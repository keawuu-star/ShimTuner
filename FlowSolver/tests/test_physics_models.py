# -*- coding: utf-8 -*-
"""P0 物理口径测试：legacy 不变，paper/ports/port_ring 几何与论文公式可复现."""
from __future__ import annotations

import math
import sys
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.append(str(ROOT.parent / "DeflectionSolver"))

import channel_flow as cf  # noqa: E402
import coupling as cp  # noqa: E402
from physics_models import PhysicsModelSpec  # noqa: E402


def _piston() -> cf.PistonSpec:
    return cf.PistonSpec(
        d_piston_mm=45.0, d_rod_mm=20.0, n_ports=3,
        port_width_mm=16.7, port_radial_mm=6.0, port_radius_mm=15.0,
        seat_radius_mm=8.4, deck_height_mm=0.01, shim_outer_mm=19.0,
        bypass_d_mm=2.0, bypass_n=1, bypass_Cd=0.62)


def _gap(r_m, h0_mm=0.2):
    return np.full_like(np.asarray(r_m, dtype=float), h0_mm * 1e-3)


class PhysicsModelTests(unittest.TestCase):
    def test_default_legacy_unchanged(self):
        piston = _piston()
        fluid = cf.FluidSpec(rho=850, cSt=32)
        gap = lambda r: _gap(r)
        Q = piston.area_effective_m2() * 0.4
        a = cf.solve_point(Q, piston, fluid, gap, n_grid=200,
                           flow_area_model="min_normal")
        b = cf.solve_point(Q, piston, fluid, gap, n_grid=200,
                           physics=PhysicsModelSpec())
        self.assertAlmostEqual(a.F_damper, b.F_damper, places=9)
        self.assertAlmostEqual(a.A_flow_m2, b.A_flow_m2, places=12)
        self.assertEqual(b.load_model, "legacy_full_land")

    def test_paper_r0_and_area(self):
        piston = _piston()
        spec = PhysicsModelSpec(load_model="paper_annulus",
                                flow_area_model="paper_perimeter",
                                force_model="paper_chambers",
                                compression_area_mm2=300.6)
        self.assertAlmostEqual(spec.area_mm2(piston), 300.6, places=9)
        a1 = piston.r_outer_m()
        r0 = math.sqrt(a1 * a1 - 300.6e-6 / math.pi)
        self.assertAlmostEqual(spec.r0_m(piston), r0, places=12)
        self.assertAlmostEqual(spec.r0_m(piston) * 1e3, 16.288525, places=5)
        with self.assertRaises(ValueError):
            PhysicsModelSpec(load_model="paper_annulus").area_mm2(piston)

    def test_ports_area_and_mask(self):
        piston = _piston()
        spec = PhysicsModelSpec(load_model="ports")
        expect = (3 * 16.7e-3 / 15e-3 * 0.5
                  * ((18e-3) ** 2 - (12e-3) ** 2) * 1e6)
        self.assertAlmostEqual(spec.area_mm2(piston), expect, places=6)
        r = np.array([10.0, 13.0, 15.0, 18.5]) * 1e-3
        th = np.array([0.0, math.pi / 3, 2 * math.pi / 3, 0.0])
        mask = spec.load_mask(r, th, piston)
        self.assertEqual(mask.shape, (4,))
        self.assertEqual(mask[0], 0.0)   # 内缘以内不承压
        self.assertEqual(mask[3], 0.0)   # 帘幕以外不承压
        self.assertGreater(mask[1] + mask[2], 0.0)

    def test_port_ring_area_and_mask(self):
        piston = _piston()
        spec = PhysicsModelSpec(load_model="port_ring")
        area = spec.area_mm2(piston)
        expect = (3 * 16.7e-3 / 15e-3 * 0.5
                  * ((18e-3) ** 2 - (12e-3) ** 2) * 1e6)
        self.assertAlmostEqual(area, expect, places=6)
        lo, hi = spec.ring_bounds_m(piston)
        width = area * 1e-6 / (2 * math.pi * piston.r_port_m())
        self.assertAlmostEqual(lo, piston.r_port_m() - 0.5 * width, places=12)
        self.assertAlmostEqual(hi, piston.r_port_m() + 0.5 * width, places=12)
        r = np.array([lo - 1e-5, 0.5 * (lo + hi), hi + 1e-5])
        th = np.zeros(3)
        mask = spec.load_mask(r, th, piston)
        self.assertEqual(list(mask), [0.0, 1.0, 0.0])

    def test_paper_perimeter_area(self):
        piston = _piston()
        gap = lambda x: _gap(x, 0.2)
        area, section, cand, h = cf.effective_flow_area(
            piston, gap, model="paper_perimeter", n_samples=200)
        self.assertEqual(section, "paper_perimeter")
        self.assertAlmostEqual(area, 2 * math.pi * piston.r_outer_m() * 0.2e-3,
                               places=9)

    def test_default_force_model_and_removed_experiments(self):
        self.assertEqual(PhysicsModelSpec().force_model, "pressure_drop_sum")
        with self.assertRaises(ValueError):
            PhysicsModelSpec(force_model="pressure_plus_channel")
        with self.assertRaises(ValueError):
            PhysicsModelSpec(force_model="pressure_plus_viscous")

    def test_force_models(self):
        piston = _piston()
        fluid = cf.FluidSpec(rho=850, cSt=32)
        Q = piston.area_effective_m2() * 0.4
        gap = lambda r: _gap(r)
        legacy = cf.solve_point(Q, piston, fluid, gap, n_grid=200)
        paper = cf.solve_point(
            Q, piston, fluid, gap, n_grid=200,
            physics=PhysicsModelSpec(load_model="paper_annulus",
                                     flow_area_model="paper_perimeter",
                                     force_model="paper_chambers",
                                     compression_area_mm2=300.6))
        self.assertAlmostEqual(paper.F_pressure_chambers_N,
                               paper.dp_total * piston.area_piston_m2(), places=6)
        self.assertAlmostEqual(paper.F_damper, paper.F_pressure_chambers_N,
                               places=6)
        self.assertAlmostEqual(paper.F_stack_N,
                               paper.F_load_N + paper.F_jet, places=6)
        self.assertNotAlmostEqual(legacy.F_damper, paper.F_damper, places=3)

    def test_pressure_drop_sum_is_additive(self):
        piston = _piston()
        fluid = cf.FluidSpec(rho=850, cSt=32)
        Q = piston.area_effective_m2() * 0.4
        gap = lambda r: _gap(r)
        base = cf.solve_point(Q, piston, fluid, gap, n_grid=200,
                              physics=PhysicsModelSpec(
                                  load_model="paper_annulus",
                                  flow_area_model="paper_perimeter",
                                  force_model="dp_effective",
                                  compression_area_mm2=300.6))
        summed = cf.solve_point(
            Q, piston, fluid, gap, n_grid=200,
            physics=PhysicsModelSpec(load_model="paper_annulus",
                                     flow_area_model="paper_perimeter",
                                     force_model="pressure_drop_sum",
                                     compression_area_mm2=300.6))
        self.assertAlmostEqual(summed.F_damper, base.F_damper, places=9)
        self.assertAlmostEqual(
            summed.F_pressure_component_N + summed.F_channel_component_N,
            summed.dp_total * summed.force_area_m2, places=9)
        self.assertGreater(summed.F_channel_component_N, 0.0)

    def test_service_iterate_paper_mode(self):
        from backend import service
        from backend.schemas import (FluidInput, IterateParams, IterateRequest,
                                     LayerInput, PistonInput)
        layers = ([LayerInput(d_in_mm=12, d_out_mm=38, t_mm=0.3)] * 5
                  + [LayerInput(d_in_mm=12, d_out_mm=30, t_mm=0.3),
                     LayerInput(d_in_mm=12, d_out_mm=26, t_mm=0.3),
                     LayerInput(d_in_mm=12, d_out_mm=17, t_mm=0.3),
                     LayerInput(d_in_mm=12, d_out_mm=17, t_mm=0.3)])
        req = IterateRequest(
            layers=layers,
            piston=PistonInput(
                d_piston_mm=45, d_rod_mm=20, n_ports=3,
                port_width_mm=16.7, port_radial_mm=6, port_radius_mm=15,
                clamp_diameter_mm=16.8, deck_height_mm=0.01,
                shim_outer_diameter_mm=38, bypass_d_mm=2, bypass_n=1,
                bypass_Cd=0.62),
            fluid=FluidInput(rho=850, cSt=32),
            iterate=IterateParams(
                v_mps=0.4, max_iter=30, n_radial=12, n_theta=12,
                load_model="paper_annulus",
                flow_area_model="paper_perimeter",
                force_model="paper_chambers",
                compression_area_mm2=300.6))
        out = service.iterate(req)
        self.assertTrue(out["meta"]["converged"])
        self.assertEqual(out["meta"]["load_model"], "paper_annulus")
        self.assertEqual(out["meta"]["force_model"], "paper_chambers")
        self.assertGreater(out["meta"]["F_damper"], 500.0)
        self.assertLess(out["meta"]["F_damper"], 900.0)
        # 阀片内径由活塞安装位/紧固螺栓决定，可以小于杆径；不得再报“无法套装”。
        self.assertFalse(any("内径" in w or "杆径" in w
                             for w in out["report"]["warnings"]))

        # 真实 3 窗口推荐组合：只压窗口、整圈外缘出流、论文有效面积。
        req.iterate.load_model = "ports"
        out2 = service.iterate(req)
        self.assertTrue(out2["meta"]["converged"])
        self.assertEqual(out2["meta"]["load_model"], "ports")
        # 3 窗口扇区 + 整圈外缘挠度积分；12×12 网格下约 713 N，
        # 24×12 网格下约 737 N。这里用服务默认网格，允许网格敏感度。
        self.assertAlmostEqual(out2["meta"]["F_damper"], 712.7, delta=25.0)

    def test_ports_radial_power_validation_and_mean(self):
        piston = _piston()
        spec = PhysicsModelSpec(load_model="ports", load_radial_power=1.0)
        r = np.linspace(piston.r_inner_m(), piston.r_curtain_m(), 4001)
        w = spec.radial_weight(piston, r)
        trapz = np.trapezoid if hasattr(np, "trapezoid") else np.trapz
        mean = trapz(w * r, r) / trapz(r, r)
        self.assertAlmostEqual(mean, 1.0, places=3)
        uniform = PhysicsModelSpec(load_model="ports").radial_weight(
            piston, r)
        self.assertTrue(np.allclose(uniform, 1.0))
        with self.assertRaises(ValueError):
            PhysicsModelSpec(load_model="ports", load_radial_power=-1.0)

    def test_api_accepts_physics(self):
        from backend.schemas import IterateParams, PhysicsInput
        self.assertEqual(PhysicsInput().load_model, "legacy_full_land")
        par = IterateParams(v_mps=0.1, load_model="paper_annulus",
                            force_model="paper_chambers",
                            flow_area_model="paper_perimeter",
                            compression_area_mm2=300.6)
        spec = cp.IterationSpec(physics=cf.PhysicsModelSpec(
            **par.model_dump(include={"load_model", "force_model",
                                      "flow_area_model",
                                      "load_start_radius_mm",
                                      "compression_area_mm2",
                                      "rebound_area_mm2"})))
        self.assertEqual(spec.physics.load_model, "paper_annulus")
        self.assertEqual(spec.physics.flow_area_model, "paper_perimeter")
        with self.assertRaises(ValueError):
            PhysicsModelSpec(load_model="bogus")


