# -*- coding: utf-8 -*-
"""可切换的阀片物理口径（P0：对照/验证用）.

默认 ``legacy`` 精确保持 v1.2 行为；``paper`` 复现 Skackauskas 2017 的
"等效环载荷 + 整圈外缘流通 + 腔室压力力"；``ports`` 只让实际窗口扇区承压。
这些口径是显式的实验开关，不替换默认产品模型。
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from model_registry import valid_ids

# 合法 ID 以 model_registry 为单一来源，避免核心/API/UI 各维护一份名单。
LOAD_MODELS = valid_ids("load")
FLOW_MODELS = valid_ids("flow")
FORCE_MODELS = valid_ids("force")


def _as_float(value, default=None):
    if value is None:
        return default
    try:
        value = float(value)
    except (TypeError, ValueError):
        return default
    return value


@dataclass(frozen=True)
class PhysicsModelSpec:
    """阀片载荷 / 流通面积 / 力输出的口径组合.

    load_model:
      * legacy_full_land: 夹持半径→窗口外缘整个环带承受 p_up（旧行为）
      * paper_annulus:   论文等效环 r0→a1，A_s=π(a1²−r0²)
      * ports:           仅 N 个实际窗口扇区（径向 r_inner→r_curtain）
      * port_ring:       窗口中心半径 r_port 处的一圈等面积环带（面积同 ports）
    flow_area_model:
      * min_normal / curtain: 旧口径
      * paper_perimeter: 整圈外缘周向挠度积分 A=r_out·Σh(θ)·Δθ（论文 Eq.17 的离散化）
    force_model:
      * dp_effective: F=Δp·A_force（旧行为）
      * paper_chambers: 压缩 F=Δp·A_p，回弹 F=Δp·A_eff
      * chamber_network: 准静态气室压力 p2/p1，F=S2p2−S1p1−F_static
      * pressure_drop_sum: 阀口/入口压降 + 槽道压降，再乘力面积（默认）
    """

    load_model: str = "legacy_full_land"
    flow_area_model: str = "min_normal"
    force_model: str = "pressure_drop_sum"
    load_start_radius_mm: float | None = None
    # 仅 ports 载荷：径向压力权重 ∝ ((r-r_in)/(r_out-r_in))^power，
    # 按面积归一化保持总载荷不变；0=均匀（默认）。
    load_radial_power: float = 0.0
    compression_area_mm2: float | None = None
    rebound_area_mm2: float | None = None
    # 端口入口局部损失：Δp_entry = K·½ρv_port²；0 为当前口径。
    entry_loss_k: float = 0.0
    gas_preload_MPa: float = 1.5
    gas_volume_mL: float = 50.0
    stroke_mm: float = 0.0
    # 独立开阀压力判据（表压 MPa）：阀片载荷只使用 p_up-p_back-p_open 的正部；
    # 总阻尼力仍按完整 p_up 计算。0 = 关闭该判据，兼容旧结果。
    opening_pressure_MPa: float = 0.0

    def __post_init__(self):
        lm = str(self.load_model or "legacy_full_land").lower()
        fm = str(self.flow_area_model or "min_normal").lower()
        om = str(self.force_model or "pressure_drop_sum").lower()
        if lm not in LOAD_MODELS:
            raise ValueError(f"load_model 必须是 {', '.join(LOAD_MODELS)}")
        if fm not in FLOW_MODELS:
            raise ValueError(f"flow_area_model 必须是 {', '.join(FLOW_MODELS)}")
        if om not in FORCE_MODELS:
            raise ValueError(f"force_model 必须是 {', '.join(FORCE_MODELS)}")
        object.__setattr__(self, "load_model", lm)
        object.__setattr__(self, "flow_area_model", fm)
        object.__setattr__(self, "force_model", om)
        for name in ("load_start_radius_mm", "compression_area_mm2",
                     "rebound_area_mm2"):
            val = _as_float(getattr(self, name))
            if val is not None and val <= 0:
                raise ValueError(f"{name} 必须 > 0（或留空）")
            object.__setattr__(self, name, val)
        power = _as_float(getattr(self, "load_radial_power", 0.0))
        if power is None or power < 0:
            raise ValueError("load_radial_power 必须 ≥ 0")
        object.__setattr__(self, "load_radial_power", power)
        k_entry = _as_float(getattr(self, "entry_loss_k", 0.0))
        if k_entry is None or k_entry < 0:
            raise ValueError("entry_loss_k 必须 ≥ 0")
        object.__setattr__(self, "entry_loss_k", k_entry)
        for name in ("gas_preload_MPa", "gas_volume_mL"):
            val = _as_float(getattr(self, name))
            if val is None or val <= 0:
                raise ValueError(f"{name} 必须 > 0")
            object.__setattr__(self, name, val)
        stroke = _as_float(getattr(self, "stroke_mm"))
        if stroke is None or stroke < 0:
            raise ValueError("stroke_mm 必须 ≥ 0")
        object.__setattr__(self, "stroke_mm", stroke)
        p_open = _as_float(getattr(self, "opening_pressure_MPa", 0.0))
        if p_open is None or p_open < 0:
            raise ValueError("opening_pressure_MPa 必须 ≥ 0")
        object.__setattr__(self, "opening_pressure_MPa", p_open)

    # ---- 结果标识 ----
    def to_dict(self) -> dict:
        return {
            "load_model": self.load_model,
            "flow_area_model": self.flow_area_model,
            "force_model": self.force_model,
            "load_start_radius_mm": self.load_start_radius_mm,
            "load_radial_power": self.load_radial_power,
            "compression_area_mm2": self.compression_area_mm2,
            "rebound_area_mm2": self.rebound_area_mm2,
            "entry_loss_k": self.entry_loss_k,
            "gas_preload_MPa": self.gas_preload_MPa,
            "gas_volume_mL": self.gas_volume_mL,
            "stroke_mm": self.stroke_mm,
            "opening_pressure_MPa": self.opening_pressure_MPa,
        }

    def describe(self) -> str:
        names = {
            "legacy_full_land": "全环带载荷",
            "paper_annulus": "论文等效环",
            "ports": "窗口扇区载荷",
            "port_ring": "窗口中心等面积环",
            "min_normal": "最小法向面积",
            "curtain": "外缘帘幕",
            "paper_perimeter": "整圈外缘周长",
            "dp_effective": "Δp·A_force",
            "paper_chambers": "论文腔室压力",
            "chamber_network": "准静态腔室压力",
            "pressure_drop_sum": "压降分量叠加",
        }
        return (f"{names[self.load_model]} / {names[self.flow_area_model]} / "
                f"{names[self.force_model]}")

    # ---- 载荷几何 ----
    @staticmethod
    def _ports_area_mm2(piston) -> float:
        """N 个窗口扇区的等张角面积 (mm²)，与 ports/port_ring 共用."""
        r_in = piston.r_inner_m()
        r_out = piston.r_curtain_m()
        width = piston.port_width_mm * 1e-3
        return (piston.n_ports * width / piston.r_port_m()
                * 0.5 * (r_out * r_out - r_in * r_in) * 1e6)

    def ring_bounds_m(self, piston) -> tuple[float, float]:
        """port_ring 的径向范围 (m)：以 r_port 为中心、面积等于 ports 的环带.

        中心半径保持 r_port；若环带越出夹持面/窗口外缘，则整体平移，
        仍保持环带宽度，并在 ``warnings`` 中提示面积不再严格相等。
        """
        area_m2 = self._ports_area_mm2(piston) * 1e-6
        r_c = piston.r_port_m()
        width = area_m2 / (2.0 * math.pi * r_c)
        lo = r_c - 0.5 * width
        hi = r_c + 0.5 * width
        seat = piston.r_seat_m()
        edge = piston.r_curtain_m()
        if lo < seat:
            hi += seat - lo
            lo = seat
        if hi > edge:
            lo -= hi - edge
            hi = edge
        lo = max(lo, seat)
        return lo, max(hi, lo)

    def area_mm2(self, piston, direction: str = "compression") -> float:
        """当前口径的有效承压面积 (mm²)."""
        if self.load_model == "legacy_full_land":
            r0 = piston.r_seat_m()
            r1 = piston.r_curtain_m()
            return math.pi * (r1 * r1 - r0 * r0) * 1e6
        if self.load_model == "paper_annulus":
            chosen = (self.compression_area_mm2
                      if str(direction).lower() != "rebound"
                      else (self.rebound_area_mm2 or self.compression_area_mm2))
            if chosen and chosen > 0:
                return float(chosen)
            if self.load_start_radius_mm is not None:
                a1 = piston.r_outer_m()
                r0 = self.load_start_radius_mm * 1e-3
                return math.pi * max(a1 * a1 - r0 * r0, 0.0) * 1e6
            raise ValueError(
                "paper_annulus 需要 compression_area_mm2 / rebound_area_mm2，"
                "或显式 load_start_radius_mm")
        # ports / port_ring: 同一物理窗口面积的两种等效载荷分布
        return self._ports_area_mm2(piston)

    def r0_m(self, piston, direction: str = "compression") -> float:
        """载荷起始半径.

        legacy 从座面开始；ports 从窗口内缘开始；port_ring 从等面积
        环带内缘开始；paper 用 ``r0=sqrt(a1²−As/π)``，As 未给时要求
        显式 ``load_start_radius_mm``。本方法不回调 ``area_mm2``，避免
        paper 口径缺 As 时递归。
        """
        if self.load_start_radius_mm is not None:
            return self.load_start_radius_mm * 1e-3
        if self.load_model == "legacy_full_land":
            return piston.r_seat_m()
        if self.load_model == "ports":
            return piston.r_inner_m()
        if self.load_model == "port_ring":
            return self.ring_bounds_m(piston)[0]
        chosen = (self.compression_area_mm2
                  if str(direction).lower() != "rebound"
                  else (self.rebound_area_mm2 or self.compression_area_mm2))
        if not chosen or chosen <= 0:
            raise ValueError(
                "paper_annulus 需要 compression_area_mm2 / rebound_area_mm2，"
                "或显式 load_start_radius_mm")
        a1 = piston.r_outer_m()
        r0 = math.sqrt(max(a1 * a1 - chosen * 1e-6 / math.pi, 0.0))
        return min(max(r0, piston.r_seat_m()), a1)

    def load_mask(self, r_m, theta, piston,
                  direction: str = "compression") -> np.ndarray:
        """载荷区域掩膜（0/1），r_m/theta 为数组（可广播）."""
        r = np.asarray(r_m, dtype=float)
        th = np.asarray(theta, dtype=float)
        if self.load_model == "legacy_full_land":
            return ((r >= piston.r_seat_m())
                    & (r < piston.r_curtain_m())).astype(float)
        if self.load_model == "paper_annulus":
            r0 = self.r0_m(piston, direction)
            return ((r >= r0) & (r <= piston.r_outer_m())).astype(float)
        if self.load_model == "port_ring":
            lo, hi = self.ring_bounds_m(piston)
            return ((r >= lo) & (r <= hi)).astype(float)
        # ports：径向窗口带 + 最近窗口角差半宽
        r_in = piston.r_inner_m()
        r_out = piston.r_curtain_m()
        half = 0.5 * math.radians(piston.port_arc_deg())
        n = max(int(piston.n_ports), 1)
        spacing = 2.0 * math.pi / n
        half = min(half, 0.5 * spacing)
        ang = (th + 0.5 * spacing) % spacing - 0.5 * spacing
        radial = (r >= r_in) & (r <= r_out)
        return (radial & (np.abs(ang) <= half)).astype(float)

    def flow_area_override(self) -> str | None:
        return self.flow_area_model if self.flow_area_model != "min_normal" else None

    def radial_weight(self, piston, r_m) -> np.ndarray:
        """ports 载荷的径向权重（面积归一化，均值≈1）。"""
        r = np.asarray(r_m, dtype=float)
        p = float(self.load_radial_power)
        if p <= 0.0 or self.load_model != "ports":
            return np.ones_like(r)
        rin = piston.r_inner_m()
        rout = piston.r_curtain_m()
        span = max(rout - rin, 1e-12)
        x = np.clip((r - rin) / span, 0.0, 1.0)
        # ∫ x^p · r dr，x=(r-rin)/span
        num = (rin * span / (p + 1) + span ** 2 / (p + 2))
        den = 0.5 * (rout * rout - rin * rin)
        mean = float(num / max(den, 1e-18))
        return x ** p / max(mean, 1e-12)

    def warnings(self, piston=None) -> list[str]:
        out: list[str] = []
        if self.load_model == "port_ring" and piston is not None:
            area_m2 = self._ports_area_mm2(piston) * 1e-6
            width = area_m2 / (2.0 * math.pi * piston.r_port_m())
            lo_ideal = piston.r_port_m() - 0.5 * width
            hi_ideal = piston.r_port_m() + 0.5 * width
            if (lo_ideal < piston.r_seat_m() - 1e-12
                    or hi_ideal > piston.r_curtain_m() + 1e-12):
                out.append("port_ring 等面积环带越出夹持面/窗口外缘，"
                           "已整体平移；面积不再严格等于窗口面积")
        if self.flow_area_model == "paper_perimeter" and self.load_model == "legacy_full_land":
            out.append("paper_perimeter 与 legacy_full_land 混用：流通面积按整圈，"
                       "载荷却是全环带，仅用于对照，不建议作为标定口径")
        if self.load_model == "paper_annulus" and self.force_model == "dp_effective":
            out.append("paper_annulus 配 dp_effective：载荷与力面积口径不一致，"
                       "验证论文时建议同时选 pressure_drop_sum")
        return out
