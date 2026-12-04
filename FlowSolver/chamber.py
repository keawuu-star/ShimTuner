# -*- coding: utf-8 -*-
"""准静态腔室压力网络（P2 实验口径）.

这不是完整的 p1/p2/p3 常微分方程网络，而是把论文 Eq.11 的压力项
``F = S2·p2 − S1·p1`` 显式化，并用气体绝热状态估计 p2/p3：

* 气室压力 ``p_gas = p0·(V0/V)^gamma``，气体体积按杆侵入体积
  ``V = V0 − A_rod·stroke`` 变化（准静态、忽略浮活塞惯性/摩擦）；
* 压缩：``p2 = p_gas``，``p1 = max(p2 − Δp_valve, 0)``；
* 回弹：``p1 = p_gas + Δp_valve``，``p2 = p_gas``；
* 力 ``F = A_p·p2 − A_eff·p1``，再减去静止气体预载
  ``F_static = (A_p − A_eff)·p0``，得到可用于 F–v 的动态力。

``stroke=0``（最大速度、中位）时退化为 ``F_dynamic = ±A_eff·Δp``；
行程项只用于检查气室压缩对力的影响。完整瞬态网络仍待实现。
"""

from __future__ import annotations

import math
from dataclasses import dataclass


GAMMA_DEFAULT = 1.4
MIN_GAS_VOLUME_RATIO = 0.05


@dataclass(frozen=True)
class ChamberSpec:
    gas_preload_MPa: float = 1.5
    gas_volume_mL: float = 50.0
    stroke_mm: float = 0.0
    gamma: float = GAMMA_DEFAULT
    floating_mass_kg: float = 0.0
    floating_friction_N: float = 0.0
    gravity: float = 9.81

    def __post_init__(self):
        for name in ("gas_preload_MPa", "gas_volume_mL", "gamma"):
            if float(getattr(self, name)) <= 0:
                raise ValueError(f"{name} 必须 > 0")
        if self.floating_mass_kg < 0 or self.floating_friction_N < 0:
            raise ValueError("浮活塞质量/摩擦力必须 >= 0")
        if float(self.stroke_mm) < 0:
            raise ValueError("stroke_mm 必须 ≥ 0")


@dataclass(frozen=True)
class ChamberResult:
    p_compression_Pa: float
    p_rebound_Pa: float
    p_gas_Pa: float
    gas_volume_m3: float
    force_total_N: float
    force_static_N: float
    force_dynamic_N: float


def gas_pressure(p0_Pa: float, v0_m3: float, v_m3: float,
                 gamma: float = GAMMA_DEFAULT) -> float:
    """绝热气体压力，体积不低于初始体积的 5%."""
    if v0_m3 <= 0:
        raise ValueError("v0_m3 必须 > 0")
    v = max(float(v_m3), MIN_GAS_VOLUME_RATIO * v0_m3)
    return float(p0_Pa) * (float(v0_m3) / v) ** float(gamma)


def solve_chamber(piston, fluid, dp_valve_Pa: float, direction: str,
                  spec: ChamberSpec | None = None) -> ChamberResult:
    """求解一个准静态腔室压力状态.

    ``direction`` 为 ``compression`` 或 ``rebound``；``dp_valve_Pa`` 是
    当前阀/活塞通道的总压差。返回带符号的 ``force_dynamic_N``。
    """
    direction = str(direction).lower()
    if direction not in ("compression", "rebound"):
        raise ValueError("direction must be 'compression' or 'rebound'")
    spec = spec or ChamberSpec()
    if dp_valve_Pa < 0:
        raise ValueError("dp_valve_Pa 必须 ≥ 0")

    p0 = spec.gas_preload_MPa * 1e6
    v0 = spec.gas_volume_mL * 1e-6
    a_rod = piston.area_rod_m2()
    stroke = spec.stroke_mm * 1e-3
    v_gas = max(v0 - a_rod * stroke, MIN_GAS_VOLUME_RATIO * v0)
    p_gas = gas_pressure(p0, v0, v_gas, spec.gamma)

    a_p = piston.area_piston_m2()
    a_eff = piston.area_effective_m2()
    dp = float(dp_valve_Pa)
    # 浮活塞准静态力平衡：S3 p3 - S3 p2 - (Ff2 + m2 g) = 0
    a3 = piston.area_piston_m2()
    offset = (spec.floating_friction_N
              + spec.floating_mass_kg * spec.gravity) / a3
    p_gas_chamber = max(p_gas - offset, 1.0)
    if direction == "compression":
        p_comp = p_gas_chamber
        p_reb = max(p_gas_chamber - dp, 0.0)
    else:
        p_comp = p_gas_chamber
        p_reb = p_gas_chamber + dp

    force_total = a_p * p_comp - a_eff * p_reb
    force_static = (a_p - a_eff) * p0
    return ChamberResult(
        p_compression_Pa=p_comp,
        p_rebound_Pa=p_reb,
        p_gas_Pa=p_gas,
        gas_volume_m3=v_gas,
        force_total_N=force_total,
        force_static_N=force_static,
        force_dynamic_N=force_total - force_static,
    )


__all__ = [
    "GAMMA_DEFAULT",
    "ChamberSpec",
    "ChamberResult",
    "gas_pressure",
    "solve_chamber",
]
