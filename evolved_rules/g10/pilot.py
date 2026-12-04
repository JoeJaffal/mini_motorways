"""gp-10 pilot (exploratory, not a pre-registered claim): a priority tree trained for the late game.

The trigger plan swapped in trees evolved for whole games. This pilot asks whether a priority tree tuned only for
play from minute 15 on beats C*'s own tree there. See PILOT.md for the design and the reading rule.

A candidate is C*'s priority line with every `mul(w, feature)` weight scaled by exp(z[g]), where g is the
feature's group (GROUPS: route, shop, doorstep, global). z = 0 is C* exactly. CMA-ES searches z (4 numbers,
bounds [-1.1, 1.1], i.e. each group scaled by 1/3 to 3). A candidate's score is the mean over the training maps of
(twin trips - base trips), the twin branching from the base game's minute-15 snapshot with the candidate's
priority tree; all candidates play the same maps. The priority level matters, not only the ranking: a route is
built only while the best priority clears the hold threshold (agent.decide), so global-term weights act.

    PY -m evolved_rules.g10.pilot train   --pool DIR --out DIR [--seeds 400-449] [--workers N] [--gens 30]
                                          [--hours 14] [--popsize 8] [--sigma0 0.5] [--seed 1]
    PY -m evolved_rules.g10.pilot holdout --pool DIR --train DIR --out DIR [--seeds ...] [--workers N]

The pool is an s01 play of C* with a minute-15 snapshot (PILOT.md gives the command). `train` resumes from its
out dir (es.pkl, cache.json). `holdout` plays CMA's final MEAN (not the best sample) and gp-3's priority tree, both
from minute 15, and prints paired one-sided tests against C*.
"""
from __future__ import annotations

import argparse
import json
import math
import pickle
import re
import statistics as st
import subprocess
import sys
import time
from pathlib import Path

from evolved_rules.g10.library import BASE
from evolved_rules.ops import s01, s0twin

MINUTE = 15
GROUPS = {
    "route": ["tiles_needed", "bridges_needed", "path_len", "turns", "new_junctions", "shared_cells", "is_attach",
              "is_direct", "is_separated", "path_cost_s", "is_clean", "is_evo", "pair_connected", "tiles_saved"],
    "shop": ["house_served", "shop_demand", "shop_unassigned", "shop_capacity", "shop_overcrowded", "shop_rate",
             "shop_houses", "colour_margin", "shop_stuck"],
    "doorstep": ["near_shop_junctions", "ends_near_shop", "shop_doorstep_degree", "shop_heading"],
    "global": ["road_stock", "bridge_stock", "time", "unserved_houses", "pending_refunds", "next_offer_s",
               "disconnected_components", "unserved_shops", "edge_distance", "worst_overcrowded", "worst_margin",
               "shops", "houses", "worst_doorstep_degree", "most_stuck_near_shop", "stuck_cars"],
}
GROUP_NAMES = list(GROUPS)
_GROUP_OF = {f: i for i, g in enumerate(GROUP_NAMES) for f in GROUPS[g]}
_MUL = re.compile(r"mul\((-?\d+(?:\.\d+)?), ([a-z_0-9]+)\)")
BOUND = 1.1
DONOR_GP3 = Path("evolved_rules/g10/donors/prio_gp3.txt")


def base_priority_line() -> str:
    return next(l for l in BASE.read_text(encoding="utf-8").splitlines() if l.startswith("priority:"))


def candidate_line(base_line: str, z: list[float]) -> str:
    """base_line with each mul(w, f) weight scaled by exp(z[group(f)]), rounded to 4 decimals."""
    if len(z) != len(GROUP_NAMES):
        raise ValueError(f"z must have {len(GROUP_NAMES)} entries")
    def sub(m: re.Match) -> str:
        w, f = float(m.group(1)), m.group(2)
        if f not in _GROUP_OF:
            raise ValueError(f"feature {f!r} has no group")
        return f"mul({round(w * math.exp(z[_GROUP_OF[f]]), 4)}, {f})"
    out = _MUL.sub(sub, base_line)
    if re.sub(_MUL, "", out) != re.sub(_MUL, "", base_line):
        raise ValueError("the tree changed outside its mul(w, f) terms")
    return out


def _map(r: dict) -> str:
    return f"{r['city']}|{r['seed']}"


