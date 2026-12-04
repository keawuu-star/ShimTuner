"""FlowSolver/tests/test_fsi_table.py — 准静态 FSI 流量表."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np  # noqa: E402
import fsi_table as ft  # noqa: E402
import transient_chamber as tc  # noqa: E402


class TestFlowTable(unittest.TestCase):
    def _table(self):
        return ft.FlowTable([0.0, 1.0e-4, 2.0e-4],
                            [0.0, 0.1e6, 0.2e6])

    def test_interpolation_and_sign(self):
        q = self._table().valve_flow()
        self.assertAlmostEqual(q(0.0, 1.0e6, 1.15e6), 1.5e-4)
        self.assertAlmostEqual(q(0.0, 1.15e6, 1.0e6), -1.5e-4)
        self.assertEqual(q(0.0, 1.0e6, 1.0e6), 0.0)

    def test_from_points_skips_unconverged(self):
        pts = [
            {"Q_valve_m3s": 0.0, "dp_MPa": 0.0, "converged": True},
            {"Q_valve_m3s": 1e-4, "dp_MPa": 0.1, "converged": True},
            {"Q_valve_m3s": 9e-4, "dp_MPa": 9.0, "converged": False},
        ]
        tab = ft.FlowTable.from_points(pts)
        self.assertEqual(tab.metadata["n_points"], 2)
        self.assertAlmostEqual(tab.dp_pa[1], 0.1e6)

    def test_auto_origin_prevents_step(self):
        tab = ft.FlowTable([6.4e-5, 1.28e-4], [0.16e6, 0.32e6])
        q = tab.valve_flow()
        self.assertEqual(q(0.0, 1.5e6, 1.5e6), 0.0)
        small = q(0.0, 1.5e6, 1.5001e6)
        self.assertGreater(small, 0.0)
        self.assertLess(small, 1.0e-5)

    def test_rejects_short_table(self):
        with self.assertRaises(ValueError):
            ft.FlowTable([0.0], [0.0])

    def test_rejects_length_mismatch(self):
        with self.assertRaises(ValueError):
            ft.FlowTable([0.0, 1e-4], [0.0])


    def test_bidirectional_uses_matching_table(self):
        comp = ft.FlowTable([0.0, 1e-4], [0.0, 0.2e6])
        reb = ft.FlowTable([0.0, 2e-4], [0.0, 0.1e6])
        q = ft.bidirectional_valve_flow(comp, reb)
        self.assertGreater(q(0.0, 1.0e6, 1.1e6), 0.0)
        # 负压差用回弹表：同样 0.1 MPa 下回弹表流量更大
        self.assertLess(q(0.0, 1.1e6, 1.0e6), 0.0)
        self.assertGreater(abs(q(0.0, 1.1e6, 1.0e6)),
                           abs(q(0.0, 1.0e6, 1.1e6)))

    def test_bidirectional_blend_is_continuous(self):
        comp = ft.FlowTable([0.0, 1e-4], [0.0, 0.2e6])
        reb = ft.FlowTable([0.0, 2e-4], [0.0, 0.1e6])
        q = ft.bidirectional_valve_flow(comp, reb, blend_pa=2000.0)
        lo = q(0.0, 1.0e6, 0.999e6)
        mid = q(0.0, 1.0e6, 1.0e6)
        hi = q(0.0, 1.0e6, 1.001e6)
        self.assertEqual(mid, 0.0)
        self.assertGreater(hi, 0.0)
        self.assertLess(lo, 0.0)
        self.assertLess(abs(hi - mid), 1e-5)
        self.assertLess(abs(mid - lo), 1e-5)

    def test_table_callback_drives_transient_loop(self):
        tab = ft.FlowTable([0.0, 1.0e-4, 2.0e-4],
                           [0.0, 0.2e6, 0.4e6])
        r = tc.simulate(tc.TransientSpec(), 
                        lambda t: 0.2 * np.sin(2.0 * np.pi * t),
                        tab.valve_flow(), 0.5, dt_s=5e-4)
        self.assertGreater(max(r.F_dynamic_N), 0.0)
        self.assertLess(min(r.F_dynamic_N), 0.0)
        self.assertGreater(r.p2_Pa.max(), r.p2_Pa.min())

    def test_lift_and_area_are_carried(self):
        tab = ft.FlowTable([0.0, 1e-4, 2e-4], [0.0, 0.2e6, 0.4e6],
                           lift_um=[0.0, 180.0, 360.0],
                           area_mm2=[0.0, 14.0, 28.0])
        self.assertAlmostEqual(tab.lift_at(0.1e6), 90.0)
        self.assertAlmostEqual(tab.lift_at(0.4e6), 360.0)
        self.assertAlmostEqual(tab.area_mm2[-1], 28.0)

    def test_from_points_reads_lift_area(self):
        pts = [
            {"Q_valve_m3s": 0.0, "dp_MPa": 0.0, "converged": True,
             "h_port_um": 0.0, "A_flow_mm2": 0.0},
            {"Q_valve_m3s": 1e-4, "dp_MPa": 0.1, "converged": True,
             "h_port_um": 200.0, "A_flow_mm2": 16.0},
        ]
        tab = ft.FlowTable.from_points(pts)
        self.assertAlmostEqual(tab.lift_at(0.05e6), 100.0)
        self.assertAlmostEqual(tab.area_mm2[1], 16.0)

    def test_rejects_lift_length_mismatch(self):
        with self.assertRaises(ValueError):
            ft.FlowTable([0.0, 1e-4], [0.0, 1e5], lift_um=[0.0])


if __name__ == "__main__":
    unittest.main()
