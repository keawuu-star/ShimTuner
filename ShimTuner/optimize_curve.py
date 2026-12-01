# -*- coding: utf-8 -*-
"""
ShimTuner 目标 v–F 曲线反推阀片堆叠（命令行）
==============================================

目标 CSV 支持：
    v_mps,F_N
    v_mps,F_N,weight,tolerance_pct

也接受带表头的 ``v`` / ``F`` / ``weight`` / ``tolerance_pct`` 列。默认使用
FlowSolver 的分层接触与流固耦合模型：先用线性、低分辨率曲线快速筛选，
再对入围候选做完整目标重排和可选 vK/窗口载荷高保真复核。

示例：
    python -X utf8 ShimTuner/optimize_curve.py --target target.csv
    python -X utf8 ShimTuner/optimize_curve.py --target target.csv --effort fast
    python -X utf8 ShimTuner/optimize_curve.py --target target.csv --catalog-od 30,32,34,36,38,40,42 --out optimized.json --csv fit.csv
"""
from __future__ import annotations

import argparse
import csv
import inspect
import json
import math
import os
import sys
from pathlib import Path

_HERE = os.path.dirname(os.path.abspath(__file__))
_FLOW = os.path.abspath(os.path.join(_HERE, "..", "FlowSolver"))
if _FLOW not in sys.path:
    sys.path.insert(0, _FLOW)

import channel_flow as cf  # noqa: E402
import coupling as cp  # noqa: E402
import optimization as opt  # noqa: E402


DEFAULT_LAYERS = "18,42,0.25;18,36,0.20;18,30,0.20"
DEFAULT_THICKNESSES = (0.10, 0.15, 0.20, 0.25, 0.30)


def parse_layers(text: str) -> list[tuple[float, float, float]]:
    layers: list[tuple[float, float, float]] = []
    for chunk in str(text).split(";"):
        chunk = chunk.strip()
        if not chunk:
            continue
        parts = [x.strip() for x in chunk.replace("，", ",").split(",")]
        if len(parts) != 3:
            raise ValueError(f"堆叠格式应为 '内径,外径,厚度;...': 「{chunk}」")
        layers.append(tuple(float(x) for x in parts))  # type: ignore[arg-type]
    if not layers:
        raise ValueError("至少需要一片阀片")
    return layers


def parse_floats(text: str, label: str) -> tuple[float, ...]:
    values = tuple(float(x.strip()) for x in str(text).split(",") if x.strip())
    if not values:
        raise ValueError(f"{label}不能为空")
    return values


def _as_float(text: str, *, row: int, column: str) -> float:
    try:
        value = float(str(text).strip())
    except (TypeError, ValueError) as exc:
        raise ValueError(f"第 {row} 行 {column} 不是数值: {text!r}") from exc
    if not math.isfinite(value):
        raise ValueError(f"第 {row} 行 {column} 不是有限数值")
    return value


def _split_csv_line(line: str) -> list[str]:
    delimiter = max((",", ";", "\t"),
                    key=lambda mark: line.count(mark))
    return next(csv.reader([line], delimiter=delimiter))


