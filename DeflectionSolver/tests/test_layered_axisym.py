# -*- coding: utf-8 -*-
"""Axisymmetric fast-kernel numerical gates."""

from __future__ import annotations

import os
import sys
import unittest

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FLOW = os.path.join(os.path.dirname(ROOT), "FlowSolver")
for path in (ROOT, FLOW):
    if path not in sys.path:
        sys.path.insert(0, path)

import channel_flow as cf  # noqa: E402
import coupling as cp  # noqa: E402
from shim_layered import LayeredStack  # noqa: E402
from shim_layered_axisym import AxisymmetricLayeredStack  # noqa: E402
from shim_physics_core import ShimLayer, ShimStackCore  # noqa: E402


def _pressure(stack, value):
    stack.set_pressure(lambda r, _theta: value)


class AxisymmetricLinearGate(unittest.TestCase):
    def test_single_layer_matches_thin_plate_reference(self):
        layer = ShimLayer(6.0, 10.0, 0.1)
        pressure = 1.0e6
        axisym = AxisymmetricLayeredStack(
            [layer], n_elem_base_radial=20, load_layer=0)
        _pressure(axisym, pressure)
        axisym.solve(1.0)
        reference = ShimStackCore(
            [layer], n_elem_base=100).edge_deflections(pressure)[0]
        rel = abs(axisym.tip_deflections()[0] - reference) / abs(reference)
        self.assertLess(rel, 1.0e-3)

    def test_equal_stack_degenerates_to_sum_of_stiffness(self):
        layer = ShimLayer(6.0, 10.0, 0.1)
        pressure = 1.0e6
        single = AxisymmetricLayeredStack(
            [layer], n_elem_base_radial=40, load_layer=0)
        _pressure(single, pressure)
        single.solve(1.0)
        stacked = AxisymmetricLayeredStack(
            [layer] * 3, n_elem_base_radial=40, load_layer=2)
        _pressure(stacked, pressure)
        stacked.solve(1.0)
        expected = single.tip_deflections()[0] / 3.0
        actual = stacked.tip_deflections()[0]
        self.assertLess(abs(actual - expected) / abs(expected), 1.0e-4)

    def test_contact_penalty_plateau_and_penetration(self):
        layers = [
            ShimLayer(18.0, 42.0, 0.25),
            ShimLayer(18.0, 36.0, 0.20),
            ShimLayer(18.0, 30.0, 0.20),
        ]
        pressure = 1.0e6
        out = []
        for alpha in (1.0e5, 1.0e6):
            stack = AxisymmetricLayeredStack(
                layers, n_elem_base_radial=40, clamp_radius_mm=9.0,
                load_layer=0, contact_alpha=alpha)
            _pressure(stack, pressure)
            info = stack.solve(1.0)
            out.append(stack.tip_deflections())
            self.assertGreater(info["n_active"], 0)
            self.assertLess(info["penetration_max"],
                            1.0e-4 * 0.20e-3)
        rel = np.max(np.abs(out[0] - out[1])) / np.max(np.abs(out[1]))
        self.assertLess(rel, 2.0e-3)


class AxisymmetricNonlinearGate(unittest.TestCase):
    def test_vk_small_load_and_tangent(self):
        layer = ShimLayer(18.0, 42.0, 0.25)
        small_p = 1.0e3
        linear = AxisymmetricLayeredStack(
            [layer], n_elem_base_radial=20, nl=False)
        _pressure(linear, small_p)
        linear.solve(1.0)
        nonlinear = AxisymmetricLayeredStack(
            [layer], n_elem_base_radial=20, nl=True)
        _pressure(nonlinear, small_p)
        nonlinear.solve(1.0, n_steps=2, tol=1.0e-6)
        ratio = (nonlinear.tip_deflections()[0]
                 / linear.tip_deflections()[0])
        self.assertAlmostEqual(ratio, 1.0, delta=5.0e-3)
        self.assertLess(nonlinear.tangent_fd_check(), 1.0e-5)

    def test_vk_tapered_contact_curve_agrees_with_converged_2d(self):
        # 2D theta=16/24 is under-converged in the contact tangential
        # direction; theta=48 is the reference used for the kernel gate.
        piston, fluid = cf.demo_piston(), cf.DEMO_FLUID
        internal = [
            ShimLayer(18.0, 30.0, 0.20),
            ShimLayer(18.0, 36.0, 0.20),
            ShimLayer(18.0, 42.0, 0.25),
        ]
        velocities = (0.05, 0.15, 0.25)

        spec2 = cp.IterationSpec(
            n_radial=20, n_theta=48, nl=False, max_iter=25)
        ref = LayeredStack(
            internal, n_elem_base_radial=20, n_theta=48,
            clamp_radius_mm=9.0, nl=False, load_layer=2)
        w = None
        ref_force = []
        for velocity in velocities:
            point = cp.iterate_point(
                velocity, piston, fluid, ref, spec2, w0=w)
            w = point["w"]
            ref_force.append(point["res"].F_damper)

        spec1 = cp.IterationSpec(
            n_radial=20, n_theta=1, nl=False, max_iter=25)
        fast = AxisymmetricLayeredStack(
            internal, n_elem_base_radial=20, clamp_radius_mm=9.0,
            nl=False, load_layer=2)
        w = None
        fast_force = []
        for velocity in velocities:
            point = cp.iterate_point(
                velocity, piston, fluid, fast, spec1, w0=w)
            w = point["w"]
            fast_force.append(point["res"].F_damper)
        rel = np.abs(np.asarray(fast_force)
                     - np.asarray(ref_force)) / np.asarray(ref_force)
        # 最小法向面积模型下，轴对称快路径与 2D nθ=48 的偏差仍 < 0.5%
        self.assertLess(float(rel.max()), 5.0e-3)


if __name__ == "__main__":
    unittest.main(verbosity=2)
