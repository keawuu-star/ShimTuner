"""Experiment: add radial-channel resistance to the piston pressure force.

Compares ``dp_effective`` against ``pressure_plus_channel`` on the four
small-diameter ReStackor reference curves, scanning Cd so neither model is
penalised by the other's calibrated Cd.

Outputs a compact markdown table to stdout; diagnostic only.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "FlowSolver"))

from FlowSolver.restackor_small_reference import (  # noqa: E402
    compare_reference, geometry_calibration, load_reference,
)

VEL = [0.1, 0.2, 0.4, 0.6, 1.0]
CASES = [
    ("A", "compression", "capture_compression"),
    ("A", "rebound", "capture_rebound"),
    ("B", "compression", "capture_B_compression"),
    ("B", "rebound", "capture_B_rebound"),
    ("C", "compression", "capture_C_compression"),
    ("C", "rebound", "capture_C_rebound"),
    ("D", "compression", "capture_D_compression"),
    ("D", "rebound", "capture_D_rebound"),
]
MODELS = ["dp_effective", "pressure_plus_channel", "pressure_plus_viscous"]
CDS = [0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0]


def main() -> int:
    base = ROOT / "paper_analysis" / "small_reference"
    print("geom dir model best_cd MAPE% RMSE_N")
    for geom, direction, folder in CASES:
        ref = load_reference(base / folder / "stack.out")
        profile = geometry_calibration(geom)
        for model in MODELS:
            best = None
            for cd in CDS:
                cmp = compare_reference(
                    ref, VEL, geometry=geom, direction=direction,
                    c_d=cd, load_scale=profile["load_scale"],
                    n_radial=12, n_theta=12, force_model=model)
                if cmp.mape_pct is None:
                    continue
                row = (cmp.mape_pct, cd, cmp.rmse_N)
                if best is None or row < best:
                    best = row
            if best is None:
                print(geom, direction, model, "no-data")
                continue
            print(f"{geom} {direction:11s} {model:22s} "
                  f"{best[1]:.2f} {best[0]:.2f} {best[2]:.1f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
