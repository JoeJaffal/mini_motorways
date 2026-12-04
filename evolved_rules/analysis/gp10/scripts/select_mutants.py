"""Judge redo, section 3 of gp10-notes/2026-11-30-judge-redo-plan.md, applied mechanically:
keep a mutant if it acts on >= 70% of ALL screened maps and its median divergence is <= minute 13 (8 min after the
edit); walk the kept mutants in seed order, taking at most 10 per tree, until 24 are taken; the 16 lowest seeds are
train mutants, the other 8 test mutants. Usage: select_mutants.py OUT.json SCREEN_DIR [SCREEN_DIR ...]"""
import json, statistics as st, sys
from pathlib import Path

out, dirs = Path(sys.argv[1]), [Path(d) for d in sys.argv[2:]]
index = {f"m{d['seed']}": d for d in json.load(open("gp10-night/pool300/index.json"))}
rows = []
for d in dirs:
    for line in open(d / "games.jsonl", encoding="utf-8"):
        r = json.loads(line)
        if r.get("error") or r.get("prefix_mismatch"):
            raise SystemExit(f"{d}: error row {r.get('city')} {r.get('seed')}")
        rows.append(r)
maps = {(r["city"], r["seed"]) for r in rows}
assert len(maps) == len(rows), "duplicate maps across screening dirs"
stats = []
for m, info in index.items():
    ts = [r["diverged"][m]["t"] for r in rows if m in r["diverged"]]
    rate = len(ts) / len(rows)
    med = st.median(ts) / 60 if ts else None
    stats.append({"mutant": m, "seed": info["seed"], "tree": info["tree"], "kind": info["kind"], "act_rate": round(rate, 3),
                  "median_tdiv_min": round(med, 2) if med is not None else None})
kept = [s for s in stats if s["act_rate"] >= 0.70 and s["median_tdiv_min"] is not None and s["median_tdiv_min"] <= 13.0]
kept.sort(key=lambda s: s["seed"])
# amended 12-01 00:50, before any twin: fill 24 evenly across trees (round-robin over trees in seed order, so a tree
# with few qualifying mutants gives its share to the others), then split WITHIN each tree: the lowest 2/3 of seeds
# (rounded) train, the rest test, so train and test have the same tree mix.
by_tree = {}
for s in kept:
    by_tree.setdefault(s["tree"], []).append(s)
taken, per_tree, i = [], {}, 0
while len(taken) < 24 and any(by_tree.values()):
    for t in sorted(by_tree):
        if by_tree[t] and len(taken) < 24:
            taken.append(by_tree[t].pop(0)); per_tree[t] = per_tree.get(t, 0) + 1
for t in per_tree:
    mine = sorted((s for s in taken if s["tree"] == t), key=lambda s: s["seed"])
    n_train = round(len(mine) * 2 / 3)
    for j, s in enumerate(mine):
        s["role"] = "train" if j < n_train else "test"
taken.sort(key=lambda s: (s["role"] != "train", s["seed"]))
res = {"rule": "act_rate >= 0.70 over all screened maps, median t_div <= minute 13; 24 round-robin over trees in seed "
               "order; split within each tree, lowest 2/3 of seeds train", "n_maps": len(rows), "screen_dirs": [str(d) for d in dirs],
       "n_qualifying": len(kept), "mutants": taken,
       "act_rate_hist": {f">={x / 10:.1f}": sum(s["act_rate"] >= x / 10 for s in stats) for x in range(0, 11)}}
out.write_text(json.dumps(res, indent=1), encoding="utf-8")
print(f"{len(rows)} maps; {len(kept)} mutants qualify; taken {len(taken)}: per tree {per_tree}")
for s in taken:
    print(f"  {s['role']:5s} {s['mutant']} {s['tree']:8s} {s['kind']:9s} acts on {s['act_rate']:.0%}  median divergence minute {s['median_tdiv_min']}")
