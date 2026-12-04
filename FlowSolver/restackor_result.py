"""ReSTACKOR-oriented result schema and CSV export.

The internal solvers use SI units and Python dataclasses.  This module is the
thin adapter that turns one ``FlowResult`` into the standard result fields
described in ``RESTACKOR_SHIM_DAMPING_MODEL.md`` §10.  It deliberately does
not try to invent values the current solver cannot provide (chamber dynamics,
cavitation, clicker closed/wide-open sweeps); those fields are left empty or
marked with their current approximation.

Quick use::

    from restackor_result import from_flow_result, write_csv
    row = from_flow_result(res, case_id="abs1_comp_closed",
                           direction="compression", shaft_speed=0.4,
                           converged=True, iterations=11,
                           model_version="flow-fsi-v1.5")
    write_csv([row], "result.csv")
"""

from __future__ import annotations

import csv
import io
import math
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable

RESULT_SCHEMA_VERSION = "restackor-result-v1"


# Canonical column order, SI units, from RESTACKOR_SHIM_DAMPING_MODEL.md §10.1.
STANDARD_COLUMNS = (
    "case_id",
    "stroke_direction",
    "shaft_speed",              # m/s
    "pressure_drop",            # Pa
    "damping_force",            # N
    "damping_coefficient",      # N·s/m
    "stack_force",              # N
    "port_edge_lift",           # m
    "area_closed",              # m² (None = not modelled)
    "area_current",             # m²
    "area_wide_open",           # m² (None = not modelled)
    "volume_flow",              # m³/s
    "pressure_compression",     # Pa (boundary pressure, not chamber dynamics)
    "pressure_rebound",         # Pa
    "pressure_reservoir",       # Pa
    "liquid_fraction",          # 1.0 unless a cavitation model is enabled
    "converged",
    "iterations",
    # Provenance fields requested by §10.
    "model_version",
    "schema_version",
    "calibration_id",
    "input_hash",
    "mesh_level",
    "cavitating",
    "extrapolated",
)

# Columns whose values may legitimately be unknown in the current solver.
_OPTIONAL_COLUMNS = {"area_closed", "area_wide_open"}


def _finite(value):
    """Convert numpy scalars / None / non-finite values to JSON/CSV-safe."""
    if value is None:
        return None
    try:
        f = float(value)
    except (TypeError, ValueError):
        return value
    if not math.isfinite(f):
        return None
    return f


@dataclass
class ResultPoint:
    """One solver point in the ReSTACKOR-compatible result schema."""

    case_id: str
    stroke_direction: str
    shaft_speed: float
    pressure_drop: float
    damping_force: float
    damping_coefficient: float
    stack_force: float
    port_edge_lift: float
    area_closed: float | None
    area_current: float
    area_wide_open: float | None
    volume_flow: float
    pressure_compression: float
    pressure_rebound: float
    pressure_reservoir: float
    liquid_fraction: float
    converged: bool
    iterations: int
    model_version: str = ""
    schema_version: str = RESULT_SCHEMA_VERSION
    calibration_id: str = ""
    input_hash: str = ""
    mesh_level: str = ""
    cavitating: bool = False
    extrapolated: bool = False

    def as_dict(self) -> dict:
        return asdict(self)


