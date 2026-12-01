# -*- coding: utf-8 -*-
"""Read-only FEM efficiency benchmark for ring-loaded valve stacks."""

from __future__ import annotations

import argparse
import csv
import inspect
import json
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import channel_flow as cf  # noqa: E402
import coupling as cp  # noqa: E402
import optimization as opt  # noqa: E402


LAYERS = ((18.0, 42.0, 0.25),
          (18.0, 36.0, 0.20),
          (18.0, 30.0, 0.20))


def iteration_spec(*, nr: int, nt: int, nl: bool, kernel: str):
    kwargs = dict(
        alpha=0.5, tol_um=2.0, max_iter=25, relax_step_um=150.0,
        nl=nl, n_radial=nr, n_theta=nt, nl_tol=1e-4,
        sector_reduction=True, window_load=False,
    )
    if "kernel" in inspect.signature(cp.IterationSpec).parameters:
        kwargs["kernel"] = kernel
    spec = cp.IterationSpec(**kwargs)
    if hasattr(spec, "kernel"):
        spec.kernel = kernel
    return spec


def run_case(name: str, *, nr: int, nt: int, nl: bool, kernel: str,
             velocities):
    spec = iteration_spec(nr=nr, nt=nt, nl=nl, kernel=kernel)
    evaluator = opt.FlowCurveEvaluator(
        cf.demo_piston(), cf.DEMO_FLUID,
        screen_spec=spec, verify_spec=spec)
    points = [opt.TargetPoint(float(v), 1.0) for v in velocities]
    wall0 = time.perf_counter()
    result = evaluator(LAYERS, points, fidelity="verify")
    wall = time.perf_counter() - wall0
    for row in result.points:
        row.pop("warnings", None)
    return {
        "name": name,
        "kernel": kernel,
        "nl": bool(nl),
        "grid": f"{nr}x{nt}",
        "wall_s": round(wall, 4),
        "ms_per_point": round(wall * 1e3 / max(1, len(points)), 2),
        "valid": bool(result.valid),
        "all_converged": bool(result.all_converged),
        "error": result.error,
        "points": result.points,
    }


