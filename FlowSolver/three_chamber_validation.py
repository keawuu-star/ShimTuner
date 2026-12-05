"""Three-chamber (p1/p2/p3) transient validation on the paper F-v loops.

The valve flow is the calibrated steady FSI table (compression/rebound each
own table).  The chamber model is the massless-IFP three-chamber network from
`three_chamber.py`, i.e. p3 is linked to p2 by the floating piston and the
gas volume, while V1/V2/V3 are all tracked.

Usage:
  python FlowSolver/three_chamber_validation.py
"""
from __future__ import annotations

import argparse
import csv
import math
from pathlib import Path

import numpy as np

import fsi_table as ft
import three_chamber as tc3

ROOT = Path(__file__).resolve().parent.parent
PAIRS = {
    "abs1_closed": ("abs1_comp_closed", "abs1_reb_closed", 1),
    "abs1_open": ("abs1_comp_open", "abs1_reb_open", 1),
    "abs2_open": ("abs2_comp_open", "abs2_reb_open", 2),
}
D_ROD = {1: 20.0, 2: 12.4}


def _rows(path: Path) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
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


def run_pair(name, cfg, rows, freq_hz=2.0, t_end=0.3, dt=1e-3):
    comp_name, reb_name, ab = cfg
    d_p = 45.0 if ab == 1 else 40.0
    d_rod = D_ROD[ab]
    a_p = math.pi / 4 * d_p ** 2 * 1e-6
    a_eff = math.pi / 4 * (d_p ** 2 - d_rod ** 2) * 1e-6
    comp = _table(rows[comp_name], a_eff)
    reb = _table(rows[reb_name], a_eff)
    q = ft.bidirectional_valve_flow(comp, reb, blend_pa=2000.0)
    spec = tc3.ThreeChamberSpec(S1_mm2=a_eff * 1e6, S2_mm2=a_p * 1e6,
                                S3_mm2=a_p * 1e6, V10_mL=105.0,
                                V20_mL=105.0, V30_mL=50.0)
    v = max(float(r["v_mps"]) for r in rows[comp_name])
    sim = tc3.simulate(spec, lambda t: v * math.cos(2 * math.pi * freq_hz * t),
                       q, t_end, dt_s=dt, method="BDF", rtol=1e-6, atol=1e-2)
    f = np.asarray(sim.F_dynamic_N)
    exp_p = max(float(r["F_exp_N"]) for r in rows[comp_name])
    exp_n = -max(float(r["F_exp_N"]) for r in rows[reb_name])
    return dict(pair=name, comp=comp_name, reb=reb_name,
                F_peak_pos=max(f), F_peak_neg=min(f),
                F_exp_pos=exp_p, F_exp_neg=exp_n,
                pos_err_pct=(max(f) - exp_p) / exp_p * 100.0,
                neg_err_pct=(min(f) - exp_n) / abs(exp_n) * 100.0,
                p1_min_MPa=sim.p1_Pa.min() / 1e6,
                p1_max_MPa=sim.p1_Pa.max() / 1e6,
                p2_min_MPa=sim.p2_Pa.min() / 1e6,
                p2_max_MPa=sim.p2_Pa.max() / 1e6,
                p3_min_MPa=sim.p3_Pa.min() / 1e6,
                p3_max_MPa=sim.p3_Pa.max() / 1e6,
                V3_min_mL=sim.V3_m3.min() / 1e-6,
                V3_max_mL=sim.V3_m3.max() / 1e-6)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", default=str(ROOT / "paper_analysis" / "validation"
                                         / "paper_calibrated.csv"))
    ap.add_argument("--out", default=str(ROOT / "paper_analysis" / "validation"))
    args = ap.parse_args()
    rows = _rows(Path(args.csv))
    recs = []
    print(f"{'pair':12s} {'F+':>8s} {'F-':>8s} {'p3max':>8s} {'V3min':>8s}")
    for name, cfg in PAIRS.items():
        rec = run_pair(name, cfg, rows)
        recs.append(rec)
        print(f"{name:12s} {rec['F_peak_pos']:8.1f} {rec['F_peak_neg']:8.1f} "
              f"{rec['p3_max_MPa']:8.2f} {rec['V3_min_mL']:8.2f}")
    out = Path(args.out) / "three_chamber_peaks.csv"
    with out.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(recs[0]))
        w.writeheader()
        w.writerows(recs)
    print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
