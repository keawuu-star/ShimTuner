"""Plot corrected small-valve geometry mapping (A-D)."""
import sys
from pathlib import Path

import matplotlib.pyplot as plt

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "FlowSolver"))
from restackor_small_reference import (  # noqa: E402
    compare_reference, load_reference, reference_force,
)

VEL = [0.1, 0.2, 0.4, 0.6, 1.0]
CASES = [
    ("A", "capture", 0.75, "compression"),
    ("A", "capture", 0.75, "rebound"),
    ("B", "capture_B", 0.70, "compression"),
    ("B", "capture_B", 0.70, "rebound"),
    ("C", "capture_C", 0.50, "compression"),
    ("C", "capture_C", 0.50, "rebound"),
    ("D", "capture_D", 0.70, "compression"),
    ("D", "capture_D", 0.70, "rebound"),
]
fig, axes = plt.subplots(4, 2, figsize=(10.5, 13.5), dpi=140)
for ax, (geom, sub, cd, direction) in zip(axes.ravel(), CASES):
    ref = load_reference(
        f"paper_analysis/small_reference/{sub}_{direction}/stack.out")
    cmp = compare_reference(ref, VEL, c_d=cd, geometry=geom,
                            direction=direction)
    xs = [p["v_mps"] for p in cmp.points]
    ys = [p["F_N"] for p in cmp.points]
    refs = [reference_force(ref, x) for x in xs]
    ax.plot(xs, refs, "o-", label="ReStackor", lw=1.5)
    ax.plot(xs, ys, "s--", label=f"FlowSolver Cd={cd:.2f}", lw=1.2)
    ax.set_title(f"{geom} {direction}: MAPE {cmp.mape_pct:.1f}%", fontsize=10)
    ax.grid(alpha=0.25)
    ax.set_xlabel("v [m/s]")
    ax.set_ylabel("F [N]")
    ax.legend(fontsize=7)
fig.suptitle("Small-valve mapping after w.port correction "
             "(per-geometry Cd; A calibration)", fontsize=11)
fig.tight_layout(rect=(0, 0, 1, 0.97))
out = Path("paper_analysis/validation/small_reference_mapping.png")
fig.savefig(out, facecolor="white")
print("saved", out)
