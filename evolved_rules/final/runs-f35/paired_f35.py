"""Paired comparisons for the f35 reruns (evolved_rules/final/runs-f35/).

Pairs runs by scenario seed; reports means, medians, paired mean difference,
bootstrap 95% CI (10,000 resamples, seed 12345), paired t, Wilcoxon and wins/losses.
Run from the repository root:  python evolved_rules/final/runs-f35/paired_f35.py
"""
import json
import sys
from pathlib import Path

import numpy as np
from scipy import stats

HERE = Path(__file__).resolve().parent


def games(*names):
    out = {}
    for name in names:
        for line in (HERE / name / "games.jsonl").read_text().splitlines():
            g = json.loads(line)
            out[int(g.get("scenario_seed", g.get("seed")))] = float(g["trips"])
    return out


def ppo(mode):
    out = {}
    for f in sorted((HERE / "ppo-9000-stream").glob(f"ppo-{mode}-stream-*.json")):
        for g in json.loads(f.read_text())["results"]:
            out[int(g["scenario_seed"])] = float(g["trips"])
    return out


RUNS = {
    "C* keyed 9000": lambda: games("cstar-9000-keyed"),
    "C* stream 9000": lambda: games("cstar-9000-stream-a", "cstar-9000-stream-b"),
    "PPO sampled stream 9000": lambda: ppo("sampled"),
    "PPO deterministic stream 9000": lambda: ppo("deterministic"),
    "gp3 keyed 9000": lambda: games("gp3final-9000-keyed"),
    "C* keyed 7000": lambda: games("cstar-7000-keyed"),
    "gp3 keyed 7000": lambda: games("gp3-7000-keyed-a", "gp3-7000-keyed-b"),
    "CMA keyed 7000": lambda: games("cma-7000-keyed"),
    "separated keyed 7000": lambda: games("separated-7000-keyed"),
    "hand keyed 7000": lambda: games("hand-7000-keyed"),
}
PAIRS = [
    ("C* stream 9000", "PPO sampled stream 9000"),
    ("C* stream 9000", "PPO deterministic stream 9000"),
    ("C* keyed 9000", "gp3 keyed 9000"),
    ("C* keyed 7000", "gp3 keyed 7000"),
    ("C* keyed 7000", "CMA keyed 7000"),
    ("C* keyed 7000", "separated keyed 7000"),
    ("C* keyed 7000", "hand keyed 7000"),
    ("CMA keyed 7000", "gp3 keyed 7000"),
]


def main():
    data = {k: f() for k, f in RUNS.items()}
    rows = {"runs": {}, "pairs": {}}
    print("| Run | n | Mean | Median |\n| --- | ---: | ---: | ---: |")
    for k, v in data.items():
        a = np.array(list(v.values()))
        rows["runs"][k] = {"n": int(a.size), "mean": round(float(a.mean()), 2), "median": float(np.median(a))}
        print(f"| {k} | {a.size} | {a.mean():.1f} | {np.median(a):.1f} |")
    print("\n| Comparison | n | Mean diff | Bootstrap 95% CI | Paired t p | Wilcoxon p | Better/worse/ties |")
    print("| --- | ---: | ---: | --- | ---: | ---: | --- |")
    rng = np.random.default_rng(12345)
    for x, y in PAIRS:
        seeds = sorted(set(data[x]) & set(data[y]))
        d = np.array([data[x][s] - data[y][s] for s in seeds])
        boot = d[rng.integers(0, d.size, size=(10000, d.size))].mean(axis=1)
        lo, hi = np.percentile(boot, [2.5, 97.5])
        t_p = stats.ttest_1samp(d, 0).pvalue
        w_p = stats.wilcoxon(d).pvalue if np.any(d != 0) else 1.0
        b, w, t = int((d > 0).sum()), int((d < 0).sum()), int((d == 0).sum())
        rows["pairs"][f"{x} - {y}"] = {"n": int(d.size), "mean_diff": round(float(d.mean()), 2),
                                       "boot_ci": [round(float(lo), 1), round(float(hi), 1)],
                                       "t_p": float(t_p), "wilcoxon_p": float(w_p), "better_worse_ties": [b, w, t]}
        print(f"| {x} - {y} | {d.size} | {d.mean():+.1f} | [{lo:+.1f}, {hi:+.1f}] | {t_p:.2g} | {w_p:.2g} | {b}/{w}/{t} |")
    (HERE / "paired_f35.json").write_text(json.dumps(rows, indent=1) + "\n", encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
