"""Repeat the frozen comparison from heldout-protocol.md using the active interpreter."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
from time import perf_counter

archive = Path(__file__).resolve().parent
runner = archive.parents[2] / "generalization/dndp/run.py"
output = archive / "heldout-results.jsonl"

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=output)
    with parser.parse_args().output.open("x", encoding="utf-8") as stream:
        for repeat in range(4):
            for instance in range(3, 11):
                policies = ["gp8", "greedy"]
                if (repeat + instance) % 2:
                    policies.reverse()
                for policy in policies:
                    start = perf_counter()
                    raw = subprocess.check_output(
                        [sys.executable, str(runner), "--instances", str(instance), "--policies", policy],
                        text=True,
                    )
                    elapsed = perf_counter() - start
                    row = dict(json.loads(raw), repeat=repeat+1, cli_seconds=elapsed)
                    stream.write(json.dumps(row) + "\n")
                    stream.flush()
