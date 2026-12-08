# -*- coding: utf-8 -*-
"""计算模型目录（供 API / 桌面端 / 命令行统一发现、描述与校验）。

这里把“可以在软件里切换的计算口径”收敛成稳定的模型 ID 与元数据：
载荷模型、流通面积模型、力模型、求解内核。核心数值实现仍分别在
`physics_models.py` / `channel_flow.py` / `coupling.py` 中，本模块只
负责目录、参数契约和组合校验，避免每个入口各写一套下拉框和校验。

用法：
    python model_registry.py --json
    from model_registry import catalog, get_model, validate_physics
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from typing import Any, Iterable

CATALOG_VERSION = "1.0"
MODEL_VERSION = "flow-fsi-v1.5"

CATEGORY_ORDER = ("load", "flow", "force", "kernel")
CATEGORY_LABELS = {
    "load": "载荷口径",
    "flow": "流通面积",
    "force": "力口径",
    "kernel": "求解内核",
}


@dataclass(frozen=True)
class ParamSpec:
    """模型参数契约（仅描述，不在这里做物理计算）。"""

    key: str
    label: str
    unit: str = ""
    kind: str = "number"  # number | bool | select
    required: bool = False
    default: Any = None
    minimum: float | None = None
    maximum: float | None = None
    options: tuple[str, ...] = ()
    help: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class ModelDescriptor:
    id: str
    category: str
    label: str
    summary: str
    description: str = ""
    status: str = "stable"  # default | stable | experimental | reference
    version: str = "1"
    source: str = ""
    params: tuple[ParamSpec, ...] = ()
    notes: tuple[str, ...] = ()
    tags: tuple[str, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["category_label"] = CATEGORY_LABELS.get(self.category, self.category)
        data["params"] = [p.to_dict() if isinstance(p, ParamSpec) else p
                          for p in self.params]
        return data


def _p(key: str, label: str, unit: str = "", **kw: Any) -> ParamSpec:
    return ParamSpec(key=key, label=label, unit=unit, **kw)


_MODELS: dict[str, ModelDescriptor] = {}


def _add(model: ModelDescriptor) -> ModelDescriptor:
    if model.id in _MODELS:
        raise ValueError(f"duplicate model id: {model.id}")
    if model.category not in CATEGORY_LABELS:
        raise ValueError(f"unknown category: {model.category}")
    _MODELS[model.id] = model
    return model


# ---------------------------------------------------------------------------
# 载荷口径
# ---------------------------------------------------------------------------
LOAD_MODELS = (
    _add(ModelDescriptor(
        id="legacy_full_land", category="load",
        label="全环带（旧）",
        summary="从夹持半径到窗口外缘的整圈环带全部按 p_up 加载。",
        description="默认兼容口径：r_seat→r_curt 全环带承压。"
                    "不是论文的真实承压区，但与旧版本结果一致。",
        status="default",
        params=(),
        notes=("保持旧结果，默认不改变",),
    )),
    _add(ModelDescriptor(
        id="paper_annulus", category="load",
        label="论文等效环 r0→a1",
        summary="用等效面积 As 反算 r0，只加载 r0→a1，给第一片均布压差。",
        description="Skackauskas 2017 的力法假设：q 均布在 r0→a1，"
                    "As=π(a1²−r0²)。需要给 As 或 r0。",
        status="reference",
        source="Skackauskas et al. 2017, Eq. 15/17",
        params=(
            _p("compression_area_mm2", "压缩等效面积 As", "mm²",
               minimum=0.0, help="论文 Table 2 的压缩孔总面积"),
            _p("rebound_area_mm2", "回弹等效面积 As", "mm²",
               minimum=0.0, help="论文 Table 2 的回弹孔总面积"),
            _p("load_start_radius_mm", "载荷起始半径 r0", "mm",
               minimum=0.0, help="缺省由 As 反算 r0"),
        ),
    )),
    _add(ModelDescriptor(
        id="ports", category="load",
        label="仅窗口扇区",
        summary="只在实际窗口（径向 r_inner→r_curt、角向窗口张角内）加载。",
        description="用活塞窗口几何直接构造载荷掩膜，适合 3 个大窗口的"
                    "压缩侧真实载荷；周向分辨率不足时会自动加密 nθ。",
        status="stable",
        params=(),
        notes=("推荐用于 3 窗口/论文几何对照",),
    )),
    _add(ModelDescriptor(
        id="port_ring", category="load",
        label="r_port 等面积环",
        summary="把窗口总面积等效成 r_port 处一圈等面积环带。",
        description="环带面积等于窗口总面积 A，宽度 Δr=A/(2πr_port)，"
                    "只保留径向位置效应；用于载荷形状对照实验。",
        status="experimental",
        params=(
            _p("compression_area_mm2", "压缩等效面积 As", "mm²",
               minimum=0.0, help="缺省由活塞窗口几何计算"),
            _p("rebound_area_mm2", "回弹等效面积 As", "mm²",
               minimum=0.0),
        ),
        notes=("实验中：高速峰值好、低速偏硬；不替代 ports",),
        tags=("experiment", "load-shape"),
    )),
)

# ---------------------------------------------------------------------------
# 流通面积模型
# ---------------------------------------------------------------------------
FLOW_MODELS = (
    _add(ModelDescriptor(
        id="min_normal", category="flow",
        label="最小法向（旧）",
        summary="对窗口取外缘帘幕与两个侧边积分面积的较小值。",
        description="默认兼容口径：A=min(A_outer, A_side)，内缘默认关闭。",
        status="default",
    )),
    _add(ModelDescriptor(
        id="curtain", category="flow",
        label="外缘帘幕",
        summary="只用窗口外缘的帘幕面积 A=N·w_out·h(r_out)。",
        description="旧帘幕模型，保留用于对照；不考虑侧边和整圈出流。",
        status="stable",
    )),
    _add(ModelDescriptor(
        id="paper_perimeter", category="flow",
        label="整圈外缘挠度积分",
        summary="按整圈外缘周向挠度分布积分 A=∫h(θ)ds。",
        description="窗口只决定载荷入口，油液从阀片堆与活塞之间的整圈外缘"
                    "流出；面积由外缘周向挠度分布积分得到。",
        status="stable",
        notes=("3 窗口推荐与论文口径一起使用",),
    )),
)

# ---------------------------------------------------------------------------
# 力口径
# ---------------------------------------------------------------------------
FORCE_MODELS = (
    _add(ModelDescriptor(
        id="dp_effective", category="force",
        label="Δp·A_force（旧）",
        summary="用总压降乘有效面积 A_force 得到阻尼力。",
        description="默认兼容口径；A_force 在 mid 模式为 A_eff、base 为 A_rod。",
        status="default",
    )),
    _add(ModelDescriptor(
        id="paper_chambers", category="force",
        label="论文腔室压力",
        summary="用 p_up−p_back 乘压缩面积 A_p 或回弹面积 A_eff。",
        description="对应论文压力腔作用力；压缩取 A_p、回弹取 A_eff。"
                    "需要与载荷面积口径区分。",
        status="stable",
        source="Skackauskas et al. 2017, Eq. 11/16",
    )),
    _add(ModelDescriptor(
        id="chamber_network", category="force",
        label="准静态腔室压力（P2 实验）",
        summary="p2/p1 由气室绝热压力与阀压差给出，F=S2p2−S1p1−F_static。",
        description="准静态压力网络：气室压力按杆侵入体积变化；"
                    "stroke=0 时退化为 ±A_eff·Δp。"
                    "不是完整 p1/p2/p3 瞬态网络。",
        params=(
            ParamSpec("gas_preload_MPa", "气室初始压力", unit="MPa",
                      default=1.5, minimum=0.1, maximum=20.0,
                      help="气室初始绝对压力"),
            ParamSpec("gas_volume_mL", "气室初始体积", unit="mL",
                      default=50.0, minimum=1.0, maximum=2000.0,
                      help="气室初始体积"),
            ParamSpec("stroke_mm", "活塞行程", unit="mm",
                      default=0.0, minimum=0.0, maximum=200.0,
                      help="压缩为正；0=中位/最大速度"),
        ),
        status="experimental",
        source="Skackauskas et al. 2017, Eq. 3/11",
    )),
    _add(ModelDescriptor(
        id="pressure_drop_sum", category="force",
        label="压差分量叠加（核验）",
        summary="F=(Δp_阀口+Δp_槽道)·A_force，先加压力再乘面积。",
        description="按“活塞压差 + 流道阻力”正确叠加压力分量，"
                    "避免把槽道力再加一次；结果与 paper_chambers 等价。",
        status="experimental",
    )),
    _add(ModelDescriptor(
        id="pressure_plus_viscous", category="force",
        label="压差力+黏性阻力（实验）",
        summary="F=(p_up−p_back)·A_force + |Δp_visc|·A_force。",
        description="仅把径向槽道的黏性压降作为第二项；"
                    "用于区分“槽道总压积分”和“黏性阻力”两种解释。",
        status="experimental",
    )),
    _add(ModelDescriptor(
        id="pressure_plus_channel", category="force",
        label="压差力+槽道阻力（实验）",
        summary="F=(p_up−p_back)·A_force + ∫(p−p_back)·2πr dr。",
        description="按目标模型把活塞两侧压差力与径向槽道黏性阻力积分叠加；"
                    "仅用于核验“两部分叠加”假设，不作为默认产品口径。",
        status="experimental",
    )),
)

# ---------------------------------------------------------------------------
# 求解内核
# ---------------------------------------------------------------------------
KERNELS = (
    _add(ModelDescriptor(
        id="layered2d", category="kernel",
        label="分层 2D（默认）",
        summary="2D 极坐标 Mindlin 分层阀片 + 逐层 penalty 接触。",
        description="最完整的内核；支持窗口/扇区载荷和 vK 大挠度。",
        status="default",
        params=(),
    )),
    _add(ModelDescriptor(
        id="axisymmetric", category="kernel",
        label="轴对称快路径",
        summary="1D 轴对称分层 Mindlin/vK 快路径，适合无窗口分布载荷。",
        description="速度优先的内核；有窗口分布载荷时会退回 layered2d。",
        status="stable",
    )),
    _add(ModelDescriptor(
        id="auto", category="kernel",
        label="自动",
        summary="无窗口载荷时优先轴对称，否则 layered2d。",
        description="由 coupling.build_stack 按载荷类型自动选内核。",
        status="stable",
    )),
)


GROUPS: dict[str, tuple[ModelDescriptor, ...]] = {
    "load": LOAD_MODELS,
    "flow": FLOW_MODELS,
    "force": FORCE_MODELS,
    "kernel": KERNELS,
}

DEFAULTS = {
    "load": "legacy_full_land",
    "flow": "min_normal",
    "force": "dp_effective",
    "kernel": "layered2d",
}

# 预置对比方案：桌面“模型实验台”默认加载这些组合。
RECOMMENDED: tuple[dict[str, Any], ...] = (
    {
        "id": "legacy",
        "label": "旧口径（默认）",
        "description": "全环带 + 最小法向 + Δp·A_force",
        "load": "legacy_full_land", "flow": "min_normal",
        "force": "dp_effective", "kernel": "layered2d",
    },
    {
        "id": "paper_3port",
        "label": "3 窗口推荐",
        "description": "窗口扇区 + 整圈外缘 + 腔室压力",
        "load": "ports", "flow": "paper_perimeter",
        "force": "paper_chambers", "kernel": "layered2d",
    },
    {
        "id": "paper_annulus",
        "label": "论文等效环",
        "description": "r0→a1 等效环 + 整圈外缘 + 腔室压力",
        "load": "paper_annulus", "flow": "paper_perimeter",
        "force": "paper_chambers", "kernel": "layered2d",
    },
    {
        "id": "port_ring",
        "label": "中心等面积环（实验）",
        "description": "r_port 等面积环 + 整圈外缘 + 腔室压力",
        "load": "port_ring", "flow": "paper_perimeter",
        "force": "paper_chambers", "kernel": "layered2d",
    },
    {
        "id": "axisym_legacy",
        "label": "轴对称快路径",
        "description": "旧口径 + 轴对称内核（无窗口分布载荷时）",
        "load": "legacy_full_land", "flow": "min_normal",
        "force": "dp_effective", "kernel": "axisymmetric",
    },
)


def get_model(model_id: str) -> ModelDescriptor:
    try:
        return _MODELS[model_id]
    except KeyError as exc:
        raise KeyError(f"未知模型: {model_id}") from exc


def models_for(category: str) -> tuple[ModelDescriptor, ...]:
    try:
        return GROUPS[category]
    except KeyError as exc:
        raise KeyError(f"未知模型类别: {category}") from exc


def valid_ids(category: str) -> tuple[str, ...]:
    return tuple(m.id for m in models_for(category))


def _resolve_selection(selection: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for cat in CATEGORY_ORDER:
        value = selection.get(cat, DEFAULTS[cat])
        if value not in valid_ids(cat):
            raise ValueError(f"{cat} 模型非法: {value!r}；可选 {valid_ids(cat)}")
        out[cat] = value
    return out


def validate_physics(load: str, flow: str, force: str,
                     kernel: str = "layered2d") -> list[str]:
    """校验组合并返回提示（不抛错表示组合可用）。"""
    _resolve_selection({"load": load, "flow": flow,
                        "force": force, "kernel": kernel})
    warnings: list[str] = []
    if load in ("paper_annulus", "port_ring") and flow != "paper_perimeter":
        warnings.append("paper_annulus/port_ring 通常配合 paper_perimeter 使用")
    if load == "paper_annulus" and force != "paper_chambers":
        warnings.append("paper_annulus 是论文力法口径，建议配合 paper_chambers")
    if kernel == "axisymmetric" and load in ("ports", "port_ring"):
        warnings.append("窗口/环带载荷会退回 layered2d，axisymmetric 可能不生效")
    return warnings


def describe_selection(selection: dict[str, Any]) -> dict[str, Any]:
    resolved = _resolve_selection(selection)
    return {
        "selection": resolved,
        "models": {cat: get_model(resolved[cat]).to_dict()
                   for cat in CATEGORY_ORDER},
        "warnings": validate_physics(**resolved),
    }


def catalog() -> dict[str, Any]:
    return {
        "catalog_version": CATALOG_VERSION,
        "model_version": MODEL_VERSION,
        "categories": [
            {"id": cat, "label": CATEGORY_LABELS[cat],
             "default": DEFAULTS[cat],
             "models": [m.to_dict() for m in models_for(cat)]}
            for cat in CATEGORY_ORDER
        ],
        "defaults": dict(DEFAULTS),
        "recommended": [dict(r) for r in RECOMMENDED],
        "parameter_docs": {
            "compression_area_mm2": "压缩行程等效承压/孔总面积（论文 As）",
            "rebound_area_mm2": "回弹行程等效面积",
            "load_start_radius_mm": "paper_annulus 的载荷起始半径 r0",
            "kernel": "layered2d / axisymmetric / auto",
        },
    }


def flatten_models() -> list[ModelDescriptor]:
    return [m for cat in CATEGORY_ORDER for m in models_for(cat)]


def main(argv: Iterable[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="FlowSolver 计算模型目录")
    parser.add_argument("--json", action="store_true", help="输出 JSON 目录")
    parser.add_argument("--check", action="store_true",
                        help="校验预置组合并打印")
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.check:
        for r in RECOMMENDED:
            try:
                validate_physics(r["load"], r["flow"], r["force"], r["kernel"])
                print(f"OK   {r['id']}  {r['label']}")
            except ValueError as exc:
                print(f"FAIL {r['id']}  {exc}")
                return 2
        return 0
    print(json.dumps(catalog(), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
