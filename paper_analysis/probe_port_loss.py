import math
import sys

sys.path.insert(0, "FlowSolver")
from restackor_small_reference import (  # noqa: E402
    small_valve_b_piston, small_valve_c_piston, small_valve_d_piston,
    small_valve_piston,
)

rho = 850.0
g = 9.80665


def read_table(path):
    lines = open(path, encoding="utf-8", errors="replace").read().splitlines()
    start = next(i for i, line in enumerate(lines) if line.strip().startswith("Uwhl"))
    rows = []
    for line in lines[start + 1:]:
        parts = line.split()
        if len(parts) < 7:
            continue
        try:
            rows.append([float(x) for x in parts])
        except ValueError:
            continue
    return rows


cases = [
    ("A", small_valve_piston(), "capture"),
    ("B", small_valve_b_piston(), "capture_B"),
    ("C", small_valve_c_piston(), "capture_C"),
    ("D", small_valve_d_piston(), "capture_D"),
]
for name, p, sub in cases:
    a_eff = p.area_effective_m2()
    a_port = (p.n_ports * p.port_width_mm * 1e-3
              * p.port_radial_mm * 1e-3)
    rows = read_table(f"paper_analysis/small_reference/{sub}_compression/stack.out")
    print(name, "Aeff", a_eff * 1e6, "Aport", a_port * 1e6)
    for row in rows:
        u, _, _, _, fstack, fshaft, pressure = row[:7]
        if u < 0.1:
            continue
        p_pa = pressure * 1e3
        dp_port = p_pa - (fstack * g) / a_eff
        q = a_eff * u
        dyn = 0.5 * rho * (q / a_port) ** 2
        print(f"  u={u:.2f} p={p_pa/1e6:.2f} dp_port={dp_port/1e6:.2f} K={dp_port/dyn:.2f}")
