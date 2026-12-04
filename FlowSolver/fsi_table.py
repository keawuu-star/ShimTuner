"""准静态 FSI 流量表：把 FlowSolver 的 Q–Δp 结果接到瞬态腔室模型.

这不是升程 FSI 的替代品；它把每个工作点的阀片平衡流量/压差做成表，
供 `transient_chamber.simulate` 在时间推进中插值使用，用于验证
“腔室 + 准静态阀”的耦合，而不必每个 RHS 都跑一次分层迭代。
"""
from __future__ import annotations

from dataclasses import dataclass, field
import math

import numpy as np


@dataclass
class FlowTable:
    q_m3s: list[float]
    dp_pa: list[float]
    direction: str = "compression"
    metadata: dict = field(default_factory=dict)
    lift_um: list[float] | None = None
    area_mm2: list[float] | None = None

    def __post_init__(self) -> None:
        if len(self.q_m3s) != len(self.dp_pa) or len(self.q_m3s) < 2:
            raise ValueError("q_m3s 与 dp_pa 长度必须相同且至少 2 点")
        q = np.asarray(self.q_m3s, dtype=float)
        dp = np.asarray(self.dp_pa, dtype=float)
        lift = (None if self.lift_um is None
                else np.asarray(self.lift_um, dtype=float))
        area = (None if self.area_mm2 is None
                else np.asarray(self.area_mm2, dtype=float))
        if lift is not None and len(lift) != len(q):
            raise ValueError("lift_um 长度必须与 q_m3s 相同")
        if area is not None and len(area) != len(q):
            raise ValueError("area_mm2 长度必须与 q_m3s 相同")
        order = np.argsort(np.abs(dp))
        q = q[order]
        dp = dp[order]
        if lift is not None:
            lift = lift[order]
        if area is not None:
            area = area[order]
        # 表必须包含 (0,0)：否则 p1≈p2 时 np.interp 会直接跳到首个
        # 工作点流量，造成瞬态 RHS 的阶跃/刚性。若首点不是零则补原点。
        if abs(float(dp[0])) > 1e-9 and abs(float(q[0])) > 1e-15:
            q = np.concatenate(([0.0], q))
            dp = np.concatenate(([0.0], dp))
            if lift is not None:
                lift = np.concatenate(([0.0], lift))
            if area is not None:
                area = np.concatenate(([0.0], area))
        self.q_m3s = q.tolist()
        self.dp_pa = dp.tolist()
        self.lift_um = None if lift is None else lift.tolist()
        self.area_mm2 = None if area is None else area.tolist()

    @classmethod
    def from_points(cls, points: list[dict], direction: str = "compression") -> "FlowTable":
        """从 `coupling.fv_curve` 的 points 构造."""
        ok = [p for p in points if p.get("converged", True)]
        q = [float(p["Q_valve_m3s"]) for p in ok]
        dp = [float(p["dp_MPa"]) * 1.0e6 for p in ok]
        lift = ([float(p["h_port_um"]) for p in ok]
                if ok and "h_port_um" in ok[0] else None)
        area = ([float(p["A_flow_mm2"]) for p in ok]
                if ok and "A_flow_mm2" in ok[0] else None)
        return cls(q, dp, direction=direction,
                   metadata={"n_points": len(q), "source": "fv_curve"},
                   lift_um=lift, area_mm2=area)

    def lift_at(self, dp_pa: float) -> float:
        """按 |dp| 插值阀口开度 [µm]；无 lift 数据时返回 NaN."""
        if self.lift_um is None:
            return float("nan")
        dp = np.abs(np.asarray(self.dp_pa, dtype=float))
        lift = np.abs(np.asarray(self.lift_um, dtype=float))
        return float(np.interp(abs(float(dp_pa)), dp, lift))

    def valve_flow(self):
        """返回 Q(t,p1,p2)：按 |p2-p1| 在表中插值，符号由压差决定."""
        q = np.asarray(self.q_m3s, dtype=float)
        dp = np.abs(np.asarray(self.dp_pa, dtype=float))
        q = np.abs(q)
        # np.interp 要求递增 x；按压差排序后再插值
        order = np.argsort(dp)
        dp_sorted = dp[order]
        q_sorted = q[order]

        def q_valve(t, p1, p2):
            delta = float(p2) - float(p1)
            a = abs(delta)
            if a <= 0.0:
                return 0.0
            flow = float(np.interp(a, dp_sorted, q_sorted))
            return flow if delta > 0 else -flow

        return q_valve



def bidirectional_valve_flow(compression: "FlowTable",
                             rebound: "FlowTable",
                             blend_pa: float = 0.0):
    """压缩/回弹双表切换：dp>=0 用压缩表，dp<0 用回弹表.

    blend_pa>0 时在零压差附近用 tanh 平滑混合两张表，避免瞬时换向
    的流量阶跃；blend_pa=0 保持硬切换。
    """
    qc = compression.valve_flow()
    qr = rebound.valve_flow()
    if blend_pa < 0.0:
        raise ValueError("blend_pa 必须 >= 0")

    def q_valve(t, p1, p2):
        delta = float(p2) - float(p1)
        if blend_pa <= 0.0:
            return qc(t, p1, p2) if delta >= 0.0 else qr(t, p1, p2)
        w = 0.5 * (1.0 + math.tanh(delta / blend_pa))
        return w * qc(t, p1, p2) + (1.0 - w) * qr(t, p1, p2)

    return q_valve


def build_fsi_table(piston, fluid, layers_mm, velocities,
                    spec=None, direction: str = "compression") -> FlowTable:
    """用耦合模型生成 Q–Δp 表（调用 `coupling.fv_curve`）."""
    from coupling import IterationSpec, fv_curve

    s = spec or IterationSpec()
    curve = fv_curve(velocities, piston, fluid, layers_mm, s,
                     direction=direction)
    return FlowTable.from_points(curve["points"], direction=direction)
