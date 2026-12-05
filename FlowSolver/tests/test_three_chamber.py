"""Tests for the p1/p2/p3 three-chamber volume network."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np
import three_chamber as tc3


class TestThreeChamber(unittest.TestCase):
    def _spec(self):
        return tc3.ThreeChamberSpec(V10_mL=100.0, V20_mL=100.0, V30_mL=50.0,
                                    S1_mm2=1200.0, S2_mm2=1500.0,
                                    S3_mm2=1200.0)

    def test_static_state_holds(self):
        r = tc3.simulate(self._spec(), lambda t: 0.0,
                         lambda t, p1, p2: 0.0, 0.05, dt_s=1e-3)
        self.assertAlmostEqual(r.p1_Pa[-1], 1.5e6, places=-1)
        self.assertAlmostEqual(r.p2_Pa[-1], 1.5e6, places=-1)
        self.assertAlmostEqual(r.p3_Pa[-1], 1.5e6, places=-1)
        self.assertAlmostEqual(r.x2_m[-1], 0.0, places=9)
        self.assertAlmostEqual(r.V3_m3[-1], 50e-6, places=12)

    def test_compression_raises_p2_and_p3(self):
        r = tc3.simulate(self._spec(), lambda t: 0.05,
                         lambda t, p1, p2: 0.0, 0.05, dt_s=1e-3)
        self.assertGreater(r.p2_Pa[-1], 1.5e6)
        self.assertGreater(r.p3_Pa[-1], 1.5e6)
        self.assertLess(r.V3_m3[-1], 50e-6)
        self.assertGreater(r.x2_m[-1], 0.0)
        self.assertGreater(r.F_dynamic_N[-1], 0.0)

    def test_positive_flow_moves_p2_to_p1(self):
        r = tc3.simulate(self._spec(), lambda t: 0.0,
                         lambda t, p1, p2: 1.0e-5, 0.01, dt_s=1e-3)
        self.assertGreater(r.p1_Pa[-1], 1.5e6)
        self.assertLess(r.p2_Pa[-1], 1.5e6)

    def test_gas_law(self):
        p = tc3.gas_pressure(1.5e6, 50e-6, 25e-6, 1.4)
        self.assertAlmostEqual(p, 1.5e6 * 2.0 ** 1.4, delta=1.0)

    def test_volumes_are_positive(self):
        r = tc3.simulate(self._spec(), lambda t: 0.1,
                         lambda t, p1, p2: 1.0e-5, 0.02, dt_s=1e-3)
        self.assertGreater(r.V1_m3.min(), 0.0)
        self.assertGreater(r.V2_m3.min(), 0.0)
        self.assertGreater(r.V3_m3.min(), 0.0)

    def test_rejects_bad_spec(self):
        with self.assertRaises(ValueError):
            tc3.ThreeChamberSpec(V30_mL=0.0).validate()

    def test_volume_sum_matches_rod_displacement(self):
        spec = self._spec()
        r = tc3.simulate(spec, lambda t: 0.1,
                         lambda t, p1, p2: 1.0e-5, 0.02, dt_s=1e-3)
        s1 = spec.S1_mm2 * 1e-6
        s2 = spec.S2_mm2 * 1e-6
        v_sum = r.V1_m3 + r.V2_m3 + r.V3_m3
        v0 = (spec.V10_mL + spec.V20_mL + spec.V30_mL) * 1e-6
        expected = v0 + (s1 - s2) * r.x1_m
        np.testing.assert_allclose(v_sum, expected, rtol=0, atol=1e-15)

    def test_p3_equals_p2_massless_ifp(self):
        r = tc3.simulate(self._spec(), lambda t: 0.05,
                         lambda t, p1, p2: 1.0e-5, 0.02, dt_s=1e-3)
        np.testing.assert_allclose(r.p3_Pa, r.p2_Pa, rtol=1e-12,
                                   atol=1e-6)


if __name__ == "__main__":
    unittest.main()
