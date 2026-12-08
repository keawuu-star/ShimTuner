# -*- coding: utf-8 -*-
"""
流固耦合内核：Q → w → P → w′ 定点迭代（可复用、无 Web 依赖）
=============================================================
被三处复用：
  * `backend/service.py`：HTTP 接口 `/api/iterate`、`/api/fv-curve`
  * `ShimTuner/fv_curve.py`：总项目命令行（跨两个 solver）
  * `couple_demo.py`：最小演示

单点迭代（`iterate_point`）：
  1. 间隙场 h(r) = h_deck − w(r)
  2. FlowSolver: 给定 Q 与 h(r) → p(r)（含窗口射流压力包）
  3. DeflectionSolver: 以 −(p−p_back) 为阀片底面载荷 → w_P
  4. w ← w + α·clip(w_P − w, ±Δmax)，直到 max|Δw| < tol

曲线（`fv_curve`）：沿速度序列逐点求解，用上一点收敛的 w 热启动。
"""
from __future__ import annotations

import math
import os
import sys
import time

import numpy as np

_HERE = os.path.dirname(os.path.abspath(__file__))
_DEFL = os.path.abspath(os.path.join(_HERE, "..", "DeflectionSolver"))
# 本目录优先；DeflectionSolver 追加到末尾，避免其 backend/ 包遮蔽 FlowSolver/backend
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
if _DEFL not in sys.path:
    sys.path.append(_DEFL)

import channel_flow as cf                       # noqa: E402
from shim_layered import LayeredStack           # noqa: E402
from shim_physics_core import ShimLayer         # noqa: E402

__all__ = ["build_stack", "iterate_point", "fv_curve",
           "window_profile", "IterationSpec"]


