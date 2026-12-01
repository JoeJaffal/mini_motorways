"""Cross-check the top-level rerun and summarize the three methods."""
import csv
import json
from pathlib import Path
from statistics import median

archive = Path(__file__).resolve().parent


def records(filename):
    return [json.loads(line) for line in (archive / filename).read_text().splitlines()]


def key(row):
    return row["instance"], row["policy"], row["repeat"]


old = {key(r): r for r in records("heldout-results.jsonl")}
repeat = records("top-level-repeat.jsonl")
assert len(repeat) == len(old) == 64
assert {key(r) for r in repeat} == old.keys()
for row in repeat:
    for field in ("links", "cost", "budget", "travel_time", "equilibrium_calls"):
        assert row[field] == old[key(row)][field], (key(row), field)
    assert row["cost"] <= row["budget"]

published = records("leblanc-rest.jsonl")
assert sorted(r["instance"] for r in published) == list(range(3, 11))
summary = []
for solver in published:
    i = solver["instance"]
    def samples(policy):
        return [r for r in repeat if r["instance"] == i and r["policy"] == policy]
    gp, greedy = samples("gp8"), samples("greedy")
    tgp = median(r["cli_seconds"] for r in gp)
    tgr = median(r["cli_seconds"] for r in greedy)
    a, b, c = gp[0]["travel_time"], greedy[0]["travel_time"], solver["verified_travel_time"]
    summary.append(dict(instance=i, gp8_travel=a, greedy_travel=b, leblanc_travel=c,
                        gp8_cli_seconds=tgp, greedy_cli_seconds=tgr, speed_ratio=tgr/tgp,
                        gp8_above_greedy_pct=100*(a/b-1), gp8_above_leblanc_pct=100*(a/c-1)))
with (archive/"rest-results.csv").open("w", newline="") as stream:
    writer = csv.DictWriter(stream, fieldnames=summary[0])
    writer.writeheader()
    writer.writerows(summary)
for row in summary:
    print(*(round(x, 2) for x in row.values()))
print("medians", *(round(median(r[k] for r in summary), 2) for k in
                   ("speed_ratio", "gp8_above_greedy_pct", "gp8_above_leblanc_pct")))
