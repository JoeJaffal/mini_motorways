"""Recompute the in-game paired comparisons from the committed per-game rows (offline, numpy + scipy only).

    python evolved_rules/final/recompute_paired.py

Pairs runs/<run>/games.jsonl by scenario_seed and recomputes, for each comparison A - B: the means, the paired
mean difference, a 95% BCa bootstrap CI (scipy.stats.bootstrap, 10,000 resamples, random_state 0), the paired-t
95% CI, the two-sided Wilcoxon signed-rank p and the better / worse / tied counts. The results are checked
against the committed records h2h_ppo_9000-9099.json (GP vs PPO, LA 9000-9099) and test_7000-7099.json (LA
7000-7099): means, mean differences and W/L/T must match exactly (to rounding), CI bounds within +/-0.2 (BCa
draws can differ between scipy versions) and p-values within 1% relative.
The -s2 runs repeat the four test policies on simulator 2026-11-08.7; they have no committed comparison record,
so they are printed for information and only their means are checked against each run's own summary.json.
Exit code 0 if every check passes, 1 otherwise.
"""
import json
import math
import sys
from pathlib import Path

import numpy as np
from scipy import stats

HERE = Path(__file__).resolve().parent
RUNS = HERE / "runs"
CI_TOL, P_RTOL, MEAN_TOL = 0.2, 0.01, 0.005
H2H = {"gp": "h2h-gp", "ppo_det": "h2h-ppo-deterministic", "ppo_sampled": "h2h-ppo-sampled"}
TEST = {"gp": "test-gp", "cma": "test-cma", "hand": "test-hand", "separated": "test-separated"}
TEST_S2 = {k: v + "-s2" for k, v in TEST.items()}
FAILS = []


def load(run):
    rows = [json.loads(line) for line in (RUNS / run / "games.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    games = {int(r["scenario_seed"]): float(r["trips"]) for r in rows}
    assert len(games) == len(rows), f"{run}: duplicate scenario seeds"
    return games


def paired(a, b, seeds):
    d = np.array([a[s] - b[s] for s in seeds])
    n = len(d)
    sd = d.std(ddof=1)
    boot = stats.bootstrap((d,), np.mean, n_resamples=10000, method="BCa", confidence_level=0.95, random_state=0)
    half = stats.t.ppf(0.975, n - 1) * sd / math.sqrt(n)
    return dict(n=n, mean_diff=float(d.mean()), sd_diff=float(sd),
                boot_ci=[float(boot.confidence_interval.low), float(boot.confidence_interval.high)],
                t_ci=[float(d.mean() - half), float(d.mean() + half)],
                wilcoxon_p=float(stats.wilcoxon(d).pvalue),
                better=int((d > 0).sum()), worse=int((d < 0).sum()), ties=int((d == 0).sum()))


def check(label, ok, detail):
    print(f"  {'PASS' if ok else 'FAIL'}  {label}: {detail}")
    if not ok:
        FAILS.append(label)


def block(title, runs, seeds, record=None):
    print(f"\n== {title} (seeds {seeds[0]}-{seeds[-1]}, n={len(seeds)})")
    games = {k: load(v) for k, v in runs.items()}
    for k, g in games.items():
        missing = [s for s in seeds if s not in g]
        check(f"{runs[k]} complete", not missing, f"{len(seeds) - len(missing)}/{len(seeds)} seeds")
        mean = float(np.mean([g[s] for s in seeds]))
        summ = json.loads((RUNS / runs[k] / "summary.json").read_text(encoding="utf-8"))["aggregate"]["trips"]
        summ = summ["mean"] if isinstance(summ, dict) else summ
        check(f"{runs[k]} mean vs its summary.json", abs(mean - summ) < MEAN_TOL, f"{mean:.2f} vs {summ:.2f}")
        if record:
            rec = record["runs"][k]["mean"]
            check(f"{k} mean vs record", abs(mean - rec) < MEAN_TOL, f"{mean:.2f} vs {rec:.2f}")
    pairs = list(record["comparisons"]) if record else [f"gp - {k}" for k in runs if k != "gp"] + ["separated - hand"]
    for name in pairs:
        a, b = (x.strip() for x in name.split(" - "))
        r = paired(games[a], games[b], seeds)
        print(f"  {name:18s} diff {r['mean_diff']:+7.2f}  BCa95 [{r['boot_ci'][0]:+.1f}, {r['boot_ci'][1]:+.1f}]  "
              f"t95 [{r['t_ci'][0]:+.1f}, {r['t_ci'][1]:+.1f}]  Wilcoxon p {r['wilcoxon_p']:.2g}  "
              f"W/L/T {r['better']}/{r['worse']}/{r['ties']}")
        if not record:
            continue
        c = record["comparisons"][name]
        check(f"{name} mean diff", abs(r["mean_diff"] - c["mean_diff"]) < MEAN_TOL, f"{r['mean_diff']:+.2f} vs {c['mean_diff']:+.2f}")
        check(f"{name} W/L/T", (r["better"], r["worse"], r["ties"]) == (c["better"], c["worse"], c["ties"]),
              f"{r['better']}/{r['worse']}/{r['ties']} vs {c['better']}/{c['worse']}/{c['ties']}")
        for key in ("boot_ci", "t_ci"):
            gap = max(abs(x - y) for x, y in zip(r[key], c[key]))
            check(f"{name} {key}", gap <= CI_TOL, f"max bound gap {gap:.3f} (tol {CI_TOL})")
        rel = abs(r["wilcoxon_p"] - c["wilcoxon_p"]) / c["wilcoxon_p"]
        check(f"{name} Wilcoxon p", rel <= P_RTOL, f"{r['wilcoxon_p']:.3g} vs {c['wilcoxon_p']:.3g}")


def main():
    block("GP vs PPO head-to-head, LA", H2H, list(range(9000, 9100)),
          json.loads((HERE / "h2h_ppo_9000-9099.json").read_text(encoding="utf-8")))
    block("One-time test, LA (simulator of 2026-11-07)", TEST, list(range(7000, 7100)),
          json.loads((HERE / "test_7000-7099.json").read_text(encoding="utf-8")))
    block("Same test policies rerun on simulator 2026-11-08.7 (-s2, information only)", TEST_S2, list(range(7000, 7100)))
    print(f"\n{'ALL CHECKS PASS' if not FAILS else f'{len(FAILS)} CHECK(S) FAILED: ' + ', '.join(FAILS)}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
