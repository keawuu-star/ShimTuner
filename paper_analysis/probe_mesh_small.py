import sys
import time

sys.path.insert(0, "FlowSolver")
from restackor_small_reference import compare_reference, load_reference  # noqa: E402

v = [0.1, 0.2, 0.4, 0.6, 1.0]
configs = [
    ("A", "capture", 0.75),
    ("B", "capture_B", 0.70),
    ("C", "capture_C", 0.50),
    ("D", "capture_D", 0.70),
]
for name, sub, cd in configs:
    ref = load_reference(
        f"paper_analysis/small_reference/{sub}_compression/stack.out")
    print(name)
    for nr, nt in ((8, 6), (12, 8), (16, 12), (24, 12)):
        t0 = time.perf_counter()
        cmp = compare_reference(ref, v, c_d=cd, geometry=name,
                                n_radial=nr, n_theta=nt)
        dt = time.perf_counter() - t0
        print(f"  {nr}x{nt}: MAPE={cmp.mape_pct:.2f}% time={dt:.2f}s")
