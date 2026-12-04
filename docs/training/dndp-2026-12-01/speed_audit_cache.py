"""Sensitivity check: apply a per-process exact-design cache to the original evaluator."""
from pathlib import Path
import json
import os
import subprocess
import sys
from functools import lru_cache
from time import perf_counter

archive = Path(__file__).resolve().parent
benchmark = archive.parents[2] / "generalization/dndp"


def worker(instance, policy):
    os.chdir(benchmark)
    sys.path.insert(0, str(benchmark))
    import run
    original = run.total_time

    @lru_cache(maxsize=None)
    def cached(i, links):
        return original(i, links)

    run.total_time = lambda i, links: cached(i, tuple(sorted(links)))
    row = run.run(instance, policy)
    row.update(unique_solves=cached.cache_info().misses, cache_hits=cached.cache_info().hits)
    print(json.dumps(row))


if __name__ == "__main__":
    if len(sys.argv) == 3:
        worker(int(sys.argv[1]), sys.argv[2])
    else:
        with (archive/"speed-audit-cache.jsonl").open("x") as stream:
            for repeat in range(4):
                for instance in range(3, 11):
                    methods = ("greedy","gp8") if (repeat+instance)%2 else ("gp8","greedy")
                    for method in methods:
                        start = perf_counter()
                        raw = subprocess.check_output([sys.executable,__file__,str(instance),method],text=True)
                        elapsed = perf_counter()-start
                        print(json.dumps(dict(json.loads(raw),repeat=repeat+1,cli_seconds=elapsed)),file=stream,flush=True)
