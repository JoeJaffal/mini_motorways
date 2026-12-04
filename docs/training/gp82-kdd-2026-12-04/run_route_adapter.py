"""Play a model text through the Harare route adapter on the four KDD 2023 maps.

The harness is docs/training/harare-adapted-gp-2026-12-02 with transfer-contribution-2026-12-03/variants.py at
commit fe5812f9 (branch transfer-preprint), used unchanged. VariantAdapter scores every proposed route with the
text's priority tree, exactly as the archived C* adapter does; tie="first" builds the first of the routes tied at
the best score (the archived rule), tie="last" the last one (a robustness check).

Run in the Zheng benchmark environment (ZHENG_ROOT set, harness root on PYTHONPATH):
    python run_route_adapter.py --harness <checkout of fe5812f9> --model <text> --name <label> --out measurements
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

LAYOUTS = {"Harare": "Epworth_Demo", "CapeTown1": "CapeTown1", "CapeTown2": "CapeTown2", "Mumbai": "india"}
HARNESS_COMMIT = "fe5812f9"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--harness", type=Path, required=True)
    ap.add_argument("--model", type=Path, required=True)
    ap.add_argument("--name", required=True)
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    out = a.out.resolve()
    model = a.model.resolve()
    head = subprocess.check_output(["git", "-C", str(a.harness), "rev-parse", "HEAD"], text=True).strip()
    if not head.startswith(HARNESS_COMMIT):
        raise SystemExit(f"harness checkout is at {head}, expected {HARNESS_COMMIT}")
    sys.path.insert(0, str(a.harness / "docs/training/transfer-contribution-2026-12-03"))
    from evolved_rules.gp import TreePolicy
    from variants import VariantAdapter, run_variant
    policy = TreePolicy(model.read_text())
    out.mkdir(parents=True, exist_ok=True)
    for key, layout in LAYOUTS.items():
        for tie in ("first", "last"):
            adapter = VariantAdapter(lambda f, gain, delta, cost: policy.priority(f), tie=tie)
            result = run_variant(layout, adapter)
            result.update(harness="route_adapter", harness_commit=head, map=key, model=a.name, tie=tie)
            (out / f"route-{a.name}-{tie}-{key}.json").write_text(json.dumps(result, allow_nan=False, indent=1) + "\n")
            print(key, a.name, tie, {k: result[k] for k in ("connected", "first_access", "ad", "cost", "segments")},
                  flush=True)


if __name__ == "__main__":
    main()
