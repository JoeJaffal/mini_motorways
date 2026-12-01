"""Score every affordable design of the ten 10-project Sioux Falls instances."""
import contextlib
import csv
import io
import os
import sys
from concurrent.futures import ProcessPoolExecutor
from itertools import combinations
from pathlib import Path


def score_instance(instance):
    benchmark = Path(__file__).resolve().parents[3] / "generalization" / "dndp"
    os.chdir(benchmark)
    sys.path.insert(0, str(benchmark))
    from run import network, total_time

    rows = []
    with contextlib.redirect_stdout(io.StringIO()):
        net = network(instance)
        projects = net.links2
        assert len(projects) == 10
        for count in range(len(projects) + 1):
            for selection in combinations(projects, count):
                cost = sum(link.cost for link in selection)
                if cost <= net.B:
                    ids = sorted(link.id for link in selection)
                    score = total_time(instance, ids)
                    rows.append((instance, " ".join(map(str, ids)), cost, net.B, score))
    return rows


if __name__ == "__main__":
    output = Path(sys.argv[1])
    with output.open("x", newline="", encoding="utf-8") as stream, ProcessPoolExecutor(4) as pool:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(("instance", "links", "cost", "budget", "travel_time"))
        for rows in pool.map(score_instance, range(1, 11)):
            writer.writerows(rows)
            stream.flush()
            print(f"Instance {rows[0][0]}: {len(rows)} feasible, best {min(r[-1] for r in rows):.6f}", flush=True)
