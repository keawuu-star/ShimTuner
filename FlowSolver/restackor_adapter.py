"""ReStackor Stack.in / restackor.csv adapter.

This module is deliberately a thin, dependency-free bridge between the
FlowSolver case description and the ReStackor executable.  It does not run
ReStackor itself; it generates the exact text input ReStackor expects and
parses the CSV/stack.out output back into SI units.

ReStackor's input format is described in ``ReStackor/User_Manual``.  The
adapter records the two easy-to-miss rules from the manual:

* the last two STACK CONFIGURATION rows are the clamp washer and nut,
  not shims;
* the final ``-1,-1,-1`` row terminates the stack listing.

Keeping these rules in code avoids the silent "stack force = 0" failures
seen when a stack was written as shims only.
"""
from __future__ import annotations

import csv
import io
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

KG_FORCE_TO_N = 9.80665
KPA_TO_PA = 1000.0
LITRE_PER_MIN_TO_M3_S = 1.0e-3 / 60.0


def _num(value: float) -> str:
    return f"{float(value):.6f}"


@dataclass
class RestackorCase:
    """A single ReStackor valve case.

    Lengths are millimetres, forces kgf, velocities m/s, oil temperature °C.
    ``shims`` are the active shim stack in ReStackor order: shim #1 is the
    face shim on the valve face (the tip side), and later entries move
    inward toward the clamp.  The final two entries written to ``Stack.in``
    are the clamp washer and nut, not shims.
    """

    name: str
    d_rod_mm: float
    d_valve_mm: float
    w_seat_mm: float
    r_port_mm: float
    d_port_mm: float
    w_port_mm: float
    n_port: int
    h_deck_mm: float
    did_mm: float
    shims: list[tuple[float, float]]
    clamp_diameter_mm: float
    clamp_thickness_mm: float
    nut_diameter_mm: float
    nut_thickness_mm: float
    d_leak_mm: float = 0.0
    d_thrt_mm: float = 0.0
    n_thrt: int = 0
    d_bleed_mm: float = 0.0
    max_clicks: int = 30
    clicks: int = 0
    oil_temp_C: float = 40.0
    f_stack_max_kgf: float = 200.0
    u_wheel_mps: float = 0.4
    valve_spec: str = "MVc"
    needle_file: str = "C:/ReStackor/Work_Dir/Needles/clkdat.in"

    def __post_init__(self) -> None:
        if len(self.shims) > 48:
            raise ValueError("ReStackor supports at most 48 shims + clamp/nut")
        for d, t in self.shims:
            if d <= self.did_mm:
                raise ValueError(f"shim OD {d} must exceed shim ID {self.did_mm}")
            if t <= 0:
                raise ValueError("shim thickness must be positive")
        if self.clamp_diameter_mm <= self.did_mm:
            raise ValueError("clamp washer OD must exceed shim ID")
        if self.nut_diameter_mm <= 0:
            raise ValueError("nut OD must be positive")
        if self.n_port < 1 or self.n_port > 20:
            raise ValueError("n_port outside ReStackor's practical range")
        if self.u_wheel_mps <= 0:
            raise ValueError("u_wheel_mps must be positive")
        if self.f_stack_max_kgf <= 0:
            raise ValueError("f_stack_max_kgf must be positive")
        self.flow_port_geometry()

    def shims_clamp_outward(self) -> list[tuple[float, float]]:
        """Return shims in FlowSolver layer order (first shim on the piston).

        ReStackor lists shim #1 on the valve face (tip) and moves toward the
        clamp; FlowSolver's ``layers[0]`` is the clamp-side/piston shim.  The
        two orders are therefore reversed.
        """
        return list(reversed(self.shims))

    def flow_port_geometry(self) -> dict[str, float | int]:
        """Map ReStackor port dimensions to FlowSolver's centreline geometry.

        ReStackor uses the port inner radius ``r.port`` and radial seat length
        ``d.port``; FlowSolver stores the centre radius and radial width.  The
        port width ``w.port`` is measured at the **outside** edge, while
        FlowSolver's ``port_width_mm`` is an arc length at the centre radius.
        The conversion assumes straight radial port sides.
        """
        outer = float(self.r_port_mm) + float(self.d_port_mm)
        if outer <= 0:
            raise ValueError("r_port + d_port must be positive")
        if outer * 2.0 > float(self.d_valve_mm) + 1e-9:
            raise ValueError(
                "r_port + d_port exceeds half of Dvalve; ReStackor rejects this geometry"
            )
        circumference = 2.0 * math.pi * outer
        if float(self.n_port) * float(self.w_port_mm) > circumference + 1e-9:
            raise ValueError(
                "Nport * w_port exceeds the outer port circumference"
            )
        centre = 0.5 * (float(self.r_port_mm) + outer)
        return {
            "port_inner_radius_mm": float(self.r_port_mm),
            "port_outer_radius_mm": outer,
            "port_center_radius_mm": centre,
            "port_radial_mm": float(self.d_port_mm),
            "port_width_outer_mm": float(self.w_port_mm),
            "port_width_center_mm": float(self.w_port_mm) * centre / outer,
            "n_ports": int(self.n_port),
            "deck_height_mm": float(self.h_deck_mm),
        }

    def build_stack_in(self) -> str:
        """Return the exact ASCII text for ``C:/ReStackor/Work_Dir/Stack.in``."""
        self.__post_init__()
        lines = [
            '"GEOM: Intl, Drod, Dvalve, Wseat, Vspec"',
            f"1.2345,{_num(self.d_rod_mm)},{_num(self.d_valve_mm)},"
            f'{_num(self.w_seat_mm)},"{self.valve_spec} "',
            '"PORT: Rport, Dport, Wport, Nport, Hdeck, Dleak, Dthrt, '
            'Nthrt, Dbleed, MAXclks"',
            f"{_num(self.r_port_mm)},{_num(self.d_port_mm)},"
            f"{_num(self.w_port_mm)},{self.n_port},{_num(self.h_deck_mm)},"
            f'"0",{_num(self.d_thrt_mm)},{self.n_thrt},'
            f"{_num(self.d_bleed_mm)},{self.max_clicks}",
            f'"{self.needle_file}"',
            '"HSC_CONFIGURATION: hscid, zpre, xkhsc, Offset, cfstk, xLsat, dToil"',
            "0,0,0,0,1,-.015,0",
            '"SETTINGS: Nclick, Toil, xLcav, xKstock, xKcstm"',
            f"{self.clicks},-1,1,-1",
            '"STACK: Fmax, Uwheel, Did, Tbleed"',
            f"{_num(self.f_stack_max_kgf)},{_num(self.u_wheel_mps)},"
            f"{_num(self.did_mm)},0",
            '"STACK CONFIGURATION:"',
        ]
        for index, (diameter, thickness) in enumerate(self.shims, start=1):
            lines.append(f"{index},{_num(diameter)},{_num(thickness)}")
        next_index = len(self.shims) + 1
        # Manual: the final two entries are the clamp washer and nut.
        lines.append(
            f"{next_index},{_num(self.clamp_diameter_mm)},"
            f"{_num(self.clamp_thickness_mm)}"
        )
        lines.append(
            f"{next_index + 1},{_num(self.nut_diameter_mm)},"
            f"{_num(self.nut_thickness_mm)}"
        )
        for index in range(next_index + 2, 51):
            lines.append(f'{index},"-1",-1')
        lines.append("-1,-1,-1")
        return "\n".join(lines) + "\n"

    def write_stack_in(self, path: str | Path) -> Path:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.build_stack_in(), encoding="ascii", newline="\n")
        return path

    def run_metadata(self) -> dict[str, float | int | str]:
        """Small JSON-serialisable description for manifests/reports."""
        return {
            "name": self.name,
            "d_rod_mm": self.d_rod_mm,
            "d_valve_mm": self.d_valve_mm,
            "r_port_mm": self.r_port_mm,
            "d_port_mm": self.d_port_mm,
            "w_port_mm": self.w_port_mm,
            "n_port": self.n_port,
            "h_deck_mm": self.h_deck_mm,
            "did_mm": self.did_mm,
            "shim_count": len(self.shims),
            "oil_temp_C": self.oil_temp_C,
            "u_wheel_mps": self.u_wheel_mps,
        }