def read_target_csv(path: str | os.PathLike[str]) -> list[dict]:
    """读取并校验目标曲线；返回可直接交给 optimize_vf 的目标点。"""
    file_path = Path(path)
    if not file_path.is_file():
        raise ValueError(f"目标文件不存在: {file_path}")

    with file_path.open("r", encoding="utf-8-sig", newline="") as handle:
        raw_lines = [line for line in handle if line.strip()
                     and not line.lstrip().startswith("#")]
    if len(raw_lines) < 3:
        raise ValueError("目标曲线至少需要 3 个点")

    first = [cell.strip() for cell in _split_csv_line(raw_lines[0])]
    header = False
    try:
        float(first[0])
        float(first[1])
    except (IndexError, ValueError):
        header = True

    rows = list(csv.reader(raw_lines,
                           delimiter=max((",", ";", "\t"),
                                         key=lambda mark: raw_lines[0].count(mark))))
    if header:
        rows = rows[1:]

    if header:
        normalized = [str(x).strip().lower().replace(" ", "_") for x in first]

        def find(*aliases: str) -> int | None:
            for alias in aliases:
                if alias in normalized:
                    return normalized.index(alias)
            return None

        iv = find("v", "v_mps", "velocity", "speed")
        iff = find("f", "f_n", "force", "damping_force")
        iw = find("weight", "w")
        it = find("tolerance_pct", "tolerance", "tol")
        if iv is None or iff is None:
            raise ValueError("CSV 表头必须包含 v（或 v_mps）与 F（或 F_N）")
    else:
        iv, iff, iw, it = 0, 1, 2, 3

    points = []
    for line_no, row in enumerate(rows, 2 if header else 1):
        if not row or not any(str(cell).strip() for cell in row):
            continue
        try:
            v_mps = _as_float(row[iv], row=line_no, column="v")
            f_n = _as_float(row[iff], row=line_no, column="F")
            weight = (_as_float(row[iw], row=line_no, column="weight")
                      if iw is not None and iw < len(row)
                      and str(row[iw]).strip() else 1.0)
            tolerance = (_as_float(row[it], row=line_no, column="tolerance")
                         if it is not None and it < len(row)
                         and str(row[it]).strip() else None)
        except IndexError as exc:
            raise ValueError(f"第 {line_no} 行缺少目标列") from exc
        points.append({
            "v_mps": v_mps,
            "F_N": f_n,
            "weight": weight,
            "tolerance_pct": tolerance,
        })
    return points


def default_outer_diameters(
    layers: list[tuple[float, float, float]],
    clamp_diameter_mm: float,
    max_outer_diameter_mm: float,
) -> tuple[float, ...]:
    values = {float(layer[1]) for layer in layers}
    start = max(
        int(math.ceil((clamp_diameter_mm + 2.0) / 2.0) * 2),
        int(math.ceil(min(values) / 2.0) * 2),
    )
    stop = int(math.floor(max_outer_diameter_mm / 2.0) * 2)
    values.update(float(x) for x in range(start, stop + 1, 2))
    return tuple(sorted(x for x in values
                        if clamp_diameter_mm < x <= max_outer_diameter_mm))


def _iteration_spec(args, *, nr: int, nt: int, nl: bool,
                    verify_stage: bool = False):
    kernel = ("layered2d"
              if verify_stage or args.window_load or args.no_axisym
              else "auto")
    kwargs = dict(
        alpha=args.alpha,
        tol_um=args.tol,
        max_iter=args.max_iter,
        relax_step_um=args.relax_step,
        nl=nl,
        n_radial=nr,
        n_theta=nt,
        C_d=args.cd,
        C_f=args.cf,
        window_load=args.window_load,
        window_contrast=args.window_contrast,
        sector_reduction=not args.no_sector,
        nl_tol=args.nl_tol,
        valve_type=args.valve,
    )
    if "kernel" in inspect.signature(cp.IterationSpec).parameters:
        kwargs["kernel"] = kernel
    spec = cp.IterationSpec(**kwargs)
    if hasattr(spec, "kernel"):
        spec.kernel = kernel
    return spec


