# -*- coding: utf-8 -*-
"""目标 v–F 反推核心回归：目标函数、离散约束、搜索复现与取消。"""

from __future__ import annotations

import json
import math
import os
import random
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import channel_flow as cf  # noqa: E402
import coupling as cp  # noqa: E402
import optimization as opt  # noqa: E402


BASE = ((18.0, 36.0, 0.15),)
KNOWN = ((18.0, 42.0, 0.25), (18.0, 36.0, 0.15))
VELOCITIES = (0.05, 0.15, 0.30)


def synthetic_force(layers, v_mps):
    stiffness = sum((dout / 42.0) ** 2 * (t / 0.25) ** 3
                    for _din, dout, t in layers)
    return 120.0 * stiffness * (v_mps / 0.10) ** 0.8


class SyntheticEvaluator:
    """可解析、稳定的伪正向器；只用于验证搜索，不模拟物理。"""

    def __init__(self):
        self.calls = 0
        self.fidelities = []

    def __call__(self, layers, points, *, fidelity, cancel_event=None,
                 point_progress=None):
        self.calls += 1
        self.fidelities.append(fidelity)
        rows = []
        for index, point in enumerate(points):
            if cancel_event is not None and cancel_event.is_set():
                raise opt.OptimizationCancelled()
            force = synthetic_force(layers, point.v_mps)
            rows.append({
                "v_mps": point.v_mps,
                "F_N": force,
                "Q_m3s": 0.0,
                "Q_bypass_m3s": 0.0,
                "dp_MPa": force / 1000.0,
                "h_port_um": 100.0,
                "w_tip_um": 50.0,
                "iterations": 3,
                "residual_um": 0.5,
                "converged": True,
                "warnings": [],
            })
            if point_progress is not None:
                point_progress(index + 1, len(points),
                               fidelity=fidelity, point=rows[-1])
        return opt.Evaluation(points=rows)


class FidelityShiftEvaluator(SyntheticEvaluator):
    """Only the known stack is correct at verify fidelity."""

    def __call__(self, layers, points, *, fidelity, cancel_event=None,
                 point_progress=None):
        effective = KNOWN if fidelity == "verify" and tuple(layers) == KNOWN \
            else BASE
        return super().__call__(
            effective, points, fidelity=fidelity,
            cancel_event=cancel_event, point_progress=point_progress)


def target_points():
    return [
        opt.TargetPoint(v, synthetic_force(KNOWN, v), 1.0, 1.0)
        for v in VELOCITIES
    ]


def catalog():
    return opt.ShimCatalog(
        d_in_mm=18.0,
        d_out_mm=(36.0, 42.0),
        t_mm=(0.15, 0.25),
        min_layers=1,
        max_layers=2,
        max_total_t_mm=0.50,
    )


class ObjectiveTest(unittest.TestCase):
    def test_near_zero_uses_force_floor(self):
        targets = [opt.TargetPoint(0.1, 0.0, tolerance_pct=1.0)]
        evaluation = opt.Evaluation(points=[{"F_N": 0.2, "converged": True}])
        metrics = opt.score_curve(targets, evaluation)
        self.assertAlmostEqual(metrics["rmse_normalized"], 0.2 / 5.0)
        self.assertEqual(metrics["out_of_band_count"], 1)

    def test_weight_and_band(self):
        targets = [
            opt.TargetPoint(0.1, 100.0, weight=3.0, tolerance_pct=10.0),
            opt.TargetPoint(0.2, 200.0, weight=1.0, tolerance_pct=10.0),
        ]
        evaluation = opt.Evaluation(points=[
            {"F_N": 105.0, "converged": True},
            {"F_N": 240.0, "converged": True},
        ])
        metrics = opt.score_curve(targets, evaluation)
        self.assertEqual(metrics["out_of_band_count"], 1)
        self.assertTrue(metrics["points"][0]["within_band"])
        self.assertFalse(metrics["points"][1]["within_band"])
        expect = math.sqrt((3 * 0.05 ** 2 + 0.20 ** 2) / 4.0)
        self.assertAlmostEqual(metrics["rmse_normalized"], expect)

    def test_nonconverged_never_matches_band(self):
        targets = [opt.TargetPoint(0.1, 100.0)]
        evaluation = opt.Evaluation(points=[
            {"F_N": 100.0, "converged": False},
        ])
        metrics = opt.score_curve(targets, evaluation)
        self.assertFalse(metrics["all_within_band"])

    def test_representative_points_keep_endpoints_and_weight(self):
        points = [
            opt.TargetPoint(0.01 * (index + 1), 10.0 * (index + 1),
                            weight=(7.0 if index == 7 else 1.0))
            for index in range(10)
        ]
        selected = opt._representative_points(points, 6)
        self.assertEqual(len(selected), 6)
        self.assertEqual(selected[0], points[0])
        self.assertEqual(selected[-1], points[-1])
        self.assertIn(points[7], selected)


