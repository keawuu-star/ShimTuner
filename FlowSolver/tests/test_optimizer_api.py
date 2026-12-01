# -*- coding: utf-8 -*-
"""逆优化后台任务 API 的轻量回归（不运行真实 FEM）。"""

from __future__ import annotations

import os
import sys
import threading
import time
import unittest
from unittest.mock import patch

from fastapi import HTTPException
from pydantic import ValidationError

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from backend import app as backend_app  # noqa: E402
from backend import service  # noqa: E402
from backend.jobs import JobManager  # noqa: E402
from backend.schemas import OptimizeRequest  # noqa: E402


def optimize_request() -> OptimizeRequest:
    return OptimizeRequest(
        layers=[
            {"d_in_mm": 18, "d_out_mm": 42, "t_mm": 0.25},
            {"d_in_mm": 18, "d_out_mm": 36, "t_mm": 0.20},
            {"d_in_mm": 18, "d_out_mm": 30, "t_mm": 0.20},
        ],
        target={
            "tolerance_pct": 10,
            "points": [
                {"v_mps": 0.05, "F_N": 68.8},
                {"v_mps": 0.15, "F_N": 146.3},
                {"v_mps": 0.25, "F_N": 212.1},
            ],
        },
        catalog={
            "d_in_mm": 18,
            "d_out_mm": [30, 36, 42],
            "t_mm": [0.20, 0.25],
            "min_layers": 1,
            "max_layers": 5,
            "max_total_t_mm": 2.0,
        },
        search={"effort": "fast", "max_evaluations": 20},
        verify={"nl": False, "n_radial": 8, "n_theta": 8,
                "max_iter": 10},
    )


class OptimizeApiTest(unittest.TestCase):
    def tearDown(self):
        active = backend_app.MANAGER.active_id()
        if active:
            backend_app.MANAGER.cancel(active)
            deadline = time.time() + 3
            while backend_app.MANAGER.active_id() and time.time() < deadline:
                time.sleep(0.02)

    def test_job_completes_and_can_be_read(self):
        def fake_optimize(_req, cancel_event=None, progress=None):
            if progress:
                progress({"stage": "search", "progress": 0.5,
                          "message": "半程", "best_summary": {"id": "x"}})
            return {"solver": "optimize-vf", "ok": True}

        with patch.object(backend_app.service, "validate_optimize"), \
                patch.object(backend_app.service, "optimize",
                             side_effect=fake_optimize):
            created = backend_app.start_optimize(optimize_request())
            self.assertEqual(created["status"], "queued")
            job_id = created["job_id"]

        deadline = time.time() + 3
        status = None
        while time.time() < deadline:
            status = backend_app.optimize_status(job_id)
            if status["status"] in ("done", "failed"):
                break
            time.sleep(0.02)
        self.assertIsNotNone(status)
        self.assertEqual(status["status"], "done")
        self.assertTrue(status["result"]["ok"])
        self.assertEqual(status["result"]["solver"], "optimize-vf")

    def test_active_job_blocks_other_solves_and_can_cancel(self):
        started = threading.Event()

        def blocked(_req, cancel_event=None, progress=None):
            started.set()
            cancel_event.wait(2.0)
            return {
                "solver": "optimize-vf",
                "status": "cancelled",
                "cancelled": True,
            }

        with patch.object(backend_app.service, "validate_optimize"), \
                patch.object(backend_app.service, "optimize",
                             side_effect=blocked):
            created = backend_app.start_optimize(optimize_request())
            self.assertTrue(started.wait(1.0))
            with self.assertRaises(HTTPException) as ctx:
                backend_app.fv_curve(None)
            self.assertEqual(ctx.exception.status_code, 409)
            with self.assertRaises(HTTPException) as ctx2:
                backend_app.start_optimize(optimize_request())
            self.assertEqual(ctx2.exception.status_code, 409)
            cancelled = backend_app.cancel_optimize(created["job_id"])
            self.assertEqual(cancelled["status"], "cancelling")

        deadline = time.time() + 3
        status = None
        while time.time() < deadline:
            status = backend_app.optimize_status(created["job_id"])
            if status["status"] == "cancelled":
                break
            time.sleep(0.02)
        self.assertIsNotNone(status)
        self.assertEqual(status["status"], "cancelled")
        self.assertTrue(status["partial"])

    def test_unknown_job_is_404(self):
        with self.assertRaises(HTTPException) as ctx:
            backend_app.optimize_status("missing-job")
        self.assertEqual(ctx.exception.status_code, 404)

    def test_cancel_after_terminal_state_is_noop(self):
        manager = JobManager()
        release = threading.Event()
        job_id = manager.start(
            lambda _cancel, _progress: (release.wait(1.0),
                                        {"solver": "optimize-vf"})[1])
        release.set()
        deadline = time.time() + 2
        while manager.active_id() and time.time() < deadline:
            time.sleep(0.01)
        self.assertEqual(manager.get(job_id)["status"], "done")
        self.assertEqual(manager.cancel(job_id)["status"], "done")
        self.assertIsNone(manager.active_id())

    def test_semantic_validation_and_real_low_budget(self):
        req = optimize_request()
        service.validate_optimize(req)
        bad = optimize_request()
        bad.catalog.d_out_mm = [40, 42]
        with self.assertRaises(service.ValidationError):
            service.validate_optimize(bad)
        bad_layers = optimize_request()
        bad_layers.catalog.min_layers = 4
        bad_layers.catalog.max_layers = 5
        with self.assertRaises(service.ValidationError):
            service.validate_optimize(bad_layers)

        events = []
        out = service.optimize(
            req,
            cancel_event=threading.Event(),
            progress=events.append,
        )
        self.assertEqual(out["solver"], "optimize-vf")
        self.assertTrue(out["meta"]["verified"])
        self.assertLessEqual(
            out["best"]["metrics"]["out_of_band_count"], 3)
        self.assertTrue(events)
        self.assertEqual(events[-1]["stage"], "done")

    def test_acceleration_contract(self):
        req = optimize_request()
        payload = req.model_dump()
        payload["acceleration"] = {
            "fast_axisymmetric": True, "cache": False, "workers": "auto"}
        req = OptimizeRequest(**payload)
        self.assertEqual(req.acceleration.workers, "auto")
        self.assertFalse(req.acceleration.cache)
        with self.assertRaises(ValidationError):
            payload["acceleration"]["workers"] = 3
            OptimizeRequest(**payload)
        with self.assertRaises(ValidationError):
            payload["acceleration"]["workers"] = True
            OptimizeRequest(**payload)


if __name__ == "__main__":
    unittest.main(verbosity=2)
