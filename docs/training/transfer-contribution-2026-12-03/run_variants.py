"""Tie-break sensitivity (protocol.json "tie_test"): C* with ties broken by the last route.

    python run_variants.py --workers 8

Writes measurements/tie-last-<method>-<layout>.json in the archive's result format. The official environment
rejects any illegal build (CompetitionEnv.step), and play() asserts the full budget is used.
"""
import argparse
import json
from concurrent.futures import ProcessPoolExecutor

from variants import HERE, LAYOUTS, VariantAdapter, run_variant


def job(args):
    method, layout = args
    result = run_variant(layout, VariantAdapter(method, tie="last"))
    result.update(layout=layout, method=method, tie="last")
    path = HERE / "measurements" / f"tie-last-{method}-{layout}.json"
    path.write_text(json.dumps(result, allow_nan=False, indent=1, default=float) + "\n")
    return method, layout, result["ad"], result["first_access"], result["unserved_area"], float(result["cost"])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--workers", type=int, default=8)
    args = parser.parse_args()
    jobs = [(m, layout) for m in ("cstar",) for layout in LAYOUTS]
    with ProcessPoolExecutor(args.workers) as pool:
        for row in pool.map(job, jobs):
            print(*row, flush=True)


if __name__ == "__main__":
    main()
