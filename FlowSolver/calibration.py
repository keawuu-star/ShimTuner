# -*- coding: utf-8 -*-
"""Skackauskas (2017) external-data calibration / hold-out validation (P1).

Only the 30 public experimental points are used, with a strict train/hold-out
split so external validation data never becomes an internal optimization target.

Calibrated parameters (7 active):
  deck_mm          initial deck gap h_deck
  C_d_comp         compression-stroke discharge coefficient (needle closed)
  C_d_reb          rebound-stroke discharge coefficient
  C_d_open_abs1    absorber-1 compression discharge coefficient (needle open)
  C_d_open_abs2    absorber-2 compression discharge coefficient (needle open)
  A_fixed_comp1    absorber-1 compression fixed additional-orifice area, mm2
  A_fixed_comp2    absorber-2 compression fixed additional-orifice area, mm2
  A_fixed_reb1     rebound fixed additional-orifice area, mm2 (fit -> 0)

Split:
  train: v = 0.05, 0.20, 0.40 m/s  (3 points per case, 18 total)
  hold-out: v = 0.10, 0.30 m/s     (2 points per case, 12 total)

Usage:
  python calibration.py --fit --n-radial 12 --n-theta 8
  python calibration.py --validate --params paper_analysis/validation/calibration.json
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import math
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "FlowSolver"))
sys.path.append(str(ROOT / "DeflectionSolver"))

import paper_validation as pv  # noqa: E402
import optimization as opt  # noqa: E402

TRAIN_SPEEDS = (0.05, 0.20, 0.40)
VALID_SPEEDS = (0.10, 0.30)

CALIBRATION_SCHEMA_VERSION = "calibration-v1"
DATASET_ID = "skackauskas2017-30pt-v1"


def _canonical_hash(payload) -> str:
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True,
                     separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


def calibration_id(params: dict, n_radial: int, n_theta: int) -> str:
    """Stable id for this parameter set, model and calibration grid."""
    return _canonical_hash(dict(
        schema=CALIBRATION_SCHEMA_VERSION,
        model_version=opt.MODEL_VERSION,
        dataset=DATASET_ID,
        n_radial=int(n_radial),
        n_theta=int(n_theta),
        params={k: round(float(v), 9) for k, v in sorted(params.items())},
    ))

DEFAULT_PARAMS = dict(deck_mm=0.014, C_d_comp=0.47125, C_d_reb=0.32,
                      C_d_open_abs1=0.59, C_d_open_abs2=0.37,
                      A_fixed_comp1_mm2=4.125, A_fixed_comp2_mm2=0.0,
                      A_fixed_reb1_mm2=0.0)
BOUNDS = dict(deck_mm=(0.010, 0.045), C_d_comp=(0.45, 0.72),
              C_d_reb=(0.24, 0.52), C_d_open_abs1=(0.35, 0.90),
              C_d_open_abs2=(0.25, 0.75), A_fixed_comp1_mm2=(0.0, 6.0),
              A_fixed_comp2_mm2=(0.0, 4.0), A_fixed_reb1_mm2=(0.0, 2.0))


def _params_copy(p):
    return dict(p)


def _fixed_area(case_name: str, p: dict) -> float:
    _area, direction, _bypass, _points = pv.EXP[case_name]
    if direction == "rebound":
        return float(p.get("A_fixed_reb1_mm2", 0.0))
    absorber = pv.CASES[case_name]["absorber"]
    key = "A_fixed_comp1_mm2" if absorber == 1 else "A_fixed_comp2_mm2"
    return float(p.get(key, 0.0))


def _case_points(case_name: str, speeds: tuple[float, ...]):
    pts = pv.EXP[case_name][3]
    return [(v, f) for v, f in pts if any(abs(v - s) < 1e-9 for s in speeds)]


def _build(case_name: str, p: dict, n_radial: int, n_theta: int):
    area, direction, bypass_d, _points = pv.EXP[case_name]
    case = pv.CASES[case_name]
    a1 = max(r for r, _t in case["layers"])
    fixed = _fixed_area(case_name, p)
    piston = pv._piston(case, a1, p["deck_mm"], bypass_d,
                        fixed_orifice_area_mm2=fixed)
    physics = pv.cf.PhysicsModelSpec(
        load_model="ports", flow_area_model="paper_perimeter",
        force_model="paper_chambers",
        compression_area_mm2=area, rebound_area_mm2=area)
    c_d_open = None
    if direction == "compression":
        c_d_open = float(p.get(f"C_d_open_abs{case['absorber']}",
                               p["C_d_comp"]))
    spec = pv._spec(physics, n_radial, n_theta,
                    C_d=p["C_d_comp"], C_d_rebound=p["C_d_reb"],
                    C_d_open=c_d_open)
    stack = pv.cp.build_stack(pv._layers(case, a1), piston, spec)
    return case_name, area, direction, piston, physics, spec, stack


def _run(case_name: str, p: dict, speeds, n_radial: int, n_theta: int,
         cold: bool = False):
    """Run one case at the given speeds.

    cold=True starts every speed from w=0.  This avoids path-dependent
    multiple branches when the same case is re-scanned out of order; it is
    used for the final all-speed report, while the fit keeps warm starts for
    stable convergence.
    """
    _name, area, direction, piston, _physics, spec, stack = _build(
        case_name, p, n_radial, n_theta)
    fluid = pv.cf.FluidSpec(rho=860.0, T_C=20.0, KV40=32.0,
                            KV100=5.5, VI=100.0)
    rows = []
    w0 = None
    for v, f_exp in _case_points(case_name, speeds):
        if cold:
            # 真正冷启动：重建求解器，避免残留接触活动集/LU 影响分支。
            _n, _a, _d, _p, _ph, _sp, stack = _build(
                case_name, p, n_radial, n_theta)
        pt = pv.cp.iterate_point(v, piston, fluid, stack, spec,
                                 w0=None if cold else w0,
                                 direction=direction)
        w0 = pt["w"]
        r = pt["res"]
        rows.append(dict(case=case_name, direction=direction, v_mps=v,
                         F_exp_N=float(f_exp),
                         F_model_N=float(r.F_damper),
                         converged=bool(pt["converged"]),
                         iterations=int(pt["iterations"]),
                         A_flow_mm2=float(r.A_flow_m2) * 1e6,
                         dp_MPa=float(r.dp_total) / 1e6,
                         h_port_um=float(r.h_port) * 1e6))
    return rows


def _metrics(rows):
    out = {}
    for name in pv.EXP:
        sub = [r for r in rows if r["case"] == name]
        if not sub:
            continue
        err = [(r["F_model_N"] - r["F_exp_N"]) / r["F_exp_N"] * 100
               for r in sub]
        out[name] = dict(
            MAPE=round(sum(abs(e) for e in err) / len(err), 2),
            bias_pct=round(sum(err) / len(err), 2),
            peak_err_pct=round(err[-1], 2),
            low_err_pct=round(err[0], 2),
            points=len(sub))
    errs = [(r["F_model_N"] - r["F_exp_N"]) / r["F_exp_N"] * 100
            for r in rows]
    out["_overall"] = dict(
        MAPE=round(sum(abs(e) for e in errs) / len(errs), 2),
        RMSE_N=round(math.sqrt(sum((r["F_model_N"] - r["F_exp_N"]) ** 2
                                   for r in rows) / len(rows)), 2),
        bias_pct=round(sum(errs) / len(errs), 2),
        points=len(rows),
        converged=sum(1 for r in rows if r["converged"]))
    return out


def evaluate(p: dict, n_radial: int, n_theta: int,
             speeds=TRAIN_SPEEDS, verbose=False, cold=False):
    rows = []
    for name in pv.EXP:
        sub = _run(name, p, speeds, n_radial, n_theta, cold=cold)
        rows.extend(sub)
        if verbose:
            print(f"  {name}: " + " ".join(
                f"{r['F_model_N']:.0f}/{r['F_exp_N']:.0f}" for r in sub))
    m = _metrics(rows)
    return rows, m


def objective(p: dict, n_radial: int, n_theta: int) -> float:
    rows, m = evaluate(p, n_radial, n_theta, TRAIN_SPEEDS)
    value = m["_overall"]["MAPE"]
    nc = m["_overall"]["points"] - m["_overall"]["converged"]
    return value + 100.0 * nc


def fit(n_radial: int, n_theta: int, rounds: int = 3):
    p = _params_copy(DEFAULT_PARAMS)
    best = objective(p, n_radial, n_theta)
    steps = dict(deck_mm=0.004, C_d_comp=0.03, C_d_reb=0.03,
                 C_d_open_abs1=0.04, C_d_open_abs2=0.04,
                 A_fixed_comp1_mm2=1.0, A_fixed_comp2_mm2=0.5,
                 A_fixed_reb1_mm2=0.5)
    print(f"start objective={best:.3f} p={p}")
    for rnd in range(1, rounds + 1):
        improved = False
        for key in BOUNDS:
            lo, hi = BOUNDS[key]
            for sign in (+1, -1):
                q = _params_copy(p)
                q[key] = min(hi, max(lo, p[key] + sign * steps[key]))
                if abs(q[key] - p[key]) < 1e-12:
                    continue
                val = objective(q, n_radial, n_theta)
                print(f"  round {rnd} {key}{sign:+d} -> {q[key]:.4f}: "
                      f"{val:.3f}")
                if val + 1e-6 < best:
                    p, best, improved = q, val, True
        for k in steps:
            steps[k] *= 0.5
        print(f"round {rnd}: objective={best:.3f} p={p}")
        if not improved:
            break
    return p, best


def validate(p: dict, n_radial: int, n_theta: int):
    cid = calibration_id(p, n_radial, n_theta)
    out = dict(schema_version=CALIBRATION_SCHEMA_VERSION,
               calibration_id=cid, model_version=opt.MODEL_VERSION,
               dataset_id=DATASET_ID, n_radial=int(n_radial),
               n_theta=int(n_theta), train_speeds=list(TRAIN_SPEEDS),
               validation_speeds=list(VALID_SPEEDS),
               params=p, train={}, validation={}, all={})
    for label, speeds in (("train", TRAIN_SPEEDS),
                          ("validation", VALID_SPEEDS)):
        rows, m = evaluate(p, n_radial, n_theta, speeds)
        out[label] = m
        out[label + "_rows"] = rows
    rows, m = evaluate(p, n_radial, n_theta,
                       tuple(sorted(TRAIN_SPEEDS + VALID_SPEEDS)), cold=True)
    out["all"] = m
    out["all_rows"] = rows
    out["all_cold_start"] = True
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fit", action="store_true")
    ap.add_argument("--validate", action="store_true")
    ap.add_argument("--params", default="")
    ap.add_argument("--n-radial", type=int, default=10)
    ap.add_argument("--n-theta", type=int, default=8)
    ap.add_argument("--rounds", type=int, default=3)
    ap.add_argument("--out", default=str(ROOT / "paper_analysis" / "validation"))
    ap.add_argument("--validation-out", default="",
                    help="validation.json 输出路径（默认 <out>/validation.json）")
    args = ap.parse_args()
    outdir = Path(args.out)
    outdir.mkdir(parents=True, exist_ok=True)

    if args.fit:
        t0 = time.time()
        p, best = fit(args.n_radial, args.n_theta, args.rounds)
        print(f"fit done in {time.time()-t0:.1f}s objective={best:.3f}")
    elif args.params:
        p = json.loads(Path(args.params).read_text(encoding="utf-8"))
        p = p.get("params", p)
    else:
        p = _params_copy(DEFAULT_PARAMS)

    result = validate(p, args.n_radial, args.n_theta)
    path = outdir / "calibration.json"
    path.write_text(json.dumps(result, ensure_ascii=False, indent=2),
                    encoding="utf-8")
    vpath = (Path(args.validation_out) if args.validation_out
             else outdir / "validation.json")
    def _cases(metrics):
        return {k: v for k, v in metrics.items()
                if k not in ("_overall", "_rows")}

    validation = dict(
        schema_version=result["schema_version"],
        calibration_id=result["calibration_id"],
        model_version=result["model_version"],
        dataset_id=result["dataset_id"],
        n_radial=result["n_radial"], n_theta=result["n_theta"],
        train_speeds=result["train_speeds"],
        validation_speeds=result["validation_speeds"],
        params=result["params"],
        train=result["train"]["_overall"],
        validation=result["validation"]["_overall"],
        all=result["all"]["_overall"],
        train_cases=_cases(result["train"]),
        validation_cases=_cases(result["validation"]),
        all_cases=_cases(result["all"]),
    )
    vpath.write_text(json.dumps(validation, ensure_ascii=False, indent=2),
                     encoding="utf-8")
    print(json.dumps(dict(params=p,
                          train=result["train"]["_overall"],
                          validation=result["validation"]["_overall"],
                          all=result["all"]["_overall"]),
                     ensure_ascii=False, indent=2))
    print("written", path)
    print("written", vpath)


if __name__ == "__main__":
    main()

