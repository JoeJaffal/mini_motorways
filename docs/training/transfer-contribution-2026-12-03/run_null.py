"""Null control (protocol.json): rank the adapter's routes with random weights instead of C*'s.

    python run_null.py --null gauss --start 0 --count 1000 --workers 8
    python run_null.py --pack            # after all draws exist: one JSONL per null and map

Draw i of null n uses numpy.random.default_rng([seed, i, n]), so shards on different machines produce
identical draws. Each (draw, map) result goes to measurements/null/raw/<null>-<layout>-<i>.json and is skipped
if that file already exists, so an interrupted run resumes where it stopped.
"""
import argparse
import json
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

from variants import FEATURES, HERE, LAYOUTS, LinearScorer, VariantAdapter, run_variant

PROTOCOL = json.loads((HERE / "protocol.json").read_text())
EFFECTIVE = json.loads((HERE / "measurements" / "cstar-effective-weights.json").read_text())
NULLS = {"gauss": 0, "perm": 1}
RAW = HERE / "measurements" / "null" / "raw"


def draw_weights(null, i):
    """Weight dict for draw i of the named null, exactly as protocol.json defines it."""
    rng = np.random.default_rng([PROTOCOL["seed"], i, NULLS[null]])
    s = np.array([EFFECTIVE["scales"][k] for k in FEATURES])
    if null == "gauss":
        w = rng.standard_normal(len(FEATURES)) / s
    else:
        c = np.array([EFFECTIVE["weights"][k] for k in FEATURES])
        w = (c * s)[rng.permutation(len(FEATURES))] / s
    return dict(zip(FEATURES, w.tolist()))


def run_draw(layout, weights):
    """Compact record of one full-budget episode ranked by LinearScorer(weights)."""
    result = run_variant(layout, VariantAdapter(LinearScorer(weights)))
    return dict(weights=weights, connected=bool(result["connected"]),
                final_ad=result["ad"], first_access=result["first_access"],
                unserved_area=result["unserved_area"], cost=float(result["cost"]),
                edges=[a["edge"] for a in result["actions"]])


def job(args):
    null, i, layout = args
    path = RAW / f"{null}-{layout}-{i:04d}.json"
    if path.exists():
        return path.name, "skipped"
    record = dict(null=null, i=i, layout=layout, **run_draw(layout, draw_weights(null, i)))
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(record) + "\n")
    tmp.replace(path)
    return path.name, "done"


def pack():
    """Merge the raw files into measurements/null/<null>-<layout>.jsonl, one line per draw, in draw order."""
    for null in NULLS:
        for layout in LAYOUTS:
            files = sorted(RAW.glob(f"{null}-{layout}-*.json"))
            if len(files) != PROTOCOL["draws"]:
                raise SystemExit(f"{null}-{layout}: {len(files)} of {PROTOCOL['draws']} draws present")
            out = HERE / "measurements" / "null" / f"{null}-{layout}.jsonl"
            out.write_text("".join(f.read_text() for f in files))
            print(out.name, len(files))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--null", choices=sorted(NULLS))
    parser.add_argument("--start", type=int, default=0)
    parser.add_argument("--count", type=int, default=PROTOCOL["draws"])
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--pack", action="store_true")
    parser.add_argument("--layouts", nargs="+", choices=LAYOUTS, default=LAYOUTS,
                        help="maps to run (default: all four)")
    args = parser.parse_args()
    if args.pack:
        return pack()
    RAW.mkdir(parents=True, exist_ok=True)
    # Largest maps first so the slow jobs don't straggle at the end.
    order = [m for m in ["india", "CapeTown2", "CapeTown1", "Epworth_Demo"] if m in args.layouts]
    jobs = [(args.null, i, layout) for layout in order for i in range(args.start, args.start + args.count)]
    done = 0
    with ProcessPoolExecutor(args.workers) as pool:
        for name, status in pool.map(job, jobs, chunksize=1):
            done += 1
            if status == "done" and done % 50 == 0:
                print(f"{done}/{len(jobs)} {name}", flush=True)
    print(f"finished {len(jobs)} jobs")


if __name__ == "__main__":
    main()
