# -*- coding: utf-8 -*-
"""Fast axisymmetric ranking must stay within 0.65% of 2D 16x12 force."""

from __future__ import annotations

import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import channel_flow as cf  # noqa: E402
import coupling as cp  # noqa: E402
import optimization as opt  # noqa: E402


class AxisymmetricCalibrationTest(unittest.TestCase):
    def test_linear_screen_matrix_stays_within_half_percent(self):
        piston, fluid = cf.demo_piston(), cf.DEMO_FLUID
        screen = cp.IterationSpec(
            n_radial=12, n_theta=12, nl=False, kernel="auto")
        verify = cp.IterationSpec(
            n_radial=12, n_theta=12, nl=False, kernel="layered2d")
        evaluator = opt.FlowCurveEvaluator(
            piston, fluid, screen_spec=screen, verify_spec=verify,
            cache_enabled=False)
        candidates = (
            ((18, 42, 0.30),),
            ((18, 42, 0.25), (18, 36, 0.20), (18, 30, 0.20)),
            ((18, 42, 0.15), (18, 42, 0.15),
             (18, 36, 0.15), (18, 30, 0.15)),
        )
        point = [opt.TargetPoint(0.15, 1.0)]
        for layers in candidates:
            fast = evaluator(layers, point, fidelity="screen")
            ref = evaluator(layers, point, fidelity="verify")
            self.assertLessEqual(
                abs(fast.points[0]["F_N"] / ref.points[0]["F_N"] - 1.0),
                0.0065)

    def test_six_point_curve_stays_within_half_percent(self):
        piston, fluid = cf.demo_piston(), cf.DEMO_FLUID
        screen = cp.IterationSpec(
            n_radial=16, n_theta=12, nl=True, nl_tol=1e-4,
            max_iter=30, kernel="auto")
        verify = cp.IterationSpec(
            n_radial=16, n_theta=12, nl=True, nl_tol=1e-4,
            max_iter=30, kernel="layered2d")
        evaluator = opt.FlowCurveEvaluator(
            piston, fluid, screen_spec=screen, verify_spec=verify,
            cache_enabled=False)
        velocities = (0.05, 0.09, 0.13, 0.17, 0.21, 0.25)
        points = [opt.TargetPoint(v, 1.0) for v in velocities]
        layers = ((18, 42, 0.25), (18, 36, 0.20), (18, 30, 0.20))
        fast = evaluator(layers, points, fidelity="screen")
        ref = evaluator(layers, points, fidelity="verify")
        for got, expected in zip(fast.points, ref.points):
            self.assertLessEqual(
                abs(got["F_N"] / expected["F_N"] - 1.0), 0.0065)

    def test_one_point_candidate_matrix(self):
        piston, fluid = cf.demo_piston(), cf.DEMO_FLUID
        candidates = (
            ((18, 42, 0.30),),
            ((18, 42, 0.25), (18, 36, 0.20), (18, 30, 0.20)),
            ((18, 42, 0.20), (18, 36, 0.15)),
            ((18, 42, 0.15), (18, 42, 0.15),
             (18, 36, 0.15), (18, 30, 0.15)),
            ((18, 42, 0.10), (18, 40, 0.10), (18, 38, 0.10),
             (18, 36, 0.10), (18, 32, 0.10)),
        )
        screen = cp.IterationSpec(
            n_radial=16, n_theta=12, nl=True, nl_tol=1e-4,
            max_iter=30, kernel="auto")
        verify = cp.IterationSpec(
            n_radial=16, n_theta=12, nl=True, nl_tol=1e-4,
            max_iter=30, kernel="layered2d")
        evaluator = opt.FlowCurveEvaluator(
            piston, fluid, screen_spec=screen, verify_spec=verify,
            cache_enabled=False)
        points = [opt.TargetPoint(0.15, 1.0)]
        for layers in candidates:
            fast = evaluator(layers, points, fidelity="screen")
            ref = evaluator(layers, points, fidelity="verify")
            self.assertTrue(fast.valid and fast.all_converged)
            self.assertTrue(ref.valid and ref.all_converged)
            self.assertEqual(fast.kernel_path, "axisymmetric-calibrated")
            force_fast = fast.points[0]["F_N"]
            force_ref = ref.points[0]["F_N"]
            self.assertLessEqual(abs(force_fast / force_ref - 1.0), 0.0065)

    def test_window_load_never_uses_axisymmetric_kernel(self):
        piston, fluid = cf.demo_piston(), cf.DEMO_FLUID
        spec = cp.IterationSpec(
            n_radial=8, n_theta=48, nl=False, max_iter=20,
            window_load=True, kernel="auto")
        evaluator = opt.FlowCurveEvaluator(
            piston, fluid, screen_spec=spec, verify_spec=spec,
            cache_enabled=False)
        layers = ((18, 42, 0.25), (18, 36, 0.20), (18, 30, 0.20))
        result = evaluator(
            layers, [opt.TargetPoint(0.15, 1.0)], fidelity="screen")
        self.assertEqual(result.kernel_path, "layered2d")

    def test_large_radial_mesh_falls_back_to_2d(self):
        piston, fluid = cf.demo_piston(), cf.DEMO_FLUID
        spec = cp.IterationSpec(
            n_radial=40, n_theta=12, nl=False, max_iter=20,
            kernel="auto")
        evaluator = opt.FlowCurveEvaluator(
            piston, fluid, screen_spec=spec, verify_spec=spec,
            cache_enabled=False)
        layers = ((18, 42, 0.25), (18, 36, 0.20), (18, 30, 0.20))
        result = evaluator(
            layers, [opt.TargetPoint(0.15, 1.0)], fidelity="screen")
        self.assertEqual(result.kernel_path, "layered2d")
        self.assertTrue(any("limit 24" in reason
                            for reason in result.fallback_reasons))


if __name__ == "__main__":
    unittest.main(verbosity=2)
