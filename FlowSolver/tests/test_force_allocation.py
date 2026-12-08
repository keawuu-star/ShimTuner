import unittest

from FlowSolver.force_allocation import (
    effective_stack_area_mm2, rows_for_geometry, summarize,
)


class TestForceAllocation(unittest.TestCase):
    def test_effective_area_is_force_over_pressure(self):
        self.assertAlmostEqual(effective_stack_area_mm2(10.0, 1.0), 10.0)
        self.assertEqual(effective_stack_area_mm2(10.0, 0.0), 0.0)

    def test_reference_ratio_is_half_of_model_on_a(self):
        rows = rows_for_geometry("A", speeds=(0.4,))
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertAlmostEqual(row.stack_ratio_ref_pct, 14.8, delta=0.5)
        self.assertAlmostEqual(row.stack_ratio_model_pct, 31.4, delta=0.6)
        self.assertAlmostEqual(row.stack_area_ref_mm2, 9.8, delta=0.5)
        self.assertAlmostEqual(row.stack_area_model_mm2, 20.7, delta=0.5)
        self.assertAlmostEqual(row.geometric_load_area_mm2, 20.62, delta=0.02)

    def test_c_load_scale_is_reflected_in_stack_force(self):
        rows = rows_for_geometry("C", speeds=(0.4,))
        row = rows[0]
        # C 的 load_scale=0.70；F_stack 必须使用缩放后的结构载荷。
        self.assertAlmostEqual(row.stack_ratio_model_pct, 7.08, delta=0.3)
        self.assertAlmostEqual(row.stack_area_model_mm2, 4.67, delta=0.15)
        self.assertLess(row.stack_ratio_model_pct, 10.0)

    def test_summary_has_four_geometries(self):
        rows = summarize()
        self.assertEqual([row["geometry"] for row in rows], ["A", "B", "C", "D"])
        for row in rows:
            self.assertGreater(row["ratio_model_pct"], row["ratio_ref_pct"])


if __name__ == "__main__":
    unittest.main()