def force_delta(reference: dict, candidate: dict):
    if not (reference.get("valid") and candidate.get("valid")):
        return None
    ref = [float(p["F_N"]) for p in reference["points"]]
    got = [float(p["F_N"]) for p in candidate["points"]]
    if len(ref) != len(got):
        return None
    return max(abs(a - b) / max(abs(b), 1e-12) for a, b in zip(got, ref))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="ShimTuner FEM 快路径分项基准（只读，不修改项目）")
    parser.add_argument("--points", type=int, default=6)
    parser.add_argument("--v-min", type=float, default=0.05)
    parser.add_argument("--v-max", type=float, default=0.25)
    parser.add_argument("--json", default=None,
                        help="可选：写 JSON 结果；缺省只打印")
    parser.add_argument("--optimize-runs", type=int, default=0,
                        help="额外运行完整平衡逆优化的次数（0=不运行）")
    args = parser.parse_args(argv)
    velocities = np.linspace(args.v_min, args.v_max, max(3, args.points))

    cases = [
        run_case("2D linear", nr=8, nt=12, nl=False,
                 kernel="layered2d", velocities=velocities),
        run_case("2D vK 16x12", nr=16, nt=12, nl=True,
                 kernel="layered2d", velocities=velocities),
    ]
    try:
        axisym_linear = run_case(
            "axisymmetric linear", nr=12, nt=1, nl=False,
            kernel="axisymmetric", velocities=velocities)
        axisym_vk = run_case(
            "axisymmetric vK", nr=12, nt=1, nl=True,
            kernel="axisymmetric", velocities=velocities)
        cases.extend([axisym_linear, axisym_vk])
    except Exception as exc:  # noqa: BLE001 - benchmark reports unavailable path
        cases.append({
            "name": "axisymmetric", "available": False,
            "error": f"{type(exc).__name__}: {exc}",
        })

    reference = cases[1]
    axisym = next((c for c in cases if c["name"] == "axisymmetric vK"), None)
    delta = force_delta(reference, axisym or {})
    report = {
        "layers": [dict(d_in_mm=a, d_out_mm=b, t_mm=c)
                   for a, b, c in LAYERS],
        "velocities_mps": velocities.tolist(),
        "cpu_count": os.cpu_count(),
        "cases": cases,
        "axisym_vs_2d_vk_max_force_delta_pct": (
            None if delta is None else delta * 100.0),
    }
    if args.optimize_runs > 0:
        from backend import schemas, service
        from shim_layered import clear_prep_cache
        target_path = os.path.join(
            os.path.dirname(HERE), "ShimTuner", "sample_target.csv")
        target_rows = []
        with open(target_path, encoding="utf-8-sig") as handle:
            for row in csv.DictReader(handle):
                target_rows.append({
                    "v_mps": float(row["v_mps"]),
                    "F_N": float(row["F_N"]),
                    "weight": float(row.get("weight") or 1.0),
                    "tolerance_pct": float(row.get("tolerance_pct") or 10.0),
                })
        req = schemas.OptimizeRequest(
            layers=[
                {"d_in_mm": 18, "d_out_mm": 42, "t_mm": 0.25},
                {"d_in_mm": 18, "d_out_mm": 36, "t_mm": 0.20},
                {"d_in_mm": 18, "d_out_mm": 30, "t_mm": 0.20},
            ],
            target={"points": target_rows, "tolerance_pct": 10.0},
            catalog={
                "d_in_mm": 18,
                "d_out_mm": [30, 32, 34, 36, 38, 40, 42],
                "t_mm": [0.10, 0.15, 0.20, 0.25, 0.30],
                "min_layers": 1, "max_layers": 5,
                "max_total_t_mm": 2.0,
            },
            search={"effort": "balanced", "seed": 20261201},
            acceleration={
                "fast_axisymmetric": True,
                "cache": False,
                "workers": "auto",
            },
        )
        optimize_s = []
        for _ in range(args.optimize_runs):
            clear_prep_cache()
            time0 = time.perf_counter()
            outcome = service.optimize(req)
            optimize_s.append(time.perf_counter() - time0)
            report.setdefault("optimize_runs", []).append({
                "seconds": round(optimize_s[-1], 3),
                "headline": outcome["headline"],
                "timings_ms": outcome["meta"]["execution"]["timings_ms"],
                "workers": outcome["meta"]["execution"]["workers"],
                "parallel": outcome["meta"]["execution"]["parallel"],
                "out_of_band": outcome["best"]["metrics"]["out_of_band_count"],
            })
        report["optimize_seconds"] = optimize_s
        report["optimize_median_s"] = float(np.median(optimize_s))
        report["optimize_p90_s"] = float(np.percentile(optimize_s, 90))

    print("=" * 78)
    print("ShimTuner FEM efficiency benchmark")
    print("=" * 78)
    for case in cases:
        if case.get("available") is False:
            print(f"{case['name']:>24}: unavailable · {case['error']}")
            continue
        print(f"{case['name']:>24}: {case['wall_s']:8.3f} s  "
              f"{case['ms_per_point']:8.1f} ms/point  "
              f"{'converged' if case['all_converged'] else 'CHECK'}")
    if delta is not None:
        print(f"{'axisym vs 2D vK':>24}: max force delta {delta * 100:.4f}%")
    if args.optimize_runs > 0:
        print(f"{'optimized median':>24}: {np.median(optimize_s):.2f} s")
        print(f"{'optimized P90':>24}: "
              f"{np.percentile(optimize_s, 90):.2f} s")
    if args.json:
        with open(args.json, "w", encoding="utf-8") as handle:
            json.dump(report, handle, ensure_ascii=False, indent=2)
        print(f"JSON: {os.path.abspath(args.json)}")
    return 0 if all(c.get("valid", True) for c in cases) else 1


if __name__ == "__main__":
    raise SystemExit(main())
