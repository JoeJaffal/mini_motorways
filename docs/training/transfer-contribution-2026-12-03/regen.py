"""Regenerate the archive's deterministic runs from scratch and compare them with the archived JSON.

Usage (inside the environment described in CONTRIBUTION.md, section "Environment"):
    python regen.py [--workers 8]

Each run goes through the archive's own evaluate.run, which writes to $HARARE_OUTPUT. The regenerated
result must equal the archived file exactly (the parsed JSON, every field of every action). Wall time per
run is written to measurements/regen-timing.json; it sizes the null control (protocol.json "draws").
"""
import argparse
import json
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
ARCHIVE = HERE.parent / "harare-adapted-gp-2026-12-02"
sys.path.insert(0, str(ARCHIVE))

LAYOUTS = ["Epworth_Demo", "CapeTown1", "CapeTown2", "india"]
JOBS = [(layout, method, 0) for layout in LAYOUTS for method in ("cstar", "simple", "greedy")] + \
       [(layout, "hs", seed) for layout in LAYOUTS for seed in (0, 1, 2)]


def job(args):
    layout, method, seed = args
    import evaluate  # noqa: E402  (imports the pinned benchmark through the archive's common.py)
    from common import OUT
    start = time.perf_counter()
    evaluate.run(layout, method, seed)
    seconds = time.perf_counter() - start
    name = f"{method}-{layout}-{seed}.json"
    fresh = json.loads((OUT / name).read_text())
    archived = json.loads((ARCHIVE / "measurements" / name).read_text())
    return name, seconds, fresh == archived


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--workers", type=int, default=8)
    args = parser.parse_args()
    timing, identical = {}, 0
    with ProcessPoolExecutor(args.workers) as pool:
        for name, seconds, same in pool.map(job, JOBS):
            method, layout, seed = name[:-5].split("-")
            key = method if method != "hs" else f"hs-{seed}"
            timing.setdefault(layout, {})[key] = round(seconds, 2)
            identical += same
            print(f"{name:28s} {seconds:8.1f} s  {'identical' if same else 'MISMATCH'}", flush=True)
    out = HERE / "measurements" / "regen-timing.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(dict(workers=args.workers, seconds=timing,
                                   identical=identical, runs=len(JOBS)), indent=1) + "\n")
    print(f"{identical}/{len(JOBS)} identical")
    sys.exit(0 if identical == len(JOBS) else 1)


if __name__ == "__main__":
    main()
