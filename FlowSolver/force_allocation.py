"""Force-allocation diagnostics: ReStackor Fstack vs FlowSolver F_stack.

ReStackor's ``stack.out`` reports two different quantities:

* ``Fstack`` -- the fluid force applied to the shim-stack face (kgf);
* ``Fshaft`` -- the resulting axial damper force (kgf).

FlowSolver likewise reports ``F_stack_N`` (force applied to the shim) and
``F_shaft_N`` (total damper force).  Their ratio is **not** a universal
constant: it depends on the pressurized port area and on the piston swept
area.  This module makes that difference explicit so the ratio is not
mistaken for a calibration target.

Run as a script for a compact Markdown table::

    python FlowSolver/force_allocation.py
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

try:  # package import (tests) and flat import (CLI) both work
    from .physics_models import PhysicsModelSpec
    from .restackor_small_reference import (
        compare_reference,
        geometry_calibration,
        load_reference,
        small_valve_b_piston,
        small_valve_c_piston,
        small_valve_d_piston,
        small_valve_piston,
    )
except ImportError:  # pragma: no cover - CLI execution from FlowSolver/
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from physics_models import PhysicsModelSpec
    from restackor_small_reference import (
        compare_reference,
        geometry_calibration,
        load_reference,
        small_valve_b_piston,
        small_valve_c_piston,
        small_valve_d_piston,
        small_valve_piston,
    )

_PISTONS = {
    "A": small_valve_piston,
    "B": small_valve_b_piston,
    "C": small_valve_c_piston,
    "D": small_valve_d_piston,
}


@dataclass
class ForceAllocationRow:
    geometry: str
    direction: str
    speed_mps: float
    shaft_ref_N: float
    stack_ref_N: float
    pressure_ref_MPa: float
    shaft_model_N: float
    stack_model_N: float
    dp_model_MPa: float
    stack_area_ref_mm2: float
    stack_area_model_mm2: float
    geometric_load_area_mm2: float
    load_scale: float
    stack_ratio_ref_pct: float
    stack_ratio_model_pct: float


def effective_stack_area_mm2(force_N: float, pressure_MPa: float) -> float:
    """Effective stack-face area implied by ``Fstack / pressure``."""
    if pressure_MPa <= 0:
        return 0.0
    return force_N / (pressure_MPa * 1e6) * 1e6


def rows_for_geometry(
    geometry: str,
    direction: str = "compression",
    speeds: Iterable[float] = (0.1, 0.2, 0.4, 0.6, 1.0),
) -> list[ForceAllocationRow]:
    """Compare ReStackor and FlowSolver force allocation for one geometry."""
    geometry = geometry.upper()
    if geometry not in _PISTONS:
        raise ValueError(f"unknown small-valve geometry: {geometry!r}")
    sub = (
        "capture_compression"
        if geometry == "A" and direction == "compression"
        else f"capture_{geometry}_{direction}"
    )
    ref_path = f"paper_analysis/small_reference/{sub}/stack.out"
    ref = load_reference(ref_path)
    calibration = geometry_calibration(geometry)
    model = compare_reference(
        ref, list(speeds), geometry=geometry, direction=direction
    )
    piston = _PISTONS[geometry]()
    spec = PhysicsModelSpec(
        load_model="ports",
        flow_area_model="paper_perimeter",
        force_model="paper_chambers",
    )
    geometric_area = spec.area_mm2(piston, direction)
    rows: list[ForceAllocationRow] = []
    for point in model.points:
        reference = min(ref, key=lambda item: abs(item.u_wheel_mps - point["v_mps"]))
        stack_area_ref = effective_stack_area_mm2(
            reference.stack_force_N, reference.pressure_Pa / 1e6
        )
        stack_area_model = effective_stack_area_mm2(
            point["F_stack_N"], point["dp_MPa"]
        )
        rows.append(
            ForceAllocationRow(
                geometry=geometry,
                direction=direction,
                speed_mps=point["v_mps"],
                shaft_ref_N=reference.shaft_force_N,
                stack_ref_N=reference.stack_force_N,
                pressure_ref_MPa=reference.pressure_Pa / 1e6,
                shaft_model_N=point["F_N"],
                stack_model_N=point["F_stack_N"],
                dp_model_MPa=point["dp_MPa"],
                stack_area_ref_mm2=stack_area_ref,
                stack_area_model_mm2=stack_area_model,
                geometric_load_area_mm2=geometric_area,
                load_scale=calibration["load_scale"],
                stack_ratio_ref_pct=100.0
                * reference.stack_force_N
                / reference.shaft_force_N,
                stack_ratio_model_pct=100.0
                * point["F_stack_N"]
                / point["F_N"],
            )
        )
    return rows


def summarize() -> list[dict[str, float | str]]:
    """Average force-allocation ratios and areas over all geometries."""
    summary: list[dict[str, float | str]] = []
    for geometry in "ABCD":
        rows = rows_for_geometry(geometry)
        summary.append(
            {
                "geometry": geometry,
                "ratio_ref_pct": sum(r.stack_ratio_ref_pct for r in rows) / len(rows),
                "ratio_model_pct": sum(r.stack_ratio_model_pct for r in rows) / len(rows),
                "area_ref_mm2": sum(r.stack_area_ref_mm2 for r in rows) / len(rows),
                "area_model_mm2": sum(r.stack_area_model_mm2 for r in rows) / len(rows),
                "geometric_area_mm2": rows[0].geometric_load_area_mm2,
                "load_scale": rows[0].load_scale,
            }
        )
    return summary


def format_markdown(rows: list[ForceAllocationRow]) -> str:
    lines = [
        "| 几何 | 方向 | v (m/s) | Fstack/Fshaft 参考 | Fstack/Fshaft 模型 | "
        "有效面积参考 (mm²) | 有效面积模型 (mm²) | 几何承压面积 (mm²) |",
        "|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    for row in rows:
        lines.append(
            f"| {row.geometry} | {row.direction} | {row.speed_mps:.2f} | "
            f"{row.stack_ratio_ref_pct:.2f}% | {row.stack_ratio_model_pct:.2f}% | "
            f"{row.stack_area_ref_mm2:.2f} | {row.stack_area_model_mm2:.2f} | "
            f"{row.geometric_load_area_mm2:.2f} |"
        )
    return "\n".join(lines)


def main() -> None:
    rows = []
    for geometry in "ABCD":
        rows.extend(rows_for_geometry(geometry))
    print(format_markdown(rows))
    print("\n## 汇总")
    print("| 几何 | 参考比例 | 模型比例 | 参考有效面积 | 模型有效面积 | 0.5×几何面积 |")
    print("|---|---:|---:|---:|---:|---:|")
    for item in summarize():
        print(
            f"| {item['geometry']} | {item['ratio_ref_pct']:.2f}% | "
            f"{item['ratio_model_pct']:.2f}% | {item['area_ref_mm2']:.2f} | "
            f"{item['area_model_mm2']:.2f} | {0.5 * item['geometric_area_mm2']:.2f} |"
        )


if __name__ == "__main__":
    main()
