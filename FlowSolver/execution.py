# -*- coding: utf-8 -*-
"""Execution helpers for cached and explicitly parallel curve evaluations."""

from __future__ import annotations

import copy
import multiprocessing as mp
import os
import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Iterable, Sequence
from typing import Any


class LRUCache:
    """Small thread-safe LRU store; callers decide key and invalidation."""

    def __init__(self, capacity: int):
        self.capacity = max(1, int(capacity))
        self._data: OrderedDict[Any, Any] = OrderedDict()
        self._lock = threading.RLock()
        self.hits = 0
        self.misses = 0

    def get(self, key, default=None):
        with self._lock:
            if key not in self._data:
                self.misses += 1
                return default
            value = self._data.pop(key)
            self._data[key] = value
            self.hits += 1
            return copy.deepcopy(value)

    def put(self, key, value):
        with self._lock:
            self._data.pop(key, None)
            self._data[key] = copy.deepcopy(value)
            while len(self._data) > self.capacity:
                self._data.popitem(last=False)

    def clear(self):
        with self._lock:
            self._data.clear()

    def stats(self) -> dict[str, int]:
        with self._lock:
            return {
                "capacity": self.capacity,
                "size": len(self._data),
                "hits": int(self.hits),
                "misses": int(self.misses),
            }


CURVE_CACHE = LRUCache(512)
ASSEMBLY_TEMPLATE_CACHE = LRUCache(64)


def resolve_workers(value: int | str | None) -> int:
    """Resolve the explicit worker setting; ``1`` means no process pool."""
    if value is None or value == 1:
        return 1
    if value == "auto":
        return min(6, max(2, (os.cpu_count() or 2) // 4))
    workers = int(value)
    # ``auto`` may resolve to an intermediate count such as 5; this function
    # is also called again with that already-resolved integer.
    return workers if 1 <= workers <= 6 else 1


def explain_workers(value: int | str | None) -> dict[str, Any]:
    requested = "auto" if value == "auto" else int(value or 1)
    return {
        "requested": requested,
        "resolved": resolve_workers(value),
        "cpu_count": os.cpu_count(),
    }


def _worker_evaluate(task):
    """Spawn-safe module-level worker.

    ``task`` is ``(evaluator, layers, points, fidelity)``.  No closure or
    callback is sent to the child, keeping Windows spawn deterministic.
    """
    evaluator, layers, points, fidelity = task
    try:
        result = evaluator(
            tuple(tuple(float(v) for v in layer) for layer in layers),
            list(points),
            fidelity=fidelity,
            cancel_event=None,
            point_progress=None,
        )
        return True, result
    except Exception as exc:  # noqa: BLE001 - parent decides fallback policy
        return False, f"{type(exc).__name__}: {exc}"


def evaluate_many(
    evaluator,
    jobs: Sequence[tuple[Any, Sequence[Any], str]],
    *,
    workers: int | str = 1,
    cancel_event=None,
    on_result: Callable[[int, Any], None] | None = None,
    poll_seconds: float = 0.05,
) -> tuple[list[Any], dict[str, Any]]:
    """Evaluate independent candidate curves in input order.

    Falls back to sequential evaluation if a process pool cannot start or
    crashes.  Individual evaluator failures are retried sequentially.
    """
    n = len(jobs)
    if n == 0:
        return [], {"workers": 1, "parallel": False,
                    "fallback_reason": None, "completed": 0,
                    "requested": 0, "mode": "single"}
    resolved = resolve_workers(workers)
    if resolved <= 1 or n == 1:
        out = []
        for index, (layers, points, fidelity) in enumerate(jobs):
            if cancel_event is not None and cancel_event.is_set():
                break
            out.append(evaluator(tuple(layers), list(points), fidelity=fidelity))
            if on_result is not None:
                on_result(index, out[-1])
        return out, {"workers": 1, "parallel": False,
                     "fallback_reason": None, "completed": len(out),
                     "requested": n, "mode": "single"}

    tasks = [(evaluator, layers, points, fidelity)
             for layers, points, fidelity in jobs]
    pool = None
    handles: list[Any] = []
    results: list[Any] = [None] * n
    pending = set(range(n))
    fallback_reason = None
    try:
        pool = mp.get_context("spawn").Pool(
            processes=min(resolved, n),
            maxtasksperchild=None,
        )
        handles = [pool.apply_async(_worker_evaluate, (task,))
                   for task in tasks]
        while pending:
            if cancel_event is not None and cancel_event.is_set():
                pool.terminate()
                pool.join()
                pool = None
                break
            advanced = False
            for index in list(pending):
                handle = handles[index]
                if not handle.ready():
                    continue
                ok, payload = handle.get()
                if not ok:
                    fallback_reason = (
                        f"worker {index} failed: {payload}; retried sequentially")
                    payload = evaluator(
                        tuple(jobs[index][0]), list(jobs[index][1]),
                        fidelity=jobs[index][2])
                results[index] = payload
                pending.remove(index)
                advanced = True
                if on_result is not None:
                    on_result(index, payload)
            if not advanced:
                time.sleep(max(0.005, float(poll_seconds)))
    except Exception as exc:  # noqa: BLE001
        fallback_reason = f"process pool unavailable: {exc}; used sequential"
        if pool is not None:
            try:
                pool.terminate()
                pool.join()
            except Exception:  # noqa: BLE001
                pass
            pool = None
        if cancel_event is not None and cancel_event.is_set():
            pending.clear()
        for index in sorted(pending):
            if cancel_event is not None and cancel_event.is_set():
                break
            results[index] = evaluator(
                tuple(jobs[index][0]), list(jobs[index][1]),
                fidelity=jobs[index][2])
            if on_result is not None:
                on_result(index, results[index])
        pending.clear()
    finally:
        if pool is not None:
            pool.close()
            pool.join()

    completed = [value for value in results if value is not None]
    return completed, {
        "workers": min(resolved, n),
        "parallel": fallback_reason is None and len(completed) == n,
        "fallback_reason": fallback_reason,
        "completed": len(completed),
        "requested": n,
        "mode": ("sequential-fallback" if fallback_reason
                 else "process"),
    }


__all__ = [
    "LRUCache", "CURVE_CACHE", "ASSEMBLY_TEMPLATE_CACHE",
    "resolve_workers", "explain_workers", "evaluate_many",
]
