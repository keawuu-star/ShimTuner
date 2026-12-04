"""Tests for valve-lift frequency screening."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import lift_frequency as lf


class TestLiftFrequency(unittest.TestCase):
    def test_mass_of_single_ring(self):
        # 19 mm outer, 8.4 mm inner, 0.3 mm thick steel
        m = lf.shim_stack_mass_kg([(19.0, 0.3)], 8.4)
        expected = 7850.0 * 3.141592653589793 * (0.019 ** 2 - 0.0084 ** 2) * 0.0003
        self.assertAlmostEqual(m, expected, places=9)

    def test_secant_stiffness(self):
        self.assertAlmostEqual(lf.secant_stiffness_N_m(150.0, 200.0), 750000.0)

    def test_screen_reports_quasi_static_ok(self):
        rec = lf.screen("demo", [(19.0, 0.3)] * 5, 8.4, 150.0, 200.0, 2.0)
        self.assertGreater(rec.natural_hz, 1000.0)
        self.assertTrue(rec.quasi_static_ok)
        self.assertAlmostEqual(rec.ratio, rec.natural_hz / 2.0)


if __name__ == "__main__":
    unittest.main()
