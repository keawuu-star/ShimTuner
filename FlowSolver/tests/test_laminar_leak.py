# -*- coding: utf-8 -*-
"""P2 Teflon 层流泄漏（论文 Eq.5）测试."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.append(str(ROOT.parent / "DeflectionSolver"))

import channel_flow as cf  # noqa: E402


def _piston(**kw):
    base = dict(
        d_piston_mm=45.0, d_rod_mm=20.0, n_ports=3,
        port_width_mm=16.7, port_radial_mm=6.0, port_radius_mm=15.0,
        seat_radius_mm=8.4, deck_height_mm=0.01, shim_outer_mm=19.0)
    base.update(kw)
    return cf.PistonSpec(**base)


def _gap(r):
    return np.full_like(np.asarray(r, dtype=float), 0.2e-3)


class LaminarLeakTests(unittest.TestCase):
    def test_default_disabled(self):
        piston = _piston()
        self.assertFalse(piston.laminar_leak_enabled())
        self.assertEqual(cf.laminar_leak_flow(1e6, 0.4, piston,
                                              cf.FluidSpec(cSt=32)), 0.0)

    def test_formula_and_velocity_term(self):
        piston = _piston(leak_clearance_mm=0.05, leak_length_mm=20.0)
        fluid = cf.FluidSpec(cSt=32, rho=850)
        q_p = cf.laminar_leak_flow(1e6, 0.0, piston, fluid)
        q_pv = cf.laminar_leak_flow(1e6, 0.4, piston, fluid)
        self.assertGreater(q_p, 0.0)
        self.assertGreater(q_pv, q_p)

    def test_split_balance_and_force_drop(self):
        fluid = cf.FluidSpec(rho=850, cSt=32)
        Q = _piston().area_effective_m2() * 0.25
        base = cf.solve_split(Q, _piston(), fluid, _gap)
        p2 = _piston(leak_clearance_mm=0.03, leak_length_mm=20.0)
        leak = cf.solve_split(Q, p2, fluid, _gap)
        self.assertGreater(leak.Q_leak_laminar_m3s, 0.0)
        self.assertLess(leak.F_damper, base.F_damper)
        total = (leak.Q_m3s + leak.Q_bypass_m3s
                 + leak.Q_leak_laminar_m3s)
        self.assertAlmostEqual(total, Q, delta=max(Q * 1e-8, 1e-12))

    def test_validation_requires_length(self):
        with self.assertRaises(ValueError):
            _piston(leak_clearance_mm=0.05).validate()

    def test_api_schema_exposes_leak_fields(self):
        from backend.schemas import PistonInput
        p = PistonInput(leak_clearance_mm=0.03, leak_length_mm=20.0,
                        leak_diameter_mm=0.0)
        self.assertAlmostEqual(p.leak_clearance_mm, 0.03)
        self.assertAlmostEqual(p.leak_length_mm, 20.0)


if __name__ == "__main__":
    unittest.main()
