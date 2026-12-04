"""瞬态 F–v 滞回环（准静态双表）. 

压缩/回弹各用对应的 `paper_calibrated.csv` 工作点构造 FlowTable，
`bidirectional_valve_flow` 按 dp 符号切换；这是完整 F–v 环的最小验证。

用法：
  python FlowSolver/transient_loop.py --out paper_analysis/validation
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
PAIRS = {
    "abs1_closed": dict(comp="abs1_comp_closed", reb="abs1_reb_closed",
                        D=45.0, rod=20.0, v=0.4),
    "abs1_open": dict(comp="abs1_comp_open", reb="abs1_reb_open",
                      D=45.0, rod=20.0, v=0.4),
    "abs2_open": dict(comp="abs2_comp_open", reb="abs2_reb_open",
                      D=40.0, rod=12.4, v=0.4),
}


def _rows(path):
    out = {}
    with path.open(encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            if r.get("calibrated", "True") == "True":
                out.setdefault(r["case"], []).append(r)
    return out


def _table(rows, a_eff):
    return ft.FlowTable([float(r["v_mps"]) * a_eff for r in rows],
                        [float(r["dp_MPa"]) * 1e6 for r in rows],
                        lift_um=[float(r["h_port_um"]) for r in rows],
                        area_mm2=[float(r["A_flow_mm2"]) for r in rows])


def run_pair(name, cfg, rows, freq_hz=2.0, t_end=0.6, dt=1e-3):
    a_p = math.pi / 4 * cfg["D"] ** 2 * 1e-6
    a_eff = math.pi / 4 * (cfg["D"] ** 2 - cfg["rod"] ** 2) * 1e-6
    comp = _table(rows[cfg["comp"]], a_eff)
    reb = _table(rows[cfg["reb"]], a_eff)
    q = ft.bidirectional_valve_flow(comp, reb, blend_pa=2000.0)
    spec = tc.TransientSpec(S1_mm2=a_eff * 1e6, S2_mm2=a_p * 1e6,
                            S3_mm2=a_p * 1e6)
    v = cfg["v"]
    sim = tc.simulate(spec, lambda t: v * math.cos(2 * math.pi * freq_hz * t),
                      q, t_end, dt_s=dt, method="BDF",
                      rtol=1e-6, atol=1e-2)
    f = np.asarray(sim.F_dynamic_N)
    dp = np.asarray(sim.p2_Pa) - np.asarray(sim.p1_Pa)
    lift = np.asarray([comp.lift_at(d) if d >= 0.0 else reb.lift_at(-d)
                       for d in dp])
    exp_p = max(float(r["F_exp_N"]) for r in rows[cfg["comp"]])
    exp_n = -max(float(r["F_exp_N"]) for r in rows[cfg["reb"]])
    rec = dict(pair=name, comp=cfg["comp"], reb=cfg["reb"],
                lift_peak_um=float(np.nanmax(lift)),
                F_peak_pos=max(f), F_peak_neg=min(f),
                F_exp_pos=exp_p, F_exp_neg=exp_n,
                pos_err_pct=(max(f) - exp_p) / exp_p * 100.0,
                neg_err_pct=(min(f) - exp_n) / abs(exp_n) * 100.0,
                p2_min_MPa=sim.p2_Pa.min() / 1e6,
                p2_max_MPa=sim.p2_Pa.max() / 1e6)
    return sim, rec, comp, reb


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", default=str(ROOT / "paper_analysis" / "validation"
                                         / "paper_calibrated.csv"))
    ap.add_argument("--out", default=str(ROOT / "paper_analysis" / "validation"))
    args = ap.parse_args()
    rows = _rows(Path(args.csv))
    recs = []
    traces = []
    print(f"{'pair':12s} {'F+':>8s} {'exp+':>8s} {'F-':>8s} {'exp-':>8s}")
    for name, cfg in PAIRS.items():
        sim, rec, comp, reb = run_pair(name, cfg, rows)
        recs.append(rec)
        print(f"{name:12s} {rec['F_peak_pos']:8.1f} {rec['F_exp_pos']:8.1f} "
              f"{rec['F_peak_neg']:8.1f} {rec['F_exp_neg']:8.1f}")
        traces.append((name, sim, comp, reb))
    p = Path(args.out) / "transient_loops.csv"
    with p.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(recs[0]))
        w.writeheader(); w.writerows(recs)
    print(p)
    p = Path(args.out) / "transient_loop_timeseries.csv"
    with p.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["pair", "t_s", "v_mps", "F_N", "p1_MPa", "p2_MPa",
                    "lift_um"])
        for name, sim, comp, reb in traces:
            for i in range(len(sim.t)):
                dp = sim.p2_Pa[i] - sim.p1_Pa[i]
                table = comp if dp >= 0.0 else reb
                w.writerow([name, sim.t[i], sim.v1_mps[i],
                            sim.F_dynamic_N[i], sim.p1_Pa[i] / 1e6,
                            sim.p2_Pa[i] / 1e6,
                            table.lift_at(abs(dp))])
    print(p)
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        fig, axes = plt.subplots(1, 3, figsize=(12, 3.6), sharey=True)
        for ax, (name, sim, _c, _r) in zip(axes, traces):
            ax.plot(sim.v1_mps, sim.F_dynamic_N, lw=1.6)
            ax.axhline(0, color="k", lw=0.6)
            ax.axvline(0, color="k", lw=0.6)
            ax.set_title(name)
            ax.set_xlabel("v [m/s]")
            ax.grid(alpha=0.3)
        axes[0].set_ylabel("F [N]")
        fig.suptitle("Transient F-v loops (quasi-static dual table, 2 Hz)")
        fig.tight_layout()
        png = Path(args.out) / "transient_loop.png"
        fig.savefig(png, dpi=150)
        plt.close(fig)
        print(png)
    except Exception as exc:
        print("plot skipped:", exc)


if __name__ == "__main__":
    main()
