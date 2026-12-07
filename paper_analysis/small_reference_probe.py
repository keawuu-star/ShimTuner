"""Probe: run one small-diameter ReStackor case and dump its curve.

This is a diagnostic script; the reusable benchmark will be moved into
FlowSolver once the geometry mapping is validated.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from FlowSolver.restackor_adapter import RestackorCase, write_points_csv
from FlowSolver.restackor_baseline import run_case


def small_case(direction: str = "compression", variant: str = "A") -> RestackorCase:
    # ReStackor demo limit: shim OD < 10 mm, valve <= 11 mm.
    # Variant A: 10 mm body, 4 mm shaft, four ports, 6 mm face shim.
    # Variant B: same envelope, six ports and a softer/different shim stack;
    # independent validation geometry, not used for calibration.
    if variant.upper() == "C":
        return RestackorCase(
            name=f"small-C-{direction}",
            d_rod_mm=4.0,
            d_valve_mm=10.0,
            w_seat_mm=0.1,
            r_port_mm=1.8,
            d_port_mm=2.0,
            w_port_mm=1.5,
            n_port=3,
            h_deck_mm=0.4,
            did_mm=4.0,
            shims=[(9.6, 0.18), (8.6, 0.18), (7.6, 0.18),
                   (6.6, 0.18), (5.6, 0.22)],
            clamp_diameter_mm=4.2,
            clamp_thickness_mm=0.50,
            nut_diameter_mm=4.2,
            nut_thickness_mm=0.50,
            d_bleed_mm=0.0001,
            clicks=0,
            oil_temp_C=40.0,
            f_stack_max_kgf=20.0,
            u_wheel_mps=1.0,
            valve_spec="MVc" if direction == "compression" else "MVr",
        )
    if variant.upper() == "B":
        return RestackorCase(
            name=f"small-B-{direction}",
            d_rod_mm=4.0,
            d_valve_mm=10.0,
            w_seat_mm=0.1,
            r_port_mm=1.4,
            d_port_mm=2.2,
            w_port_mm=2.0,
            n_port=6,
            h_deck_mm=0.6,
            did_mm=4.0,
            shims=[(9.5, 0.20), (8.5, 0.20), (7.5, 0.20),
                   (6.5, 0.20), (5.5, 0.25)],
            clamp_diameter_mm=4.2,
            clamp_thickness_mm=0.50,
            nut_diameter_mm=4.2,
            nut_thickness_mm=0.50,
            d_bleed_mm=0.0001,
            clicks=0,
            oil_temp_C=40.0,
            f_stack_max_kgf=20.0,
            u_wheel_mps=1.0,
            valve_spec="MVc" if direction == "compression" else "MVr",
        )
    return RestackorCase(
        name=f"small-A-{direction}",
        d_rod_mm=4.0,
        d_valve_mm=10.0,
        w_seat_mm=0.1,
        r_port_mm=1.5,
        d_port_mm=2.5,
        w_port_mm=3.0,
        n_port=4,
        h_deck_mm=0.5,
        did_mm=4.0,
        shims=[(9.8, 0.15), (9.0, 0.15), (8.0, 0.15), (7.0, 0.15), (6.0, 0.20)],
        clamp_diameter_mm=4.2,
        clamp_thickness_mm=0.50,
        nut_diameter_mm=4.2,
        nut_thickness_mm=0.50,
        d_bleed_mm=0.0001,
        clicks=0,
        oil_temp_C=40.0,
        f_stack_max_kgf=20.0,
        u_wheel_mps=1.0,
        valve_spec="MVc" if direction == "compression" else "MVr",
    )


def main() -> int:
    out_dir = Path(__file__).resolve().parent / "small_reference"
    out_dir.mkdir(parents=True, exist_ok=True)
    for variant in ("A", "B"):
        for direction in ("compression", "rebound"):
            case = small_case(direction, variant)
            suffix = "" if variant == "A" else "_B"
            capture = (out_dir / f"capture_{direction}" if variant == "A"
                       else out_dir / f"capture_B_{direction}")
            points = run_case(case, allow_demo_result=True,
                              capture_dir=capture)
            path = write_points_csv(
                points, out_dir / f"restackor_{direction}{suffix}.csv")
            print(variant, direction, len(points), path)
            print(json.dumps([
                {"u": p.u_wheel_mps, "Fshaft": p.shaft_force_N,
                 "Fstack": p.stack_force_N, "p": p.pressure_Pa}
                for p in points[:5]
            ], indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
