# -*- coding: utf-8 -*-
"""In-process background job registry for long-running optimizations."""

from __future__ import annotations

import copy
import threading
import time
import traceback
import uuid
from collections import OrderedDict
from typing import Any, Callable


class JobConflict(RuntimeError):
    """Another optimization is already running."""


class JobNotFound(KeyError):
    pass


class JobManager:
    """Keep one CPU-heavy optimization and the latest finished jobs in memory."""

    def __init__(self, keep: int = 12):
        self._keep = max(2, int(keep))
        self._lock = threading.RLock()
        self._jobs: OrderedDict[str, dict[str, Any]] = OrderedDict()
        self._active_id: str | None = None
        self._cancel_events: dict[str, threading.Event] = {}

    def active_id(self) -> str | None:
        with self._lock:
            return self._active_id

    def has_active(self) -> bool:
        return self.active_id() is not None

    def start(self, worker: Callable[[threading.Event, Callable[[dict], None]], dict]):
        with self._lock:
            if self._active_id is not None:
                raise JobConflict(self._active_id)
            job_id = uuid.uuid4().hex[:12]
            cancel_event = threading.Event()
            now = time.time()
            self._jobs[job_id] = {
                "job_id": job_id,
                "status": "queued",
                "stage": "queued",
                "progress": 0.0,
                "message": "任务已排队",
                "created_at": now,
                "started_at": None,
                "finished_at": None,
                "elapsed_ms": 0.0,
                "best_summary": None,
                "result": None,
                "error": None,
                "partial": False,
            }
            self._active_id = job_id
            self._cancel_events[job_id] = cancel_event
            self._trim_locked()
        thread = threading.Thread(
            target=self._run,
            args=(job_id, worker, cancel_event),
            name=f"shimtuner-optimize-{job_id}",
            daemon=True,
        )
        thread.start()
        return job_id

    def _run(self, job_id, worker, cancel_event):
        t0 = time.perf_counter()
        self._update(job_id, status="running", stage="prepare",
                     message="正在校验目标与阀片库", started_at=time.time())

        def progress(patch: dict[str, Any]):
            allowed = {
                "stage", "progress", "message", "best_summary", "partial",
            }
            clean = {k: v for k, v in patch.items() if k in allowed}
            self._update(job_id, **clean)

        try:
            result = worker(cancel_event, progress)
            cancelled = bool(cancel_event.is_set()
                             or (isinstance(result, dict)
                                 and result.get("cancelled")))
            patch: dict[str, Any] = {
                "result": result,
                "finished_at": time.time(),
                "elapsed_ms": round((time.perf_counter() - t0) * 1e3, 1),
                "progress": 1.0 if not cancelled else
                    float(self._snapshot(job_id).get("progress") or 0.0),
                "partial": cancelled,
            }
            if cancelled:
                patch.update(status="cancelled", stage="cancelled",
                             message="任务已取消")
            else:
                patch.update(status="done", stage="done", message="优化完成")
            self._finish(job_id, **patch)
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            self._finish(
                job_id,
                status="failed",
                stage="failed",
                message=f"优化失败: {exc}",
                error=str(exc),
                finished_at=time.time(),
                elapsed_ms=round((time.perf_counter() - t0) * 1e3, 1),
            )
    def _finish(self, job_id: str, **patch):
        """Publish a terminal state and release the active slot atomically."""
        with self._lock:
            self._jobs[job_id].update(patch)
            if self._active_id == job_id:
                self._active_id = None
            self._cancel_events.pop(job_id, None)
            self._trim_locked()

    def _update(self, job_id: str, **patch):
        with self._lock:
            job = self._jobs[job_id]
            job.update(patch)

    def _snapshot(self, job_id: str) -> dict[str, Any]:
        return copy.deepcopy(self._jobs[job_id])

    def get(self, job_id: str) -> dict[str, Any]:
        with self._lock:
            if job_id not in self._jobs:
                raise JobNotFound(job_id)
            return self._snapshot(job_id)

    def cancel(self, job_id: str) -> dict[str, Any]:
        with self._lock:
            if job_id not in self._jobs:
                raise JobNotFound(job_id)
            if self._jobs[job_id]["status"] in ("done", "failed", "cancelled"):
                return self._snapshot(job_id)
            if self._active_id != job_id:
                return self._snapshot(job_id)
            event = self._cancel_events.get(job_id)
            if event is not None:
                event.set()
                self._jobs[job_id].update(
                    status="cancelling", stage="cancelling",
                    message="正在结束当前求解点…")
            return self._snapshot(job_id)

    def _trim_locked(self):
        finished = [jid for jid, job in self._jobs.items()
                    if job["status"] in ("done", "failed", "cancelled")]
        while len(self._jobs) > self._keep and finished:
            jid = finished.pop(0)
            if jid == self._active_id:
                continue
            self._jobs.pop(jid, None)


MANAGER = JobManager()
