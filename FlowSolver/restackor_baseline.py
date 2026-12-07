"""Run ReStackor and parse its output (baseline harness).

The adapter in :mod:`FlowSolver.restackor_adapter` only builds/parses text.
This module is the execution layer used for external baseline runs:

    python -m FlowSolver.restackor_baseline --check
    python -m FlowSolver.restackor_baseline --demo

It copies the ReStackor license into an isolated work directory, writes
``Stack.in``, invokes ``restackor.exe`` and parses ``restackor.csv`` /
``stack.out``.  The demo license intentionally rejects full-size paper
geometry; that condition is reported as :class:`ReStackorUnavailable` instead
of silently producing a scaled/incorrect baseline.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

from .restackor_adapter import (
    RestackorCase,
    RestackorPoint,
    demo_sample_case,
    parse_restackor_csv,
    parse_stack_out,
)

DEFAULT_EXE = Path(r"C:\ReStackor\Code\restackor.exe")
DEFAULT_LICENSE = Path(r"C:\ReStackor\Work_Dir\restackor.lic")
DEFAULT_WORK_DIR = Path(r"C:\ReStackor\Work_Dir")


class ReStackorUnavailable(RuntimeError):
    """ReStackor is missing, unlicensed, or rejected the case."""


def license_info(license_path: Path = DEFAULT_LICENSE) -> dict:
    """Return a small, JSON-serialisable license status record."""
    path = Path(license_path)
    if not path.exists():
        return {"present": False, "demo": None, "path": str(path)}
    text = path.read_text(encoding="utf-8", errors="ignore")
    return {
        "present": True,
        "demo": text.lstrip().lower().startswith("demo"),
        "path": str(path),
        "header": text.splitlines()[0].strip() if text.splitlines() else "",
    }


def run_case(
    case: RestackorCase,
    *,
    exe: Path = DEFAULT_EXE,
    license_path: Path = DEFAULT_LICENSE,
    work_dir: Path = DEFAULT_WORK_DIR,
    timeout_s: float = 120.0,
    allow_demo_result: bool = False,
    capture_dir: Path | None = None,
) -> list[RestackorPoint]:
    """Run one ReStackor case.

    ReStackor reads ``C:\\ReStackor\\Work_Dir\\Stack.in`` regardless of the
    process cwd (the manual documents that fixed path), so the case is written
    to that directory and the previous Stack.in/outputs are restored in
    ``finally``.
    """
    exe = Path(exe)
    work = Path(work_dir)
    if not exe.exists():
        raise ReStackorUnavailable(f"ReStackor executable not found: {exe}")
    if not work.exists():
        raise ReStackorUnavailable(f"ReStackor work dir not found: {work}")

    backup: dict[str, bytes] = {}
    for name in ("Stack.in", "restackor.csv", "stack.out"):
        path = work / name
        if path.exists():
            backup[name] = path.read_bytes()
    try:
        (work / "Stack.in").write_text(case.build_stack_in(), encoding="utf-8")
        for stale in ("restackor.csv", "stack.out"):
            (work / stale).unlink(missing_ok=True)
        try:
            proc = subprocess.run(
                [str(exe)],
                cwd=work,
                capture_output=True,
                text=True,
                timeout=timeout_s,
            )
        except subprocess.TimeoutExpired as exc:
            raise ReStackorUnavailable(f"ReStackor timed out after {timeout_s}s") from exc

        output_csv = work / "restackor.csv"
        output_txt = work / "stack.out"
        stdout = (proc.stdout or "") + "\n" + (proc.stderr or "")
        points: list[RestackorPoint] = []
        # ``stack.out`` is authoritative for the shaft/wheel velocity: the CSV
        # column labelled Fstack is the wheel displacement, not Uwhl.  Prefer
        # the final F-v table from stack.out, then fall back to the CSV.
        if output_txt.exists():
            points = parse_stack_out(
                output_txt.read_text(encoding="utf-8", errors="ignore"))
        if not points and output_csv.exists():
            points = parse_restackor_csv(
                output_csv.read_text(encoding="utf-8", errors="ignore"))
        if not points:
            raise ReStackorUnavailable(
                "ReStackor produced no usable restackor.csv/stack.out. "
                f"exit={proc.returncode}; output={stdout.strip()[:1200]}"
            )
        if license_info(license_path).get("demo") and not allow_demo_result:
            # Demo is only trustworthy for its own <=10 mm samples.  Callers
            # must not treat this as a paper-geometry baseline.
            raise ReStackorUnavailable(
                "ReStackor demo license ran the case, but demo results are not a "
                "full-geometry baseline; restore a pro/trial license before calibration."
            )
        if capture_dir is not None:
            capture = Path(capture_dir)
            capture.mkdir(parents=True, exist_ok=True)
            for name in ("Stack.in", "restackor.csv", "stack.out"):
                src = work / name
                if src.exists():
                    (capture / name).write_bytes(src.read_bytes())
        return points
    finally:
        for name, data in backup.items():
            (work / name).write_bytes(data)


def _points_to_json(points: list[RestackorPoint]) -> list[dict]:
    return [
        {
            "u_wheel_mps": p.u_wheel_mps,
            "shaft_force_N": p.shaft_force_N,
            "stack_force_N": p.stack_force_N,
            "pressure_Pa": p.pressure_Pa,
        }
        for p in points
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run a ReStackor baseline case")
    parser.add_argument("--check", action="store_true", help="print license/exe status")
    parser.add_argument("--demo", action="store_true", help="run the bundled demo sample")
    parser.add_argument("--json", action="store_true", help="JSON output")
    args = parser.parse_args(argv)

    if args.check:
        payload = {"license": license_info(), "executable": str(DEFAULT_EXE), "exists": DEFAULT_EXE.exists()}
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0
    if args.demo:
        try:
            points = run_case(demo_sample_case(), allow_demo_result=True)
        except ReStackorUnavailable as exc:
            print(f"UNAVAILABLE: {exc}", file=sys.stderr)
            return 2
        payload = {"points": _points_to_json(points), "count": len(points)}
        if args.json:
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            print(f"demo points: {len(points)}")
            for p in points:
                print(f"  u={p.u_wheel_mps:.4f} m/s  Fshaft={p.shaft_force_N:.2f} N  p={p.pressure_Pa/1e6:.4f} MPa")
        return 0
    parser.print_help()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
