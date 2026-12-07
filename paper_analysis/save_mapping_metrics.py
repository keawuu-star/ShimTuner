import json
import sys

sys.path.insert(0, "FlowSolver")
from restackor_small_reference import compare_reference, load_reference

VEL = [0.1, 0.2, 0.4, 0.6, 1.0]
SUB = {"A": "capture", "B": "capture_B", "C": "capture_C", "D": "capture_D"}
out = {}
for g, sub in SUB.items():
    out[g] = {}
    for direction in ("compression", "rebound"):
        ref = load_reference(
            f"paper_analysis/small_reference/{sub}_{direction}/stack.out")
        for cd in (0.70, 0.75):
            cmp = compare_reference(ref, VEL, c_d=cd, geometry=g)
            out[g][f"{direction}_{cd:.2f}"] = round(cmp.mape_pct, 2)
    print(g, out[g])
with open("paper_analysis/validation/small_reference_mapping.json", "w",
          encoding="utf-8") as fh:
    json.dump(out, fh, ensure_ascii=False, indent=1)
