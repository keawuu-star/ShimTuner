"""Capture the raw stack.out for the small case (diagnostic)."""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from paper_analysis.small_reference_probe import small_case

WORK = Path(r"C:\ReStackor\Work_Dir")
EXE = Path(r"C:\ReStackor\Code\restackor.exe")
OUT = Path(__file__).resolve().parent / "small_reference"
OUT.mkdir(exist_ok=True)


def main() -> int:
    case = small_case("compression")
    backup = {}
    for name in ("Stack.in", "restackor.csv", "stack.out"):
        p = WORK / name
        if p.exists():
            backup[name] = p.read_bytes()
    try:
        (WORK / "Stack.in").write_text(case.build_stack_in(), encoding="utf-8")
        for name in ("restackor.csv", "stack.out"):
            (WORK / name).unlink(missing_ok=True)
        proc = subprocess.run([str(EXE)], cwd=WORK, capture_output=True,
                              text=True, timeout=120)
        raw = (WORK / "stack.out").read_text(encoding="utf-8", errors="ignore")
        (OUT / "raw_small_compression.out").write_text(raw, encoding="utf-8")
        text = (WORK / "restackor.csv").read_text(encoding="utf-8", errors="ignore")
        (OUT / "raw_small_compression.csv").write_text(text, encoding="utf-8")
        print("exit", proc.returncode)
        print("--- stack.out around table ---")
        lines = raw.splitlines()
        for i, line in enumerate(lines):
            if "Uwhl" in line and "Uwo" in line:
                for j in range(i, min(i + 12, len(lines))):
                    print(lines[j])
                break
        print("--- csv head ---")
        for line in text.splitlines()[:6]:
            print(line)
    finally:
        for name, data in backup.items():
            (WORK / name).write_bytes(data)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