class IterationSpec:
    """迭代参数（纯 Python，避免依赖 pydantic）。"""

    def __init__(self, alpha: float = 0.5, tol_um: float = 2.0,
                 max_iter: int = 25, relax_step_um: float = 150.0,
                 nl: bool = False, n_radial: int = 16, n_theta: int = 12,
                 grid: int = 240, C_d: float = 0.70, C_f: float = 0.30,
                 C_d_rebound: float | None = None,
                C_d_open: float | None = None,
                C_d_rebound_open: float | None = None,
                 window_load: bool = False, window_contrast: float | None = None,
                 sector_reduction: bool = True,
                 sector_load: bool | None = None,
                 sector_scale: bool | None = None,
                 nl_tol: float = 1e-6,
                 valve_type: str = "mid",
                 kernel: str = "layered2d",
                 flow_area_model: str = "min_normal",
                 inner_edge_open: bool = False,
                 physics: cf.PhysicsModelSpec | None = None,
                 load_model: str | None = None,
                 force_model: str | None = None,
                 load_start_radius_mm: float | None = None,
                 compression_area_mm2: float | None = None,
                 rebound_area_mm2: float | None = None,
                 load_scale: float = 1.0):
        self.alpha = float(alpha)
        self.tol_um = float(tol_um)
        self.max_iter = int(max_iter)
        self.relax_step_um = float(relax_step_um)
        self.nl = bool(nl)
        self.n_radial = int(n_radial)
        self.n_theta = int(n_theta)
        self.grid = int(grid)
        self.C_d = float(C_d)
        # 压缩/回弹分别的流量系数（论文 §3.1 明确两者几何不同，可用不同 Cd）
        self.C_d_rebound = (float(C_d) if C_d_rebound is None
                            else float(C_d_rebound))
        # 针阀打开（存在可变孔流量）时可用不同 Cd；默认为对应的关闭值。
        self.C_d_open = (self.C_d if C_d_open is None else float(C_d_open))
        self.C_d_rebound_open = (self.C_d_rebound if C_d_rebound_open is None
                                  else float(C_d_rebound_open))
        self.C_f = float(C_f)
        # 窗口分布载荷（v2）：周向平滑调制 W(θ) + N 个圆形射流冲击压强叠加。
        # 旧参数 sector_load 作为兼容别名（旧的"阶跃掩膜"已删除）。
        self.window_load = bool(window_load) or bool(sector_load)
        self.window_contrast = (None if window_contrast is None
                                else float(window_contrast))
        self.sector_load = self.window_load          # 兼容旧字段（废弃）
        self.sector_scale = (True if sector_scale is None
                             else bool(sector_scale))  # 废弃，仅保留
        # 扇区降维：N 重周期载荷（N 个均布窗口/轴对称）只解 1/N 扇区 + 周期边界
        self.sector_reduction = bool(sector_reduction)
        # vK Newton 内层相对残差容差（耦合中间步可放宽到 1e-4 提速）
        self.nl_tol = float(nl_tol)
        # 阀类型：mid（活塞阀，Q=A_eff·v） / base（底阀，Q=A_rod·v）
        self.valve_type = "base" if str(valve_type).lower() == "base" else "mid"
        kernel = str(kernel).lower()
        self.kernel = (kernel if kernel in
                       ("auto", "axisymmetric", "layered2d")
                       else "layered2d")
        # 有效流通面积模型：min_normal（文档 §7.5）/ curtain（旧模型）
        fam = str(flow_area_model or "min_normal").lower()
        self.flow_area_model = (fam if fam in
                                ("min_normal", "curtain", "paper_perimeter")
                                else "min_normal")
        self.inner_edge_open = bool(inner_edge_open)
        # 有效承压面积/载荷比例：1.0=当前端口载荷；<1 用于验证 ReStackor
        # 观察到的"只有部分窗口压力作用在阀片"假设。
        self.load_scale = float(load_scale)
        if not (0.0 < self.load_scale <= 1.0):
            raise ValueError("load_scale 必须在 (0, 1]")
        if physics is None:
            physics = cf.PhysicsModelSpec(
                load_model=load_model or "legacy_full_land",
                flow_area_model=self.flow_area_model,
                force_model=force_model or "pressure_drop_sum",
                load_start_radius_mm=load_start_radius_mm,
                compression_area_mm2=compression_area_mm2,
                rebound_area_mm2=rebound_area_mm2)
        self.physics = physics
        self.flow_area_model = physics.flow_area_model
        self.direction = "compression"

    def n_theta_eff(self) -> int:
        """分布载荷要分辨射流斑（σ≈w_port/2）：自动把 nθ 抬到 ≥48."""
        if self.window_load:
            return max(self.n_theta, 48)
        return self.n_theta

    def as_dict(self) -> dict:
        return dict(alpha=self.alpha, tol_um=self.tol_um,
                    max_iter=self.max_iter, relax_step_um=self.relax_step_um,
                    nl=self.nl, n_radial=self.n_radial,
                    n_theta=self.n_theta, n_theta_eff=self.n_theta_eff(),
                    grid=self.grid, C_d=self.C_d,
                    C_d_rebound=self.C_d_rebound, C_f=self.C_f,
                    C_d_open=self.C_d_open,
                    C_d_rebound_open=self.C_d_rebound_open,
                    window_load=self.window_load,
                    window_contrast=self.window_contrast,
                    sector_reduction=self.sector_reduction,
                    nl_tol=self.nl_tol, valve_type=self.valve_type,
                    kernel=self.kernel, flow_area_model=self.flow_area_model,
                    inner_edge_open=self.inner_edge_open,
                    load_scale=self.load_scale,
                    physics_model=self.physics.to_dict())


