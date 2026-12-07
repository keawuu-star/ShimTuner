"""Generate an independent small-valve geometry D in ReStackor demo mode."""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

WORK = Path(r"C:\ReStackor\Work_Dir")
EXE = Path(r"C:\ReStackor\Code\restackor.exe")
OUT = Path(r"D:\Desktop\shim stacker\paper_analysis\small_reference")

TEMPLATE = '''"GEOM: Intl, Drod, Dvalve, Wseat, Vspec"
1.2345,4.000000,10.000000,0.100000,"{vspec}"
"PORT: Rport, Dport, Wport, Nport, Hdeck, Dleak, Dthrt, Nthrt, Dbleed, MAXclks"
1.800000,2.000000,2.400000,5,0.500000,"0",0.000000,0,0.000100,30
"C:/ReStackor/Work_Dir/Needles/clkdat.in"
"HSC_CONFIGURATION: hscid, zpre, xkhsc, Offset, cfstk, xLsat, dToil"
0,0,0,0,1,-.015,0
"SETTINGS: Nclick, Toil, xLcav, xKstock, xKcstm"
0,-1,1,-1
"STACK: Fmax, Uwheel, Did, Tbleed"
20.000000,1.000000,4.000000,0
"STACK CONFIGURATION:"
1,9.600000,0.150000
2,8.400000,0.150000
3,7.200000,0.180000
4,6.000000,0.180000
5,4.800000,0.200000
6,4.200000,0.500000
7,4.200000,0.500000
8,"-1",-1
9,"-1",-1
10,"-1",-1
11,"-1",-1
12,"-1",-1
13,"-1",-1
14,"-1",-1
15,"-1",-1
16,"-1",-1
17,"-1",-1
18,"-1",-1
19,"-1",-1
20,"-1",-1
'''


def run(vspec: str, folder: str) -> int:
    backup = {}
    for name in ("Stack.in", "restackor.csv", "stack.out"):
        p = WORK / name
        if p.exists():
            backup[name] = p.read_bytes()
    try:
        (WORK / "Stack.in").write_text(TEMPLATE.format(vspec=vspec), encoding="utf-8")
        for name in ("restackor.csv", "stack.out"):
            (WORK / name).unlink(missing_ok=True)
        proc = subprocess.run([str(EXE)], cwd=WORK, capture_output=True,
                              text=True, timeout=120)
        target = OUT / folder
        target.mkdir(parents=True, exist_ok=True)
        for name in ("Stack.in", "restackor.csv", "stack.out"):
            src = WORK / name
            if src.exists():
                shutil.copy2(src, target / name)
        print(folder, "exit", proc.returncode)
        return proc.returncode
    finally:
        for name, data in backup.items():
            (WORK / name).write_bytes(data)


if __name__ == "__main__":
    raise SystemExit(run("MVc ", "capture_D_compression") or
                     run("MVr ", "capture_D_rebound"))
