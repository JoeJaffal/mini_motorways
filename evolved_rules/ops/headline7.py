"""gp-7 test headline (plan 2.3), run once on 2026-11-19 after the test completed.

  PYTHONPATH=. python evolved_rules/ops/headline7.py OUT.json

Reads the per-map validation and test games from the committed CSVs in evolved_rules/final/gp7/games/ (one row
per seed: C* and the other challengers played from the frozen commit 6b80889, L and hand from gp6-final f7bf5f5),
calls stats7.decide_headline(val, val_L, test_c, test_L) and adds the descriptive test stats and the headline vs
hand. It also recomputes the plan 2.4 gp-7 vs cma-7 validation secondary (paired_t_two_sided, Holm over 2), which
was first added to final/gp7/headline7.json in a second step with the same stats7 functions.

On 2026-11-19 the script read the run folders of the two worktrees directly. The CSVs hold the trips of those same
games (committed with the write-up, 6543540e). Rerun from the CSVs (2026-12-04, numpy 2.5.4, scipy 1.18.1), every
count, mean, SD, t and decision equals final/gp7/headline7.json exactly; p-values and BCa bounds agree to about 1e-15
relative (last-digit floating-point differences between library builds). BCa uses the fixed seed stats7.BOOT_SEED.
"""
import csv, json, statistics, sys
from pathlib import Path
from evolved_rules.stats7 import (decide_headline, paired_diffs, paired_t_one_sided, paired_t_two_sided, bca_interval,
                                  wilcoxon_one_sided, holm)
GAMES = Path(__file__).resolve().parents[1] / "final" / "gp7" / "games"
def games(csv_name, label, rng):
    out = {}
    with open(GAMES / csv_name, newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            out[int(row["seed"])] = float(row[f"{label}_trips"])
    return {s: v for s, v in out.items() if s in rng}
VAL, TEST = range(1550,1750), range(6100,7000)
VCSV, TCSV = "validation_1550-1749.csv", "test_6100-6999.csv"
val = {c: games(VCSV, c, VAL) for c in ("x0star","cma7_final","gp7_final")}
val_L = games(VCSV, "L", VAL)
tc = games(TCSV, "gp7_final", TEST); tL = games(TCSV, "L", TEST); th = games(TCSV, "hand", TEST)
print("counts", {k: len(v) for k, v in val.items()}, len(val_L), len(tc), len(tL), len(th))
r = decide_headline(val, val_L, tc, tL)
# secondary, descriptive: vs hand on test
seeds = list(TEST)
dh = paired_diffs(tc, th, seeds)
r["secondary_vs_hand_test"] = {**paired_t_one_sided(dh), "bca90": list(bca_interval(dh, 0.90)),
    "wilcoxon_p_one_sided": wilcoxon_one_sided(dh), "mean_hand": statistics.fmean(th[s] for s in seeds)}
xs = sorted(tc[s] for s in seeds)
r["test_c_descriptive"] = {"median": statistics.median(xs), "min": xs[0], "max": xs[-1], "sd": statistics.stdev(xs),
    "median_L": statistics.median(tL[s] for s in seeds), "max_L": max(tL[s] for s in seeds),
    "wins_vs_L": sum(tc[s] > tL[s] for s in seeds), "ties_vs_L": sum(tc[s] == tL[s] for s in seeds)}
# plan 2.4 secondary (descriptive, Holm over 2): gp-7 final vs cma-7 final on validation, two-sided
vs = list(VAL)
dv = paired_diffs(val["gp7_final"], val["cma7_final"], vs)
p_hand = r["secondary_vs_hand_test"]["p"]
g = paired_t_two_sided(dv)
r["secondary"] = {"gp7_vs_cma7_validation": {**g, "bca95": list(bca_interval(dv, 0.95)),
    "gp7_wins": sum(val["gp7_final"][s] > val["cma7_final"][s] for s in vs),
    "note": "gp7_final = cma-7 gen-53 mean; cma7_final = gen-73 mean; ledgers 16,976 vs 22,128 charged games (23% apart)"},
    "headline_vs_hand_test_p_one_sided": p_hand,
    "holm": holm({"headline_vs_hand": p_hand, "gp7_vs_cma7": g["p"]})}
json.dump(r, open(sys.argv[1], "w"), indent=1, default=float)
print(json.dumps(r, indent=1, default=float))
