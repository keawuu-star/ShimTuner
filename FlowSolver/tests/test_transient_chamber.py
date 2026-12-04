# -*- coding: utf-8 -*-
"""P3 瞬态腔室骨架测试：静平衡、压缩/回弹符号、气室压缩与空化保护."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import transient_chamber as tc  # noqa: E402
import channel_flow as cf  # noqa: E402


class TransientChamberTests(unittest.TestCase):
    def test_static_equilibrium(self):
        s = tc.TransientSpec()
        r = tc.simulate(s, lambda t: 0.0,
                        lambda t, p1, p2: 0.0, 0.01, dt_s=1e-3)
        self.assertAlmostEqual(r.F_dynamic_N[-1], 0.0, places=6)
        self.assertAlmostEqual(r.p1_Pa[-1], 1.5e6, delta=10.0)
        self.assertAlmostEqual(r.p2_Pa[-1], 1.5e6, delta=10.0)
        self.assertAlmostEqual(r.x2_m[-1], 0.0, delta=1e-9)

    def test_compression_with_matched_flow(self):
        s = tc.TransientSpec()
        v = 0.1
        r = tc.simulate(s, lambda t: v,
                        lambda t, p1, p2: s.S1_mm2 * 1e-6 * v,
                        0.005, dt_s=1e-4)
        self.assertGreater(r.F_dynamic_N[-1], 0.0)
        self.assertGreater(r.p2_Pa[-1], 1.5e6)
        self.assertGreater(r.x2_m[-1], 0.0)
        self.assertAlmostEqual(r.p1_Pa[-1], 1.5e6, delta=1e4)

    def test_rebound_with_matched_flow(self):
        s = tc.TransientSpec()
        v = -0.1
        r = tc.simulate(s, lambda t: v,
                        lambda t, p1, p2: s.S1_mm2 * 1e-6 * v,
                        0.005, dt_s=1e-4)
        self.assertLess(r.F_dynamic_N[-1], 0.0)
        self.assertLess(r.p2_Pa[-1], 1.5e6)
        self.assertLess(r.x2_m[-1], 0.0)
        self.assertAlmostEqual(r.p1_Pa[-1], 1.5e6, delta=1e4)

    def test_vapor_pressure_floor(self):
        s = tc.TransientSpec(p_vapor_MPa=0.0)
        r = tc.simulate(s, lambda t: 0.5, lambda t, p1, p2: 0.0,
                        0.002, dt_s=1e-4)
        self.assertGreaterEqual(float(r.p1_Pa.min()), 0.0)

    def test_validation(self):
        with self.assertRaises(ValueError):
            tc.TransientSpec(V30_mL=0.0).validate()
        with self.assertRaises(ValueError):
            tc.TransientSpec(gamma=0.0).validate()


    def test_orifice_flow_callback(self):
        p = cf.PistonSpec(d_piston_mm=45.0, d_rod_mm=20.0)
        f = cf.FluidSpec(rho=850.0, cSt=32.0)
        q = tc.orifice_flow(p, f, flow_area_m2=20e-6)
        self.assertGreater(q(0.0, 1.0e6, 1.2e6), 0.0)
        self.assertLess(q(0.0, 1.2e6, 1.0e6), 0.0)
        self.assertAlmostEqual(q(0.0, 1.0e6, 1.0e6), 0.0)

    def test_transient_with_orifice_valve(self):
        s = tc.TransientSpec()
        p = cf.PistonSpec(d_piston_mm=45.0, d_rod_mm=20.0)
        f = cf.FluidSpec(rho=850.0, cSt=32.0)
        q = tc.orifice_flow(p, f, flow_area_m2=20e-6)
        r = tc.simulate(s, lambda t: 0.1, q, 0.01, dt_s=2e-4)
        self.assertGreater(r.F_dynamic_N[-1], 0.0)
        self.assertGreater(r.p2_Pa[-1], r.p1_Pa[-1])


if __name__ == "__main__":
    unittest.main()