class CatalogAndMutationTest(unittest.TestCase):
    def setUp(self):
        self.piston = cf.demo_piston()
        self.cat = catalog()
        self.items = self.cat.items(self.piston)

    def test_catalog_filters_geometry(self):
        bad = opt.ShimCatalog(18.0, (18.0, 50.0), (0.10,),
                              min_layers=1, max_layers=3,
                              max_total_t_mm=1.0)
        with self.assertRaises(opt.OptimizationError):
            bad.validate(self.piston)

    def test_invalid_base_rejected(self):
        with self.assertRaises(opt.OptimizationError):
            opt.optimize_vf(
                base_layers=((18, 42, 0.25), (18, 36, 0.15),
                             (18, 30, 0.15)),
                target_points=target_points(),
                catalog=self.cat,
                piston=self.piston,
                effort="fast",
                max_evaluations=10,
                evaluator=SyntheticEvaluator(),
            )

    def test_all_mutations_remain_legal(self):
        rng = random.Random(7)
        base = ((18.0, 42.0, 0.25), (18.0, 36.0, 0.15))
        cat = opt.ShimCatalog(18.0, (36.0, 40.0, 42.0),
                              (0.10, 0.15, 0.20, 0.25),
                              min_layers=1, max_layers=3,
                              max_total_t_mm=0.60)
        for op in ("replace", "insert", "delete", "move", "swap", "duplicate"):
            layers = opt._mutate(base, self.items, cat, rng, op=op)
            self.assertGreaterEqual(len(layers), cat.min_layers)
            self.assertLessEqual(len(layers), cat.max_layers)
            self.assertLessEqual(sum(x[2] for x in layers),
                                 cat.max_total_t_mm + 1e-12)
            for din, dout, t in layers:
                self.assertLess(din, dout)
                self.assertGreater(t, 0)

    def test_engineering_cost_identity_and_changes(self):
        self.assertEqual(opt.engineering_cost(KNOWN, KNOWN), 0.0)
        changed = ((18.0, 36.0, 0.15),)
        self.assertGreater(opt.engineering_cost(KNOWN, changed), 0.0)

    def test_pareto_dominance(self):
        def rec(cid, rmse, cost, layers):
            metrics = {"rmse_normalized": rmse, "valid": True}
            return opt.Candidate(tuple(layers), opt.Evaluation(points=[]),
                                 metrics, cost, "verify", candidate_id=cid)

        records = [
            rec("a", 0.01, 0.5, [(18, 42, .25), (18, 36, .15)]),
            rec("b", 0.02, 0.1, [(18, 36, .15)]),
            rec("c", 0.03, 0.7, [(18, 42, .25)]),
        ]
        pareto = {records[i].candidate_id for i in opt.pareto_indices(records)}
        self.assertIn("a", pareto)
        self.assertIn("b", pareto)
        self.assertNotIn("c", pareto)


