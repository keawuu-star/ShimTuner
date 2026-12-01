# -*- coding: utf-8 -*-
"""Cache and explicit process-parallel execution regression."""

from __future__ import annotations

import os
import sys
import threading
import time
import unittest
from unittest.mock import patch

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import execution  # noqa: E402
from execution import LRUCache, evaluate_many, explain_workers  # noqa: E402


class ValueEvaluator:
    def __call__(self, layers, points, *, fidelity, cancel_event=None,
                 point_progress=None):
        return {"value": sum(layer[0] for layer in layers),
                "fidelity": fidelity}


class SlowEvaluator(ValueEvaluator):
    def __call__(self, layers, points, *, fidelity, cancel_event=None,
                 point_progress=None):
        time.sleep(0.4)
        return super().__call__(
            layers, points, fidelity=fidelity,
            cancel_event=cancel_event, point_progress=point_progress)


class ExecutionTest(unittest.TestCase):
    def test_cache_copy_and_lru_eviction(self):
        cache = LRUCache(2)
        source = {"x": [1]}
        cache.put("a", source)
        source["x"].append(2)
        got = cache.get("a")
        self.assertEqual(got, {"x": [1]})
        got["x"].append(3)
        self.assertEqual(cache.get("a"), {"x": [1]})
        cache.put("b", 2)
        cache.put("c", 3)
        self.assertIsNone(cache.get("a"))
        self.assertEqual(cache.stats()["hits"], 2)

    def test_worker_resolution(self):
        info = explain_workers("auto")
        self.assertEqual(info["resolved"],
                         min(6, max(2, (os.cpu_count() or 2) // 4)))
        self.assertEqual(explain_workers(1)["resolved"], 1)
        self.assertEqual(explain_workers(3)["resolved"], 3)
        self.assertEqual(explain_workers(8)["resolved"], 1)

    def test_process_results_are_stable_and_ordered(self):
        jobs = [
            ([(value, 2, 3)], [1, 2], "verify")
            for value in (5, 1, 3, 2)
        ]
        out, meta = evaluate_many(
            ValueEvaluator(), jobs, workers=2, poll_seconds=0.01)
        self.assertEqual([row["value"] for row in out], [5, 1, 3, 2])
        self.assertEqual(meta["workers"], 2)
        self.assertEqual(meta["completed"], 4)

    def test_cancel_before_pool_start(self):
        event = threading.Event()
        event.set()
        out, meta = evaluate_many(
            ValueEvaluator(),
            [([(1, 2, 3)], [1], "verify")] * 3,
            workers=2,
            cancel_event=event,
            poll_seconds=0.01,
        )
        self.assertEqual(out, [])
        self.assertEqual(meta["completed"], 0)

    def test_cancel_terminates_running_pool(self):
        event = threading.Event()
        threading.Timer(0.12, event.set).start()
        started = time.perf_counter()
        out, meta = evaluate_many(
            SlowEvaluator(),
            [([(1, 2, 3)], [1], "verify")] * 4,
            workers=2,
            cancel_event=event,
            poll_seconds=0.01,
        )
        self.assertLess(time.perf_counter() - started, 2.0)
        self.assertLess(len(out), 4)
        self.assertLess(meta["completed"], 4)

    def test_spawn_failure_falls_back_sequentially(self):
        with patch.object(execution.mp, "get_context",
                          side_effect=OSError("spawn unavailable")):
            out, meta = evaluate_many(
                ValueEvaluator(),
                [([(1, 2, 3)], [1], "verify")] * 3,
                workers=2,
            )
        self.assertEqual(len(out), 3)
        self.assertEqual(meta["mode"], "sequential-fallback")
        self.assertIn("spawn unavailable", meta["fallback_reason"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