class CalibrationInterfaceTests(unittest.TestCase):
    def test_fixed_orifice_adds_to_bypass_area(self):
        base = cf.PistonSpec(
            d_piston_mm=45, d_rod_mm=20, n_ports=3,
            port_width_mm=16.7, port_radial_mm=6, port_radius_mm=15,
            seat_radius_mm=8.4, deck_height_mm=0.01, shim_outer_mm=19,
            bypass_d_mm=2.0, bypass_n=1, fixed_orifice_area_mm2=4.0)
        self.assertAlmostEqual(base.area_needle_m2() * 1e6, math.pi, 6)
        self.assertAlmostEqual(base.area_bypass_m2() * 1e6, math.pi + 4.0, 6)

    def test_direction_specific_cd(self):
        spec = cp.IterationSpec(C_d=0.70, C_d_rebound=0.32)
        self.assertEqual(spec.as_dict()["C_d_rebound"], 0.32)
        self.assertEqual(cp.IterationSpec(C_d=0.70).C_d_rebound, 0.70)

    def test_calibration_fixed_area_mapping(self):
        import calibration as cal
        p = dict(A_fixed_comp1_mm2=4.1, A_fixed_comp2_mm2=0.0,
                 A_fixed_reb1_mm2=0.0)
        self.assertEqual(cal._fixed_area("abs1_comp_closed", p), 4.1)
        self.assertEqual(cal._fixed_area("abs2_comp_open", p), 0.0)
        self.assertEqual(cal._fixed_area("abs1_reb_open", p), 0.0)


if __name__ == "__main__":
    unittest.main()
