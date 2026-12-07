"""Reusable small-diameter ReStackor reference + FlowSolver comparison.

The reference data is produced by ``paper_analysis/small_reference_probe.py``
from a ReStackor demo/trial run (small valve only).  This module never invokes
ReStackor in tests; it consumes the saved ``stack.out`` text.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

try:
    from .channel_flow import FluidSpec, PistonSpec
    from .coupling import IterationSpec, fv_curve
    from .physics_models import PhysicsModelSpec
    from .restackor_adapter import RestackorPoint, parse_stack_out
except ImportError:  # direct execution / test sys.path insertion
    import sys
    from pathlib import Path as _Path
    sys.path.insert(0, str(_Path(__file__).resolve().parent))
    from channel_flow import FluidSpec, PistonSpec
    from coupling import IterationSpec, fv_curve
    from physics_models import PhysicsModelSpec
    from restackor_adapter import RestackorPoint, parse_stack_out


@dataclass(frozen=True)
class SmallReferenceComparison:
    reference: list[RestackorPoint]
    points: list[dict]
    mape_pct: float | None
    rmse_N: float | None


def load_reference(path: str | Path) -> list[RestackorPoint]:
    text = Path(path).read_text(encoding="utf-8", errors="ignore")
    points = parse_stack_out(text)
    if not points:
        raise ValueError(f"no Uwhl/Fshaft table in {path}")
    return points


def reference_force(points: list[RestackorPoint], v_mps: float,
                    tol: float = 0.011) -> float | None:
    """Nearest Fshaft at shaft velocity ``v_mps`` (stack.out prints 2 dp)."""
    best = None
    for p in points:
        if p.shaft_force_N is None:
            continue
        d = abs(p.u_wheel_mps - v_mps)
        if d <= tol and (best is None or d < best[0]):
            best = (d, p.shaft_force_N)
    return None if best is None else best[1]


def small_valve_piston(deck_mm: float = 0.002) -> PistonSpec:
    # ReStackor: Dvalve=10, Drod=4, N=4, r.port=1.5, d.port=2.5,
    # w.port=3 at the outer edge.  FlowSolver's port_width is the arc length
    # at the centre radius, hence 3*2.75/4.
    return PistonSpec(
        d_piston_mm=10.0, d_rod_mm=4.0, n_ports=4,
        port_width_mm=3.0 * 2.75 / 4.0, port_radial_mm=2.5,
        port_radius_mm=2.75, seat_radius_mm=2.1,
        deck_height_mm=deck_mm, shim_outer_mm=4.9,
    )


def small_valve_layers() -> list[tuple[float, float, float]]:
    # FlowSolver order: first shim on the piston; ReStackor is face->clamp.
    return [(4.0, 9.8, 0.15), (4.0, 9.0, 0.15),
            (4.0, 8.0, 0.15), (4.0, 7.0, 0.15),
            (4.0, 6.0, 0.20)]


def small_valve_b_piston(deck_mm: float = 0.002) -> PistonSpec:
    # Independent validation geometry B: 6 ports, clamp 4.2 mm.
    return PistonSpec(
        d_piston_mm=10.0, d_rod_mm=4.0, n_ports=6,
        port_width_mm=2.0 * 2.5 / 3.6, port_radial_mm=2.2,
        port_radius_mm=2.5, seat_radius_mm=2.1,
        deck_height_mm=deck_mm, shim_outer_mm=4.75,
    )


def small_valve_b_layers() -> list[tuple[float, float, float]]:
    return [(4.0, 9.5, 0.20), (4.0, 8.5, 0.20),
            (4.0, 7.5, 0.20), (4.0, 6.5, 0.20),
            (4.0, 5.5, 0.25)]


def small_valve_c_piston(deck_mm: float = 0.002) -> PistonSpec:
    return PistonSpec(
        d_piston_mm=10.0, d_rod_mm=4.0, n_ports=3,
        port_width_mm=1.5 * 2.8 / 3.8, port_radial_mm=2.0,
        port_radius_mm=2.8, seat_radius_mm=2.1,
        deck_height_mm=deck_mm, shim_outer_mm=4.8,
    )


def small_valve_c_layers() -> list[tuple[float, float, float]]:
    return [(4.0, 9.6, 0.18), (4.0, 8.6, 0.18),
            (4.0, 7.6, 0.18), (4.0, 6.6, 0.18),
            (4.0, 5.6, 0.22)]


def small_valve_d_piston(deck_mm: float = 0.002) -> PistonSpec:
    # Independent geometry D: 5 ports, clamp 4.2 mm, 0.2 mm top shim.
    return PistonSpec(
        d_piston_mm=10.0, d_rod_mm=4.0, n_ports=5,
        port_width_mm=2.4 * 2.8 / 3.8, port_radial_mm=2.0,
        port_radius_mm=2.8, seat_radius_mm=2.1,
        deck_height_mm=deck_mm, shim_outer_mm=4.8,
    )


def small_valve_d_layers() -> list[tuple[float, float, float]]:
    return [(4.0, 9.6, 0.15), (4.0, 8.4, 0.15), (4.0, 7.2, 0.18),
            (4.0, 6.0, 0.18), (4.0, 4.8, 0.20)]


def compare_reference(reference: list[RestackorPoint],
                      velocities: list[float],
                      deck_mm: float = 0.002,
                      c_d: float = 0.75,
                      direction: str = "compression",
                      geometry: str = "A",
                      n_radial: int = 16,
                      n_theta: int = 12,
                      load_scale: float = 1.0,
                      load_model: str = "ports",
                      load_radial_power: float = 0.0,
                      flow_area_model: str = "min_normal",
                      entry_loss_k: float = 0.0) -> SmallReferenceComparison:
    """Compare calibrated small-valve FlowSolver against ReStackor.

    Defaults are the calibration on consistent geometry A (clamp 4.2 mm):
    Cd=0.75 and a 2 碌m initial deck.  Geometry B is an independent validation
    geometry and must not be used to tune these values.
    """
    spec = IterationSpec(
        n_radial=n_radial, n_theta=n_theta, grid=240, C_d=c_d,
                       load_scale=load_scale,
        physics=PhysicsModelSpec(
            load_model=load_model, flow_area_model=flow_area_model,
            load_radial_power=load_radial_power,
            entry_loss_k=entry_loss_k,
            force_model="dp_effective"))
    if geometry.upper() == "B":
        piston = small_valve_b_piston(deck_mm)
        layers = small_valve_b_layers()
    elif geometry.upper() == "C":
        piston = small_valve_c_piston(deck_mm)
        layers = small_valve_c_layers()
    elif geometry.upper() == "D":
        piston = small_valve_d_piston(deck_mm)
        layers = small_valve_d_layers()
    else:
        piston = small_valve_piston(deck_mm)
        layers = small_valve_layers()
    curve = fv_curve(velocities, piston,
                     FluidSpec(rho=850, cSt=32),
                     layers, spec, direction=direction)
    errs = []
    sq = []
    for pt in curve["points"]:
        ref = reference_force(reference, pt["v_mps"])
        if ref is None or ref <= 1.0:
            continue
        err = pt["F_N"] - ref
        errs.append(abs(err) / ref * 100.0)
        sq.append(err * err)
    n = len(errs)
    return SmallReferenceComparison(
        reference=reference,
        points=curve["points"],
        mape_pct=(sum(errs) / n) if n else None,
        rmse_N=((sum(sq) / n) ** 0.5) if n else None,
    )
