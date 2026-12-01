"""Check paired results and reproduce both runtime estimands."""
import csv
import json
from pathlib import Path
from statistics import median

archive = Path(__file__).resolve().parent
summary = []
designs = {}
for filename in ("heldout-results.jsonl", "top-level-repeat.jsonl", "speed-audit-cache.jsonl"):
    rows = [json.loads(s) for s in (archive/filename).read_text().splitlines()]
    assert len(rows) == 64
    ratios = []
    calls = set()
    seconds = {"gp8": 0., "greedy": 0.}
    for instance in range(3, 11):
        times = {}
        for policy in seconds:
            group = [r for r in rows if (r["instance"], r["policy"]) == (instance,policy)]
            assert sorted(r["repeat"] for r in group) == [1,2,3,4]
            for r in group:
                assert r["cli_seconds"] >= r["seconds"] > 0 and r["cost"] <= r["budget"]
                signature = (r["links"], r["cost"], r["budget"], r["travel_time"])
                assert designs.setdefault((instance,policy),signature) == signature
                if policy == "greedy":
                    calls.add(r.get("unique_solves",r["equilibrium_calls"]))
            times[policy] = median(r["cli_seconds"] for r in group)
            seconds[policy] += sum(r["cli_seconds"] for r in group)
        ratios.append(times["greedy"]/times["gp8"])
        summary.append(dict(source=filename, instance=instance, gp8_seconds=times["gp8"],
                            greedy_seconds=times["greedy"], speedup=ratios[-1]))
    print(filename, median(ratios),seconds["greedy"]/seconds["gp8"],min(calls),max(calls))
with (archive/"speed-audit.csv").open("w",newline="") as f:
    writer = csv.DictWriter(f,fieldnames=summary[0])
    writer.writeheader()
    writer.writerows(summary)
