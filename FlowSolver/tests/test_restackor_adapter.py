from pathlib import Path
import unittest

from FlowSolver.restackor_adapter import (
    RestackorCase,
    demo_sample_case,
    parse_restackor_csv,
    parse_stack_out,
)


class RestackorAdapterTests(unittest.TestCase):
    def test_demo_stack_in_has_clamp_and_nut_as_last_two_rows(self):
        text = demo_sample_case().build_stack_in()
        self.assertIn('"STACK CONFIGURATION:"', text)
        self.assertTrue(text.rstrip().endswith("-1,-1,-1"))
        section = text.split('"STACK CONFIGURATION:"', 1)[1]
        rows = [line for line in section.splitlines() if line and line[0].isdigit() and '"-1"' not in line]
        # 6 demo shims + clamp washer + nut
        self.assertEqual(len(rows), 8)
        self.assertTrue(rows[-2].startswith("7,10.000000,0.500000"))
        self.assertTrue(rows[-1].startswith("8,10.000000,0.500000"))

    def test_shim_only_stack_rejected(self):
        case = demo_sample_case()
        case.clamp_diameter_mm = 0.5  # smaller than shim ID
        with self.assertRaises(ValueError):
            RestackorCase(**{**case.__dict__, "shims": case.shims[:1]})

    def test_parse_demo_csv(self):
        source = Path(__file__).resolve().parents[2] / "paper_analysis" / "restackor_demo" / "restackor.csv"
        if not source.exists():
            self.skipTest("ReStackor demo output backup not present")
        points = parse_restackor_csv(source.read_text(encoding="utf-8", errors="ignore"))
        self.assertGreater(len(points), 10)
        first = points[0]
        self.assertIsNotNone(first.u_wheel_mps)
        self.assertIsNotNone(first.shaft_force_N)
        self.assertGreater(first.pressure_Pa, 0.0)
        # ReStackor writes kgf; 1 kgf = 9.80665 N
        if first.stack_force_N is not None:
            self.assertAlmostEqual(
                first.stack_force_N,
                float(first.raw["10"].split()[0]) * 9.80665,
                places=3,
            )

    def test_parse_stack_out_table(self):
        text = "\n".join([
            "   Uwhl     Uwo     Uclsd   Gv      Fstack  Fshaft Pressure",
            "   0.01    0.03    0.00    0.00     0.0     0.0     0.3",
            "   0.04    0.10    0.00    0.01     0.0     0.0     2.7",
        ])
        points = parse_stack_out(text)
        self.assertEqual(len(points), 2)
        self.assertAlmostEqual(points[0].pressure_Pa, 300.0)
        self.assertAlmostEqual(points[1].u_wheel_mps, 0.04)

    def test_parse_stack_out_uses_final_table(self):
        text = "\n".join([
            "   Uwhl     Uwo     Uclsd   Gv      Fstack  Fshaft Pressure",
            "   0.10    0.20    0.00    1.00     1.0     2.0     100.0",
            "   0.20    0.30    0.00    2.00     2.0     4.0     200.0",
            "   Uwhl     Uwo     Uclsd   Gv      Fstack  Fshaft Pressure",
            "   0.10    0.20    0.00    1.00     1.0     3.0     100.0",
        ])
        points = parse_stack_out(text)
        self.assertEqual(len(points), 1)
        self.assertAlmostEqual(points[0].shaft_force_N, 3.0 * 9.80665)

    def test_build_rejects_bad_geometry(self):
        case = demo_sample_case()
        case.shims = [(0.5, 0.1)]
        with self.assertRaises(ValueError):
            case.build_stack_in()

    def test_flow_port_geometry_uses_outer_width_and_center_radius(self):
        geometry = demo_sample_case().flow_port_geometry()
        self.assertAlmostEqual(geometry["port_inner_radius_mm"], 1.5)
        self.assertAlmostEqual(geometry["port_outer_radius_mm"], 4.9)
        self.assertAlmostEqual(geometry["port_center_radius_mm"], 3.2)
        self.assertAlmostEqual(geometry["port_radial_mm"], 3.4)
        # w.port is measured at the outside edge; FlowSolver stores the arc
        # length at the port centre radius.
        self.assertAlmostEqual(geometry["port_width_center_mm"], 3.0 * 3.2 / 4.9)

    def test_shims_reversed_into_flow_layer_order(self):
        case = demo_sample_case()
        ordered = case.shims_clamp_outward()
        self.assertEqual(ordered, list(reversed(case.shims)))
        self.assertEqual(ordered[0], case.shims[-1])
        self.assertEqual(ordered[-1], case.shims[0])

    def test_flow_geometry_rejects_port_outside_valve(self):
        case = demo_sample_case()
        case.d_valve_mm = 8.0  # r.port + d.port = 4.9 > 8/2
        with self.assertRaises(ValueError):
            case.build_stack_in()


if __name__ == "__main__":
    unittest.main()
