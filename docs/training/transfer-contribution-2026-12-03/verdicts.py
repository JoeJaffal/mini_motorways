"""Offline check of the preregistered C3 (H3) verdicts: does game training add signal beyond the route adapter?

    python docs/training/transfer-contribution-2026-12-03/verdicts.py

Needs only numpy and the committed files: protocol.json, measurements/null/*.jsonl, measurements/summary.json,
measurements/cstar-effective-weights.json, measurements/tie-last-*.json and the archived C* and HS-MC
trajectories in ../harare-adapted-gp-2026-12-02/measurements (checked against that archive's manifest.json).
It does not import common.py or variants.py and does not need ZHENG_ROOT or the benchmark clones.

It (1) checks the archived inputs against the archive's sha256 manifest, (2) checks every null draw's weights
against the protocol's RNG rule, (3) recomputes C*'s percentile, the null median and 5th-95th range, the
disconnected count and the share of draws beating HS-MC on final_ad for every map, metric and null, (4) applies
the protocol's decision rule, and (5) asserts that all of it equals measurements/summary.json. Exit code 0 if
everything matches, 1 otherwise.
"""
import hashlib
import json
import math
import sys
from pathlib import Path
from statistics import mean

import numpy as np

HERE = Path(__file__).resolve().parent
MEAS = HERE / "measurements"
ARCHIVE = HERE.parent / "harare-adapted-gp-2026-12-02"
PROTOCOL = json.loads((HERE / "protocol.json").read_text(encoding="utf-8"))
SUMMARY = json.loads((MEAS / "summary.json").read_text(encoding="utf-8"))
EFFECTIVE = json.loads((MEAS / "cstar-effective-weights.json").read_text(encoding="utf-8"))
MAPS, FEATURES = PROTOCOL["maps"], PROTOCOL["features"]
METRICS = list(PROTOCOL["metrics"])
NULLS = {"gauss": 0, "perm": 1}  # protocol "rng": n = 0 for gauss and 1 for perm
THRESHOLD, MIN_MAPS = 0.95, 3     # protocol "decision_rule": >= 0.95 under BOTH nulls on at least 3 of the 4 maps
FAILS = []
CHECKS = [0]


def check(label, ok, detail=""):
    CHECKS[0] += 1
    if not ok:
        FAILS.append(label)
        print(f"  FAIL  {label} {detail}")


def value(x):
    return math.inf if x is None else float(x)


def metrics_of(r):
    if "actions" in r:  # archive-format trajectory
        return dict(final_ad=value(r["ad"]), first_access=value(r["first_access"]),
                    unserved_area=float(sum(a["inaccessible"] for a in r["actions"])), cost=float(r["cost"]))
    return {m: value(r[m]) for m in METRICS}


def archived(method, layout, seeds):
    runs = []
    for s in seeds:
        rel = f"measurements/{method}-{layout}-{s}.json"
        data = (ARCHIVE / rel).read_bytes()
        check(f"manifest {rel}", hashlib.sha256(data).hexdigest() == MANIFEST.get(rel), "sha256 differs from manifest.json")
        runs.append(metrics_of(json.loads(data)))
    return {m: mean(r[m] for r in runs) for m in METRICS}


def protocol_weights(null, i):
    rng = np.random.default_rng([PROTOCOL["seed"], i, NULLS[null]])
    s = np.array([EFFECTIVE["scales"][k] for k in FEATURES])
    if null == "gauss":
        w = rng.standard_normal(len(FEATURES)) / s
    else:
        c = np.array([EFFECTIVE["weights"][k] for k in FEATURES])
        w = (c * s)[rng.permutation(len(FEATURES))] / s
    return w


def percentile(target, xs):
    return (sum(x > target for x in xs) + 0.5 * sum(x == target for x in xs)) / len(xs)


def quantile(xs, q):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(q * (len(xs) - 1) + 0.5))]


def same(a, b):
    return a == b or (isinstance(a, float) and isinstance(b, float) and math.isclose(a, b, rel_tol=1e-12, abs_tol=1e-12))


MANIFEST = {e["archived"]: e["sha256"] for e in json.loads((ARCHIVE / "manifest.json").read_text(encoding="utf-8"))}


