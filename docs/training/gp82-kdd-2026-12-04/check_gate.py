"""Gate: the archived C* replayed through run_kdd_gp8.py and run_route_adapter.py must match both archives.

kdd_gp8: actions and metrics equal docs/training/kdd-gp8-harare/*result.json at d6c5e7e2.
Route adapter (tie=first): built edges, AD, cost and first access equal
docs/training/harare-adapted-gp-2026-12-02/measurements/cstar-<layout>-0.json at fe5812f9.

    python check_gate.py --kdd-harness <d6c5e7e2> --route-harness <fe5812f9> --runs <dir with the cstar runs>
"""
import argparse
import json
from pathlib import Path

KDD_ARCHIVE = {"Harare": "result.json", "CapeTown1": "CapeTown1-result.json", "CapeTown2": "CapeTown2-result.json",
               "Mumbai": "india-result.json"}
LAYOUTS = {"Harare": "Epworth_Demo", "CapeTown1": "CapeTown1", "CapeTown2": "CapeTown2", "Mumbai": "india"}


def load(p):
    return json.loads(Path(p).read_text())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--kdd-harness", type=Path, required=True)
    ap.add_argument("--route-harness", type=Path, required=True)
    ap.add_argument("--runs", type=Path, required=True)
    a = ap.parse_args()
    ok = True
    for key, name in KDD_ARCHIVE.items():
        old = load(a.kdd_harness / "docs/training/kdd-gp8-harare" / name)
        new = load(a.runs / f"kdd_gp8-cstar-{key}.json")
        same = old["actions"] == new["actions"] and old["metrics"] == new["metrics"] \
            and old["model_sha256"] == new["model_sha256"]
        ok &= same
        print(f"kdd_gp8 {key:9s} {'match' if same else 'MISMATCH'}  archived {old['metrics']}")
    for key, layout in LAYOUTS.items():
        old = load(a.route_harness / "docs/training/harare-adapted-gp-2026-12-02/measurements" / f"cstar-{layout}-0.json")
        new = load(a.runs / f"route-cstar-first-{key}.json")
        same = ([r["edge"] for r in old["actions"]] == [r["edge"] for r in new["actions"]]
                and all(old[k] == new[k] for k in ("connected", "ad", "cost", "first_access", "segments")))
        ok &= same
        print(f"route   {key:9s} {'match' if same else 'MISMATCH'}  archived AD {old['ad']:.6f} cost {old['cost']:.4f} "
              f"first access {old['first_access']}")
    print("GATE", "PASSED" if ok else "FAILED")
    raise SystemExit(0 if ok else 1)


if __name__ == "__main__":
    main()
