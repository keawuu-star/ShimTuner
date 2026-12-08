# -*- coding: utf-8 -*-
"""独立开阀压力判据：只作用于阀片载荷，不改变总阻尼力."""
from __future__ import annotations

import sys
import unittest
from dataclasses import replace
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.append(str(ROOT.parent / "DeflectionSolver"))

import channel_flow as cf  # noqa: E402


def _piston(**kw):
    base = dict(d_piston_mm=45.0, d_rod_mm=20.0, n_ports=3,
                port_width_mm=16.7, port_radial_mm=6.0,
                port_radius_mm=15.0, seat_radius_mm=8.4,
                deck_height_mm=0.20, shim_outer_mm=19.0)
    base.update(kw)
    return cf.PistonSpec(**base)


def _solve(opening_mpa):
    p = _piston()
    fluid = cf.FluidSpec(rho=850.0, cSt=32.0, p_back_MPa=0.0)
    phys = cf.PhysicsModelSpec(
        force_model="pressure_drop_sum", opening_pressure_MPa=opening_mpa)
    r = np.linspace(p.r_seat_m(), p.r_outer_m(), 40)
    gap = cf.ArrayGap(r, np.zeros_like(r), h_deck_m=p.h_deck_m())
    q = 0.15 * p.area_effective_m2()
    return cf.solve_point(q, p, fluid, gap, C_d=0.70, physics=phys)


class OpeningPressureTests(unittest.TestCase):
    def test_default_zero_preserves_flow_result(self):
        r0 = _solve(0.0)
        r1 = _solve(0.02)
        self.assertAlmostEqual(r0.p_load, r0.p_up, places=6)
        self.assertAlmostEqual(r0.p_load - r1.p_load, 0.02e6, delta=1.0)
        # 总阻尼力由流量/压降决定，开阀判据只影响结构载荷
        self.assertAlmostEqual(r1.F_damper, r0.F_damper, places=6)
        self.assertLess(r1.F_stack_N, r0.F_stack_N)

    def test_opening_pressure_subtracts_from_load(self):
        r0 = _solve(0.0)
        r1 = _solve(0.02)
        self.assertAlmostEqual(r0.p_up - r1.p_load, 0.02e6, delta=1.0)
        self.assertLessEqual(r1.F_load_N, r0.F_load_N)

    def test_negative_opening_pressure_rejected(self):
        with self.assertRaises(ValueError):
            cf.PhysicsModelSpec(opening_pressure_MPa=-0.01)

    def test_replace_keeps_default(self):
        ph = cf.PhysicsModelSpec()
        self.assertEqual(ph.opening_pressure_MPa, 0.0)
        ph2 = replace(ph, opening_pressure_MPa=0.05)
        self.assertEqual(ph2.opening_pressure_MPa, 0.05)


if __name__ == "__main__":
    unittest.main()
