# -*- coding: utf-8 -*-
"""p1/p2/p3 three-chamber volume-conservation network (paper Eq.1-3).

This is the **massless-IFP** limit of the three-chamber network:

    V1 = V10 + S1*x1
    V2 = V20 + S3*x2 - S2*x1
    V3 = V30 - S3*x2
    p3 = p0*(V30/V3)^gamma = p2      (floating piston force balance)

so p1 and p2 are integrated, while x2/p3/V1/V2/V3 are algebraic.  This keeps
the three chamber volumes and their conservation terms explicit without the
stiff floating-piston mass ODE (m2 -> 0).  A finite-IFP-mass version needs an
additional x2/v2 state and is outside this module's scope.

    dp1/dt = E/V1 * (Q - S1*v1)
    dp2/dt = E/V2 * (-Q - (S3*v2 - S2*v1))

`Q` is positive from compression chamber (p2) to rebound chamber (p1), and is
supplied by the caller, e.g. an FSI flow table.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.integrate import solve_ivp

_MM2 = 1.0e-6
_MPA = 1.0e6
_ML = 1.0e-6


@dataclass(frozen=True)
class ThreeChamberSpec:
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
                raise ValueError(f"{name} must be > 0")
        if self.p_vapor_MPa < 0:
            raise ValueError("p_vapor must be >= 0")


@dataclass
class ThreeChamberResult:
    t: np.ndarray
    x1_m: np.ndarray
    v1_mps: np.ndarray
    p1_Pa: np.ndarray
    p2_Pa: np.ndarray
    p3_Pa: np.ndarray
    x2_m: np.ndarray
    V1_m3: np.ndarray
    V2_m3: np.ndarray
    V3_m3: np.ndarray
    F_total_N: np.ndarray
    F_dynamic_N: np.ndarray


def gas_pressure(p0_Pa: float, V30_m3: float, V3_m3: float,
                 gamma: float) -> float:
    if V3_m3 <= 1e-15:
        raise FloatingPointError("gas volume <= 0")
    return p0_Pa * (V30_m3 / V3_m3) ** gamma


def simulate(spec: ThreeChamberSpec, velocity_fn, q_valve_fn,
             t_end_s: float, dt_s: float = 1e-4,
             method: str = "BDF", rtol: float = 1e-6,
             atol: float = 1e-2) -> ThreeChamberResult:
    """Integrate p1/p2/p3 (massless IFP) network.

    velocity_fn(t)->v1 [m/s], compression positive.
    q_valve_fn(t,p1,p2)->Q [m3/s], compression->rebound positive.
    """
    spec.validate()
    if t_end_s <= 0 or dt_s <= 0:
        raise ValueError("t_end_s/dt_s must be > 0")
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
        V1 = max(V10 + S1 * x1, 0.02 * V10)
        V2 = max(V20 + S3 * x2 - S2 * x1, 0.02 * V20)
        V3 = max(V30 - S3 * x2, 0.05 * V30)
        # p3=p2 的浮活塞平衡；由 p2 方程与气室绝热方程消去 v2
        num = E / V2 * (-q + S2 * v1)
        den = spec.gamma * p2 * S3 / V3 + E * S3 / V2
        v2 = num / den
        p1d = E / V1 * (q - S1 * v1)
        p2d = spec.gamma * p2 * S3 * v2 / V3
        if p1 <= p_vap and p1d < 0.0:
            p1d = 0.0
        if p2 <= p_vap and p2d < 0.0:
            p2d = 0.0
        return [p1d, p2d]

    n = max(int(round(t_end_s / dt_s)) + 1, 2)
    t_eval = np.linspace(0.0, t_end_s, n)
    sol = solve_ivp(rhs, (0.0, t_end_s), [p0, p0], t_eval=t_eval,
                    method=method, rtol=rtol, atol=atol)
    if not sol.success:
        raise RuntimeError(f"three-chamber integration failed: {sol.message}")
    p1, p2 = sol.y
    p1 = np.maximum(p1, p_vap)
    p2 = np.maximum(p2, p_vap)
    t = sol.t
    x1 = np.array([_integrate(velocity_fn, tt) for tt in t])
    v1 = np.array([float(velocity_fn(tt)) for tt in t])
    x2 = np.array([x2_of(float(p)) for p in p2])
    V1 = V10 + S1 * x1
    V2 = V20 + S3 * x2 - S2 * x1
    V3 = V30 - S3 * x2
    if min(V1.min(), V2.min(), V3.min()) <= 0.0:
        raise RuntimeError("chamber volume <= 0 in solution")
    p3 = np.array([gas_pressure(p0, V30, float(v), spec.gamma) for v in V3])
    F_total = S2 * p2 - S1 * p1
    F_static = (S2 - S1) * p0
    return ThreeChamberResult(
        t=t, x1_m=x1, v1_mps=v1, p1_Pa=p1, p2_Pa=p2, p3_Pa=p3,
        x2_m=x2, V1_m3=V1, V2_m3=V2, V3_m3=V3,
        F_total_N=F_total, F_dynamic_N=F_total - F_static)


def _integrate(fn, t: float, n: int = 60) -> float:
    if t <= 0:
        return 0.0
    ts = np.linspace(0.0, t, n)
    vs = np.array([float(fn(tt)) for tt in ts])
    trap = np.trapezoid if hasattr(np, "trapezoid") else np.trapz
    return float(trap(vs, ts))


__all__ = ["ThreeChamberSpec", "ThreeChamberResult", "gas_pressure", "simulate"]
