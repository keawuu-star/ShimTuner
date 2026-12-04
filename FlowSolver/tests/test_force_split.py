import sys
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
for p in (ROOT / "FlowSolver", ROOT / "DeflectionSolver"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import channel_flow as cf


class ForceSplitTests(unittest.TestCase):
    def _gap(self, piston):
        r = np.linspace(piston.r_inner_m(), piston.r_curtain_m(), 20)
        return cf.ArrayGap(r, -np.full_like(r, 1.0e-4),
                           h_deck_m=piston.h_deck_m())

    def test_mid_and_base_forces_are_exclusive(self):
        piston = cf.demo_piston()
        fluid = cf.FluidSpec()
        gap = self._gap(piston)
        q = 200e-6
        mid = cf.solve_split(q, piston, fluid, gap, valve_type="mid")
        base = cf.solve_split(q, piston, fluid, gap, valve_type="base")
        self.assertAlmostEqual(mid.F_mid_N, mid.F_damper)
        self.assertEqual(mid.F_base_N, 0.0)
        self.assertAlmostEqual(base.F_base_N, base.F_damper)
        self.assertEqual(base.F_mid_N, 0.0)

    def test_default_is_mid(self):
        piston = cf.demo_piston()
        fluid = cf.FluidSpec()
        gap = self._gap(piston)
        res = cf.solve_split(200e-6, piston, fluid, gap)
        self.assertAlmostEqual(res.F_mid_N, res.F_damper)
        self.assertEqual(res.F_base_N, 0.0)


if __name__ == "__main__":
    unittest.main()
