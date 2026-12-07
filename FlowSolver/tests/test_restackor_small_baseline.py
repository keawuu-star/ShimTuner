# -*- coding: utf-8 -*-
"""小直径 ReStackor 基线的 A/B/C/D 回归测试。"""
from __future__ import annotations

import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from FlowSolver.restackor_small_reference import (  # noqa: E402
    compare_reference, geometry_calibration, load_reference,
)

REF_DIR = os.path.join(ROOT, "paper_analysis", "small_reference")
VEL = [0.1, 0.2, 0.4, 0.6, 1.0]
CASES = [
    ("A", "capture", 0.75, 6.0),
    ("B", "capture_B", 0.70, 7.0),
    ("C", "capture_C", 0.50, 13.0),
    ("D", "capture_D", 0.70, 8.0),
]


class SmallReferenceBaselineTest(unittest.TestCase):
    def test_geometries_remain_within_baseline(self):
        for name, sub, cd, limit in CASES:
            ref = load_reference(os.path.join(REF_DIR, sub + "_compression", "stack.out"))
            cmp = compare_reference(ref, VEL, c_d=cd, geometry=name,
                                    n_radial=8, n_theta=6)
            self.assertLess(cmp.mape_pct, limit,
                            f"{name} MAPE={cmp.mape_pct:.2f}% >= {limit}%")

    def test_width_conversion(self):
        # w.port 是外缘宽度，比较函数应使用中心弧长；A 的中心宽度为 2.0625 mm
        from FlowSolver.restackor_small_reference import small_valve_piston
        piston = small_valve_piston()
        self.assertAlmostEqual(piston.port_width_mm, 2.0625, places=3)

    def test_geometry_calibration_profile(self):
        self.assertEqual(geometry_calibration("A")["c_d"], 0.75)
        self.assertEqual(geometry_calibration("C")["load_scale"], 0.70)
        self.assertEqual(geometry_calibration("unknown")["load_scale"], 1.0)
        ref = load_reference(os.path.join(REF_DIR, "capture_C_compression", "stack.out"))
        cmp = compare_reference(ref, VEL, geometry="C", n_radial=8, n_theta=6)
        self.assertLess(cmp.mape_pct, 12.0,
                        f"C calibrated MAPE={cmp.mape_pct:.2f}%")


if __name__ == "__main__":
    unittest.main()
