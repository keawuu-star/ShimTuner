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


def small_case(direction: str = "compression") -> RestackorCase:
    # ReStackor demo limit: shim OD < 10 mm, valve <= 11 mm.
    # Geometry is a deliberately simple, physically consistent small valve:
    # 10 mm body, 4 mm shaft, four ports, 6 mm face shim, 6 mm clamp/nut.
    return RestackorCase(
        name=f"small-{direction}",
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
        clamp_diameter_mm=6.0,
        clamp_thickness_mm=0.50,
        nut_diameter_mm=6.0,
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
    for direction in ("compression", "rebound"):
        case = small_case(direction)
        points = run_case(case, allow_demo_result=True,
                          capture_dir=out_dir / f"capture_{direction}")
        path = write_points_csv(points, out_dir / f"restackor_{direction}.csv")
        print(direction, len(points), path)
        print(json.dumps([
            {"u": p.u_wheel_mps, "Fshaft": p.shaft_force_N,
             "Fstack": p.stack_force_N, "p": p.pressure_Pa}
            for p in points[:5]
        ], indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