def base_games(pool: Path, seeds: set[int] | None) -> dict[str, dict]:
    """Base games that reached the minute-15 snapshot (only these have a twin), keyed city|seed."""
    out = {}
    for g in s01.load_games(pool).values():
        if seeds is not None and int(g["seed"]) not in seeds:
            continue
        if g.get("error") or str(MINUTE) not in g.get("snaps", {}):
            continue
        out[_map(g)] = g
    return out


def play(donor_line: str, out: Path, pool: Path, seeds_arg: str, workers: int) -> None:
    """Twins of every pool game from minute 15 with donor_line as the priority tree (one retry for errored rows)."""
    out.mkdir(parents=True, exist_ok=True)
    (out / "donor.txt").write_text(donor_line + "\n", encoding="utf-8")
    cmd = [sys.executable, "-m", "evolved_rules.ops.s0twin", "twin", "--base", str(pool), "--policy", f"f0={BASE.as_posix()}",
           "--minutes", str(MINUTE), "--variants", "edit", "--edit-tree", "priority", "--edit-from", str(out / "donor.txt"),
           "--workers", str(workers), "--out", str(out / "twins"), "--resume"]
    if seeds_arg:
        cmd += ["--seeds", seeds_arg]
    for _ in range(2):
        if subprocess.run(cmd, stdin=subprocess.DEVNULL).returncode == 0:
            return


def score(out: Path, base: dict[str, dict]) -> dict:
    """Paired diffs of a played candidate against the base games."""
    diffs, changed, errors = {}, 0, 0
    for r in s0twin.load_rows(out / "twins").values():
        if str(r.get("variant")).split("@", 1)[0] != "edit":
            continue
        k = _map(r)
        if k not in base:
            continue
        if r.get("error"):
            errors += 1
            continue
        diffs[k] = int(r["trips"]) - int(base[k]["trips"])
        changed += r.get("trace") != base[k].get("trace")
    v = list(diffs.values())
    return {"n": len(v), "mean": st.mean(v) if v else float("nan"), "sd": st.pstdev(v) if v else float("nan"),
            "changed": changed, "errors": errors, "missing": len(base) - len(v), "diffs": diffs}


def _seed_set(arg: str) -> set[int]:
    out = set()
    for part in arg.split(","):
        a, _, b = part.partition("-")
        out.update(range(int(a), int(b or a) + 1))
    return out


def train(a) -> None:
    import cma
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    pool = Path(a.pool)
    base = base_games(pool, _seed_set(a.seeds))
    if not base:
        sys.exit("no base game with a minute-15 snapshot in the pool for these seeds")
    bline = base_priority_line()
    cache_p, es_p, log_p = out / "cache.json", out / "es.pkl", out / "gens.jsonl"
    cache = json.loads(cache_p.read_text()) if cache_p.exists() else {}
    if es_p.exists():
        es = pickle.loads(es_p.read_bytes())
    else:
        es = cma.CMAEvolutionStrategy([0.0] * len(GROUP_NAMES), a.sigma0,
                                      {"popsize": a.popsize, "bounds": [-BOUND, BOUND], "seed": a.seed, "verbose": -9})
    (out / "config.json").write_text(json.dumps({**vars(a), "maps": len(base), "base_line": bline,
                                                 "groups": GROUPS}, indent=1))
    t0 = time.time()
    print(f"pilot train: {len(base)} maps with a minute-{MINUTE} snapshot; popsize {a.popsize}", flush=True)
    while es.countiter < a.gens and (time.time() - t0) / 3600 < a.hours:
        X = [[round(float(x), 3) for x in xs] for xs in es.ask()]
        res = []
        for z in X:
            key = json.dumps(z)
            if key not in cache:
                line = bline if all(x == 0 for x in z) else candidate_line(bline, z)
                if line == bline:
                    s = {"n": len(base), "mean": 0.0, "sd": 0.0, "changed": 0, "errors": 0, "missing": 0}
                else:
                    tag = f"g{es.countiter + 1:02d}_" + "_".join(f"{x:+.3f}" for x in z)
                    play(line, out / "cand" / tag, pool, a.seeds, a.workers)
                    s = {k: v for k, v in score(out / "cand" / tag, base).items() if k != "diffs"}
                    s["dir"] = tag
                cache[key] = s
                cache_p.write_text(json.dumps(cache))
            res.append(cache[key])
        es.tell([list(map(float, z)) for z in X], [-(r["mean"] if math.isfinite(r["mean"]) else -1e9) for r in res])
        es_p.write_bytes(pickle.dumps(es))
        means = [r["mean"] for r in res]
        bi = max(range(len(X)), key=lambda i: means[i])
        rec = {"gen": es.countiter, "wall_h": round((time.time() - t0) / 3600, 2), "best": round(means[bi], 1),
               "best_z": X[bi], "pop_mean": round(st.mean(means), 1), "es_mean": [round(float(x), 3) for x in es.mean],
               "sigma": round(float(es.sigma), 3), "changed_share": round(st.mean(r["changed"] / max(r["n"], 1) for r in res), 2),
               "errors": sum(r["errors"] for r in res), "missing": sum(r["missing"] for r in res),
               "cands": [{"z": z, **{k: (round(v, 1) if isinstance(v, float) else v) for k, v in r.items()}} for z, r in zip(X, res)]}
        with log_p.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec) + "\n")
        print(f"gen {rec['gen']}: best {rec['best']:+.1f} pop avg {rec['pop_mean']:+.1f} | mean z {rec['es_mean']} "
              f"sigma {rec['sigma']} changed {rec['changed_share']} errors {rec['errors']}", flush=True)
    zm = [round(float(x), 3) for x in es.mean]
    final = {"gens": es.countiter, "es_mean_z": zm, "es_mean_line": candidate_line(bline, zm),
             "best_seen": max(cache.items(), key=lambda kv: kv[1]["mean"])}
    (out / "final.json").write_text(json.dumps(final, indent=1))
    print("final CMA mean z", zm, flush=True)


