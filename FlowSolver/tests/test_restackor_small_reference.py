import unittest

from FlowSolver.restackor_adapter import parse_stack_out
from FlowSolver.restackor_small_reference import (
    load_reference, reference_force, small_valve_b_layers, small_valve_b_piston,
    small_valve_c_layers, small_valve_c_piston, small_valve_layers,
    small_valve_piston, small_valve_d_layers, small_valve_d_piston,
)


class TestRestackorSmallReference(unittest.TestCase):
    def test_load_reference_uses_final_table(self):
        import tempfile
        text = "\n".join([
            "   Uwhl     Uwo     Uclsd   Gv      Fstack  Fshaft Pressure",
            "   0.10    0.20    0.00    1.00     1.0     2.0     100.0",
            "   Uwhl     Uwo     Uclsd   Gv      Fstack  Fshaft Pressure",
            "   0.10    0.20    0.00    1.00     1.0     5.0     100.0",
        ])
        with tempfile.NamedTemporaryFile("w", suffix=".out", delete=False,
                                         encoding="utf-8") as handle:
            handle.write(text)
            path = handle.name
        try:
            pts = load_reference(path)
            self.assertEqual(len(pts), 1)
            self.assertAlmostEqual(pts[0].shaft_force_N, 5.0 * 9.80665)
        finally:
            import os
            os.unlink(path)

    def test_reference_force_nearest_velocity(self):
        pts = parse_stack_out("\n".join([
            "   Uwhl     Uwo     Uclsd   Gv      Fstack  Fshaft Pressure",
            "   0.10    0.20    0.00    1.00     1.0     2.0     100.0",
            "   0.20    0.30    0.00    2.00     2.0     4.0     200.0",
        ]))
        self.assertAlmostEqual(reference_force(pts, 0.10), 2.0 * 9.80665)
        self.assertIsNone(reference_force(pts, 0.50))

    def test_small_valve_geometry(self):
        piston = small_valve_piston()
        self.assertAlmostEqual(piston.d_piston_mm, 10.0)
        self.assertAlmostEqual(piston.port_width_mm, 3.0 * 2.75 / 4.0)
        self.assertEqual(len(small_valve_layers()), 5)

    def test_independent_geometry_b(self):
        piston = small_valve_b_piston()
        self.assertEqual(piston.n_ports, 6)
        self.assertGreater(piston.port_radius_mm, piston.seat_radius_mm)
        self.assertGreater(piston.shim_outer_mm, piston.port_radius_mm)
        self.assertEqual(len(small_valve_b_layers()), 5)
        piston.validate()

    def test_independent_geometry_d(self):
        piston = small_valve_d_piston()
        self.assertEqual(piston.n_ports, 5)
        self.assertGreater(piston.shim_outer_mm, piston.port_radius_mm)
        self.assertEqual(len(small_valve_d_layers()), 5)
        piston.validate()

    def test_independent_geometry_c(self):
        piston = small_valve_c_piston()
        self.assertEqual(piston.n_ports, 3)
        self.assertGreater(piston.port_radius_mm, piston.seat_radius_mm)
        self.assertGreater(piston.shim_outer_mm, piston.port_radius_mm)
        self.assertEqual(len(small_valve_c_layers()), 5)
        piston.validate()


if __name__ == "__main__":
    unittest.main()
