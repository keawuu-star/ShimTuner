# -*- coding: utf-8 -*-
"""Skackauskas et al. (2017) 外部验证 runner（P0）.

用法：
  python paper_validation.py --model paper
  python paper_validation.py --model legacy --out paper_analysis/validation
  python paper_validation.py --model port_ring --out paper_analysis/validation

数据来源：论文 Table 1/2、Fig.6/7 数字化值（`paper_analysis/validation/
validation_table.csv` 中的实验列）；不参与任何内部优化目标。
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "FlowSolver"))
sys.path.append(str(ROOT / "DeflectionSolver"))

import channel_flow as cf  # noqa: E402
import coupling as cp  # noqa: E402

# 实验点：论文 Fig.6/7 与正文（与 validation_table.csv 一致）
EXP = {
    "abs1_comp_closed": (325.5, "compression", 0.0,
                         [(0.05, 300), (0.10, 400), (0.20, 550),
                          (0.30, 700), (0.40, 860)]),
    "abs1_comp_open": (325.5, "compression", 2.0,
                       [(0.05, 128), (0.10, 220), (0.20, 400),
                        (0.30, 550), (0.40, 710)]),
    "abs1_reb_closed": (102.4, "rebound", 0.0,
                        [(0.05, 650), (0.10, 1000), (0.20, 1800),
                         (0.30, 2500), (0.40, 2890)]),
    "abs1_reb_open": (102.4, "rebound", 2.0,
                      [(0.05, 300), (0.10, 600), (0.20, 1200),
                       (0.30, 1700), (0.40, 2050)]),
    "abs2_comp_open": (237.2, "compression", 2.0,
                       [(0.05, 253), (0.10, 335), (0.20, 534),
                        (0.30, 696), (0.40, 830)]),
    "abs2_reb_open": (72.8, "rebound", 2.0,
                      [(0.05, 455), (0.10, 780), (0.20, 1303),
                       (0.30, 1798), (0.40, 2360)]),
}

# 论文 Table 1/2 + 照片：压缩侧为 3 个大窗口，回弹侧按同一活塞的 3 个窗口缩放。
# 窗口几何只决定“载荷从哪几个扇区进入”；出流面积由整圈外缘挠度分布积分，
# 不能再用 6 个等效窗口或窗口侧边面积。
CASES = {
    "abs1_comp_closed": dict(absorber=1, n=3, r_in=12.0, r_out=18.65,
                             w=16.3158, layers=[(19.0, 0.30)] * 5
                             + [(15.0, 0.30), (13.0, 0.30)]),
    "abs1_comp_open": dict(absorber=1, n=3, r_in=12.0, r_out=18.65,
                           w=16.3158, layers=[(19.0, 0.30)] * 5
                           + [(15.0, 0.30), (13.0, 0.30)]),
    "abs1_reb_closed": dict(absorber=1, n=3, r_in=11.0, r_out=16.95,
                            w=5.7367, layers=[(17.0, 0.30)] * 3
                            + [(15.0, 0.30), (12.5, 0.30)]),
    "abs1_reb_open": dict(absorber=1, n=3, r_in=11.0, r_out=16.95,
                          w=5.7367, layers=[(17.0, 0.30)] * 3
                          + [(15.0, 0.30), (12.5, 0.30)]),
    "abs2_comp_open": dict(absorber=2, n=3, r_in=10.5, r_out=16.45,
                           w=13.2885, layers=[(17.0, 0.30), (15.0, 0.30),
                                              (12.5, 0.30), (11.0, 0.30),
                                              (9.0, 0.30), (7.5, 0.30),
                                              (7.5, 0.30)]),
    "abs2_reb_open": dict(absorber=2, n=3, r_in=9.5, r_out=14.75,
                          w=4.6222, layers=[(15.0, 0.30), (15.0, 0.30),
                                            (13.75, 0.30), (11.0, 0.30),
                                            (9.0, 0.30), (8.5, 0.30),
                                            (8.5, 0.30)]),
}

ABS = {1: dict(D=45.0, rod=20.0, b=8.4), 2: dict(D=40.0, rod=12.4, b=7.0)}


def _piston(case: dict, a1: float, deck: float,
            bypass_d: float = 0.0,
            fixed_orifice_area_mm2: float = 0.0) -> cf.PistonSpec:
    ab = ABS[case["absorber"]]
    r_port = 0.5 * (case["r_in"] + case["r_out"])
    n_bypass = 1 if bypass_d > 0 else 0
    return cf.PistonSpec(
        d_piston_mm=ab["D"], d_rod_mm=ab["rod"], n_ports=case["n"],
        port_width_mm=case["w"], port_radial_mm=case["r_out"] - case["r_in"],
        port_radius_mm=r_port, seat_radius_mm=ab["b"],
        deck_height_mm=deck, shim_outer_mm=a1,
        bypass_d_mm=bypass_d, bypass_n=n_bypass, bypass_Cd=0.62,
        fixed_orifice_area_mm2=fixed_orifice_area_mm2)


def _layers(case: dict, a1: float) -> list[tuple[float, float, float]]:
    b = ABS[case["absorber"]]["b"]
    return [(2.0 * b, 2.0 * a1, t) for (a1, t) in case["layers"]]


def _spec(physics: cf.PhysicsModelSpec, n_radial: int,
          n_theta: int, C_d: float = 0.7,
          C_d_rebound: float | None = None,
          C_d_open: float | None = None) -> cp.IterationSpec:
    return cp.IterationSpec(
        alpha=0.5, tol_um=2.0, max_iter=40, relax_step_um=150.0,
        nl=False, n_radial=n_radial, n_theta=n_theta, grid=240,
        C_d=C_d, C_f=0.3, C_d_rebound=C_d_rebound,
        C_d_open=C_d_open,
        sector_reduction=True, kernel="layered2d",
        physics=physics)


def _fixed_area(params: dict | None, case_name: str) -> float:
    if not params:
        return 0.0
    case = CASES[case_name]
    direction = EXP[case_name][1]
    if direction == "rebound":
        return float(params.get("A_fixed_reb1_mm2", 0.0))
    key = f"A_fixed_comp{case['absorber']}_mm2"
    return float(params.get(key, 0.0))


def run(model: str, n_radial: int, n_theta: int, deck: float,
        params: dict | None = None, warm_start: bool = False,
        force_model: str | None = None, opening_pressure: float = 0.0):
    fluid = cf.FluidSpec(rho=860.0, T_C=20.0, KV40=32.0,
                         KV100=5.5, VI=100.0)
    rows = []
    for name, (area, direction, bypass_d, points) in EXP.items():
        case = CASES[name]
        a1 = max(r for r, _t in case["layers"])
        case_deck = float(params["deck_mm"]) if params else deck
        fixed = _fixed_area(params, name)
        piston = _piston(case, a1, case_deck, bypass_d,
                         fixed_orifice_area_mm2=fixed)
        if model == "legacy":
            physics = cf.PhysicsModelSpec(flow_area_model="min_normal")
        elif model == "paper":
            # 论文真实口径：3 个窗口承压；油从整圈外缘间隙流出；
            # 阻尼力用活塞有效面积（压缩 Ap / 回弹 Aeff）。
            physics = cf.PhysicsModelSpec(
                load_model="ports", flow_area_model="paper_perimeter",
                force_model="pressure_drop_sum", compression_area_mm2=area,
                rebound_area_mm2=area)
        elif model == "port_ring":
            # 试验口径：把窗口载荷等效成 r_port 处的一圈等面积环带。
            physics = cf.PhysicsModelSpec(
                load_model="port_ring", flow_area_model="paper_perimeter",
                force_model="pressure_drop_sum", compression_area_mm2=area,
                rebound_area_mm2=area)
        elif model == "chamber":
            # P2 准静态腔室网络：p2/p1 由气室压力与阀压差给出。
            physics = cf.PhysicsModelSpec(
                load_model="ports", flow_area_model="paper_perimeter",
                force_model="chamber_network", compression_area_mm2=area,
                rebound_area_mm2=area)
        else:
            physics = cf.PhysicsModelSpec(
                load_model="ports", flow_area_model="min_normal",
                force_model="pressure_drop_sum")
        if force_model or float(opening_pressure) > 0.0:
            from dataclasses import replace
            physics = replace(
                physics, force_model=force_model or physics.force_model,
                opening_pressure_MPa=float(opening_pressure))
        C_d = float(params["C_d_comp"]) if params else 0.7
        C_d_reb = float(params["C_d_reb"]) if params else None
        c_d_open = None
        if params and direction == "compression":
            c_d_open = float(params.get(
                f"C_d_open_abs{case['absorber']}",
                params.get("C_d_open", C_d)))
        spec = _spec(physics, n_radial, n_theta, C_d=C_d,
                     C_d_rebound=C_d_reb, C_d_open=c_d_open)
        stack = cp.build_stack(_layers(case, a1), piston, spec)
        w0 = None
        for v, f_exp in points:
            if not warm_start:
                # 真正冷启动：新建求解器，不能继承上一点的接触活动集/LU。
                stack = cp.build_stack(_layers(case, a1), piston, spec)
            pt = cp.iterate_point(v, piston, fluid, stack, spec,
                                  w0=w0 if warm_start else None,
                                  direction=direction)
            w0 = pt["w"]
            r = pt["res"]
            rows.append(dict(
                case=name, direction=direction, model=model, v_mps=v,
                F_exp_N=f_exp, F_model_N=round(float(r.F_damper), 3),
                A_s_mm2=area, deck_mm=case_deck,
                C_d_comp=C_d, C_d_reb=C_d_reb,
                fixed_orifice_mm2=fixed,
                calibrated=bool(params),
                r0_mm=round(float(r.load_start_radius_m) * 1e3, 4)
                if r.load_start_radius_m else None,
                A_flow_mm2=round(float(r.A_flow_m2) * 1e6, 4),
                dp_MPa=round(float(r.dp_total) / 1e6, 5),
                h_port_um=round(float(r.h_port) * 1e6, 3),
                F_load_N=round(float(r.F_load_N), 2),
                iterations=pt["iterations"], converged=bool(pt["converged"]),
                area_residual_pct=pt.get("area_residual_pct")))
    return rows


def _metrics(rows, model):
    out = {}
    for name in EXP:
        sub = [r for r in rows if r["case"] == name and r["model"] == model]
        err = [(r["F_model_N"] - r["F_exp_N"]) / r["F_exp_N"] * 100
               for r in sub]
        out[name] = dict(
            MAPE=round(sum(abs(e) for e in err) / len(err), 2),
            peak_err_pct=round(err[-1], 2),
            low_err_pct=round(err[0], 2),
            points=len(sub))
    all_err = [(r["F_model_N"] - r["F_exp_N"]) / r["F_exp_N"] * 100
               for r in rows if r["model"] == model]
    out["_overall"] = dict(
        MAPE=round(sum(abs(e) for e in all_err) / len(all_err), 2),
        RMSE_N=round(math.sqrt(sum((r["F_model_N"] - r["F_exp_N"]) ** 2
                                   for r in rows if r["model"] == model)
                               / len(all_err)), 2))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", choices=["legacy", "paper", "ports", "port_ring", "chamber"],
                    default="paper")
    ap.add_argument("--n-radial", type=int, default=24)
    ap.add_argument("--n-theta", type=int, default=12)
    ap.add_argument("--deck", type=float, default=0.02)
    ap.add_argument("--params", default="",
                    help="calibration.json（含 params）；给出后启用标定参数")
    ap.add_argument("--out", default=str(ROOT / "paper_analysis" / "validation"))
    ap.add_argument("--tag", default="",
                    help="输出文件名标签；默认 calibrated 或模型名")
    ap.add_argument("--force-model", default="",
                    help="覆盖 physics.force_model（默认 pressure_drop_sum）")
    ap.add_argument("--warm-start", action="store_true",
                    help="逐点热启动（默认冷启动，避免停留到错误面积分支）")
    ap.add_argument("--opening-pressure", type=float, default=0.0,
                    help="独立开阀压力 MPa（表压，0=关闭判据）")
    args = ap.parse_args()
    params = None
    if args.params:
        raw = json.loads(Path(args.params).read_text(encoding="utf-8"))
        params = raw.get("params", raw)
    rows = run(args.model, args.n_radial, args.n_theta, args.deck,
               params=params, warm_start=args.warm_start,
               force_model=args.force_model or None,
               opening_pressure=args.opening_pressure)
    outdir = Path(args.out)
    outdir.mkdir(parents=True, exist_ok=True)
    tag = args.tag or ("calibrated" if params else args.model)
    csv_path = outdir / f"paper_{tag}.csv"
    with csv_path.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    diag = []
    for row in rows:
        f_exp = float(row["F_exp_N"])
        f_mod = float(row["F_model_N"])
        diag.append(dict(
            case=row["case"], direction=row["direction"],
            v_mps=row["v_mps"], F_exp_N=f_exp, F_model_N=f_mod,
            error_pct=round((f_mod - f_exp) / f_exp * 100.0, 3),
            A_flow_mm2=row["A_flow_mm2"], dp_MPa=row["dp_MPa"],
            h_port_um=row["h_port_um"], F_load_N=row["F_load_N"],
            iterations=row["iterations"], converged=row["converged"],
            area_residual_pct=row.get("area_residual_pct")))
    diag_path = outdir / f"paper_{tag}_diagnostics.csv"
    with diag_path.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(diag[0]))
        w.writeheader()
        w.writerows(diag)
    metrics = _metrics(rows, args.model)
    (outdir / f"paper_{tag}_metrics.json").write_text(
        json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(dict(model=args.model, calibrated=bool(params),
                          overall=metrics["_overall"],
                          cases={k: v for k, v in metrics.items()
                                 if k != "_overall"}),
                     ensure_ascii=False, indent=2))
    print("written", csv_path)
    print("written", diag_path)


if __name__ == "__main__":
    main()
