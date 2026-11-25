"""Seed-averaged paired comparison (ruling R76-P): several (a, b) pairs of runs on the same maps, one pair per
training seed, compared as one claim.

    python -m strokeq.seedavg --pair RUN_A RUN_B [--pair RUN_A RUN_B ...] [--intersect] [--level 0.95]
                              [--resamples 10000] [--seed 0] --out JSON

Each pair k is loaded with compare.load_run and re-keyed (map seed, k), so compare.paired with cluster_by="seed"
gives, per map, the mean over the pairs of a_k - b_k, and a BCa CI over maps (training seeds held fixed, maps
resampled). With one pair this is exactly compare.paired of that pair. Every pair must have the same map set; with
--intersect the maps ok in every run of every pair are kept and the dropped counts are stated. Also reported:
each pair's own paired result, and the between-seed spread of the per-pair mean differences (mean, SD and a
Student-t interval over the pairs, the seed-level view, n = the number of pairs). Exit codes: 0 done, 2 refused.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
from scipy import stats

from strokeq.compare import Refused, load_run, paired


def seed_averaged(pairs: list[tuple[dict, dict]], *, intersect: bool = False, resamples: int = 10000, seed: int = 0,
                  level: float = 0.95) -> dict:
    """The R76-P result of the (a, b) load_run pairs (see the module docstring)."""
    if not pairs:
        raise Refused("no pairs")
    maps = [{s for (s, _r) in side} for a, b in pairs for side in (a, b)]
    reps = [{r for (_s, r) in side} for a, b in pairs for side in (a, b)]
    if any(r != {0} for r in reps):
        raise Refused("runs with reps other than 0 are not supported")
    common = set.intersection(*maps)
    dropped = [len(m - common) for m in maps]
    if not intersect and any(dropped):
        raise Refused(f"map sets differ across the pairs (maps outside the common {len(common)}: {dropped}); "
                      "use --intersect")
    a_all, b_all, per_pair = {}, {}, []
    for k, (a, b) in enumerate(pairs):
        a_k = {s: a[(s, 0)] for s in common}
        b_k = {s: b[(s, 0)] for s in common}
        per_pair.append(paired({(s, 0): v for s, v in a_k.items()}, {(s, 0): v for s, v in b_k.items()},
                               resamples=resamples, seed=seed, level=level))
        a_all.update({(s, k): v for s, v in a_k.items()})
        b_all.update({(s, k): v for s, v in b_k.items()})
    pooled = paired(a_all, b_all, resamples=resamples, seed=seed, level=level,
                    cluster_by="seed" if len(pairs) > 1 else None)
    means = np.array([p["diff"]["mean"] for p in per_pair])
    spread = {"n_pairs": len(pairs), "means": means.tolist(), "mean": float(means.mean())}
    if len(pairs) > 1:
        sd = float(means.std(ddof=1))
        h = float(stats.t.ppf(0.5 + level / 2, len(pairs) - 1) * sd / np.sqrt(len(pairs)))
        spread.update({"sd": sd, "t_ci": [float(means.mean() - h), float(means.mean() + h)], "level": level})
    return {"maps": len(common), "dropped": dropped, "pooled": pooled, "per_pair": per_pair, "seed_spread": spread}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m strokeq.seedavg", description=__doc__.split("\n\n")[0])
    p.add_argument("--pair", nargs=2, action="append", required=True, metavar=("RUN_A", "RUN_B"))
    p.add_argument("--intersect", action="store_true")
    p.add_argument("--level", type=float, default=0.95)
    p.add_argument("--resamples", type=int, default=10000)
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--out", required=True, type=Path)
    args = p.parse_args(argv)
    try:
        pairs = [(load_run(a), load_run(b)) for a, b in args.pair]
        res = seed_averaged(pairs, intersect=args.intersect, resamples=args.resamples, seed=args.seed,
                            level=args.level)
    except Refused as e:
        print(f"refused: {e}", file=sys.stderr)
        return 2
    res["pairs"] = [list(x) for x in args.pair]
    args.out.write_text(json.dumps(res, indent=1), encoding="utf-8")
    d = res["pooled"]["diff"]
    print(f"maps {res['maps']}, pairs {len(pairs)}: seed-averaged a - b {d['mean']:.1f} "
          f"[{d['ci'][0]:.1f}, {d['ci'][1]:.1f}] (SE {d['se']:.1f}); per pair "
          + ", ".join(f"{m:.1f}" for m in res["seed_spread"]["means"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