def _write_curve_csv(path: str, result: dict) -> None:
    rows = result["best"]["metrics"]["points"]
    detail = {float(p["v_mps"]): p for p in result["best"]["curve"]}
    with open(path, "w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.writer(handle)
        writer.writerow([
            "candidate_id", "v_mps", "target_F_N", "predicted_F_N",
            "absolute_error_N", "relative_error_pct", "tolerance_pct",
            "within_band", "converged", "iterations", "residual_um",
        ])
        for row in rows:
            raw = detail.get(float(row["v_mps"]), {})
            writer.writerow([
                result["best"]["id"], f"{row['v_mps']:.9g}",
                f"{row['target_F_N']:.6f}", f"{row['predicted_F_N']:.6f}",
                f"{row['absolute_error_N']:.6f}",
                f"{row['relative_error_pct']:.6f}",
                f"{row['tolerance_pct']:.6f}",
                int(row["within_band"]), int(row["converged"]),
                raw.get("iterations", ""),
                (f"{raw['residual_um']:.6f}"
                 if raw.get("residual_um") is not None else ""),
            ])


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="目标 v–F 曲线反推离散阀片堆叠（FlowSolver FSI）")
    parser.add_argument("--target", required=True, help="目标曲线 CSV")
    parser.add_argument("--layers", default=DEFAULT_LAYERS,
                        help="基础堆叠 '内径,外径,厚度;...'（mm）")
    parser.add_argument("--direction", choices=["comp", "reb"],
                        default="comp", help="压缩 / 回弹（单向）")
    parser.add_argument("--valve", choices=["mid", "base"], default="mid")
    parser.add_argument("--effort", choices=["fast", "balanced", "deep"],
                        default="balanced")
    parser.add_argument("--seed", type=int, default=20261201)
    parser.add_argument("--max-evaluations", type=int, default=None)
    parser.add_argument("--verify-top-k", type=int, default=None)
    parser.add_argument("--workers", choices=["1", "2", "4", "6", "auto"],
                        default="1",
                        help="2D 终验并行进程；默认 1（关闭并行）")
    parser.add_argument("--no-axisym", action="store_true",
                        help="禁用轴对称快路径，强制使用 2D")
    parser.add_argument("--no-cache", action="store_true",
                        help="禁用进程内装配与曲线缓存")
    parser.add_argument("--tolerance", type=float, default=10.0,
                        help="默认误差带 ±%%（默认 10）")

    parser.add_argument("--catalog-in", type=float, default=None,
                        help="离散片库固定内径（默认 = 夹持直径）")
    parser.add_argument("--catalog-od", default=None,
                        help="外径库，逗号分隔；缺省为当前外径 + 2 mm 步长")
    parser.add_argument("--catalog-t", default="0.10,0.15,0.20,0.25,0.30",
                        help="厚度库，逗号分隔 mm")
    parser.add_argument("--min-layers", type=int, default=1)
    parser.add_argument("--max-layers", type=int, default=5)
    parser.add_argument("--max-total-t", type=float, default=2.0,
                        help="最大总厚 mm（默认 2.0）")

    parser.add_argument("--d-piston", type=float, default=46.0)
    parser.add_argument("--d-rod", type=float, default=18.0)
    parser.add_argument("--ports", type=int, default=6)
    parser.add_argument("--port-w", type=float, default=8.0)
    parser.add_argument("--port-radial", type=float, default=4.0)
    parser.add_argument("--port-r", type=float, default=16.0)
    parser.add_argument("--clamp-diameter", type=float, default=18.0)
    parser.add_argument("--deck", type=float, default=0.10)
    parser.add_argument("--shim-outer-diameter", type=float, default=42.0)
    parser.add_argument("--bypass-d", type=float, default=0.0)
    parser.add_argument("--bypass-n", type=int, default=0)
    parser.add_argument("--bypass-cd", type=float, default=0.62)

    parser.add_argument("--rho", type=float, default=850.0)
    parser.add_argument("--cst", type=float, default=15.0)
    parser.add_argument("--back", type=float, default=0.0)
    parser.add_argument("--vapor", type=float, default=0.0)
    parser.add_argument("--T", type=float, default=40.0)
    parser.add_argument("--kv40", type=float, default=0.0)
    parser.add_argument("--kv100", type=float, default=0.0)
    parser.add_argument("--vi", type=float, default=0.0)
    parser.add_argument("--cd", type=float, default=0.70)
    parser.add_argument("--cf", type=float, default=0.30)

    parser.add_argument("--alpha", type=float, default=0.5)
    parser.add_argument("--tol", type=float, default=2.0,
                        help="内层耦合残差 µm")
    parser.add_argument("--max-iter", type=int, default=25)
    parser.add_argument("--relax-step", type=float, default=150.0)
    parser.add_argument("--screen-nr", type=int, default=8)
    parser.add_argument("--screen-nt", type=int, default=12)
    parser.add_argument("--verify-nr", type=int, default=16)
    parser.add_argument("--verify-nt", type=int, default=12)
    parser.add_argument("--nl", dest="nl", action="store_true", default=True,
                        help="高保真复核启用分层大挠度 vK（默认）")
    parser.add_argument("--linear-verify", dest="nl", action="store_false",
                        help="高保真复核仍用线性模型（快速诊断）")
    parser.add_argument("--nl-tol", type=float, default=1e-3,
                        help="vK Newton 相对容差（默认1e-3，力差<0.05%）")
    parser.add_argument("--window-load", action="store_true")
    parser.add_argument("--window-contrast", type=float, default=None)
    parser.add_argument("--no-sector", action="store_true")

    parser.add_argument("--out", default="optimization-result.json",
                        help="结果 JSON（默认 optimization-result.json）")
    parser.add_argument("--csv", default=None,
                        help="可选：最佳候选逐点拟合 CSV")
    return parser


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    args = build_parser().parse_args(argv)
    try:
        base_layers = parse_layers(args.layers)
        targets = read_target_csv(args.target)
        max_outer = float(args.shim_outer_diameter)
        od = (parse_floats(args.catalog_od, "外径库")
              if args.catalog_od
              else default_outer_diameters(
                  base_layers, args.clamp_diameter, max_outer))
        catalog = opt.ShimCatalog(
            d_in_mm=args.catalog_in or args.clamp_diameter,
            d_out_mm=tuple(sorted(set(od))),
            t_mm=tuple(sorted(set(parse_floats(args.catalog_t, "厚度库")))),
            min_layers=args.min_layers,
            max_layers=args.max_layers,
            max_total_t_mm=args.max_total_t,
        )
        if abs(catalog.d_in_mm - args.clamp_diameter) > 1e-9:
            raise ValueError("阀片库内径必须等于夹持直径")
        bad_inner = [i for i, layer in enumerate(base_layers, 1)
                     if abs(layer[0] - catalog.d_in_mm) > 1e-9]
        if bad_inner:
            raise ValueError(
                f"基础堆叠第 {bad_inner[0]} 片内径必须等于片库内径 "
                f"Ø{catalog.d_in_mm:g} mm")
        if any(v <= args.clamp_diameter + 1e-9
               or v > max_outer + 1e-9 for v in catalog.d_out_mm):
            raise ValueError("片库外径必须大于夹持直径且不超过最大阀片直径")
        if any(v <= 0 for v in catalog.t_mm):
            raise ValueError("片库厚度必须大于 0")
        piston = cf.PistonSpec(
            d_piston_mm=args.d_piston,
            d_rod_mm=args.d_rod,
            n_ports=args.ports,
            port_width_mm=args.port_w,
            port_radial_mm=args.port_radial,
            port_radius_mm=args.port_r,
            seat_radius_mm=args.clamp_diameter / 2.0,
            deck_height_mm=args.deck,
            shim_outer_mm=max_outer / 2.0,
            bypass_d_mm=args.bypass_d,
            bypass_n=args.bypass_n,
            bypass_Cd=args.bypass_cd,
        )
        piston.validate()
        fluid = cf.FluidSpec(
            rho=args.rho,
            cSt=args.cst,
            p_back_MPa=args.back,
            p_vapor_kPa=args.vapor,
            T_C=args.T,
            KV40=args.kv40,
            KV100=args.kv100,
            VI=args.vi,
        )
        fluid.validate()
        screen_spec = _iteration_spec(
            args, nr=args.screen_nr, nt=args.screen_nt, nl=False)
        verify_spec = _iteration_spec(
            args, nr=args.verify_nr, nt=args.verify_nt, nl=args.nl,
            verify_stage=True)

        last_bucket = {"value": -1}

        def progress(event: dict) -> None:
            percent = int(round(float(event.get("progress", 0.0)) * 100))
            bucket = percent // 5
            if bucket <= last_bucket["value"] and event.get("stage") != "done":
                return
            last_bucket["value"] = bucket
            print(
                f"[{percent:3d}%] {event.get('stage', '-'):>7} · "
                f"{event.get('message', '')}",
                flush=True,
            )

        print("=" * 96)
        print("ShimTuner · 目标 v–F 反推阀片堆叠")
        print("=" * 96)
        print(f"目标: {args.target} · {len(targets)} 点 · "
              f"方向 {args.direction} · {args.valve}-valve")
        print(f"片库: ID Ø{catalog.d_in_mm:g} · OD {list(catalog.d_out_mm)} · "
              f"t {list(catalog.t_mm)} mm")
        print(f"约束: {catalog.min_layers}–{catalog.max_layers} 片 · "
              f"最大总厚 {catalog.max_total_t_mm:g} mm · "
              f"容差 ±{args.tolerance:g}%")
        print(f"阶段: {args.effort} · screen {screen_spec.n_radial}×"
              f"{screen_spec.n_theta_eff()} · verify "
              f"{verify_spec.n_radial}×{verify_spec.n_theta_eff()} · "
              f"{'vK' if args.nl else 'linear'}")
        workers = args.workers
        acceleration = {
            "fast_axisymmetric": not args.no_axisym,
            "cache": not args.no_cache,
            "workers": (workers if workers == "auto" else int(workers)),
        }
        print(f"加速: kernel={getattr(screen_spec, 'kernel', 'auto')} → "
              f"layered2d · cache={acceleration['cache']} · "
              f"workers={workers}")
        print("-" * 96)

        optimize_kwargs = dict(
            base_layers=base_layers,
            target_points=targets,
            catalog=catalog,
            piston=piston,
            fluid=fluid,
            screen_spec=screen_spec,
            verify_spec=verify_spec,
            direction=("rebound" if args.direction == "reb"
                       else "compression"),
            effort=args.effort,
            seed=args.seed,
            max_evaluations=args.max_evaluations,
            verify_top_k=args.verify_top_k,
            tolerance_pct=args.tolerance,
            progress=progress,
        )
        if "acceleration" in inspect.signature(opt.optimize_vf).parameters:
            optimize_kwargs["acceleration"] = acceleration
        result = opt.optimize_vf(**optimize_kwargs)

        out_path = os.path.abspath(args.out)
        with open(out_path, "w", encoding="utf-8") as handle:
            json.dump(result, handle, ensure_ascii=False, indent=2,
                      allow_nan=False)
        if args.csv:
            _write_curve_csv(args.csv, result)

        best = result["best"]
        print("-" * 96)
        print(result["headline"])
        print(f"状态: {result['status']} · "
              f"容差内: {result['within_tolerance']} · "
              f"耗时 {result['elapsed_ms']/1000:.1f} s")
        execution = ((result.get("meta") or {}).get("execution") or {})
        if execution:
            print("执行: " + json.dumps(execution, ensure_ascii=False,
                                        separators=(",", ":")))
        print("推荐堆叠（第 1 片 = 贴活塞）:")
        for index, layer in enumerate(best["layers"], 1):
            print(f"  {index}: Ø{layer['d_out_mm']:g} × "
                  f"Ø{layer['d_in_mm']:g} × {layer['t_mm']:.3g} mm")
        print(f"结果 JSON: {out_path}")
        if args.csv:
            print(f"拟合 CSV: {os.path.abspath(args.csv)}")
        for warning in result["report"]["warnings"]:
            print(f"[警告] {warning}")
        return 0 if result["within_tolerance"] else 2
    except (ValueError, OSError, json.JSONDecodeError) as exc:
        print(f"错误: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("\n已取消。", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
