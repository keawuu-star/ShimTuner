# -*- coding: utf-8 -*-
"""P2 并联支路测试：clicker/泄漏面积拆分与默认结果不变."""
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


def _piston(**kw) -> cf.PistonSpec:
    base = dict(d_piston_mm=45.0, d_rod_mm=20.0, n_ports=3,
                port_width_mm=16.7, port_radial_mm=6.0,
                port_radius_mm=15.0, seat_radius_mm=8.4,
                deck_height_mm=0.01, shim_outer_mm=19.0,
                bypass_d_mm=2.0, bypass_n=1, bypass_Cd=0.62)
    base.update(kw)
    return cf.PistonSpec(**base)


def _gap(r_m, h0_mm=0.2):
    return np.full_like(np.asarray(r_m, dtype=float), h0_mm * 1e-3)


class P2BranchTests(unittest.TestCase):
    def test_branch_areas_sum(self):
        p = _piston(fixed_orifice_area_mm2=1.0,
                    clicker_area_mm2=3.0, leak_area_mm2=2.0)
        needle = p.area_needle_m2()
        self.assertAlmostEqual(p.area_fixed_m2(), 1e-6)
        self.assertAlmostEqual(p.area_clicker_m2(), 3e-6)
        self.assertAlmostEqual(p.area_leak_m2(), 2e-6)
        self.assertAlmostEqual(p.area_bypass_m2(),
                               needle + 6e-6, places=15)

    def test_default_bypass_unchanged(self):
        p0 = _piston()
        p1 = _piston(clicker_area_mm2=0.0, leak_area_mm2=0.0)
        self.assertEqual(p0.area_bypass_m2(), p1.area_bypass_m2())
        fluid = cf.FluidSpec(rho=850, cSt=32)
        Q = p0.area_effective_m2() * 0.4
        gap = lambda r: _gap(r)
        r0 = cf.solve_split(Q, p0, fluid, gap, n_grid=120)
        r1 = cf.solve_split(Q, p1, fluid, gap, n_grid=120)
        self.assertAlmostEqual(r0.F_damper, r1.F_damper, places=8)

    def test_branch_split_conserves_flow(self):
        p = _piston(fixed_orifice_area_mm2=1.0,
                    clicker_area_mm2=3.0, leak_area_mm2=2.0)
        fluid = cf.FluidSpec(rho=850, cSt=32)
        Q = p.area_effective_m2() * 0.4
        r = cf.solve_split(Q, p, fluid, lambda r_: _gap(r_), n_grid=160)
        self.assertGreater(r.Q_bypass_m3s, 0.0)
        self.assertAlmostEqual(r.A_clicker_m2, 3e-6, places=15)
        self.assertAlmostEqual(r.A_leak_m2, 2e-6, places=15)
        self.assertAlmostEqual(
            r.Q_clicker_m3s / r.Q_bypass_m3s,
            r.A_clicker_m2 / r.A_bypass_m2, places=10)
        self.assertAlmostEqual(
            r.Q_leak_m3s / r.Q_bypass_m3s,
            r.A_leak_m2 / r.A_bypass_m2, places=10)
        self.assertAlmostEqual(
            r.Q_m3s + r.Q_bypass_m3s, Q, places=15)

    def test_schema_exposes_branch_areas(self):
        from backend.schemas import PistonInput
        p = PistonInput(clicker_area_mm2=3.0, leak_area_mm2=2.0)
        self.assertEqual(p.clicker_area_mm2, 3.0)
        self.assertEqual(p.leak_area_mm2, 2.0)

    def test_open_cd_defaults_and_api(self):
        import coupling as cp
        from backend.schemas import CoefficientInput
        spec = cp.IterationSpec(C_d=0.7, C_d_rebound=0.4)
        self.assertAlmostEqual(spec.C_d_open, 0.7)
        self.assertAlmostEqual(spec.C_d_rebound_open, 0.4)
        spec2 = cp.IterationSpec(C_d=0.7, C_d_open=0.5)
        self.assertAlmostEqual(spec2.C_d_open, 0.5)
        c = CoefficientInput(C_d_open=0.5, C_d_rebound_open=0.3)
        self.assertEqual(c.C_d_open, 0.5)
        self.assertEqual(c.C_d_rebound_open, 0.3)


if __name__ == "__main__":
    unittest.main()
