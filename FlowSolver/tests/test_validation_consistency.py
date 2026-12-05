import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for p in (ROOT / "FlowSolver", ROOT / "DeflectionSolver"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import calibration as cal
import channel_flow as cf
import coupling as cp
import paper_validation as pv


class ValidationConsistencyTests(unittest.TestCase):
    def test_warm_start_does_not_pin_wrong_outer_area(self):
        """热启动的 w 不能把整圈外缘面积留在错误分支。

        回归 Abs1 回弹闭 0.1 m/s：旧实现热启动沿用 0.15 mm 面积种子，
        得到约 655 N；冷启动/实验约 1000 N。
        """
        name = "abs1_reb_closed"
        case = pv.CASES[name]
        area, direction, bypass_d, points = pv.EXP[name]
        a1 = max(r for r, _t in case["layers"])
        p = dict(cal.DEFAULT_PARAMS)
        piston = pv._piston(case, a1, p["deck_mm"], bypass_d,
                            fixed_orifice_area_mm2=pv._fixed_area(p, name))
        physics = cf.PhysicsModelSpec(
            load_model="ports", flow_area_model="paper_perimeter",
            force_model="paper_chambers",
            compression_area_mm2=area, rebound_area_mm2=area)
        spec = pv._spec(physics, 12, 8, C_d=p["C_d_comp"],
                        C_d_rebound=p["C_d_reb"])
        fluid = cf.FluidSpec(rho=860.0, T_C=20.0, KV40=32.0,
                             KV100=5.5, VI=100.0)
        layers = pv._layers(case, a1)
        low_v = points[0][0]
        kink_v = points[1][0]
        stack = cp.build_stack(layers, piston, spec)
        low = cp.iterate_point(low_v, piston, fluid, stack, spec,
                               direction=direction)
        warm = cp.iterate_point(kink_v, piston, fluid, stack, spec,
                                w0=low["w"], direction=direction)
        cold_stack = cp.build_stack(layers, piston, spec)
        cold = cp.iterate_point(kink_v, piston, fluid, cold_stack, spec,
                                direction=direction)
        self.assertTrue(warm["converged"])
        self.assertTrue(cold["converged"])
        f_warm = float(warm["res"].F_damper)
        f_cold = float(cold["res"].F_damper)
        self.assertLess(abs(f_warm - f_cold) / f_cold, 0.02)
        self.assertIsNotNone(warm["area_residual_pct"])
        self.assertLess(warm["area_residual_pct"], 1.0)


if __name__ == "__main__":
    unittest.main()