@dataclass
class RestackorPoint:
    u_wheel_mps: float
    stack_force_N: float | None
    shaft_force_N: float | None
    pressure_Pa: float | None
    flow_m3_s: float | None
    lift_mm: float | None
    raw: dict[str, str] = field(default_factory=dict, repr=False)


def _float_or_none(text: str) -> float | None:
    text = text.strip()
    if not text or text.startswith("*"):
        return None
    try:
        return float(text)
    except ValueError:
        return None


def parse_restackor_csv(text: str) -> list[RestackorPoint]:
    """Parse ``restackor.csv`` into SI-unit points.

    ReStackor writes forces in kgf, pressure in kPa, Gv in L/min and lift in
    mm.  Cavitation / contact failures are written as ``***************`` and
    are returned as ``None`` instead of aborting the parse.
    """
    rows = [row for row in csv.reader(io.StringIO(text)) if row]
    if len(rows) < 4:
        return []
    points: list[RestackorPoint] = []
    for row in rows[3:]:
        if len(row) < 13:
            continue
        u = _float_or_none(row[0])
        if u is None:
            continue
        stack = _float_or_none(row[10])
        shaft = _float_or_none(row[11])
        press = _float_or_none(row[12])
        flow = _float_or_none(row[9])
        lift = _float_or_none(row[1])
        points.append(
            RestackorPoint(
                u_wheel_mps=u,
                stack_force_N=None if stack is None else stack * KG_FORCE_TO_N,
                shaft_force_N=None if shaft is None else shaft * KG_FORCE_TO_N,
                pressure_Pa=None if press is None else press * KPA_TO_PA,
                flow_m3_s=None if flow is None else flow * LITRE_PER_MIN_TO_M3_S,
                lift_mm=lift,
                raw={str(i): value.strip() for i, value in enumerate(row)},
            )
        )
    return points