def from_flow_result(
    res,
    *,
    case_id: str,
    direction: str,
    shaft_speed: float,
    converged: bool = True,
    iterations: int = 0,
    model_version: str = "",
    schema_version: str = RESULT_SCHEMA_VERSION,
    calibration_id: str = "",
    input_hash: str = "",
    mesh_level: str = "",
    cavitating: bool | None = None,
    extrapolated: bool = False,
) -> ResultPoint:
    """Build one standard row from a ``channel_flow.FlowResult``.

    ``area_current`` is the solver's effective flow area.  When branch
    areas are available, ``area_closed`` is the fixed branch only and
    ``area_wide_open`` is fixed + needle + clicker; otherwise both stay None.  Pressures are the solver boundary pressures:
    for compression ``p_up`` is reported as compression pressure and ``p_back``
    as rebound pressure; for rebound the roles are reversed.  This is a
    documentation convention, not a chamber-dynamics model.
    """
    direction = str(direction).lower()
    if direction not in ("compression", "rebound"):
        raise ValueError("direction must be 'compression' or 'rebound'")

    if cavitating is None:
        cavitating = any("空化" in str(w) for w in getattr(res, "warnings", ()))
    v = float(shaft_speed)
    f = float(res.F_shaft_N if res.F_shaft_N else res.F_damper)
    coeff = f / v if v > 0 else 0.0

    if direction == "compression":
        p_comp = float(getattr(res, "p_compression_Pa", res.p_up))
        p_reb = float(getattr(res, "p_rebound_Pa", res.p_back))
    else:
        p_comp = float(getattr(res, "p_compression_Pa", res.p_back))
        p_reb = float(getattr(res, "p_rebound_Pa", res.p_up))

    # P2 branch split: fixed/clicker/needle areas are available when the
    # caller uses the branch-aware PistonSpec.  Closed = fixed branch only;
    # wide-open = all parallel branches.  Older results without the fields
    # keep the historical ``None`` (not modelled) value.
    a_fixed = float(getattr(res, "A_fixed_m2", 0.0) or 0.0)
    a_needle = float(getattr(res, "A_needle_m2", 0.0) or 0.0)
    a_clicker = float(getattr(res, "A_clicker_m2", 0.0) or 0.0)
    area_closed = a_fixed if (a_fixed or a_needle or a_clicker) else None
    area_wide_open = (a_fixed + a_needle + a_clicker
                      if (a_fixed or a_needle or a_clicker) else None)

    return ResultPoint(
        case_id=str(case_id),
        stroke_direction=direction,
        shaft_speed=v,
        pressure_drop=float(res.dp_total),
        damping_force=f,
        damping_coefficient=coeff,
        stack_force=float(res.F_stack_N),
        port_edge_lift=float(getattr(res, "h_port", 0.0)),
        area_closed=area_closed,
        area_current=float(res.A_flow_m2),
        area_wide_open=area_wide_open,
        volume_flow=float(getattr(res, "Q_total_m3s", res.Q_m3s)),
        pressure_compression=p_comp,
        pressure_rebound=p_reb,
        pressure_reservoir=float(getattr(res, "p_back", 0.0)),
        liquid_fraction=0.0 if cavitating else 1.0,
        converged=bool(converged),
        iterations=int(iterations),
        model_version=str(model_version),
        schema_version=str(schema_version),
        calibration_id=str(calibration_id),
        input_hash=str(input_hash),
        mesh_level=str(mesh_level),
        cavitating=bool(cavitating),
        extrapolated=bool(extrapolated),
    )


def _row_for_csv(row) -> dict:
    d = row.as_dict() if hasattr(row, "as_dict") else dict(row)
    out = {}
    for key in STANDARD_COLUMNS:
        raw = d.get(key)
        if isinstance(raw, bool):
            out[key] = "true" if raw else "false"
            continue
        value = _finite(raw)
        if value is None:
            out[key] = ""
        elif isinstance(value, float):
            # 12 significant digits keeps SI values compact without changing
            # comparisons at the usual engineering resolution.
            out[key] = f"{value:.12g}"
        else:
            out[key] = value
    return out


def rows_to_csv(rows: Iterable) -> str:
    """Serialize rows to CSV text with the canonical header."""
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=STANDARD_COLUMNS, lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow(_row_for_csv(row))
    return buf.getvalue()


def write_csv(rows: Iterable, path: str | Path) -> Path:
    """Write rows to a UTF-8 CSV file and return the resolved path."""
    p = Path(path)
    p.write_text(rows_to_csv(rows), encoding="utf-8", newline="")
    return p


def parse_csv(path: str | Path) -> list[dict]:
    """Read a standard result CSV back (useful for calibration reports/tests)."""
    with Path(path).open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def validate_row(row) -> list[str]:
    """Return a list of human-readable problems; empty means valid enough."""
    d = row.as_dict() if hasattr(row, "as_dict") else dict(row)
    problems = []
    if not d.get("case_id"):
        problems.append("case_id 为空")
    if d.get("stroke_direction") not in ("compression", "rebound"):
        problems.append("stroke_direction 必须是 compression/rebound")
    for key in ("shaft_speed", "volume_flow", "area_current"):
        value = d.get(key)
        if value is None or not isinstance(value, (int, float)):
            problems.append(f"{key} 缺失或非数值")
        elif value < 0:
            problems.append(f"{key} 为负")
    if not isinstance(d.get("converged"), bool):
        problems.append("converged 必须是布尔值")
    return problems


__all__ = [
    "RESULT_SCHEMA_VERSION",
    "STANDARD_COLUMNS",
    "ResultPoint",
    "from_flow_result",
    "rows_to_csv",
    "write_csv",
    "parse_csv",
    "validate_row",
]
