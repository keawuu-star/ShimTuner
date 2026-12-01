# -*- coding: utf-8 -*-
"""2D vK layered FEM hot-path regression and micro benchmark."""

from __future__ import annotations

import os
from pathlib import Path
import sys
import time
import unittest
from unittest.mock import patch

import numpy as np
from scipy.sparse.linalg import splu as _splu

DEFL = Path(__file__).resolve().parents[1]
ROOT = DEFL.parent
FLOW = ROOT / "FlowSolver"
for path in (str(DEFL), str(FLOW)):
    if path not in sys.path:
        sys.path.insert(0, path)

import channel_flow as cf  # noqa: E402
import coupling as cp  # noqa: E402
import optimization as opt  # noqa: E402
import shim_layered as layered  # noqa: E402


LAYERS = ((18, 42, 0.25), (18, 36, 0.20), (18, 30, 0.20))
REFERENCE_F = (
    85.43525620530646,
    236.00417663355555,
    400.1970022280692,
)


def make_evaluator(nr: int = 8):
    spec = cp.IterationSpec(
        n_radial=nr, n_theta=12, nl=True, nl_tol=1e-4, max_iter=30)
    return opt.FlowCurveEvaluator(
        cf.demo_piston(), cf.DEMO_FLUID,
        screen_spec=spec, verify_spec=spec)


class LayeredPerfRegression(unittest.TestCase):
    def test_vk_curve_matches_pre_optimization_reference(self):
        evaluator = make_evaluator(8)
        points = [
            opt.TargetPoint(v, 1.0) for v in (0.05, 0.15, 0.25)
        ]
        result = evaluator(LAYERS, points, fidelity="verify")
        self.assertTrue(result.valid)
        self.assertTrue(result.all_converged)
        actual = [p["F_N"] for p in result.points]
        np.testing.assert_allclose(actual, REFERENCE_F, rtol=1e-9, atol=1e-9)

    def test_nl_preparation_is_cached(self):
        stack = layered.LayeredStack(
            LAYERS, n_elem_base_radial=8, n_theta=12,
            clamp_radius_mm=9, nl=True, load_layer=2)
        first = stack._prep_nl()
        second = stack._prep_nl()
        self.assertIs(first, second)
        self.assertTrue(first[0]["gauss"][0][0].flags.c_contiguous)

    def test_nl_template_is_shared_across_identical_stacks(self):
        layered.clear_prep_cache()
        first = layered.LayeredStack(
            LAYERS, n_elem_base_radial=8, n_theta=12,
            clamp_radius_mm=9, nl=True, load_layer=2)
        first._prep_nl()
        second = layered.LayeredStack(
            LAYERS, n_elem_base_radial=8, n_theta=12,
            clamp_radius_mm=9, nl=True, load_layer=2)
        second._prep_nl()
        stats = layered.prep_cache_stats()
        self.assertGreaterEqual(stats["hits"], 1)

    def test_mmd_ata_lu_is_used_for_newton(self):
        stack = layered.LayeredStack(
            LAYERS, n_elem_base_radial=8, n_theta=12,
            clamp_radius_mm=9, nl=True, load_layer=2)
        stack.set_pressure(lambda _r, _theta: -1.0e5)
        calls = []

        def capture(matrix, **kwargs):
            calls.append(dict(kwargs))
            return _splu(matrix, **kwargs)

        with patch.object(layered, "splu", side_effect=capture):
            stack.solve(1.0, n_steps=1, tol=1e-4)
        self.assertTrue(calls)
        self.assertTrue(all(c.get("permc_spec") == "MMD_ATA" for c in calls))

    def test_geometric_block_solver_residual(self):
        stack = layered.LayeredStack(
            LAYERS, n_elem_base_radial=8, n_theta=12,
            clamp_radius_mm=9, nl=True, load_layer=2)
        active = np.ones(stack.n_pairs, dtype=bool)
        r, K, _, _ = stack.assemble(
            np.zeros(stack.n_dof), 1.0, True, active)
        du = _splu(K, permc_spec="MMD_ATA").solve(-r)
        residual = np.linalg.norm(K @ du + r)
        self.assertLess(residual / max(np.linalg.norm(r), 1e-30), 1e-8)

    def test_loose_vk_solver_tolerance_is_below_half_percent(self):
        values = []
        for tol in (1e-4, 1e-3):
            stack = layered.LayeredStack(
                list(reversed(LAYERS)), n_elem_base_radial=8, n_theta=12,
                clamp_radius_mm=9, nl=True, load_layer=2)
            stack.set_pressure(lambda _r, _theta: -1.0e5)
            stack.solve(1.0, n_steps=1, tol=tol)
            values.append(float(stack.w_matrix(2)[-1, 0]))
        self.assertLessEqual(abs(values[1] / values[0] - 1.0), 0.005)

    def test_assembly_microbenchmark(self):
        stack = layered.LayeredStack(
            LAYERS, n_elem_base_radial=16, n_theta=12,
            clamp_radius_mm=9, nl=True, load_layer=2)
        active = np.ones(stack.n_pairs, dtype=bool)
        U = np.zeros(stack.n_dof)
        stack.assemble(U, 1.0, True, active)  # warm preparation
        elapsed = []
        for _ in range(3):
            t0 = time.perf_counter()
            stack.assemble(U, 1.0, True, active)
            elapsed.append(time.perf_counter() - t0)
        # Broad machine-independent guard; detailed before/after timing lives
        # in this module's __main__ benchmark output.
        self.assertLess(float(np.median(elapsed)), 1.0)


def benchmark():
    print("2D layered vK benchmark: 3 target points, 16x12")
    evaluator = make_evaluator(16)
    points = [opt.TargetPoint(v, 1.0) for v in (0.05, 0.15, 0.25)]
    t0 = time.perf_counter()
    result = evaluator(LAYERS, points, fidelity="verify")
    elapsed = time.perf_counter() - t0
    print(f"elapsed={elapsed:.3f}s converged={result.all_converged}")
    print("F_N", [round(p["F_N"], 9) for p in result.points])


if __name__ == "__main__":
    unittest.main(verbosity=2)
