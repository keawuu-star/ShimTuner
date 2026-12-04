# -*- coding: utf-8 -*-
"""P2 准静态腔室网络测试：绝热气体、静载抵消、方向符号与 API 口径."""

from __future__ import annotations

import math
import sys
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.append(str(ROOT.parent / "DeflectionSolver"))

import chamber  # noqa: E402
import channel_flow as cf  # noqa: E402
from physics_models import PhysicsModelSpec  # noqa: E402


def _piston() -> cf.PistonSpec:
    return cf.PistonSpec(
        d_piston_mm=45.0, d_rod_mm=20.0, n_ports=3,
        port_width_mm=16.7, port_radial_mm=6.0, port_radius_mm=15.0,
        seat_radius_mm=8.4, deck_height_mm=0.01, shim_outer_mm=19.0)


class ChamberTests(unittest.TestCase):
    def test_gas_pressure_adiabatic(self):
        p = chamber.gas_pressure(1.5e6, 50e-6, 40e-6, 1.4)
        self.assertAlmostEqual(p / 1.5e6, (50.0 / 40.0) ** 1.4, places=9)
        clipped = chamber.gas_pressure(1.5e6, 50e-6, 0.0, 1.4)
        self.assertLess(clipped, 1e9)
        self.assertGreater(clipped, 1.5e6)

    def test_static_force_cancels_at_zero_dp(self):
        piston = _piston()
        fluid = cf.FluidSpec(rho=860.0, cSt=32.0)
        r = chamber.solve_chamber(piston, fluid, 0.0, "compression")
        self.assertAlmostEqual(r.force_dynamic_N, 0.0, places=6)
        r2 = chamber.solve_chamber(piston, fluid, 0.0, "rebound")
        self.assertAlmostEqual(r2.force_dynamic_N, 0.0, places=6)

    def test_compression_positive_rebound_negative(self):
        piston = _piston()
        fluid = cf.FluidSpec(rho=860.0, cSt=32.0)
        c = chamber.solve_chamber(piston, fluid, 0.5e6, "compression")
        r = chamber.solve_chamber(piston, fluid, 0.5e6, "rebound")
        self.assertGreater(c.force_dynamic_N, 0.0)
        self.assertLess(r.force_dynamic_N, 0.0)
        self.assertGreater(c.p_compression_Pa, c.p_rebound_Pa)
        self.assertGreater(r.p_rebound_Pa, r.p_compression_Pa)

    def test_stroke_increases_gas_pressure(self):
        piston = _piston()
        fluid = cf.FluidSpec(rho=860.0, cSt=32.0)
        base = chamber.solve_chamber(piston, fluid, 0.2e6, "compression",
                                    chamber.ChamberSpec(stroke_mm=0.0))
        stroked = chamber.solve_chamber(piston, fluid, 0.2e6, "compression",
                                       chamber.ChamberSpec(stroke_mm=30.0))
        self.assertGreater(stroked.p_gas_Pa, base.p_gas_Pa)
        self.assertGreater(stroked.force_dynamic_N, base.force_dynamic_N)

    def test_solver_chamber_network_fields(self):
        piston = _piston()
        fluid = cf.FluidSpec(rho=850.0, cSt=32.0)
        r = np.linspace(piston.r_seat_m(), piston.r_outer_m(), 80)
        gap = np.full_like(r, 0.2e-3)
        Q = piston.area_effective_m2() * 0.4
        phys = PhysicsModelSpec(force_model="chamber_network")
        res = cf.solve_point(Q, piston, fluid, lambda rr: np.full_like(np.asarray(rr), 0.2e-3),
                             n_grid=200, physics=phys, direction="compression")
        self.assertEqual(res.force_model, "chamber_network")
        self.assertGreater(res.F_damper, 0.0)
        self.assertGreater(res.p_gas_Pa, 0.0)
        self.assertGreater(res.gas_volume_m3, 0.0)
        self.assertAlmostEqual(res.F_chamber_network_N, res.F_damper, places=9)


    def test_floating_piston_balance_offset(self):
        piston = _piston()
        fluid = cf.FluidSpec(rho=860.0, cSt=32.0)
        base = chamber.solve_chamber(piston, fluid, 0.0, "compression",
                                     chamber.ChamberSpec())
        loaded = chamber.solve_chamber(
            piston, fluid, 0.0, "compression",
            chamber.ChamberSpec(floating_mass_kg=0.02))
        self.assertLess(loaded.p_compression_Pa, base.p_compression_Pa)
        self.assertGreater(base.p_compression_Pa
                           - loaded.p_compression_Pa, 0.0)


if __name__ == "__main__":
    unittest.main()
