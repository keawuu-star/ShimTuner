# -*- coding: utf-8 -*-
"""单筒减震器瞬态腔室网络（P3 骨架，论文 Eq.1–3 的浮活塞准静态简化）.

状态只保留回弹腔 p1 与压缩腔/气室共同压力 p2（浮活塞质量忽略，p3=p2）。
浮活塞位移 x2 由绝热气室代数关系给出：

    p2 = p0 * (V30 / (V30 - S3*x2))^gamma

油液体积模量方程与气室绝热方程联立，消去 x2 速度，得到稳定的一阶系统。
`q_valve_fn(t,p1,p2)` 必须由调用方提供（后续接 FlowSolver 的阀片流量）；
本模块不包含阀片升程 FSI，也不替代准静态 `chamber.py`。
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.integrate import solve_ivp

_MM2 = 1.0e-6
_MPA = 1.0e6
_ML = 1.0e-6


@dataclass(frozen=True)
class TransientSpec:
    """腔室几何/油液参数；长度 mm、面积 mm²、体积 mL、压力 MPa."""

    E_MPa: float = 1500.0
    gamma: float = 1.4
    p0_MPa: float = 1.5
    p_vapor_MPa: float = 0.0
    V10_mL: float = 105.0
    V20_mL: float = 105.0
    V30_mL: float = 50.0
    S1_mm2: float = 1276.27
    S2_mm2: float = 1590.43
    S3_mm2: float = 1276.27

    def validate(self) -> None:
        for name in ("E_MPa", "gamma", "p0_MPa", "V10_mL", "V20_mL",
                     "V30_mL", "S1_mm2", "S2_mm2", "S3_mm2"):
            if getattr(self, name) <= 0:
                raise ValueError(f"{name} 必须 > 0")
        if self.p_vapor_MPa < 0:
            raise ValueError("p_vapor_MPa 必须 >= 0")


@dataclass
class TransientResult:
    t: np.ndarray
    x1_m: np.ndarray
    v1_mps: np.ndarray
    p1_Pa: np.ndarray
    p2_Pa: np.ndarray
    x2_m: np.ndarray
    F_total_N: np.ndarray
    F_dynamic_N: np.ndarray


def simulate(spec: TransientSpec, velocity_fn, q_valve_fn,
             t_end_s: float, dt_s: float = 1e-4,
             method: str = "LSODA", rtol: float = 1e-8,
             atol: float = 1e-3) -> TransientResult:
    """积分瞬态腔室压力.

    velocity_fn(t)->v1 [m/s]，压缩为正；
    q_valve_fn(t,p1,p2)->Q [m³/s]，从压缩腔流向回弹腔为正。
    """
    spec.validate()
    if t_end_s <= 0 or dt_s <= 0:
        raise ValueError("t_end_s/dt_s 必须 > 0")
    E = spec.E_MPa * _MPA
    p0 = spec.p0_MPa * _MPA
    p_vap = spec.p_vapor_MPa * _MPA
    V10, V20, V30 = (spec.V10_mL * _ML, spec.V20_mL * _ML,
                     spec.V30_mL * _ML)
    S1, S2, S3 = (spec.S1_mm2 * _MM2, spec.S2_mm2 * _MM2,
                  spec.S3_mm2 * _MM2)

    def x1_of(t: float) -> float:
        return _integrate(velocity_fn, t)

    def x2_of(p2: float) -> float:
        ratio = (p0 / max(p2, 1.0)) ** (1.0 / spec.gamma)
        return (V30 - V30 * ratio) / S3

    def rhs(t, y):
        p1, p2 = y
        v1 = float(velocity_fn(t))
        q = float(q_valve_fn(t, p1, p2))
        x1 = x1_of(t)
        x2 = x2_of(p2)
        v3 = V30 - S3 * x2
        v2 = V20 + S3 * x2 - S2 * x1
        if v2 <= 1e-15 or v3 <= 1e-15 or V10 + S1 * x1 <= 1e-15:
            raise FloatingPointError("腔室体积 <= 0，行程超出物理范围")
        # dp2(oil) = dp2(gas) 解出浮活塞速度 v2
        num = E / v2 * (-q + S2 * v1)
        den = spec.gamma * p2 * S3 / v3 + E * S3 / v2
        vv2 = num / den
        dp1 = E / (V10 + S1 * x1) * (q - S1 * v1)
        # 简单空化保护：低于蒸气压时不再继续下降（质量守恒仍近似）
        if p1 <= p_vap and dp1 < 0:
            dp1 = 0.0
        dp2 = spec.gamma * p2 * S3 * vv2 / v3
        return [dp1, dp2]

    n = max(int(round(t_end_s / dt_s)) + 1, 2)
    t_eval = np.linspace(0.0, t_end_s, n)
    sol = solve_ivp(rhs, (0.0, t_end_s), [p0, p0], t_eval=t_eval,
                    method=method, rtol=rtol, atol=atol)
    if not sol.success:
        raise RuntimeError(f"瞬态积分失败: {sol.message}")
    p1, p2 = sol.y[0], sol.y[1]
    # 数值积分允许 1e-3 Pa 量级的越界；输出端按蒸气压截断
    p1 = np.maximum(p1, p_vap)
    t = sol.t
    x1 = np.array([_integrate(velocity_fn, tt) for tt in t])
    v1 = np.array([float(velocity_fn(tt)) for tt in t])
    x2 = np.array([x2_of(float(p)) for p in p2])
    F_total = S2 * p2 - S1 * p1
    F_static = (S2 - S1) * p0
    return TransientResult(t=t, x1_m=x1, v1_mps=v1, p1_Pa=p1, p2_Pa=p2,
                           x2_m=x2, F_total_N=F_total,
                           F_dynamic_N=F_total - F_static)


def orifice_flow(piston, fluid, C_d: float = 0.7,
                 flow_area_m2: float | None = None):
    """构造固定孔口阀流量回调 Q(t,p1,p2)，供瞬态腔室骨架使用.

    这是把腔室网络和阀流量接起来的最小接口；`flow_area_m2` 缺省用
    `piston.area_effective_m2()`，实际应对应阀片升程后的有效面积。
    """
    rho = float(fluid.rho)
    area = float(flow_area_m2) if flow_area_m2 is not None \
        else piston.area_effective_m2()
    if area <= 0:
        raise ValueError("flow_area_m2 必须 > 0")

    def q_valve(t, p1, p2):
        dp = float(p2) - float(p1)
        return C_d * area * np.sign(dp) * np.sqrt(2.0 * abs(dp) / rho)

    return q_valve


def _integrate(fn, t: float, n: int = 60) -> float:
    if t <= 0:
        return 0.0
    ts = np.linspace(0.0, t, n)
    vs = np.array([float(fn(tt)) for tt in ts])
    trap = np.trapezoid if hasattr(np, "trapezoid") else np.trapz
    return float(trap(vs, ts))


__all__ = ["TransientSpec", "TransientResult", "simulate", "orifice_flow"]
