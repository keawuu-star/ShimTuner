# -*- coding: utf-8 -*-
"""目标 v–F 曲线反推阀片堆叠（无 Web 依赖）。

本模块把逆问题拆成三个可替换部分：

1. 有序离散候选与几何约束；
2. 可注入的正向曲线 evaluator；
3. 确定性“遗传搜索 + 精英/束搜索 + 由粗到细复核”。

生产入口是 :func:`optimize_vf`。默认 evaluator 逐速度点调用
``coupling.iterate_point``，因此可以在候选之间及目标点之间响应取消。
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
import hashlib
import json
import math
import random
import threading
import time
from typing import Any, Protocol

import numpy as np

import coupling as cp
import execution as ex


MODEL_VERSION = "flow-fsi-v1.5"
RESULT_SCHEMA = "shimtuner-optimization-result/1"
MODEL_CAPABILITIES = {
    "layered_contact": True,
    "layered_von_karman": True,
    "window_load": True,
    "bypass_ports": True,
    "parallel_branches": True,
    "chamber_pressure_network": False,
    "laminar_leakage": False,
    "effective_flow_area": True,
    "flow_area_model": "min_normal",
    "physics_model_switch": True,
    "paper_validation_runner": True,
    "combined_base_mid": False,
    "crossover": False,
    "preload_float": False,
    "axisymmetric_fast_kernel": True,
    "process_parallel_verify": True,
    "model_level": "level2-partial",
    "restackor_equivalent": False,
}

EFFORT_PRESETS = {
    "fast": {"evaluations": 100, "shortlist": 8, "verify": 2},
    "balanced": {"evaluations": 300, "shortlist": 20, "verify": 5},
    "deep": {"evaluations": 900, "shortlist": 48, "verify": 8},
}

# The converged axisymmetric 1D shell matches the analytic plate, while the
# project's accepted 2D 16x12 reference still carries a stable angular
# discretization bias.  These factors map the fast *surrogate* to that
# reference for candidate ranking; every final answer is recomputed on 2D.
AXISYM_2D_CALIBRATION = {False: 1.092, True: 1.0730}


class OptimizationError(ValueError):
    """目标、片库或搜索设置不合法。"""


class OptimizationCancelled(RuntimeError):
    """用户取消；可能携带已经完成的候选摘要。"""

    def __init__(self, message: str = "逆优化已取消",
                 partial: dict[str, Any] | None = None):
        super().__init__(message)
        self.partial = partial or {}


@dataclass(frozen=True)
class TargetPoint:
    v_mps: float
    f_n: float
    weight: float = 1.0
    tolerance_pct: float | None = None

    @classmethod
    def from_value(cls, value: Any) -> "TargetPoint":
        if isinstance(value, cls):
            return value
        if isinstance(value, Mapping):
            v = value.get("v_mps", value.get("v"))
            force = value.get("F_N", value.get("f_n", value.get("F")))
            weight = value.get("weight", 1.0)
            tol = value.get("tolerance_pct", value.get("tolerance"))
            return cls(v, force, weight, tol)
        if isinstance(value, Sequence) and not isinstance(value, (str, bytes)):
            if len(value) not in (2, 3, 4):
                raise OptimizationError("目标点应为 [v, F] 或 [v, F, weight, tolerance]")
            return cls(*value)
        raise OptimizationError(f"无法识别目标点: {value!r}")

    def validate(self) -> None:
        if not _finite(self.v_mps) or self.v_mps <= 0:
            raise OptimizationError("目标速度必须为有限正数")
        if not _finite(self.f_n) or self.f_n < 0:
            raise OptimizationError("目标阻尼力必须为有限非负数")
        if not _finite(self.weight) or self.weight <= 0:
            raise OptimizationError("目标点权重必须为有限正数")
        if self.tolerance_pct is not None:
            if not _finite(self.tolerance_pct) or not (0 < self.tolerance_pct <= 100):
                raise OptimizationError("目标点容差应在 (0, 100] %")

    def as_dict(self) -> dict[str, Any]:
        return {"v_mps": float(self.v_mps), "F_N": float(self.f_n),
                "weight": float(self.weight),
                "tolerance_pct": (None if self.tolerance_pct is None
                                  else float(self.tolerance_pct))}


@dataclass(frozen=True)
class ShimCatalog:
    d_in_mm: float
    d_out_mm: tuple[float, ...]
    t_mm: tuple[float, ...]
    min_layers: int = 1
    max_layers: int = 5
    max_total_t_mm: float = 2.0

    @classmethod
    def from_value(cls, value: "ShimCatalog | Mapping[str, Any]") -> "ShimCatalog":
        if isinstance(value, cls):
            return value
        if not isinstance(value, Mapping):
            raise OptimizationError("阀片库必须是对象")
        return cls(
            d_in_mm=float(value["d_in_mm"]),
            d_out_mm=_unique_floats(value["d_out_mm"], "外径库"),
            t_mm=_unique_floats(value["t_mm"], "厚度库"),
            min_layers=int(value.get("min_layers", 1)),
            max_layers=int(value.get("max_layers", 5)),
            max_total_t_mm=float(value.get("max_total_t_mm", 2.0)),
        )

    def validate(self, piston) -> None:
        if not _finite(self.d_in_mm) or self.d_in_mm <= 0:
            raise OptimizationError("阀片内径必须为有限正数")
        if not self.d_out_mm or not self.t_mm:
            raise OptimizationError("外径库与厚度库不能为空")
        if not (1 <= self.min_layers <= self.max_layers <= 12):
            raise OptimizationError("层数范围应满足 1 ≤ min_layers ≤ max_layers ≤ 12")
        if not _finite(self.max_total_t_mm) or self.max_total_t_mm <= 0:
            raise OptimizationError("最大总厚必须为有限正数")
        if min(self.t_mm) * self.min_layers > self.max_total_t_mm + 1e-12:
            raise OptimizationError("最大总厚不足以容纳最小层数")

        max_outer = 2.0 * float(piston.shim_outer_mm)
        min_outer = 2.0 * float(piston.seat_radius_mm)
        valid_out = [
            d for d in self.d_out_mm
            if self.d_in_mm < d <= max_outer + 1e-9 and d > min_outer + 1e-9
        ]
        if not valid_out:
            raise OptimizationError(
                "外径库中没有同时大于阀片内径、夹持直径且不超过活塞最大阀片直径的尺寸")
        valid_t = [t for t in self.t_mm if t > 0 and t <= self.max_total_t_mm]
        if not valid_t:
            raise OptimizationError("厚度库中没有不超过最大总厚的正厚度")

    def items(self, piston) -> list[tuple[float, float, float]]:
        """返回经几何约束过滤后的离散片型。"""
        self.validate(piston)
        max_outer = 2.0 * float(piston.shim_outer_mm)
        min_outer = 2.0 * float(piston.seat_radius_mm)
        out = []
        for d_out in self.d_out_mm:
            if not (self.d_in_mm < d_out <= max_outer + 1e-9
                    and d_out > min_outer + 1e-9):
                continue
            for t in self.t_mm:
                if 0 < t <= self.max_total_t_mm:
                    out.append((float(self.d_in_mm), float(d_out), float(t)))
        return out

    def as_dict(self) -> dict[str, Any]:
        return {
            "d_in_mm": float(self.d_in_mm),
            "d_out_mm": list(self.d_out_mm),
            "t_mm": list(self.t_mm),
            "min_layers": int(self.min_layers),
            "max_layers": int(self.max_layers),
            "max_total_t_mm": float(self.max_total_t_mm),
        }


@dataclass(frozen=True)
class SearchSpec:
    effort: str = "balanced"
    seed: int = 20261201
    max_evaluations: int | None = None
    verify_top_k: int | None = None

    def resolved(self) -> dict[str, int | str]:
        effort = str(self.effort).lower()
        if effort not in EFFORT_PRESETS:
            raise OptimizationError("effort 必须是 fast / balanced / deep")
        preset = EFFORT_PRESETS[effort]
        n_eval = (int(self.max_evaluations) if self.max_evaluations is not None
                  else preset["evaluations"])
        n_verify = (int(self.verify_top_k) if self.verify_top_k is not None
                    else preset["verify"])
        if not (2 <= n_eval <= 5000):
            raise OptimizationError("max_evaluations 应在 2–5000")
        if not (1 <= n_verify <= 32):
            raise OptimizationError("verify_top_k 应在 1–32")
        shortlist = max(n_verify, min(int(preset["shortlist"]), n_eval))
        return {"effort": effort, "seed": int(self.seed),
                "max_evaluations": n_eval, "shortlist": shortlist,
                "verify_top_k": n_verify}


@dataclass
class Evaluation:
    """一个候选在指定 fidelity 下的正向曲线。"""

    points: list[dict[str, Any]] = field(default_factory=list)
    valid: bool = True
    error: str | None = None
    elapsed_ms: float = 0.0
    spec: dict[str, Any] = field(default_factory=dict)
    kernel_path: str = "layered2d"
    fallback_reasons: list[str] = field(default_factory=list)
    cache_hit: bool = False
    calibration: dict[str, Any] = field(default_factory=dict)

    @property
    def all_converged(self) -> bool:
        return (self.valid and bool(self.points)
                and all(bool(p.get("converged", False)) for p in self.points))

    @property
    def n_converged(self) -> int:
        return sum(bool(p.get("converged", False)) for p in self.points)

    def as_dict(self) -> dict[str, Any]:
        return {
            "valid": bool(self.valid),
            "error": self.error,
            "elapsed_ms": round(float(self.elapsed_ms), 3),
            "n_converged": self.n_converged,
            "all_converged": self.all_converged,
            "spec": dict(self.spec),
            "kernel_path": self.kernel_path,
            "fallback_reasons": list(self.fallback_reasons),
            "cache_hit": bool(self.cache_hit),
            "calibration": dict(self.calibration),
            "points": self.points,
        }


class CurveEvaluator(Protocol):
    def __call__(self, layers, points: Sequence[TargetPoint], *, fidelity: str,
                 cancel_event=None, point_progress: Callable[..., None] | None = None
                 ) -> Evaluation:
        ...


class FlowCurveEvaluator:
    """默认正向评估器：逐点复用 LayeredStack 和挠度热启动。"""

    def __init__(self, piston, fluid, *, screen_spec, verify_spec,
                 direction: str = "compression",
                 cache_enabled: bool = True):
        self.piston = piston
        self.fluid = fluid
        self.screen_spec = screen_spec
        self.verify_spec = verify_spec
        self.direction = ("rebound" if str(direction).lower() == "rebound"
                          else "compression")
        self.cache_enabled = bool(cache_enabled)
        self._cache = ex.CURVE_CACHE if self.cache_enabled else None

    def __getstate__(self):
        state = dict(self.__dict__)
        state["_cache"] = None
        state["cache_enabled"] = False
        return state

    def __setstate__(self, state):
        self.__dict__.update(state)
        self._cache = None
        self.cache_enabled = False

    def _spec_for(self, fidelity):
        return self.verify_spec if fidelity == "verify" else self.screen_spec

    def _cache_key(self, layers, points, fidelity, spec) -> str:
        def scalar_state(value):
            return {k: v for k, v in vars(value).items()
                    if isinstance(v, (int, float, str, bool, type(None)))}

        payload = {
            "model_version": MODEL_VERSION,
            "layers": [[float(v) for v in layer] for layer in layers],
            "velocities": [float(p.v_mps) for p in points],
            "fidelity": fidelity,
            "spec": spec.as_dict(),
            "piston": scalar_state(self.piston),
            "fluid": scalar_state(self.fluid),
        }
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":"),
                         ensure_ascii=True)
        return hashlib.sha1(raw.encode("ascii")).hexdigest()

    def _evaluate_stack(self, stack, points, fidelity, cancel_event,
                        point_progress) -> Evaluation:
        t0 = time.perf_counter()
        spec = self._spec_for(fidelity)
        w = np.zeros_like(stack.r_nodes)
        out: list[dict[str, Any]] = []
        try:
            for index, target in enumerate(points):
                if _cancelled(cancel_event):
                    raise OptimizationCancelled("逆优化已取消")
                pt = cp.iterate_point(target.v_mps, self.piston, self.fluid,
                                      stack, spec, w0=w)
                w = pt["w"]
                fin = pt["res"]
                row = {
                    "direction": self.direction,
                    "v_mps": float(pt["v_mps"]),
                    "F_N": float(fin.F_damper),
                    "F_shaft_N": float(fin.F_shaft_N),
                    "F_stack_N": float(fin.F_stack_N),
                    "C_sec_Ns_m": float(fin.C_sec_Ns_m),
                    "A_flow_mm2": float(fin.A_flow_m2 * 1e6),
                    "flow_section": fin.flow_section,
                    "Q_m3s": float(pt["Q_m3s"]),
                    "Q_bypass_m3s": float(fin.Q_bypass_m3s),
                    "dp_MPa": float(fin.dp_total / 1e6),
                    "h_port_um": float(fin.h_port * 1e6),
                    "w_tip_um": float(pt["w"][-1] * 1e6),
                    "iterations": int(pt["iterations"]),
                    "residual_um": float(pt["residual_um"]),
                    "converged": bool(pt["converged"]),
                    "warnings": list(fin.warnings),
                }
                out.append(row)
                if point_progress is not None:
                    _safe_progress(point_progress, index + 1, len(points),
                                   fidelity=fidelity, point=row)
            return Evaluation(
                points=out, valid=True,
                elapsed_ms=(time.perf_counter() - t0) * 1e3,
                spec=spec.as_dict())
        except OptimizationCancelled:
            raise
        except Exception as exc:  # noqa: BLE001
            return Evaluation(
                points=out, valid=False, error=f"正向求解失败: {exc}",
                elapsed_ms=(time.perf_counter() - t0) * 1e3,
                spec=spec.as_dict())

    def __call__(self, layers, points: Sequence[TargetPoint], *, fidelity: str,
                 cancel_event=None,
                 point_progress: Callable[..., None] | None = None
                 ) -> Evaluation:
        if _cancelled(cancel_event):
            raise OptimizationCancelled("逆优化已取消")
        spec = self._spec_for(fidelity)
        cache_key = (self._cache_key(layers, points, fidelity, spec)
                     if self._cache is not None else None)
        if cache_key is not None:
            cached = self._cache.get(cache_key)
            if cached is not None:
                cached.cache_hit = True
                return cached
        try:
            stack = cp.build_stack(layers, self.piston, spec)
        except Exception as exc:  # noqa: BLE001
            return Evaluation(
                valid=False, error=f"构建阀片堆叠失败: {exc}",
                elapsed_ms=0.0, spec=spec.as_dict(),
                kernel_path="layered2d")

        evaluation = self._evaluate_stack(
            stack, points, fidelity, cancel_event, point_progress)
        evaluation.kernel_path = getattr(stack, "kernel_path", "layered2d")
        reason = getattr(stack, "fallback_reason", None)
        if reason:
            evaluation.fallback_reasons.append(str(reason))

        if (evaluation.kernel_path == "axisymmetric"
                and not evaluation.all_converged
                and getattr(spec, "kernel", "layered2d") == "auto"):
            import copy
            fallback_spec = copy.copy(spec)
            fallback_spec.kernel = "layered2d"
            try:
                fallback_stack = cp.build_stack(
                    layers, self.piston, fallback_spec)
                fallback = self._evaluate_stack(
                    fallback_stack, points, fidelity, cancel_event,
                    point_progress)
                fallback.kernel_path = "layered2d"
                fallback.fallback_reasons.append(
                    "axisymmetric curve did not converge; retried 2D")
                evaluation = fallback
            except Exception as exc:  # noqa: BLE001
                evaluation.fallback_reasons.append(
                    f"axisymmetric failed and 2D retry failed: {exc}")
        if evaluation.valid and evaluation.kernel_path == "axisymmetric":
            factor = AXISYM_2D_CALIBRATION[bool(spec.nl)]
            for row in evaluation.points:
                row["F_N"] = float(row["F_N"]) * factor
            evaluation.kernel_path = "axisymmetric-calibrated"
            evaluation.calibration = {
                "reference": "layered2d-16x12",
                "force_factor": float(factor),
            }
        if cache_key is not None and evaluation.valid:
            self._cache.put(cache_key, evaluation)
        return evaluation


@dataclass
class Candidate:
    key: tuple[tuple[float, float, float], ...]
    evaluation: Evaluation
    metrics: dict[str, Any]
    engineering_cost: float
    fidelity: str
    candidate_id: str = ""

    def __post_init__(self) -> None:
        if not self.candidate_id:
            self.candidate_id = candidate_id(self.key)

    @property
    def rank_key(self) -> tuple:
        m = self.metrics
        return (
            int(m.get("out_of_band_count", 10 ** 9)),
            float(m.get("band_excess_l2", math.inf)),
            float(m.get("rmse_normalized", math.inf)),
            float(self.engineering_cost),
            self.key,
        )

    @property
    def is_valid(self) -> bool:
        return self.evaluation.valid and bool(self.metrics.get("valid", False))


def optimize_vf(
    *,
    base_layers,
    target_points,
    catalog,
    piston=None,
    fluid=None,
    screen_spec=None,
    verify_spec=None,
    direction: str = "compression",
    effort: str = "balanced",
    seed: int = 20261201,
    max_evaluations: int | None = None,
    verify_top_k: int | None = None,
    tolerance_pct: float = 10.0,
    acceleration: Mapping[str, Any] | None = None,
    evaluator: CurveEvaluator | None = None,
    cancel_event=None,
    progress: Callable[[dict[str, Any]], None] | None = None,
    model_version: str = MODEL_VERSION,
) -> dict[str, Any]:
    """搜索一个有序阀片堆叠，使 v–F 曲线逼近目标。

    ``evaluator`` 可注入用于算法单测。生产调用不传 evaluator，同时必须提供
    ``piston``、``fluid``、``screen_spec`` 与 ``verify_spec``。
    """
    t0 = time.perf_counter()
    targets = _normalize_targets(target_points)
    acc_cfg = dict(acceleration or {})
    cache_enabled = bool(acc_cfg.get("cache", True))
    workers = ex.resolve_workers(acc_cfg.get("workers", 1))
    tol_default = _validate_tolerance(tolerance_pct)
    cat = ShimCatalog.from_value(catalog)
    base = _normalize_layers(base_layers)
    if piston is None or fluid is None:
        if evaluator is None:
            raise OptimizationError("未注入 evaluator 时必须提供 piston 与 fluid")
    if evaluator is None:
        if screen_spec is None or verify_spec is None:
            raise OptimizationError("真实求解需要 screen_spec 与 verify_spec")
        evaluator = FlowCurveEvaluator(
            piston, fluid, screen_spec=screen_spec, verify_spec=verify_spec,
            direction=direction, cache_enabled=cache_enabled)

    if piston is not None:
        cat.validate(piston)
        _validate_candidate(base, cat, piston, label="基础阀片堆叠")
    search_cfg = SearchSpec(
        effort=effort, seed=seed, max_evaluations=max_evaluations,
        verify_top_k=verify_top_k).resolved()
    items = cat.items(piston) if piston is not None else _items_without_piston(cat)
    if not items:
        raise OptimizationError("阀片库中没有合法片型")

    _check_cancel(cancel_event)
    screen_points = _representative_points(targets, max_points=6)
    total_steps = int(search_cfg["max_evaluations"]) + int(search_cfg["shortlist"]) \
        + int(search_cfg["verify_top_k"])
    completed_steps = 0
    seen: set[tuple[tuple[float, float, float], ...]] = set()
    records: list[Candidate] = []
    invalid_count = 0
    kernel_paths_seen: set[str] = set()

    def emit(stage: str, message: str, *, best: Candidate | None = None,
             point=None) -> None:
        if progress is None:
            return
        _safe_progress(progress, {
            "stage": stage,
            "message": message,
            "completed": completed_steps,
            "total": total_steps,
            "progress": min(completed_steps / max(total_steps, 1), 1.0),
            "best": _candidate_summary(best) if best else None,
            "point": point,
        })

    emit("prepare", "校验目标与阀片库")
    timings: dict[str, float] = {}
    stage_t0 = time.perf_counter()

    def point_progress(done: int, total: int, *, fidelity: str, point) -> None:
        if progress is None:
            return
        fraction = (completed_steps + done / max(total, 1)) / max(total_steps, 1)
        _safe_progress(progress, {
            "stage": "search" if fidelity != "verify" else "verify",
            "message": f"正在评估候选曲线（{done}/{total} 点）",
            "completed": completed_steps,
            "total": total_steps,
            "progress": min(fraction, 1.0),
            "point": point,
        })

    def evaluate_candidate(key, points, fidelity: str) -> Candidate:
        nonlocal completed_steps, invalid_count
        _check_cancel(cancel_event)
        evaluation = evaluator(
            key, points, fidelity=fidelity, cancel_event=cancel_event,
            point_progress=point_progress)
        metrics = score_curve(targets, evaluation, default_tolerance_pct=tol_default)
        eng = engineering_cost(base, key)
        candidate = Candidate(key=key, evaluation=evaluation, metrics=metrics,
                              engineering_cost=eng, fidelity=fidelity)
        kernel_paths_seen.add(evaluation.kernel_path)
        completed_steps += 1
        if not candidate.is_valid:
            invalid_count += 1
        return candidate

    rng = random.Random(int(search_cfg["seed"]))
    seeds = _seed_candidates(base, items, cat, rng)
    valid_records: list[Candidate] = []
    best: Candidate | None = None

    # 筛选阶段：固定预算，不把失败候选偷偷换成额外成功候选。
    seed_duplicates = 0
    for key in seeds:
        if completed_steps >= int(search_cfg["max_evaluations"]):
            break
        key = _repair_candidate(key, items, cat, rng)
        if key in seen:
            seed_duplicates += 1
            if seed_duplicates >= 200:
                break
            continue
        seed_duplicates = 0
        seen.add(key)
        candidate = evaluate_candidate(key, screen_points, "screen")
        if candidate.is_valid:
            records.append(candidate)
            if candidate.evaluation.all_converged:
                valid_records.append(candidate)
                if best is None or candidate.rank_key < best.rank_key:
                    best = candidate
        emit("search", f"筛选候选 {len(seen)}/{search_cfg['max_evaluations']}",
             best=best)
        if completed_steps >= 16 and not valid_records:
            raise OptimizationError(
                "前 16 个候选均未得到全收敛曲线，请检查网格、容差或目标工况范围")

    # 精英/束搜索：持续产生变长拓扑的新候选，直到筛选预算用尽。
    duplicate_streak = 0
    while completed_steps < int(search_cfg["max_evaluations"]):
        _check_cancel(cancel_event)
        pool = valid_records or records
        if not pool:
            raise OptimizationError("没有可用的正向候选曲线")
        pool.sort(key=lambda c: c.rank_key)
        elite = pool[:min(24, len(pool))]
        parent = elite[rng.randrange(len(elite))]
        if rng.random() < 0.08:
            child_key = _random_candidate(items, cat, rng)
        else:
            child_key = _mutate(parent.key, items, cat, rng)
        child_key = _repair_candidate(child_key, items, cat, rng)
        if child_key in seen:
            # 随机尝试几个变体；全部重复时直接制造一个新随机候选。
            for _ in range(12):
                trial = _mutate(parent.key, items, cat, rng)
                trial = _repair_candidate(trial, items, cat, rng)
                if trial not in seen:
                    child_key = trial
                    break
            else:
                child_key = _random_candidate(items, cat, rng)
                if child_key in seen:
                    duplicate_streak += 1
                    if duplicate_streak >= 200:
                        # 小规模离散空间已搜尽；不要用“重复尝试”伪装成评估预算。
                        break
                    continue
        if child_key in seen:
            duplicate_streak += 1
            if duplicate_streak >= 200:
                break
            continue
        seen.add(child_key)
        duplicate_streak = 0
        candidate = evaluate_candidate(child_key, screen_points, "screen")
        if candidate.is_valid:
            records.append(candidate)
            if candidate.evaluation.all_converged:
                valid_records.append(candidate)
                if best is None or candidate.rank_key < best.rank_key:
                    best = candidate
        emit("search", f"搜索候选 {len(seen)}/{search_cfg['max_evaluations']}",
             best=best)

    if not valid_records:
        raise OptimizationError("所有候选均未得到全收敛曲线，无法进行逆优化")
    timings["search_ms"] = (time.perf_counter() - stage_t0) * 1e3

    # 完整目标重排：筛选只用代表点，入围者必须重新跑完整目标。
    stage_t0 = time.perf_counter()
    valid_records.sort(key=lambda c: c.rank_key)
    shortlist = _shortlist_with_anchors(
        valid_records, int(search_cfg["shortlist"]), base)
    refined: list[Candidate] = []
    for record in shortlist:
        _check_cancel(cancel_event)
        rec = evaluate_candidate(record.key, targets, "refine")
        if rec.is_valid and rec.evaluation.all_converged:
            refined.append(rec)
        emit("refine", f"完整目标重排 {len(refined)}/{len(shortlist)}",
             best=min(refined, key=lambda c: c.rank_key) if refined else best)
    if not refined:
        raise OptimizationError("入围候选在完整目标点上均未收敛")
    timings["refine_ms"] = (time.perf_counter() - stage_t0) * 1e3
    refined.sort(key=lambda c: c.rank_key)

    # 高保真复核：仅验证最终名单；linear 模式也保留同样的阶段与契约。
    verify_pool = refined[:int(search_cfg["verify_top_k"])]
    # 高保真目标可能与线性筛选排序明显不同；基线始终参加一次对照。
    base_record = next((c for c in refined if c.key == base), None)
    fast_screen = bool(
        screen_spec is not None
        and getattr(screen_spec, "kernel", "layered2d") == "auto"
        and acc_cfg.get("fast_axisymmetric", True))
    if (not fast_screen and base_record is not None and all(
            c.candidate_id != base_record.candidate_id for c in verify_pool)):
        verify_pool.append(base_record)
        total_steps += 1
    stage_t0 = time.perf_counter()
    verified_by_index: list[Candidate | None] = [None] * len(verify_pool)

    def score_parallel_result(index, evaluation):
        nonlocal completed_steps, invalid_count
        record = verify_pool[index]
        metrics = score_curve(
            targets, evaluation, default_tolerance_pct=tol_default)
        candidate = Candidate(
            key=record.key, evaluation=evaluation, metrics=metrics,
            engineering_cost=engineering_cost(base, record.key),
            fidelity="verify")
        kernel_paths_seen.add(evaluation.kernel_path)
        if (getattr(evaluator, "cache_enabled", False)
                and hasattr(evaluator, "_cache_key")):
            cache_key = evaluator._cache_key(
                record.key, targets, "verify", evaluator.verify_spec)
            evaluator._cache.put(cache_key, evaluation)
        completed_steps += 1
        if not candidate.is_valid:
            invalid_count += 1
        verified_by_index[index] = candidate
        current = [c for c in verified_by_index
                   if c is not None and c.is_valid
                   and c.evaluation.all_converged]
        emit("verify",
             f"高保真复核 {sum(c is not None for c in verified_by_index)}"
             f"/{len(verify_pool)}",
             best=min(current, key=lambda c: c.rank_key) if current else record)

    pending_indices: list[int] = []
    for index, record in enumerate(verify_pool):
        cached = None
        if (getattr(evaluator, "cache_enabled", False)
                and hasattr(evaluator, "_cache_key")):
            cache_key = evaluator._cache_key(
                record.key, targets, "verify", evaluator.verify_spec)
            cached = evaluator._cache.get(cache_key)
            if cached is not None:
                cached.cache_hit = True
        if cached is not None:
            score_parallel_result(index, cached)
        else:
            pending_indices.append(index)
    if pending_indices:
        pending_jobs = [
            (verify_pool[index].key, targets, "verify")
            for index in pending_indices
        ]
        evaluations, parallel_meta = ex.evaluate_many(
            evaluator,
            pending_jobs,
            workers=workers,
            cancel_event=cancel_event,
            on_result=lambda local_index, evaluation:
                score_parallel_result(
                    pending_indices[local_index], evaluation),
        )
        parallel_meta["cache_preloaded"] = (
            len(verify_pool) - len(pending_indices))
    else:
        evaluations, parallel_meta = [], {
            "workers": 1, "parallel": False, "fallback_reason": None,
            "completed": 0, "requested": 0, "mode": "cache",
            "cache_preloaded": len(verify_pool),
        }
    parallel_meta["completed"] = (
        int(parallel_meta.get("completed", 0))
        + int(parallel_meta.get("cache_preloaded", 0)))
    parallel_meta["requested"] = len(verify_pool)
    if _cancelled(cancel_event):
        raise OptimizationCancelled("逆优化已取消")
    verified = [
        candidate for candidate in verified_by_index
        if candidate is not None and candidate.is_valid
        and candidate.evaluation.all_converged
    ]
    timings["verify_ms"] = (time.perf_counter() - stage_t0) * 1e3
    try:
        from shim_layered import prep_cache_stats
        assembly_cache = prep_cache_stats()
    except Exception:  # noqa: BLE001
        assembly_cache = {}

    final_pool = verified or refined
    final_pool.sort(key=lambda c: c.rank_key)
    _assign_pareto_labels(final_pool)
    best = final_pool[0]
    within_tolerance = bool(best.metrics.get("all_within_band", False))

    warnings: list[str] = []
    if not verified:
        warnings.append("高保真复核未得到全收敛候选，当前仅返回线性完整目标的最佳努力结果")
    if not within_tolerance:
        warnings.append(
            f"最佳已复核候选仍有 {best.metrics.get('out_of_band_count', 0)} "
            f"个点超出 ±{tol_default:g}% 误差带")
    if invalid_count:
        warnings.append(f"搜索中淘汰了 {invalid_count} 个求解失败或未全收敛候选")
    warnings.append(
        "v1 只优化当前模型中的层序、外径和厚度；尚未建模 crossover、预载/float 或流量面积积分")

    output_candidates = _select_output_candidates(final_pool, max_items=8)
    result = _build_result(
        targets=targets,
        direction=direction,
        best=best,
        candidates=output_candidates,
        catalog=cat,
        search_cfg=search_cfg,
        tolerance_pct=tol_default,
        model_version=model_version,
        warnings=warnings,
        within_tolerance=within_tolerance,
        elapsed_ms=(time.perf_counter() - t0) * 1e3,
        verified=bool(verified),
        evaluations=completed_steps,
        invalid_count=invalid_count,
        execution={
            **parallel_meta,
            "workers_requested": acc_cfg.get("workers", 1),
            "workers_core": workers,
            "workers": int(parallel_meta.get("workers", workers)),
            "verify_jobs": len(verify_pool),
            "cache_enabled": cache_enabled,
            "fast_axisymmetric": bool(
                acc_cfg.get("fast_axisymmetric", True)),
            "cache": ex.CURVE_CACHE.stats(),
            "assembly_cache": assembly_cache,
            "timings_ms": timings,
            "kernel_paths": sorted(kernel_paths_seen),
            "fallbacks": sorted({
                reason
                for candidate in records + refined + final_pool
                for reason in candidate.evaluation.fallback_reasons
            }),
            "axisym_calibration": next((
                candidate.evaluation.calibration
                for candidate in records + refined + final_pool
                if candidate.evaluation.calibration
            ), {}),
        },
    )
    emit("done", "逆优化完成", best=best)
    return result


def score_curve(targets: Sequence[TargetPoint], evaluation: Evaluation, *,
                default_tolerance_pct: float = 10.0) -> dict[str, Any]:
    """计算误差带、归一化 RMSE 和逐点误差。"""
    if not evaluation.valid or len(evaluation.points) != len(targets):
        return {
            "valid": False, "all_converged": False,
            "out_of_band_count": 10 ** 9, "band_excess_l2": math.inf,
            "rmse_normalized": math.inf, "max_error": math.inf,
            "all_within_band": False, "points": [],
        }
    max_target = max((p.f_n for p in targets), default=0.0)
    force_ref = max(5.0, 0.05 * max_target)
    weighted_num = 0.0
    weighted_den = 0.0
    weighted_band = 0.0
    out_count = 0
    all_within = True
    rows: list[dict[str, Any]] = []
    for target, pred in zip(targets, evaluation.points):
        predicted = float(pred.get("F_N", math.nan))
        denom = max(abs(float(target.f_n)), force_ref)
        rel = ((predicted - float(target.f_n)) / denom
               if math.isfinite(predicted) else math.inf)
        absolute = abs(rel)
        tolerance = (float(target.tolerance_pct)
                     if target.tolerance_pct is not None
                     else float(default_tolerance_pct)) / 100.0
        excess = max(0.0, absolute - tolerance)
        within = math.isfinite(absolute) and absolute <= tolerance + 1e-12
        if not within:
            out_count += 1
            all_within = False
        weight = float(target.weight)
        weighted_num += weight * rel * rel if math.isfinite(rel) else math.inf
        weighted_den += weight
        weighted_band += weight * excess * excess
        rows.append({
            "v_mps": float(target.v_mps),
            "target_F_N": float(target.f_n),
            "predicted_F_N": predicted,
            "absolute_error_N": abs(predicted - float(target.f_n))
            if math.isfinite(predicted) else None,
            "relative_error_pct": absolute * 100.0 if math.isfinite(absolute) else None,
            "tolerance_pct": tolerance * 100.0,
            "within_band": within,
            "weight": weight,
            "converged": bool(pred.get("converged", False)),
        })
    rmse = math.sqrt(weighted_num / max(weighted_den, 1e-30))
    band_l2 = math.sqrt(weighted_band / max(weighted_den, 1e-30))
    max_error = (max((float(r["relative_error_pct"]) / 100.0
                      for r in rows if r["relative_error_pct"] is not None),
                     default=math.inf))
    return {
        "valid": math.isfinite(rmse),
        "all_converged": evaluation.all_converged,
        "n_converged": evaluation.n_converged,
        "out_of_band_count": int(out_count),
        "band_excess_l2": float(band_l2),
        "rmse_normalized": float(rmse),
        "max_error": float(max_error),
        "all_within_band": bool(all_within and evaluation.all_converged),
        "force_reference_N": float(force_ref),
        "points": rows,
    }


def engineering_cost(
    base: tuple[tuple[float, float, float], ...],
    candidate: tuple[tuple[float, float, float], ...],
) -> float:
    """有序序列的归一化编辑成本，尺寸替换考虑相对变化。"""
    n = max(len(base), len(candidate), 1)
    prev = [float(i) for i in range(len(candidate) + 1)]
    for i, a in enumerate(base, 1):
        cur = [float(i)]
        for j, b in enumerate(candidate, 1):
            diff = (abs(a[0] - b[0]) / max(abs(a[0]), abs(b[0]), 1e-9)
                    + abs(a[1] - b[1]) / max(abs(a[1]), abs(b[1]), 1e-9)
                    + abs(a[2] - b[2]) / max(abs(a[2]), abs(b[2]), 1e-9)) / 3.0
            sub = prev[j - 1] + (
                0.0 if diff <= 1e-15 else min(0.5, 0.2 + 0.8 * diff))
            cur.append(min(prev[j] + 1.0, cur[j - 1] + 1.0, sub))
        prev = cur
    return float(prev[-1] / n)


def pareto_indices(records: Sequence[Candidate]) -> list[int]:
    """三目标 Pareto：拟合、片数/总厚、相对原堆叠改动。"""
    vectors = []
    for rec in records:
        vectors.append((
            float(rec.metrics.get("rmse_normalized", math.inf)),
            float(len(rec.key)),
            float(sum(layer[2] for layer in rec.key)),
            float(rec.engineering_cost),
        ))
    out = []
    for i, vi in enumerate(vectors):
        dominated = False
        for j, vj in enumerate(vectors):
            if i == j:
                continue
            le = all(a <= b + 1e-15 for a, b in zip(vj, vi))
            lt = any(a < b - 1e-15 for a, b in zip(vj, vi))
            if le and lt:
                dominated = True
                break
        if not dominated:
            out.append(i)
    return out


def candidate_id(key: Sequence[Sequence[float]]) -> str:
    raw = json.dumps([[round(float(x), 9) for x in layer] for layer in key],
                     separators=(",", ":"), ensure_ascii=True)
    return "cand-" + hashlib.sha1(raw.encode("ascii")).hexdigest()[:12]


def _build_result(
    *, targets, direction, best, candidates, catalog, search_cfg,
    tolerance_pct, model_version, warnings, within_tolerance,
    elapsed_ms, verified, evaluations, invalid_count, execution,
) -> dict[str, Any]:
    best_points = best.metrics.get("points", [])
    xs = [r["v_mps"] for r in best_points]
    target_y = [r["target_F_N"] for r in best_points]
    predicted_y = [r["predicted_F_N"] for r in best_points]
    err_y = [r["relative_error_pct"] for r in best_points]
    tol_y = [r["tolerance_pct"] for r in best_points]
    candidate_rows = [_candidate_result(c) for c in candidates]
    headline = (
        f"v–F 反推: {len(best.key)} 片 · "
        f"归一化 RMSE {best.metrics.get('rmse_normalized', math.inf):.2%} · "
        f"带外 {best.metrics.get('out_of_band_count', 0)}/{len(targets)}"
    )
    return {
        "schema": RESULT_SCHEMA,
        "solver": "optimize-vf",
        "solver_label": "目标 v–F 反推 v1",
        "headline": headline,
        "status": "verified" if verified else "best_effort",
        "elapsed_ms": round(float(elapsed_ms), 1),
        "within_tolerance": bool(within_tolerance),
        "direction": "rebound" if direction == "rebound" else "compression",
        "charts": {
            "fit": {
                "title": "目标 v–F 与最佳候选",
                "x_label": "杆速 v [m/s]", "y_label": "阻尼力 F [N]",
                "series": [
                    {"id": "target", "label": "目标曲线", "color": "#f59e0b",
                     "dash": "dash", "width": 2.2, "marker": "circle",
                     "x": xs, "y": target_y},
                    {"id": "best", "label": "最佳候选（高保真）" if verified
                     else "最佳候选（最佳努力）", "color": "#22d3ee",
                     "dash": "solid", "width": 2.2, "marker": "none",
                     "x": xs, "y": predicted_y},
                ],
                "markers": [],
            },
            "error": {
                "title": "逐点相对误差与容差",
                "x_label": "杆速 v [m/s]", "y_label": "相对误差 [%]",
                "series": [
                    {"id": "error", "label": "最佳候选误差", "color": "#fb7185",
                     "dash": "solid", "width": 2.0, "marker": "circle",
                     "x": xs, "y": err_y},
                    {"id": "tolerance", "label": "容差带", "color": "#34d399",
                     "dash": "dash", "width": 1.5, "marker": "none",
                     "x": xs, "y": tol_y},
                ],
                "markers": [],
            },
        },
        "report": {
            "kpis": [
                {"label": "归一化 RMSE",
                 "value": f"{best.metrics.get('rmse_normalized', math.inf)*100:.1f}%",
                 "hint": "加权相对均方根误差"},
                {"label": "带外点",
                 "value": f"{best.metrics.get('out_of_band_count', 0)}/{len(targets)}",
                 "hint": f"默认容差 ±{tolerance_pct:g}%"},
                {"label": "最大相对误差",
                 "value": f"{best.metrics.get('max_error', math.inf)*100:.1f}%",
                 "hint": "高保真复核结果"},
                {"label": "候选评估",
                 "value": str(evaluations),
                 "hint": f"淘汰 {invalid_count}"},
                {"label": "总耗时", "value": f"{elapsed_ms/1000:.1f} s",
                 "hint": f"{search_cfg['effort']} 模式"},
            ],
            "warnings": warnings,
            "notes": [
                "搜索使用确定性随机种子；同一输入、版本和预算应产生相同结果。",
                "线性筛选只用于缩短名单；最终候选来自高保真复核阶段。",
                "未建模 crossover、预载/float 和连续有效流量面积；"
                "结果应视为当前正向模型内的工程候选。",
            ],
            "lines": _report_lines(targets, best, catalog, search_cfg,
                                   verified, within_tolerance),
            "layers": _layers_dict(best.key),
        },
        "target": [p.as_dict() for p in targets],
        "candidates": candidate_rows,
        "best": next(c for c in candidate_rows if c["id"] == best.candidate_id),
        "meta": {
            "best_id": best.candidate_id,
            "within_tolerance": bool(within_tolerance),
            "verified": bool(verified),
            "evaluations": int(evaluations),
            "invalid_candidates": int(invalid_count),
            "search": dict(search_cfg),
            "catalog": catalog.as_dict(),
            "tolerance_pct": float(tolerance_pct),
            "model_version": model_version,
            "model_capabilities": dict(MODEL_CAPABILITIES),
            "execution": dict(execution),
            "kernel_path": (
                "layered2d"
                if execution.get("kernel_paths") == ["layered2d"]
                else "mixed"),
            "pareto": _pareto_summary(candidates),
        },
    }


def _candidate_result(rec: Candidate) -> dict[str, Any]:
    return {
        "id": rec.candidate_id,
        "fidelity": rec.fidelity,
        "layers": _layers_dict(rec.key),
        "n_layers": len(rec.key),
        "total_t_mm": sum(layer[2] for layer in rec.key),
        "engineering_cost": float(rec.engineering_cost),
        "metrics": dict(rec.metrics),
        "curve": rec.evaluation.points,
        "evaluation": rec.evaluation.as_dict(),
        "pareto_labels": list(getattr(rec, "_pareto_labels", [])),
    }


def _candidate_summary(rec: Candidate | None) -> dict[str, Any] | None:
    if rec is None:
        return None
    return {
        "id": rec.candidate_id,
        "layers": _layers_dict(rec.key),
        "rmse_normalized": rec.metrics.get("rmse_normalized"),
        "out_of_band_count": rec.metrics.get("out_of_band_count"),
        "all_within_band": rec.metrics.get("all_within_band"),
        "engineering_cost": rec.engineering_cost,
    }


def _report_lines(targets, best, catalog, search_cfg, verified, within) -> list[str]:
    lines = [
        f"[目标 v–F 反推 v1] {len(targets)} 点 · "
        f"v {min(p.v_mps for p in targets):g}→{max(p.v_mps for p in targets):g} m/s",
        f"搜索: {search_cfg['effort']} · seed={search_cfg['seed']} · "
        f"{search_cfg['max_evaluations']} 次筛选 · "
        f"{search_cfg['shortlist']} 完整重排 · {search_cfg['verify_top_k']} 复核",
        f"阀片库: ID Ø{catalog.d_in_mm:g}, OD {list(catalog.d_out_mm)}, "
        f"t {list(catalog.t_mm)} mm",
        f"复核: {'高保真完成' if verified else '仅线性最佳努力'} · "
        f"容差: {'全部通过' if within else '存在带外点'}",
        f"{'v(m/s)':>8} {'目标 F':>10} {'预测 F':>10} {'误差%':>8} {'带内':>5}",
    ]
    for row in best.metrics.get("points", []):
        err = row["relative_error_pct"]
        lines.append(
            f"{row['v_mps']:8.3f} {row['target_F_N']:10.1f} "
            f"{row['predicted_F_N']:10.1f} "
            f"{(err if err is not None else float('nan')):8.2f} "
            f"{'是' if row['within_band'] else '否':>5}")
    lines.append("推荐堆叠（第 1 片 = 贴活塞）:")
    for i, (din, dout, t) in enumerate(best.key, 1):
        lines.append(f"  {i}: Ø{dout:g} × Ø{din:g} × {t:.3g} mm")
    return lines


def _select_output_candidates(records: Sequence[Candidate], max_items: int) -> list[Candidate]:
    ordered = _unique_records(sorted(records, key=lambda c: c.rank_key))
    out = ordered[:max_items]
    if records:
        extras = [
            min(records, key=lambda c: (len(c.key), sum(x[2] for x in c.key),
                                        c.rank_key)),
            min(records, key=lambda c: (c.engineering_cost, c.rank_key)),
        ]
        for rec in extras:
            if all(rec.candidate_id != x.candidate_id for x in out):
                out.append(rec)
    return out


def _assign_pareto_labels(records: Sequence[Candidate]) -> None:
    if not records:
        return
    for rec in records:
        rec._pareto_labels = []  # type: ignore[attr-defined]
    labels: Counter[str] = Counter()

    def add(index: int, label: str) -> None:
        rec = records[index]
        current = list(getattr(rec, "_pareto_labels", []))
        if label not in current:
            current.append(label)
            rec._pareto_labels = current  # type: ignore[attr-defined]
        labels[label] += 1

    add(min(range(len(records)),
            key=lambda i: records[i].rank_key), "最准确")
    add(min(range(len(records)),
            key=lambda i: (len(records[i].key),
                           sum(x[2] for x in records[i].key),
                           records[i].rank_key)), "最紧凑")
    add(min(range(len(records)),
            key=lambda i: (records[i].engineering_cost, records[i].rank_key)),
        "最接近原方案")
    for idx in pareto_indices(records):
        add(idx, "Pareto")


def _pareto_summary(records: Sequence[Candidate]) -> dict[str, list[str]]:
    return {
        "best_fit": [r.candidate_id for r in records
                     if "最准确" in getattr(r, "_pareto_labels", [])],
        "most_compact": [r.candidate_id for r in records
                         if "最紧凑" in getattr(r, "_pareto_labels", [])],
        "closest_to_base": [r.candidate_id for r in records
                            if "最接近原方案" in getattr(r, "_pareto_labels", [])],
    }


def _seed_candidates(base, items, catalog: ShimCatalog, rng: random.Random):
    yield base
    combos = list(items)
    rng.shuffle(combos)
    # 系统性的单点邻域。
    indexes = list(range(len(base)))
    rng.shuffle(indexes)
    for index in indexes:
        for item in combos:
            trial = list(base)
            trial[index] = item
            key = _valid_or_none(trial, catalog)
            if key:
                yield key
    # 极端软/硬和不同层数的种子。
    soft = sorted(combos, key=lambda x: (x[1], x[2]))[0]
    hard = sorted(combos, key=lambda x: (x[1], x[2]), reverse=True)[0]
    for n in range(catalog.min_layers, catalog.max_layers + 1):
        key = _valid_or_none([soft] * n, catalog)
        if key:
            yield key
        key = _valid_or_none([hard] * n, catalog)
        if key:
            yield key
    while True:
        yield _random_candidate(items, catalog, rng)


def _mutate(key, items, catalog: ShimCatalog, rng: random.Random,
            op: str | None = None):
    trial = list(key)
    choices = ["replace", "insert", "delete", "move", "swap", "duplicate"]
    weights = [4, 2, 2, 2, 2, 1]
    op = op or rng.choices(choices, weights=weights, k=1)[0]
    if op == "replace" and trial:
        trial[rng.randrange(len(trial))] = items[rng.randrange(len(items))]
    elif op == "insert" and len(trial) < catalog.max_layers:
        trial.insert(rng.randrange(len(trial) + 1), items[rng.randrange(len(items))])
    elif op == "delete" and len(trial) > catalog.min_layers:
        trial.pop(rng.randrange(len(trial)))
    elif op == "move" and len(trial) > 1:
        item = trial.pop(rng.randrange(len(trial)))
        trial.insert(rng.randrange(len(trial) + 1), item)
    elif op == "swap" and len(trial) > 1:
        i, j = rng.sample(range(len(trial)), 2)
        trial[i], trial[j] = trial[j], trial[i]
    elif op == "duplicate" and len(trial) < catalog.max_layers and trial:
        trial.insert(rng.randrange(len(trial) + 1),
                     trial[rng.randrange(len(trial))])
    return _repair_candidate(tuple(trial), items, catalog, rng)


def _random_candidate(items, catalog: ShimCatalog, rng: random.Random):
    n = rng.randint(catalog.min_layers, catalog.max_layers)
    for _ in range(50):
        trial = [items[rng.randrange(len(items))] for _ in range(n)]
        key = _valid_or_none(trial, catalog)
        if key:
            return key
    return _valid_or_none([items[0]] * catalog.min_layers, catalog) or (items[0],)


def _repair_candidate(key, items, catalog: ShimCatalog, rng: random.Random):
    trial = list(key)
    if len(trial) > catalog.max_layers:
        rng.shuffle(trial)
        trial = trial[:catalog.max_layers]
    while len(trial) < catalog.min_layers:
        trial.append(items[rng.randrange(len(items))])
    # 超总厚的候选依次换成更薄片型；仍不合法时回到随机合法候选。
    while sum(layer[2] for layer in trial) > catalog.max_total_t_mm + 1e-12:
        thin = min(items, key=lambda x: x[2])
        index = max(range(len(trial)), key=lambda i: trial[i][2])
        if trial[index][2] <= thin[2] + 1e-15:
            return _random_candidate(items, catalog, rng)
        trial[index] = thin
    fixed = tuple((float(layer[0]), float(layer[1]), float(layer[2]))
                  for layer in trial)
    if fixed in items_set(items):
        return fixed
    # 允许 base 的原始尺寸；搜索新候选必须来自目录，因此逐层替换为本库片型。
    allowed = items_set(items)
    normalized = []
    for layer in fixed:
        if layer in allowed:
            normalized.append(layer)
        else:
            nearest = min(items, key=lambda x: (
                abs(x[1] - layer[1]) + 100.0 * abs(x[2] - layer[2]), x))
            normalized.append(nearest)
    return tuple(normalized)


def _valid_or_none(layers, catalog: ShimCatalog):
    key = tuple((float(a), float(b), float(t)) for a, b, t in layers)
    if not (catalog.min_layers <= len(key) <= catalog.max_layers):
        return None
    if sum(x[2] for x in key) > catalog.max_total_t_mm + 1e-12:
        return None
    return key


def _items_without_piston(catalog: ShimCatalog):
    return [(float(catalog.d_in_mm), float(d_out), float(t))
            for d_out in catalog.d_out_mm for t in catalog.t_mm
            if catalog.d_in_mm < d_out and t > 0
            and t <= catalog.max_total_t_mm]


def items_set(items):
    return set(tuple(float(x) for x in item) for item in items)


def _normalize_targets(values) -> list[TargetPoint]:
    if not values:
        raise OptimizationError("目标曲线至少需要 3 个点")
    points = sorted((TargetPoint.from_value(v) for v in values),
                    key=lambda p: p.v_mps)
    if len(points) < 3:
        raise OptimizationError("目标曲线至少需要 3 个点")
    for point in points:
        point.validate()
    for a, b in zip(points, points[1:]):
        if math.isclose(a.v_mps, b.v_mps, rel_tol=0, abs_tol=1e-12):
            raise OptimizationError(f"目标速度重复: {a.v_mps:g} m/s")
    return points


def _normalize_layers(values) -> tuple[tuple[float, float, float], ...]:
    if not values:
        raise OptimizationError("基础阀片堆叠不能为空")
    out = []
    for index, value in enumerate(values, 1):
        if isinstance(value, Mapping):
            pair = (value.get("d_in_mm"), value.get("d_out_mm"), value.get("t_mm"))
        else:
            pair = tuple(value)
        if len(pair) != 3 or not all(_finite(float(x)) for x in pair):
            raise OptimizationError(f"第 {index} 片阀片尺寸无效")
        out.append(tuple(float(x) for x in pair))
    return tuple(out)


def _validate_candidate(layers, catalog: ShimCatalog, piston, *, label: str) -> None:
    if not (catalog.min_layers <= len(layers) <= catalog.max_layers):
        raise OptimizationError(f"{label}层数超出阀片库范围")
    if sum(x[2] for x in layers) > catalog.max_total_t_mm + 1e-12:
        raise OptimizationError(f"{label}总厚超过最大总厚")
    max_outer = 2.0 * float(piston.shim_outer_mm)
    min_outer = 2.0 * float(piston.seat_radius_mm)
    for i, (din, dout, t) in enumerate(layers, 1):
        if not (0 < din < dout):
            raise OptimizationError(f"{label}第 {i} 片应满足 0 < 内径 < 外径")
        if dout > max_outer + 1e-9:
            raise OptimizationError(f"{label}第 {i} 片外径超过活塞最大阀片直径")
        if dout <= min_outer + 1e-9:
            raise OptimizationError(f"{label}第 {i} 片外径必须大于夹持直径")
        if t <= 0:
            raise OptimizationError(f"{label}第 {i} 片厚度必须 > 0")


def _representative_points(points: Sequence[TargetPoint], max_points: int):
    if len(points) <= max_points:
        return list(points)
    selected = {
        0,
        len(points) - 1,
        len(points) // 2,
        max(range(len(points)), key=lambda i: points[i].weight),
    }
    # Add evenly spaced coverage around the mandatory endpoints/high weight.
    for k in range(max_points):
        selected.add(round(k * (len(points) - 1) / max(max_points - 1, 1)))
        if len(selected) >= max_points:
            break
    if len(selected) < max_points:
        for index in range(len(points)):
            selected.add(index)
            if len(selected) >= max_points:
                break
    required = [0, len(points) // 2,
                max(range(len(points)), key=lambda i: points[i].weight),
                len(points) - 1]
    final = list(required[:max_points])
    for index in sorted(selected):
        if index not in final:
            final.append(index)
        if len(final) >= max_points:
            break
    return [points[i] for i in sorted(final)]


def _unique_records(records: Sequence[Candidate]) -> list[Candidate]:
    out = []
    seen = set()
    for rec in records:
        if rec.candidate_id in seen:
            continue
        seen.add(rec.candidate_id)
        out.append(rec)
    return out


def _shortlist_with_anchors(records: Sequence[Candidate], size: int,
                            base) -> list[Candidate]:
    """Keep the shortlist useful across linear/vK ranking changes.

    In addition to the best screening scores, reserve slots for the baseline
    stack, the best candidate at each topology length, and the screening
    Pareto front.  This prevents a target generated with vK from losing its
    likely nonlinear optimum merely because linear screening ranked it lower.
    """
    ordered = _unique_records(sorted(records, key=lambda c: c.rank_key))
    if not ordered or size <= 0:
        return []
    out: list[Candidate] = []
    seen: set[str] = set()

    def add(record: Candidate | None) -> None:
        if record is None or record.candidate_id in seen or len(out) >= size:
            return
        seen.add(record.candidate_id)
        out.append(record)

    add(ordered[0])
    add(next((c for c in ordered if c.key == base), None))
    lengths = sorted({len(c.key) for c in ordered})
    for n_layers in lengths:
        add(next(c for c in ordered if len(c.key) == n_layers))
    for index in pareto_indices(ordered):
        add(ordered[index])
    for record in ordered:
        add(record)
        if len(out) >= size:
            break
    return out


def _layers_dict(key) -> list[dict[str, float]]:
    return [{"d_in_mm": float(a), "d_out_mm": float(b), "t_mm": float(c)}
            for a, b, c in key]


def _validate_tolerance(value: float) -> float:
    value = float(value)
    if not _finite(value) or not (0 < value <= 100):
        raise OptimizationError("tolerance_pct 应在 (0, 100]")
    return value


def _unique_floats(values, label: str) -> tuple[float, ...]:
    out = []
    for value in values:
        number = float(value)
        if not _finite(number) or number <= 0:
            raise OptimizationError(f"{label}包含非有限或非正值")
        if not any(math.isclose(number, old, rel_tol=0, abs_tol=1e-12)
                   for old in out):
            out.append(number)
    return tuple(sorted(out))


def _finite(value: Any) -> bool:
    try:
        return math.isfinite(float(value))
    except (TypeError, ValueError):
        return False


def _cancelled(event) -> bool:
    return bool(event is not None and event.is_set())


def _check_cancel(event) -> None:
    if _cancelled(event):
        raise OptimizationCancelled("逆优化已取消")


def _safe_progress(callback, *args, **kwargs) -> None:
    try:
        callback(*args, **kwargs)
    except Exception:  # noqa: BLE001 - UI 进度异常不能破坏数值任务
        pass


def cancel_event() -> threading.Event:
    """便捷构造函数，便于后端和测试保持同一接口。"""
    return threading.Event()


__all__ = [
    "MODEL_VERSION", "RESULT_SCHEMA", "MODEL_CAPABILITIES", "EFFORT_PRESETS",
    "OptimizationError", "OptimizationCancelled", "TargetPoint", "ShimCatalog",
    "SearchSpec", "Evaluation", "FlowCurveEvaluator", "Candidate",
    "optimize_vf", "score_curve", "engineering_cost", "pareto_indices",
    "candidate_id", "cancel_event",
]
