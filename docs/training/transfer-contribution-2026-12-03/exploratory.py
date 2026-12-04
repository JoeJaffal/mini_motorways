"""Exploratory checks (NOT preregistered), run after the null verdicts were known.

    python exploratory.py      # writes measurements/exploratory.json

1. Does each frozen game policy actually discriminate between routes under the adapter? (number of distinct
   priority values at the first decision of each map; a constant scorer leaves every choice to the tie rule)
2. Effective linear weights of B7 and cma-7 on the protocol features, as for C*.
3. C* with the distance-gain feature (shop_unassigned) rescaled by 0.1 and 0.01: is the result driven by the
   coefficient the game learned or by the unit the adapter chose for that feature?
4. C*'s final_ad percentile among permutation draws that put the largest standardized weight on
   shop_unassigned, versus the other permutation draws.
"""
import json
from concurrent.futures import ProcessPoolExecutor

import numpy as np

from analyze import archive_metrics, percentile
from variants import ARCHIVE, FEATURES, HERE, LAYOUTS, LinearScorer, VariantAdapter, run_variant

ROOT = ARCHIVE.parents[2]
POLICIES = {"gp3": "evolved_rules/final/gp3_final.txt", "b7": "evolved_rules/final/gp7/challengers/gp7_final.txt",
            "cma7": "evolved_rules/final/gp7/challengers/cma7_final.txt",
            "cstar": "evolved_rules/final/gp8/challengers/cstar.txt"}
EFF = json.loads((HERE / "measurements" / "cstar-effective-weights.json").read_text())


def policy(name):
    from evolved_rules.gp import TreePolicy
    return TreePolicy((ROOT / POLICIES[name]).read_text())


def first_decision_spread(name):
    """Distinct priority values over the candidate routes at the first decision of each map."""
    import os
    from common import BENCH, CompetitionEnv, config
    p, out = policy(name), {}
    for layout in LAYOUTS:
        os.chdir(BENCH)
        env = CompetitionEnv(config(layout))
        env.reset()
        adapter = VariantAdapter("cstar")
        _, rows = adapter.candidates(env._mg, (len(env._mg.edge_list) - len(env._mg.road_edges)) // 2 + 1)
        scores = [round(p.priority(f), 12) for _, f, *_ in rows]
        out[layout] = dict(candidates=len(scores), distinct_scores=len(set(scores)))
    return name, out


def weights_of(name):
    p = policy(name)
    neutral = VariantAdapter("cstar").neutral
    base = dict(neutral, is_attach=1)
    p0 = p.priority(base)
    w = {}
    for k in FEATURES:
        g = dict(base)
        if k == "coverage":
            g["shop_demand"] = g["shop_houses"] = 1.0
        else:
            g[k] = 1.0
        w[k] = p.priority(g) - p0
    return name, dict(weights=w, standardized={k: w[k] * EFF["scales"][k] for k in FEATURES})


def rescaled(args):
    layout, factor = args
    w = dict(EFF["weights"], shop_unassigned=EFF["weights"]["shop_unassigned"] * factor)
    r = run_variant(layout, VariantAdapter(LinearScorer(w)))
    return layout, factor, dict(final_ad=r["ad"], first_access=r["first_access"],
                                unserved_area=r["unserved_area"], cost=float(r["cost"]))


def main():
    out = {}
    with ProcessPoolExecutor(8) as pool:
        out["first_decision_spread"] = dict(pool.map(first_decision_spread, POLICIES))
        out["effective_weights"] = dict(pool.map(weights_of, ["cstar", "b7", "cma7", "gp3"]))
        jobs = [(layout, f) for layout in LAYOUTS for f in (0.1, 0.01)]
        out["cstar_rescaled_distance_gain"] = {}
        for layout, f, m in pool.map(rescaled, jobs):
            out["cstar_rescaled_distance_gain"].setdefault(layout, {})[str(f)] = m
    out["perm_split_final_ad"] = {}
    s = EFF["scales"]
    for layout in LAYOUTS:
        rows = [json.loads(line) for line in
                (HERE / "measurements" / "null" / f"perm-{layout}.jsonl").read_text().splitlines()]
        dom = [r for r in rows if max(r["weights"], key=lambda k: abs(r["weights"][k] * s[k])) == "shop_unassigned"]
        rest = [r for r in rows if r not in dom]
        c = archive_metrics("cstar", layout)["final_ad"]
        fad = lambda rs: [np.inf if r["final_ad"] is None else r["final_ad"] for r in rs]  # noqa: E731
        out["perm_split_final_ad"][layout] = dict(dominant_on_distance_gain=len(dom),
                                                  cstar_pct_among_them=percentile(c, fad(dom)),
                                                  cstar_pct_among_others=percentile(c, fad(rest)))
    (HERE / "measurements" / "exploratory.json").write_text(json.dumps(out, indent=1) + "\n")
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
