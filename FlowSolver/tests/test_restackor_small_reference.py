import unittest

from FlowSolver.coupling import IterationSpec
from FlowSolver.physics_models import PhysicsModelSpec
from FlowSolver.restackor_adapter import parse_stack_out
from FlowSolver.restackor_small_reference import (
    compare_reference, load_reference, reference_force,
    small_valve_b_layers, small_valve_b_piston,
    small_valve_c_layers, small_valve_c_piston, small_valve_layers,
    small_valve_piston, small_valve_d_layers, small_valve_d_piston,
)


VELOCITIES = [0.1, 0.2, 0.4, 0.6, 1.0]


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

    def test_load_scale_validation(self):
        self.assertEqual(IterationSpec().load_scale, 1.0)
        with self.assertRaises(ValueError):
            IterationSpec(load_scale=0.0)
        with self.assertRaises(ValueError):
            IterationSpec(load_scale=1.2)

    def test_entry_loss_validation(self):
        self.assertEqual(PhysicsModelSpec().entry_loss_k, 0.0)
        with self.assertRaises(ValueError):
            PhysicsModelSpec(entry_loss_k=-0.1)

    def test_mesh_coarse_geometry_is_not_converged(self):
        """B/D are contact-sensitive: their 8x6/16x12 "good" values are
        accidental cancellations, not converged results.  A fine radial mesh
        gives the actual model discrepancy (~6.4%/6.0%)."""
        for geom, sub, layers, piston in (
            ("B", "capture_B", small_valve_b_layers, small_valve_b_piston),
            ("D", "capture_D", small_valve_d_layers, small_valve_d_piston),
        ):
            ref = load_reference(
                f"paper_analysis/small_reference/{sub}_compression/stack.out")
            cmp = compare_reference(
                ref, VELOCITIES, c_d=0.70, geometry=geom,
                n_radial=32, n_theta=12)
            self.assertGreater(cmp.mape_pct, 5.0)
            self.assertLess(cmp.mape_pct, 7.5)
