"""论文 6 工况的瞬态 F–v 快速验证（准静态 FSI 表）.

用 `paper_calibrated.csv` 的稳态 Q–Δp 工作点构造 FlowTable，再以正弦
速度驱动 `transient_chamber.simulate`，比较动态力峰值与实验峰值。

注意：这是“腔室 + 准静态阀表”的快速验证，不是升程 FSI；每个方向
只用自己的表，因此换向后的负半周只作形状参考。

用法：
  python FlowSolver/transient_validation.py --out paper_analysis/validation
"""
from __future__ import annotations

import argparse
import csv
import math
from pathlib import Path

import numpy as np

import fsi_table as ft
import transient_chamber as tc

ROOT = Path(__file__).resolve().parent.parent
ABS_GEOM = {1: (45.0, 20.0), 2: (40.0, 12.4)}


def load_rows(path: Path) -> dict[str, list[dict]]:
    rows: dict[str, list[dict]] = {}
    with path.open(encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            if r.get("calibrated", "True") != "True":
                continue
            rows.setdefault(r["case"], []).append(r)
    return rows


def run_case(name: str, rows: list[dict], freq_hz: float = 2.0,
             t_end_s: float = 0.3, dt_s: float = 1e-3) -> dict:
    ab = 1 if name.startswith("abs1") else 2
    d_p, d_rod = ABS_GEOM[ab]
    a_p = math.pi / 4.0 * d_p ** 2 * 1e-6
    a_eff = math.pi / 4.0 * (d_p ** 2 - d_rod ** 2) * 1e-6
    q = [float(r["v_mps"]) * a_eff for r in rows]
    dp = [float(r["dp_MPa"]) * 1.0e6 for r in rows]
    table = ft.FlowTable(q, dp)
    v_amp = max(float(r["v_mps"]) for r in rows)
    spec = tc.TransientSpec(S1_mm2=a_eff * 1e6, S2_mm2=a_p * 1e6,
                            S3_mm2=a_p * 1e6)
    sim = tc.simulate(
        spec,
        lambda t: v_amp * math.cos(2.0 * math.pi * freq_hz * t),
        table.valve_flow(), t_end_s, dt_s=dt_s,
        method="BDF", rtol=1e-6, atol=1e-2)
    f = np.asarray(sim.F_dynamic_N)
    exp = max(float(r["F_exp_N"]) for r in rows)
    return dict(case=name, v_amp=v_amp, F_peak_pos=max(f),
                F_peak_neg=min(f), F_exp_peak=exp,
                peak_err_pct=(max(f) - exp) / exp * 100.0,
                p2_min_MPa=sim.p2_Pa.min() / 1e6,
                p2_max_MPa=sim.p2_Pa.max() / 1e6,
                n_table=len(q) + 1)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", default=str(ROOT / "paper_analysis" / "validation"
                                         / "paper_calibrated.csv"))
    ap.add_argument("--out", default=str(ROOT / "paper_analysis" / "validation"))
    ap.add_argument("--freq-hz", type=float, default=2.0)
    ap.add_argument("--cases", default="", help="逗号分隔 case 名；空为全部")
    args = ap.parse_args()
    rows = load_rows(Path(args.csv))
    if args.cases:
        want = {s.strip() for s in args.cases.split(",") if s.strip()}
        rows = {k: v for k, v in rows.items() if k in want}
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    recs = []
    print(f"{'case':28s} {'F+':>8s} {'F-':>8s} {'exp':>8s} {'err%':>7s}")
    for name in sorted(rows):
        rec = run_case(name, rows[name], freq_hz=args.freq_hz)
        recs.append(rec)
        print(f"{name:28s} {rec['F_peak_pos']:8.1f} {rec['F_peak_neg']:8.1f} "
              f"{rec['F_exp_peak']:8.1f} {rec['peak_err_pct']:7.2f}")
    p = out / "transient_peaks.csv"
    with p.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(recs[0]))
        w.writeheader()
        w.writerows(recs)
    print(p)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
