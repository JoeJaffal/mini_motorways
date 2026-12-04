"""Play a model text through the kdd_gp8 harness on the four KDD 2023 maps.

The harness is kdd_gp8/ at commit d6c5e7e2 (branch gp8-generalization), used unchanged: its play() is called
with its MODEL path pointed at the given text. Priority and hold trees are both used, as in the archived C* runs.

    python run_kdd_gp8.py --harness <checkout of d6c5e7e2> --model <text> --name <label> --out measurements
"""
import argparse
import subprocess
import sys
from pathlib import Path

MAPS = {"Harare": "harare.json", "CapeTown1": "CapeTown1.json", "CapeTown2": "CapeTown2.json",
        "Mumbai": "india.json"}
HARNESS_COMMIT = "d6c5e7e2"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--harness", type=Path, required=True)
    ap.add_argument("--model", type=Path, required=True)
    ap.add_argument("--name", required=True)
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    head = subprocess.check_output(["git", "-C", str(a.harness), "rev-parse", "HEAD"], text=True).strip()
    if not head.startswith(HARNESS_COMMIT):
        raise SystemExit(f"harness checkout is at {head}, expected {HARNESS_COMMIT}")
    subprocess.run(["git", "-C", str(a.harness), "diff", "--quiet", "HEAD", "--", "kdd_gp8", "evolved_rules"],
                   check=True)
    sys.path.insert(0, str(a.harness / "kdd_gp8"))
    import benchmark
    import run
    run.MODEL = a.model.resolve()
    a.out.mkdir(parents=True, exist_ok=True)
    for key, file in MAPS.items():
        result = run.play(a.harness / "kdd_gp8" / file)
        result.update(harness="kdd_gp8", harness_commit=head, map=key, model=a.name)
        benchmark.write(a.out / f"kdd_gp8-{a.name}-{key}.json", result)
        print(key, a.name, result["metrics"], flush=True)


if __name__ == "__main__":
    main()