def _onesided(v: list[int]) -> tuple[float, float, float]:
    n = len(v)
    m, se = st.mean(v), st.stdev(v) / math.sqrt(n)
    t = m / se if se > 0 else float("nan")
    p = 0.5 * math.erfc(t / math.sqrt(2))      # normal approximation, n in the hundreds
    return m, se, p


def holdout(a) -> None:
    out = Path(a.out)
    pool = Path(a.pool)
    base = base_games(pool, _seed_set(a.seeds) if a.seeds else None)
    final = json.loads((Path(a.train) / "final.json").read_text())
    arms = {"trained": final["es_mean_line"],
            "gp3": next(l for l in DONOR_GP3.read_text(encoding="utf-8").splitlines() if l.startswith("priority:"))}
    res = {}
    for name, line in arms.items():
        play(line, out / name, pool, a.seeds or "", a.workers)
        res[name] = score(out / name, base)
    common = sorted(set(res["trained"]["diffs"]) & set(res["gp3"]["diffs"]))
    rep = {"maps": len(common), "trained_z": final["es_mean_z"]}
    for name in arms:
        m, se, p = _onesided([res[name]["diffs"][k] for k in common])
        rep[name] = {"mean": round(m, 1), "se": round(se, 1), "p_one_sided": round(p, 4), "errors": res[name]["errors"]}
    m, se, p = _onesided([res["trained"]["diffs"][k] - res["gp3"]["diffs"][k] for k in common])
    rep["trained_minus_gp3"] = {"mean": round(m, 1), "se": round(se, 1), "p_one_sided": round(p, 4)}
    (out / "holdout.json").write_text(json.dumps(rep, indent=1))
    print(json.dumps(rep, indent=1))


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sp = ap.add_subparsers(dest="cmd", required=True)
    t = sp.add_parser("train")
    t.add_argument("--pool", required=True)
    t.add_argument("--out", required=True)
    t.add_argument("--seeds", default="400-449")
    t.add_argument("--workers", type=int, default=8)
    t.add_argument("--gens", type=int, default=30)
    t.add_argument("--hours", type=float, default=14.0)
    t.add_argument("--popsize", type=int, default=8)
    t.add_argument("--sigma0", type=float, default=0.5)
    t.add_argument("--seed", type=int, default=1)
    h = sp.add_parser("holdout")
    h.add_argument("--pool", required=True)
    h.add_argument("--train", required=True)
    h.add_argument("--out", required=True)
    h.add_argument("--seeds", default="")
    h.add_argument("--workers", type=int, default=8)
    a = ap.parse_args(argv)
    train(a) if a.cmd == "train" else holdout(a)


if __name__ == "__main__":
    main()