class SearchTest(unittest.TestCase):
    def run_search(self, seed=11):
        evaluator = SyntheticEvaluator()
        out = opt.optimize_vf(
            base_layers=BASE,
            target_points=target_points(),
            catalog=catalog(),
            piston=cf.demo_piston(),
            effort="fast",
            seed=seed,
            max_evaluations=80,
            verify_top_k=2,
            tolerance_pct=1.0,
            evaluator=evaluator,
            progress=lambda _event: None,
        )
        return out, evaluator

    def test_recovers_known_curve_and_serializes(self):
        out, evaluator = self.run_search()
        self.assertEqual(out["schema"], opt.RESULT_SCHEMA)
        self.assertEqual(out["solver"], "optimize-vf")
        self.assertTrue(out["within_tolerance"])
        self.assertEqual(out["best"]["metrics"]["out_of_band_count"], 0)
        self.assertLess(out["best"]["metrics"]["rmse_normalized"], 1e-12)
        self.assertIn("verify", evaluator.fidelities)
        self.assertTrue(out["candidates"])
        self.assertFalse(out["meta"]["model_capabilities"]["crossover"])
        json.dumps(out, allow_nan=False)

    def test_same_seed_is_deterministic(self):
        a, _ = self.run_search(seed=123)
        b, _ = self.run_search(seed=123)
        self.assertEqual(a["meta"]["best_id"], b["meta"]["best_id"])
        self.assertEqual(a["candidates"][0]["id"], b["candidates"][0]["id"])

    def test_parallel_verify_keeps_result_order(self):
        out = opt.optimize_vf(
            base_layers=BASE,
            target_points=target_points(),
            catalog=catalog(),
            piston=cf.demo_piston(),
            effort="fast",
            seed=17,
            max_evaluations=30,
            verify_top_k=2,
            tolerance_pct=1.0,
            evaluator=SyntheticEvaluator(),
            acceleration={"workers": 2, "cache": False},
        )
        self.assertTrue(out["meta"]["execution"]["parallel"])
        self.assertGreaterEqual(out["meta"]["execution"]["completed"],
                                out["meta"]["search"]["verify_top_k"])
        self.assertTrue(out["within_tolerance"])

    def test_cancel_before_search(self):
        event = opt.cancel_event()
        event.set()
        with self.assertRaises(opt.OptimizationCancelled):
            opt.optimize_vf(
                base_layers=BASE,
                target_points=target_points(),
                catalog=catalog(),
                piston=cf.demo_piston(),
                effort="fast",
                max_evaluations=20,
                evaluator=SyntheticEvaluator(),
                cancel_event=event,
            )

    def test_baseline_is_protected_when_vk_ranking_shifts(self):
        out = opt.optimize_vf(
            base_layers=KNOWN,
            target_points=target_points(),
            catalog=catalog(),
            piston=cf.demo_piston(),
            effort="fast",
            max_evaluations=30,
            verify_top_k=1,
            tolerance_pct=1.0,
            evaluator=FidelityShiftEvaluator(),
        )
        self.assertEqual(tuple(
            (x["d_in_mm"], x["d_out_mm"], x["t_mm"])
            for x in out["best"]["layers"]), KNOWN)
        self.assertTrue(out["within_tolerance"])


class RealEvaluatorTest(unittest.TestCase):
    def test_flow_evaluator_contract(self):
        piston, fluid = cf.demo_piston(), cf.DEMO_FLUID
        spec = cp.IterationSpec(n_radial=8, n_theta=8, max_iter=20,
                                tol_um=2.0)
        evaluator = opt.FlowCurveEvaluator(
            piston, fluid, screen_spec=spec, verify_spec=spec,
            cache_enabled=False)
        points = [opt.TargetPoint(0.05, 1.0), opt.TargetPoint(0.15, 1.0)]
        evaluation = evaluator(
            ((18, 42, 0.25), (18, 36, 0.20), (18, 30, 0.20)),
            points, fidelity="screen")
        self.assertTrue(evaluation.valid)
        self.assertEqual(len(evaluation.points), 2)
        self.assertTrue(all(p["F_N"] > 0 for p in evaluation.points))
        json.dumps(evaluation.as_dict(), allow_nan=False)

    def test_real_evaluator_cancels_between_points(self):
        piston, fluid = cf.demo_piston(), cf.DEMO_FLUID
        spec = cp.IterationSpec(n_radial=8, n_theta=8, max_iter=20,
                                tol_um=2.0)
        evaluator = opt.FlowCurveEvaluator(
            piston, fluid, screen_spec=spec, verify_spec=spec,
            cache_enabled=False)
        event = opt.cancel_event()

        def progress(done, _total, **_kwargs):
            if done >= 1:
                event.set()

        with self.assertRaises(opt.OptimizationCancelled):
            evaluator(
                ((18, 42, 0.25), (18, 36, 0.20), (18, 30, 0.20)),
                [opt.TargetPoint(0.05, 1.0), opt.TargetPoint(0.15, 1.0),
                 opt.TargetPoint(0.25, 1.0)],
                fidelity="screen",
                cancel_event=event,
                point_progress=progress,
            )

    def test_curve_cache_hit_returns_identical_copy(self):
        piston, fluid = cf.demo_piston(), cf.DEMO_FLUID
        spec = cp.IterationSpec(n_radial=8, n_theta=8, max_iter=20,
                                tol_um=2.0, kernel="layered2d")
        evaluator = opt.FlowCurveEvaluator(
            piston, fluid, screen_spec=spec, verify_spec=spec,
            cache_enabled=True)
        points = [opt.TargetPoint(0.05, 1.0),
                  opt.TargetPoint(0.15, 1.0),
                  opt.TargetPoint(0.25, 1.0)]
        layers = ((18, 42, 0.25), (18, 36, 0.20), (18, 30, 0.20))
        first = evaluator(layers, points, fidelity="screen")
        second = evaluator(layers, points, fidelity="screen")
        self.assertFalse(first.cache_hit)
        self.assertTrue(second.cache_hit)
        self.assertEqual(first.points, second.points)


if __name__ == "__main__":
    unittest.main(verbosity=2)
