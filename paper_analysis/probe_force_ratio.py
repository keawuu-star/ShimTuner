import sys

sys.path.insert(0, "FlowSolver")

cases = [
    ("A", "capture"),
    ("B", "capture_B"),
    ("C", "capture_C"),
    ("D", "capture_D"),
]
for name, sub in cases:
    path = f"paper_analysis/small_reference/{sub}_compression/stack.out"
    lines = open(path, encoding="utf-8", errors="replace").read().splitlines()
    starts = [i for i, line in enumerate(lines) if line.strip().startswith("Uwhl")]
    start = starts[-1]
    rows = []
    for line in lines[start + 1:]:
        parts = line.split()
        if len(parts) < 7:
            continue
        try:
            rows.append([float(x) for x in parts])
        except ValueError:
            continue
    print(name)
    for row in rows:
        u, _, _, _, fstack, fshaft, pressure = row[:7]
        if u in (0.1, 0.2, 0.4, 0.6, 1.0):
            print(f"  u={u:.2f} Fstack={fstack:.1f} Fshaft={fshaft:.1f} ratio={100*fstack/fshaft:.1f}% p={pressure/1000:.2f}MPa")
