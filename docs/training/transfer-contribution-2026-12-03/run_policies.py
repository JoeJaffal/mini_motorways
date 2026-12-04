"""Dose-response (protocol.json, descriptive): older frozen game policies through the same adapter.

    python run_policies.py --workers 8

Each policy's priority tree scores the adapter's routes exactly as C* does (same feature dict; terminals the
adapter does not supply are zero). Writes measurements/policy-<name>-<layout>.json in the null-record format.
"""
import argparse
import json
from concurrent.futures import ProcessPoolExecutor

from variants import ARCHIVE, HERE, LAYOUTS, VariantAdapter, run_variant

ROOT = ARCHIVE.parents[2]
POLICIES = {
    "gp3": "evolved_rules/final/gp3_final.txt",
    "b7": "evolved_rules/final/gp7/challengers/gp7_final.txt",
    "cma7": "evolved_rules/final/gp7/challengers/cma7_final.txt",
}


def job(args):
    name, layout = args
    from evolved_rules.gp import TreePolicy
    text = (ROOT / POLICIES[name]).read_text()
    policy = TreePolicy(text)
    result = run_variant(layout, VariantAdapter(lambda f, gain, delta, cost: policy.priority(f)))
    record = dict(policy=name, file=POLICIES[name], layout=layout, connected=bool(result["connected"]),
                  final_ad=result["ad"], first_access=result["first_access"],
                  unserved_area=result["unserved_area"], cost=float(result["cost"]),
                  edges=[a["edge"] for a in result["actions"]])
    (HERE / "measurements" / f"policy-{name}-{layout}.json").write_text(json.dumps(record) + "\n")
    return name, layout, {k: record[k] for k in ("final_ad", "first_access", "unserved_area", "cost")}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--workers", type=int, default=8)
    args = parser.parse_args()
    jobs = [(name, layout) for name in POLICIES for layout in LAYOUTS]
    with ProcessPoolExecutor(args.workers) as pool:
        for name, layout, m in pool.map(job, jobs):
            print(name, layout, m, flush=True)


if __name__ == "__main__":
    main()