def main():
    print("Inputs: archive manifest, null draws and their protocol weights")
    cstar = {L: archived("cstar", L, [0]) for L in MAPS}
    hs = {L: archived("hs", L, [0, 1, 2]) for L in MAPS}
    table = {}
    for null in NULLS:
        for L in MAPS:
            recs = [json.loads(x) for x in (MEAS / "null" / f"{null}-{L}.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
            check(f"{null}-{L} draw count", len(recs) == PROTOCOL["draws"], f"{len(recs)} != {PROTOCOL['draws']}")
            check(f"{null}-{L} draw order", [r["i"] for r in recs] == list(range(len(recs))))
            check(f"{null}-{L} labels", all(r["null"] == null and r["layout"] == L for r in recs))
            gap = max(float(np.max(np.abs(np.array([r["weights"][k] for k in FEATURES]) - protocol_weights(null, r["i"]))))
                      for r in recs)
            check(f"{null}-{L} weights follow the protocol RNG", gap < 1e-12, f"max gap {gap:.3g}")
            draws = [metrics_of(r) for r in recs]
            for m in METRICS:
                xs = [d[m] for d in draws]
                table.setdefault(m, {}).setdefault(L, {})[null] = dict(
                    cstar=cstar[L][m], percentile=percentile(cstar[L][m], xs), median=quantile(xs, .5),
                    p05=quantile(xs, .05), p95=quantile(xs, .95), disconnected=sum(math.isinf(x) for x in xs))
            table.setdefault("beats_hsmc_final_ad", {}).setdefault(L, {})[null] = \
                sum(d["final_ad"] < hs[L]["final_ad"] for d in draws) / len(draws)
    verdicts = {}
    for m in METRICS:
        maps = [L for L in MAPS if all(table[m][L][n]["percentile"] >= THRESHOLD for n in NULLS)]
        verdicts[m] = dict(maps_passing=maps, supported=len(maps) >= MIN_MAPS)

    print("Recomputed values vs measurements/summary.json")
    check("draws", SUMMARY["protocol_draws"] == PROTOCOL["draws"])
    check("decision rule text", SUMMARY["decision_rule"] == PROTOCOL["decision_rule"])
    for m in table:
        for L in MAPS:
            for null in NULLS:
                mine, rec = table[m][L][null], SUMMARY["null"][m][L][null]
                if isinstance(mine, dict):
                    for k in mine:
                        check(f"{m}/{L}/{null}/{k}", same(float(mine[k]), float(rec[k])), f"{mine[k]} vs {rec[k]}")
                else:
                    check(f"{m}/{L}/{null}", same(mine, rec), f"{mine} vs {rec}")
    check("verdicts", verdicts == SUMMARY["verdicts"], f"{verdicts} vs {SUMMARY['verdicts']}")
    for method in ("cstar", "simple"):
        for L in MAPS:
            last = metrics_of(json.loads((MEAS / f"tie-last-{method}-{L}.json").read_text(encoding="utf-8")))
            rec = SUMMARY["tie_test"][method][L]
            first = archived(method, L, [0])
            check(f"tie test {method}/{L}", all(same(first[m], float(rec["first"][m])) and same(last[m], float(rec["last"][m]))
                                                 for m in METRICS))

    print(f"\nC3 verdicts (rule: C* percentile >= {THRESHOLD} under both nulls on >= {MIN_MAPS} of {len(MAPS)} maps)")
    print(f"{'metric':14s} " + " ".join(f"{L[:12]:>15s}" for L in MAPS) + "  maps passing  verdict")
    for m in METRICS:
        cells = " ".join(f"{table[m][L]['gauss']['percentile']:6.3f}/{table[m][L]['perm']['percentile']:6.3f}"[:15].rjust(15) for L in MAPS)
        v = verdicts[m]
        print(f"{m:14s} {cells}  {len(v['maps_passing'])}/{len(MAPS)}           "
              f"{'SUPPORTED' if v['supported'] else 'NOT supported'}")
    print("(cells: C* percentile under gauss / perm; 1.0 = better than every draw)")
    print(f"\n{CHECKS[0]} checks run. "
          + ("ALL CHECKS PASS: recomputed verdicts match summary.json" if not FAILS else f"{len(FAILS)} CHECK(S) FAILED"))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
