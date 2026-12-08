# -*- coding: utf-8 -*-
"""接触模型实验：同速度下对比 face / outer_edge / none / k_n。

本脚本只做诊断，不改变 FlowSolver 生产默认。输出
``paper_analysis/validation/contact_model_experiment.{json,md}``。

用法::

    python FlowSolver/contact_diagnostics.py
    python FlowSolver/contact_diagnostics.py --geometry C --band 0.25 0.5
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))
if str(_ROOT / "DeflectionSolver") not in sys.path:
    sys.path.append(str(_ROOT / "DeflectionSolver"))

import channel_flow as cf
from coupling import IterationSpec, build_stack, iterate_point
from restackor_adapter import parse_restackor_csv
from restackor_small_reference import (
    load_reference, small_valve_b_layers, small_valve_b_piston,
    small_valve_c_layers, small_valve_c_piston, small_valve_d_layers,
    small_valve_d_piston, small_valve_layers, small_valve_piston,
)

VELOCITIES = [0.1, 0.2, 0.4, 0.6, 1.0]


def _geometry(geometry: str):
    g = str(geometry).upper()
    if g == "B":
        return small_valve_b_piston(0.002), small_valve_b_layers()
    if g == "C":
        return small_valve_c_piston(0.002), small_valve_c_layers()
    if g == "D":
        return small_valve_d_piston(0.002), small_valve_d_layers()
    return small_valve_piston(0.002), small_valve_layers()


def _csv_rows(path: Path) -> list[dict]:
    text = path.read_text(encoding="utf-8", errors="ignore")
    return [{
        "fstack_N": p.stack_force_N,
        "yport_mm": (float(p.raw["1"]) if p.raw.get("1") else None),
        "a_clsd_mm2": (float(p.raw["2"]) if p.raw.get("2") else None),
        "a_clk_mm2": (float(p.raw["3"]) if p.raw.get("3") else None),
        "a_wo_mm2": (float(p.raw["4"]) if p.raw.get("4") else None),
        "fshaft_N": p.shaft_force_N,
    } for p in parse_restackor_csv(text)]


def _interp_at_force(rows: list[dict], f_stack: float | None,
                     key: str) -> float | None:
    if f_stack is None:
        return None
    pts = sorted((r["fstack_N"], r[key]) for r in rows
                 if r["fstack_N"] is not None and r[key] is not None)
    if len(pts) < 2:
        return None
    for (f0, v0), (f1, v1) in zip(pts, pts[1:]):
        if f0 <= f_stack <= f1:
            if f1 == f0:
                return v0
            return v0 + (v1 - v0) * (f_stack - f0) / (f1 - f0)
    return None


def _run_variant(geometry: str, mode: str, band: float | None,
                 k_n: float, velocities: list[float]) -> list[dict]:
    from restackor_small_reference import geometry_calibration
    piston, layers = _geometry(geometry)
    profile = geometry_calibration(geometry)
    spec = IterationSpec(
        n_radial=12, n_theta=12, grid=240, C_d=profile["c_d"],
        load_scale=profile["load_scale"], kernel="layered2d",
        physics=cf.PhysicsModelSpec(load_model="ports",
                                    flow_area_model="min_normal",
                                    force_model="dp_effective"))
    stack = build_stack(layers, piston, spec, contact_mode=mode,
                        contact_band_mm=band, k_n=k_n)
    w = None
    out = []
    for v in velocities:
        pt = iterate_point(v, piston, cf.FluidSpec(rho=850, cSt=32),
                           stack, spec, w0=w, direction="compression")
        w = pt["w"]
        cs = stack.contact_summary()
        out.append(dict(
            v_mps=v, F_N=pt["res"].F_damper,
            F_stack_N=pt["res"].F_stack_N,
            dp_MPa=pt["res"].dp_total / 1e6,
            h_port_um=pt["res"].h_port * 1e6,
            converged=pt["converged"], iterations=pt["iterations"],
            contact=cs,
        ))
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--geometry", default="C")
    ap.add_argument("--band", nargs="*", type=float, default=[0.25, 0.5])
    ap.add_argument("--out", default=str(_ROOT / "paper_analysis" /
                                         "validation"))
    args = ap.parse_args(argv)
    geometry = args.geometry.upper()
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    cap = _ROOT / "paper_analysis" / "small_reference" / (
        f"capture_{geometry}_compression")
    ref_csv = _csv_rows(cap / "restackor.csv")
    ref_out = load_reference(cap / "stack.out")
    ref = []
    for v in VELOCITIES:
        cands = [p for p in ref_out
                 if abs(p.u_wheel_mps - v) <= 0.011 and p.shaft_force_N]
        p = min(cands, key=lambda q: abs(q.u_wheel_mps - v)) if cands else None
        fstack = None if p is None else p.stack_force_N
        ref.append(dict(
            v_mps=v, fshaft_N=(None if p is None else p.shaft_force_N),
            fstack_N=fstack,
            yport_mm=_interp_at_force(ref_csv, fstack, "yport_mm"),
            a_clsd_mm2=_interp_at_force(ref_csv, fstack, "a_clsd_mm2"),
            a_wo_mm2=_interp_at_force(ref_csv, fstack, "a_wo_mm2"),
        ))
    variants = []
    variants.append(_run_variant(geometry, "face", None, 1e15, VELOCITIES))
    for band in args.band:
        variants.append(_run_variant(geometry, "outer_edge", band,
                                     1e15, VELOCITIES))
    variants.append(_run_variant(geometry, "none", None, 1e15, VELOCITIES))
    for kn in (1e13, 1e14, 1e16, 1e17):
        variants.append(_run_variant(geometry, "face", None, kn, VELOCITIES))

    labels = (["face kn=1e15"] +
              [f"outer_edge band={b}mm kn=1e15" for b in args.band] +
              ["none"] + [f"face kn={kn:.0e}"
                          for kn in (1e13, 1e14, 1e16, 1e17)])
    result = dict(geometry=geometry, reference=ref,
                  variants=[dict(label=label, points=pts)
                            for label, pts in zip(labels, variants)])
    (out_dir / "contact_model_experiment.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")

    # Markdown table: F_MAPE, contact active, active radius, penetration
    lines = [f"# 接触模型实验 {geometry}", "",
             "## ReStackor 参考", "",
             "| v | Fshaft N | Fstack N | Yport mm | A.clsd mm² | A.wo mm² |",
             "|---:|---:|---:|---:|---:|---:|"]
    for r in ref:
        lines.append(f"| {r['v_mps']:.2f} | {r['fshaft_N']:.1f} | "
                     f"{(r['fstack_N'] or math.nan):.1f} | "
                     f"{r['yport_mm']} | {r['a_clsd_mm2']} | {r['a_wo_mm2']} |")
    lines += ["", "## 接触变体", "",
              "| 变体 | v | Fshaft N | Fstack N | F 误差% | h_port µm | 活动接触对 | 活动面积 mm² | 法向力 N | 最大穿透 µm | r_active mm |",
              "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|"]
    for vp in result["variants"]:
        for p in vp["points"]:
            rr = next(x for x in ref if abs(x["v_mps"] - p["v_mps"]) < 1e-9)
            ref_f = rr["fshaft_N"]
            err = (100.0 * (p["F_N"] - ref_f) / ref_f) if ref_f else None
            c = p["contact"]
            r = (f"{c['r_active_min_mm']:.2f}–{c['r_active_max_mm']:.2f}"
                 if c["r_active_min_mm"] is not None else "—")
            lines.append(
                f"| {vp['label']} | {p['v_mps']:.2f} | {p['F_N']:.1f} | "
                f"{p['F_stack_N']:.1f} | "
                f"{err:+.2f} | {p['h_port_um']:.1f} | {c['n_active']}/"
                f"{c['n_pairs']} | {c['active_area_mm2']:.3f} | "
                f"{c['normal_force_N']:.1f} | {c['max_penetration_um']:.2f} | {r} |")
    (out_dir / "contact_model_experiment.md").write_text(
        "\n".join(lines) + "\n", encoding="utf-8")
    print(f"written {out_dir / 'contact_model_experiment.json'}")
    print(f"written {out_dir / 'contact_model_experiment.md'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