def sector_plan(piston, spec: IterationSpec):
    """返回 (sector, n_theta_per_sector)；sector=1 表示不降维（整环）.

    条件：n_theta_eff 能被窗口数 N 整除，且每扇区 ≥3 个周向单元。
    """
    n_theta = spec.n_theta_eff()
    n_ports = int(piston.n_ports)
    # 端口扇区载荷是离散的：每扇区至少要有 ~3 个节点落在窗口角宽内，
    # 否则窄窗口（论文回弹 23°）会在粗网格上整片漏载，导致阀片不受力。
    if getattr(getattr(spec, "physics", None), "load_model", "") == "ports":
        arc = max(float(piston.port_arc_deg()), 1e-6)
        need = int(math.ceil(1080.0 / arc))  # 每窗口 3 个 10° 等效节点
        need = max(3 * n_ports, need)
        need = int(math.ceil(need / n_ports)) * n_ports
        n_theta = max(n_theta, need)
    if getattr(spec, "sector_reduction", True):
        if (n_ports >= 2 and n_theta % n_ports == 0
                and n_theta // n_ports >= 3):
            return n_ports, n_theta // n_ports
    return 1, n_theta


def build_stack(layers_mm, piston, spec: IterationSpec,
                contact_mode: str = "face",
                contact_band_mm: float | None = None,
                k_n: float | None = None) -> LayeredStack:
    """按阀片堆叠（mm）建分层模型；clamp = 活塞落座半径.

    扇区降维：载荷是 N 重周期（N 个均布窗口；轴对称载荷同样成立）时，
    只解 1/N 扇区 + 周期边界，DOF 降为 1/N；等效全环分辨率 = n_theta_eff。
    要求 n_theta_eff 能被 N 整除且每扇区 ≥3 个周向单元，否则退回整环。
    """
    # FlowSolver 约定：layers_mm[0] = 贴活塞的第 1 片（迎油面），向上依次；
    # LayeredStack 约定：layers[0] = 最上层（离活塞最远）。
    # 因此这里反转层序，并把载荷施加到反转后的最底层（= 用户第 1 片）。
    layers_std = [ShimLayer(float(a), float(b), float(t))
                  for a, b, t in layers_mm]
    layers = list(reversed(layers_std))
    kernel = getattr(spec, "kernel", "layered2d")
    want_axisym = (kernel == "axisymmetric"
                   or (kernel == "auto" and not spec.window_load))
    if contact_mode != "face":
        # 接触模型实验只能在分层 2D 内核上做；轴对称快路径没有接触对。
        want_axisym = False
    if want_axisym and kernel == "auto" and int(spec.n_radial) > 24:
        want_axisym = False
        fallback_reason = (
            f"radial mesh {spec.n_radial} exceeds axisymmetric fast-path "
            "limit 24")
    if want_axisym:
        try:
            from shim_layered_axisym import AxisymmetricLayeredStack
            stack = AxisymmetricLayeredStack(
                layers, n_elem_base_radial=spec.n_radial,
                clamp_radius_mm=piston.seat_radius_mm,
                nl=spec.nl, load_layer=len(layers) - 1)
            stack.kernel_path = "axisymmetric"
            stack.fallback_reason = None
            return stack
        except Exception as exc:  # noqa: BLE001
            if kernel == "axisymmetric":
                raise
            fallback_reason = f"axisymmetric unavailable: {exc}"
    elif kernel != "auto" or want_axisym or spec.window_load:
        fallback_reason = None
    sector, n_theta = sector_plan(piston, spec)
    stack = LayeredStack(layers, n_elem_base_radial=spec.n_radial,
                         n_theta=n_theta,
                         clamp_radius_mm=piston.seat_radius_mm,
                         nl=spec.nl, sector=sector,
                         load_layer=len(layers) - 1,
                         contact_mode=contact_mode,
                         contact_band_mm=contact_band_mm,
                         **({} if k_n is None else {"k_n": float(k_n)}))
    stack.kernel_path = "layered2d"
    stack.fallback_reason = fallback_reason
    return stack


def window_profile(piston, contrast=None):
    """周向平滑窗口权重 W(θ)（均值 1、处处为正、无阶跃）.

    物理含义：油从 N 个窗口进入 deck 间隙后沿周向扩散，压力在窗口中心最高、
    窗间最低，但窗间不会掉到 0（油是连通的）。用 N 次谐波表示：

        W(θ) = 1 + c·cos(Nθ),    c = window_contrast（默认 1−覆盖率）

    返回 (profile_fn, coverage, contrast)。
    """
    n = int(piston.n_ports)
    coverage = (n * piston.port_width_mm * 1e-3
                / (2.0 * np.pi * piston.r_port_m()))
    coverage = float(min(max(coverage, 1e-6), 1.0))
    c = (1.0 - coverage) if contrast is None else float(contrast)
    c = float(min(max(c, 0.0), 0.95))

    def prof(theta):
        th = np.asarray(theta, dtype=float)
        return 1.0 + c * np.cos(n * th)

    return prof, coverage, c


def _jet_spots(r, theta, piston, p_jet, sigma_c, sigma_r):
    """N 个窗口射流在阀片上的**椭圆（默认圆形）**冲击压强分布（周期叠加）.

    每个窗口一个高斯斑：p_k = p_jet·exp(−½[(Δr/σ_r)² + (rΔθ/σ_c)²])；
    σ_c = 周向宽度/2，σ_r = 径向宽度/2 —— 因此圆形过孔（σ_c=σ_r）与
    长条窗口会给出不同的冲击足迹。多个斑叠加在流场压力之上（不删除任何区域）。
    """
    r = np.asarray(r, dtype=float)
    th = np.asarray(theta, dtype=float)
    sigma_c = max(float(sigma_c), 1e-12)
    sigma_r = max(float(sigma_r), 1e-12)
    if p_jet <= 0.0:
        return np.zeros_like(r)
    n = int(piston.n_ports)
    rp = piston.r_curtain_m()      # 射流自窗口外缘帘幕射出
    ang = th[..., None] - (2.0 * np.pi / n) * np.arange(n)
    ang = (ang + np.pi) % (2.0 * np.pi) - np.pi      # 最小角差
    d2 = ((r[..., None] - rp) / sigma_r) ** 2 \
        + ((r[..., None] * ang) / sigma_c) ** 2
    return (p_jet * np.exp(-0.5 * d2)).sum(axis=-1)


def _pressure_fn(res_flow, piston, p_back, spec: IterationSpec | None = None,
                 direction: str = "compression"):
    """阀片底面载荷 p_load(r,θ)（负号 = 顶开）.

    legacy  ：轴对称径向分布 p(r)，射流为整圈高斯环；
    paper/ports：只在实际承压区域加 p_up，其余用 p(r)（P0 口径）；
    window_load ：基础流场压力 p(r) + 周向**平滑**调制 W(θ)（仅 legacy）。
    """
    r_port = piston.r_port_m()
    r_curt = piston.r_curtain_m()
    r_out = piston.r_outer_m()
    r_ch, p_ch = res_flow.r_m, res_flow.p_pa
    phys = getattr(spec, "physics", None) if spec is not None else None
    load_model = getattr(phys, "load_model", "legacy_full_land")
    if load_model != "legacy_full_land":
        def fn_nonlegacy(r_m, theta):
            r = np.asarray(r_m, dtype=float)
            th = np.asarray(theta, dtype=float)
            mask = phys.load_mask(r, th, piston, direction)
            scale = float(getattr(spec, "load_scale", 1.0))
            weight = phys.radial_weight(piston, r)
            p_channel = np.interp(r, r_ch, p_ch, left=p_back, right=p_back)
            p_load = float(getattr(res_flow, "p_load", res_flow.p_up))
            base = p_back + scale * np.where(
                mask > 0.0,
                (p_load - p_back) * weight,
                p_channel - p_back)
            sigma = max(res_flow.jet_sigma, 1e-12)
            bump = res_flow.p_jet * np.exp(-((r - r_curt) / sigma) ** 2)
            return -(base - p_back + bump)
        return fn_nonlegacy
    win = bool(spec is not None and spec.window_load)
    if win:
        prof, coverage, contrast = window_profile(piston, spec.window_contrast)
        # 周向非均匀性沿径向向下游衰减（油在间隙内逐渐铺开）
        Lc = max(r_out - r_curt, 1e-9)
    sigma = res_flow.jet_sigma

    def fn(r_m, theta):
        r = np.asarray(r_m, dtype=float)
        th = np.asarray(theta, dtype=float)
        land = r < r_curt
        p_load = float(getattr(res_flow, "p_load", res_flow.p_up))
        p_raw = np.where(land, p_load,
                         np.interp(r, r_ch, p_ch, left=p_load,
                                   right=p_back))
        if not win:
            bump = res_flow.p_jet * np.exp(-((r - r_curt) / sigma) ** 2)
            return -(p_raw - p_back + bump)
        # v2：基础压力 × 周向平滑调制（均值 1）+ 圆形射流斑叠加
        W = prof(th)
        decay = np.where(land, 1.0, np.exp(-(r - r_port) / Lc))
        mod = 1.0 + (W - 1.0) * decay
        base = p_back + (p_raw - p_back) * mod
        sigma_r = 0.5 * piston.port_radial_mm * 1e-3
        jet = _jet_spots(r, th, piston, res_flow.p_jet, sigma, sigma_r)
        return -(base - p_back + jet)
    return fn


def _stack_w(stack: LayeredStack) -> np.ndarray:
    # 流通间隙由"贴活塞第 1 片"（反转后的 load_layer）决定
    li = int(getattr(stack, "load_layer", 0))
    return np.array([stack.w_matrix(li)[i].mean() for i in range(stack.n_r)])


def _stack_outer_area(stack: LayeredStack, piston, h_deck_m: float,
                      w_fallback: np.ndarray | None = None) -> float:
    """整圈外缘节流面积 A = ∫₀^{2π} h(r_out, θ)·r_out dθ.

    窗口几何只决定载荷从哪几个扇区进入；油液穿过阀片后沿阀片与
    活塞之间的整圈外缘间隙流出，因此这里必须对周向挠度分布积分，
    不能只取某个窗口的侧边面积，也不能只取一个周向平均标量。
    """
    li = int(getattr(stack, "load_layer", 0))
    u = getattr(stack, "u", None)
    if u is None:
        # 第一次迭代尚未求解：用轴向初值/上一轮 w 的轴对称近似。
        if w_fallback is not None:
            w_out = float(np.asarray(w_fallback, dtype=float)[-1])
        else:
            w_out = 0.0
        h_out = max(float(h_deck_m) - w_out, 0.0)
        return 2.0 * math.pi * piston.r_outer_m() * h_out
    w2 = np.asarray(stack.w_matrix(li), dtype=float)  # (n_r, n_theta)
    if w2.ndim != 2 or w2.shape[1] < 1:
        return float("nan")
    h_out = np.maximum(float(h_deck_m) - w2[-1, :], 0.0)
    dtheta = 2.0 * math.pi / w2.shape[1]
    return float(piston.r_outer_m() * np.sum(h_out) * dtheta)


def iterate_point(v_mps: float, piston, fluid, stack: LayeredStack,
                  spec: IterationSpec, w0: np.ndarray | None = None,
                  direction: str = "compression") -> dict:
    """单点闭环迭代；返回 w / 最终流场 / 历史 / 收敛信息."""
    r_shim = stack.r_nodes
    cold_start = w0 is None
    w = np.zeros_like(r_shim) if cold_start else np.asarray(w0).copy()
    if cold_start and hasattr(stack, "_active_guess"):
        # 真正的冷启动不能继承上一点的接触活动集。
        stack._active_guess = None
    kin = cf.rod_flows(v_mps, piston, getattr(spec, "valve_type", "mid"))
    Q = kin["Q_valve_m3s"]                 # 通过当前阀的总流量（主阀 + 常通孔）
    Q_rod = kin["Q_rod_m3s"]               # 杆侵入油缸的体积速度
    A_force = kin["A_force_m2"]            # mid=A_eff / base=A_rod
    p_back = fluid.p_back_MPa * 1e6
    step0 = spec.relax_step_um * 1e-6
    step = step0
    hist: list[dict] = []
    converged = False
    res = None
    outer_area_prev = None
    area_residual = None
    area_tol_rel = 5.0e-3
    paper_perimeter = (
        getattr(getattr(spec, "physics", None), "flow_area_model", None)
        == "paper_perimeter"
    )
    # 首轮还没有挠度场：用 0.15 mm 的等效开度给整圈外缘面积一个物理起点，
    # 避免从 h_deck 直接起算导致面积过小、压力爆表、随后两周期振荡。
    # 热启动已有物理挠度场，绝不能再让种子覆盖真实面积，否则低升程点会
    # 停在错误的面积分支（Abs1 回弹闭 0.1 m/s 的 655 N 伪影）。
    area_seed = 2.0 * math.pi * piston.r_outer_m() * 0.15e-3
    t0 = time.perf_counter()

    needle_open = piston.area_needle_m2() > 0.0
    if direction == "rebound":
        C_d = (spec.C_d_rebound_open if needle_open
               else spec.C_d_rebound)
    else:
        C_d = spec.C_d_open if needle_open else spec.C_d
    for it in range(1, spec.max_iter + 1):
        area_raw = _stack_outer_area(stack, piston, piston.h_deck_m(),
                                     w_fallback=w)
        if paper_perimeter:
            if outer_area_prev is None:
                if cold_start:
                    outer_area = max(float(area_raw), area_seed)
                else:
                    outer_area = max(float(area_raw), 1.0e-12)
            else:
                # 固定点反馈阻尼：外缘自由边局部挠度对面积很敏感，直接代入
                # 会在“面积小→压力大→外缘翘起→面积大→压力小”间振荡。
                beta = 0.25
                target = float(np.clip(area_raw,
                                       0.25 * outer_area_prev,
                                       4.0 * outer_area_prev))
                outer_area = outer_area_prev + beta * (target - outer_area_prev)
        else:
            outer_area = area_raw
        gap = cf.ArrayGap(r_shim, -w, h_deck_m=piston.h_deck_m(),
                          outer_area_m2=outer_area)
        # 常通孔并联：总流量按压力自动拆分（常通孔几何固定、不随 w 变化）
        res = cf.solve_split(
            Q, piston, fluid, gap, n_grid=spec.grid,
            C_d=C_d, C_f=spec.C_f, force_area_m2=A_force,
            flow_area_model=getattr(spec, "flow_area_model", "min_normal"),
            inner_edge_open=getattr(spec, "inner_edge_open", False),
            physics=getattr(spec, "physics", None), direction=direction,
            valve_type=getattr(spec, "valve_type", "mid"))
        stack.set_pressure(_pressure_fn(res, piston, p_back, spec, direction))
        if spec.nl:
            # vK 非线性：从上一迭代位移场热启动，后续迭代单步载荷即可
            u0 = getattr(stack, "u", None) if it > 1 else None
            try:
                stack.solve(1.0, n_steps=(1 if u0 is not None else 4),
                            U0=u0, tol=spec.nl_tol)
            except RuntimeError:
                stack.solve(1.0, n_steps=4, tol=spec.nl_tol)
        else:
            stack.solve(1.0)
        w_new = _stack_w(stack)
        raw = w_new - w
        clipped = bool(np.any(np.abs(raw) > step))
        delta = np.clip(raw, -step, step)
        d = float(np.abs(delta).max())
        # 自适应松弛：残差稳定下降时逐步加大 α；回升时回退（外层定点加速）
        alpha = spec.alpha
        if hist:
            ratio = d / max(hist[-1]["_d_m"], 1e-18)
            if ratio < 0.8:
                alpha = min(0.85, alpha + 0.05)
            elif ratio > 1.05:
                alpha = max(0.2, alpha * 0.8)
        w = w + alpha * delta
        # paper_perimeter 的面积也是迭代变量：只判 w 会在热启动点提前退出，
        # 留下与挠度场不一致的面积（低升程尤其明显）。
        if paper_perimeter:
            area_new = _stack_outer_area(stack, piston, piston.h_deck_m(),
                                         w_fallback=w)
            if math.isfinite(area_new) and outer_area > 0.0:
                area_residual = abs(area_new - outer_area) / outer_area
            else:
                area_residual = float("inf")
        else:
            area_residual = None
        # 信赖域扩张：持续被截断且残差未回升时放大步长（高速工况少迭代）
        if clipped and (not hist or d <= hist[-1]["residual_um"] * 1e-6 + 1e-18):
            step = min(step * 1.6, step0 * 4.0)
        hist.append(dict(iter=it, residual_um=d * 1e6, _alpha=alpha,
                         F_N=res.F_damper, dp_MPa=res.dp_total / 1e6,
                         h_port_um=res.h_port * 1e6,
                         w_tip_um=float(w[-1]) * 1e6,
                         Q_bypass_m3s=res.Q_bypass_m3s,
                         outer_area_mm2=outer_area * 1e6,
                         area_residual_pct=(None if area_residual is None
                                            else area_residual * 100.0),
                         _d_m=d))
        if paper_perimeter:
            outer_area_prev = outer_area
        area_ok = (not paper_perimeter
                   or (area_residual is not None
                       and area_residual <= area_tol_rel))
        if d < spec.tol_um * 1e-6 and area_ok:
            converged = True
            break

    # 用收敛后的 w 再算一次流场作为最终结果；paper_perimeter 用最后一次
    # 参与求解的面积，保证最终报告与最后一次流场/挠度一致。
    gap = cf.ArrayGap(r_shim, -w, h_deck_m=piston.h_deck_m(),
                      outer_area_m2=outer_area)
    fin = cf.solve_split(
        Q, piston, fluid, gap, n_grid=spec.grid,
        C_d=C_d, C_f=spec.C_f, force_area_m2=A_force,
        flow_area_model=getattr(spec, "flow_area_model", "min_normal"),
        inner_edge_open=getattr(spec, "inner_edge_open", False),
        physics=getattr(spec, "physics", None), direction=direction,
        valve_type=getattr(spec, "valve_type", "mid"))
    for h in hist:
        h.pop("_d_m", None)
        h.pop("_alpha", None)
    # 报告口径：结构载荷按 load_scale 缩放后，F_stack 也应使用同一缩放；
    # 否则 C 几何（load_scale=0.70）的 Fstack 会按 1.0×载荷输出。
    if abs(float(getattr(spec, "load_scale", 1.0)) - 1.0) > 1e-12:
        scale = float(spec.load_scale)
        fin.F_stack_N = fin.F_load_N * scale + fin.F_jet
        fin.F_shim = fin.F_stack_N
    return dict(v_mps=float(v_mps), Q_m3s=Q, Q_rod_m3s=Q_rod, kin=kin,
                w=w, res=fin, history=hist,
                converged=converged, iterations=len(hist),
                residual_um=hist[-1]["residual_um"],
                area_residual_pct=(None if area_residual is None
                                   else area_residual * 100.0),
                elapsed_ms=(time.perf_counter() - t0) * 1e3)


def fv_curve(velocities, piston, fluid, layers_mm, spec: IterationSpec,
             direction: str = "compression") -> dict:
    """v–F 曲线：逐速度点迭代，热启动；返回点集与汇总.

    direction 只用于标注（同一阀片堆叠时压缩/回弹的流量与刚度对称）；
    若要真实的两侧不同堆叠，调用 `rod_curve(..., layers_rebound=...)`.
    """
    t0 = time.perf_counter()
    stack = build_stack(layers_mm, piston, spec)
    w = np.zeros_like(stack.r_nodes)
    points = []
    for v in velocities:
        pt = iterate_point(v, piston, fluid, stack, spec, w0=w,
                           direction=direction)
        w = pt["w"]                      # 热启动
        fin = pt["res"]
        points.append(dict(
            direction=direction,
            v_mps=pt["v_mps"], Q_m3s=pt["Q_m3s"],
            Q_valve_m3s=pt["Q_m3s"], Q_rod_m3s=pt["Q_rod_m3s"],
            Q_main_m3s=fin.Q_m3s, Q_bypass_m3s=fin.Q_bypass_m3s,
            A_bypass_mm2=fin.A_bypass_m2 * 1e6,
            F_N=fin.F_damper, F_shaft_N=fin.F_shaft_N,
            F_stack_N=fin.F_stack_N, C_sec_Ns_m=fin.C_sec_Ns_m,
            A_flow_mm2=fin.A_flow_m2 * 1e6,
            flow_section=fin.flow_section,
            dp_MPa=fin.dp_total / 1e6,
            h_port_um=fin.h_port * 1e6, w_tip_um=float(pt["w"][-1]) * 1e6,
            p_jet_MPa=fin.p_jet / 1e6, A_th_mm2=fin.A_th * 1e6,
            iterations=pt["iterations"], residual_um=pt["residual_um"],
            converged=pt["converged"], elapsed_ms=pt["elapsed_ms"],
            warnings=list(fin.warnings)))
    return dict(points=points, layers=layers_mm, spec=spec.as_dict(),
                direction=direction,
                elapsed_ms=(time.perf_counter() - t0) * 1e3,
                n_converged=sum(1 for p in points if p["converged"]))


def rod_curve(velocities, piston, fluid, layers_compression, spec,
              layers_rebound=None) -> dict:
    """活塞杆速度 → 阻尼力：压缩/回弹两条分支（可各自给定阀片堆叠）.

    流量由杆速唯一决定（由 spec.valve_type 选择）：
        mid  : Q_valve = (A_p − A_rod)·v   （活塞阀/mid-valve，力面积 A_eff）
        base : Q_valve = A_rod·v           （底阀/base-valve，力面积 A_rod）
    两者都返回 F(v)；Q_rod = A_rod·v 始终是杆侵入体积。
    """
    t0 = time.perf_counter()
    branches = {}
    if layers_compression:
        branches["compression"] = fv_curve(
            velocities, piston, fluid, layers_compression, spec,
            direction="compression")
    if layers_rebound:
        branches["rebound"] = fv_curve(
            velocities, piston, fluid, layers_rebound, spec,
            direction="rebound")
    vs = list(velocities) if len(velocities) else [0.0]
    kin = cf.rod_flows(max(vs), piston, getattr(spec, "valve_type", "mid"))
    return dict(branches=branches, kinematics=kin,
                elapsed_ms=(time.perf_counter() - t0) * 1e3)
