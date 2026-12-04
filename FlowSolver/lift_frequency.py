"""Valve-lift natural-frequency screening for quasi-static FSI tables.

The transient loop uses a steady FSI table.  That is only defensible when the
first shim-stack mode is much faster than the excitation.  This module gives a
first-order check: stack mass from the shim geometry, secant stiffness from a
steady lift point, then f_n = sqrt(k/m)/(2*pi).

It is a screening tool, not a full lift ODE.  If f_n is orders of magnitude
above the excitation, a quasi-static table is a reasonable approximation; if
not, a lift state must be integrated.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path

STEEL_DENSITY_KG_M3 = 7850.0


@dataclass(frozen=True)
class LiftFrequencyResult:
    name: str
    mass_kg: float
    stiffness_N_m: float
    natural_hz: float
    excitation_hz: float
    ratio: float
    quasi_static_ok: bool

    def to_dict(self) -> dict:
        return {"name": self.name, "mass_kg": self.mass_kg,
                "stiffness_N_m": self.stiffness_N_m,
                "natural_hz": self.natural_hz,
                "excitation_hz": self.excitation_hz,
                "ratio": self.ratio,
                "quasi_static_ok": self.quasi_static_ok}


def shim_stack_mass_kg(layers_mm, r_in_mm, density_kg_m3=STEEL_DENSITY_KG_M3) -> float:
    """Mass of a stack of (outer_radius_mm, thickness_mm) rings."""
    r_in = r_in_mm / 1000.0
    volume = 0.0
    for r_out_mm, t_mm in layers_mm:
        r_out = r_out_mm / 1000.0
        volume += math.pi * (r_out ** 2 - r_in ** 2) * (t_mm / 1000.0)
    return density_kg_m3 * volume


def secant_stiffness_N_m(force_N, lift_um) -> float:
    if lift_um <= 0.0:
        raise ValueError("lift_um must be positive")
    return abs(force_N) / (lift_um * 1e-6)


def screen(name, layers_mm, r_in_mm, force_N, lift_um, excitation_hz,
           min_ratio=10.0) -> LiftFrequencyResult:
    m = shim_stack_mass_kg(layers_mm, r_in_mm)
    k = secant_stiffness_N_m(force_N, lift_um)
    fn = math.sqrt(k / m) / (2.0 * math.pi)
    return LiftFrequencyResult(name, m, k, fn, excitation_hz,
                               fn / excitation_hz, fn >= min_ratio * excitation_hz)


def main() -> None:
    import csv
    import paper_validation as pv

    root = Path(__file__).resolve().parent.parent
    rows = list(csv.DictReader(
        (root / "paper_analysis" / "validation" / "paper_calibrated.csv").open(
            encoding="utf-8-sig")))
    out = []
    for case in pv.CASES:
        rr = [r for r in rows if r["case"] == case and r["converged"] == "True"]
        if not rr:
            continue
        mid = min(rr, key=lambda r: abs(float(r["dp_MPa"]) - 0.4))
        layers = pv.CASES[case]["layers"]
        a_p = math.pi / 4 * pv.ABS[pv.CASES[case]["absorber"]]["D"] ** 2 * 1e-6
        force = float(mid["dp_MPa"]) * 1e6 * a_p
        rec = screen(case, layers, pv.CASES[case]["r_in"], force,
                     float(mid["h_port_um"]), 2.0)
        out.append(rec.to_dict())
        print(f"{case:20s} m={rec.mass_kg*1000:7.2f} g  "
              f"fn={rec.natural_hz:8.0f} Hz  ratio={rec.ratio:7.0f}  "
              f"quasi={rec.quasi_static_ok}")
    p = root / "paper_analysis" / "validation" / "lift_frequency.json"
    p.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(p)


if __name__ == "__main__":
    main()
