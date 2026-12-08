# -*- coding: utf-8 -*-
"""接触模型实验开关的最小回归测试。"""
from __future__ import annotations

import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from FlowSolver.coupling import IterationSpec, build_stack  # noqa: E402
from FlowSolver.restackor_small_reference import (  # noqa: E402
    small_valve_c_layers, small_valve_c_piston,
)


class ContactModesTest(unittest.TestCase):
    def test_face_has_more_pairs_than_outer_edge(self):
        piston = small_valve_c_piston(0.002)
        layers = small_valve_c_layers()
        spec = IterationSpec(n_radial=8, n_theta=12, kernel="layered2d")
        face = build_stack(layers, piston, spec, contact_mode="face")
        edge = build_stack(layers, piston, spec, contact_mode="outer_edge",
                           contact_band_mm=0.5)
        none = build_stack(layers, piston, spec, contact_mode="none")
        self.assertGreater(face.n_pairs, 0)
        self.assertGreater(edge.n_pairs, 0)
        self.assertLess(edge.n_pairs, face.n_pairs)
        self.assertEqual(none.n_pairs, 0)
        self.assertAlmostEqual(face.contact_band_used_m * 1e3,
                               0.10 * min(l.b_m for l in face.layers) * 1e3,
                               places=9)

    def test_contact_summary_is_available_after_solve(self):
        piston = small_valve_c_piston(0.002)
        layers = small_valve_c_layers()
        spec = IterationSpec(n_radial=8, n_theta=12, kernel="layered2d")
        stack = build_stack(layers, piston, spec, contact_mode="face")
        stack.set_pressure(lambda r, theta: 0.2e6 + 0.0 * r)
        stack.solve(1.0)
        summary = stack.contact_summary()
        self.assertEqual(summary["mode"], "face")
        self.assertEqual(summary["n_pairs"], stack.n_pairs)
        self.assertGreaterEqual(summary["n_active"], 0)
        self.assertEqual(len(summary["layer_pairs"]),
                         len(stack.layers) - 1)


if __name__ == "__main__":
    unittest.main()