def parse_stack_out(text: str) -> list[RestackorPoint]:
    """Parse the human-readable ``stack.out`` F-v table as a fallback.

    ReStackor can print more than one table when it reruns the force balance
    (the first table is an intermediate result).  Only the final table after
    the last ``Uwhl`` header is returned; its first column is the shaft/wheel
    velocity in m/s, not the wheel displacement used in ``restackor.csv``.
    """
    blocks: list[list[RestackorPoint]] = []
    current: list[RestackorPoint] | None = None
    for line in text.splitlines():
        if "Uwhl" in line and "Uwo" in line:
            current = []
            blocks.append(current)
            continue
        if current is None:
            continue
        parts = line.split()
        if len(parts) != 7:
            continue
        try:
            u, _uwo, _uclsd, gv, stack, shaft, press = (float(p) for p in parts)
        except ValueError:
            continue
        current.append(
            RestackorPoint(
                u_wheel_mps=u,
                stack_force_N=stack * KG_FORCE_TO_N,
                shaft_force_N=shaft * KG_FORCE_TO_N,
                pressure_Pa=press * KPA_TO_PA,
                flow_m3_s=gv * LITRE_PER_MIN_TO_M3_S,
                lift_mm=None,
            )
        )
    return blocks[-1] if blocks else []


def demo_sample_case() -> RestackorCase:
    """The stock demo case shipped with ReStackor (used as adapter smoke test)."""
    return RestackorCase(
        name="restackor-demo-sample",
        d_rod_mm=2.5,
        d_valve_mm=11.0,
        w_seat_mm=0.1,
        r_port_mm=1.5,
        d_port_mm=3.4,
        w_port_mm=3.0,
        n_port=4,
        h_deck_mm=1.5,
        did_mm=1.0,
        shims=[(10.0, 0.1), (9.0, 0.1), (7.0, 0.1), (5.0, 0.1),
              (4.0, 0.5), (10.0, 0.5)],
        clamp_diameter_mm=10.0,
        clamp_thickness_mm=0.5,
        nut_diameter_mm=10.0,
        nut_thickness_mm=0.5,
        d_bleed_mm=1.0,
        clicks=10,
        f_stack_max_kgf=6.6,
        u_wheel_mps=3.0,
    )


def write_points_csv(points: Iterable[RestackorPoint], path: str | Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["u_wheel_mps", "F_shaft_N", "F_stack_N", "pressure_Pa",
                         "flow_m3_s", "lift_mm"])
        for point in points:
            writer.writerow([
                point.u_wheel_mps, point.shaft_force_N, point.stack_force_N,
                point.pressure_Pa, point.flow_m3_s, point.lift_mm,
            ])
    return path
