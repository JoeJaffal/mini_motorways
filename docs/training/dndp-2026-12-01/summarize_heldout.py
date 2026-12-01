"""Validate all timed pairs, produce the summary and presentation figure."""
from pathlib import Path
from statistics import median
import csv
import json

import matplotlib.pyplot as plt

archive = Path(__file__).resolve().parent
raw = [json.loads(line) for line in (archive / "heldout-results.jsonl").read_text().splitlines()]
assert len(raw) == 64
rows = []
for instance in range(3, 11):
    methods = {}
    for policy in ("gp8", "greedy"):
        records = [r for r in raw if (r["instance"], r["policy"]) == (instance, policy)]
        assert sorted(r["repeat"] for r in records) == [1, 2, 3, 4]
        assert all(r["cost"] <= r["budget"] for r in records)
        assert len({(tuple(r["links"]), r["travel_time"], r["equilibrium_calls"]) for r in records}) == 1
        methods[policy] = (median(r["cli_seconds"] for r in records), records[0])
    (a, gp), (b, greedy) = methods.values()
    gap = 100 * (gp["travel_time"] / greedy["travel_time"] - 1)
    rows.append(dict(instance=instance, gp8_seconds=a, greedy_seconds=b, speed_ratio=b/a,
                     gp8_calls=gp["equilibrium_calls"], greedy_calls=greedy["equilibrium_calls"],
                     gp8_travel=gp["travel_time"], greedy_travel=greedy["travel_time"], gap_pct=gap))

with (archive / "heldout-summary.csv").open("w", newline="") as f:
    writer = csv.DictWriter(f, fieldnames=rows[0].keys())
    writer.writeheader()
    writer.writerows(rows)

fig, (times, quality) = plt.subplots(1, 2, figsize=(9, 4.8), sharey=True, layout="constrained")
ids = [r["instance"] for r in rows]
for r in rows:
    times.hlines(r["instance"], r["gp8_seconds"], r["greedy_seconds"], color="0.8", lw=2)
for key, label, color in [("gp8_seconds", "GP-8", "#1864ab"), ("greedy_seconds", "Greedy", "#b35412")]:
    times.scatter([r[key] for r in rows], ids, label=label, color=color)
times.set(xlabel="Median end-to-end time (seconds)", ylabel="Sioux Falls instance", xlim=(0,None), yticks=ids)
times.invert_yaxis()
times.legend()
quality.barh(ids, [r["gap_pct"] for r in rows], height=.48, color="#1864ab")
quality.set_xlabel("GP-8 travel time above greedy (%)")
for r in rows:
    quality.text(r["gap_pct"]+.25, r["instance"], f"{r['gap_pct']:.1f}%", va="center", fontsize=9)
quality.set_xlim(0, max(r["gap_pct"] for r in rows)*1.23)
fig.suptitle("Frozen GP-8 construction policy on eight held-out Sioux Falls instances")
fig.savefig(archive / "heldout-speed-quality.png", dpi=180)
for row in rows:
    print(row["instance"], *(round(row[k], 2) for k in ("gp8_seconds","greedy_seconds","speed_ratio","gap_pct")), row["greedy_calls"])
print("median", *(round(median(row[k] for row in rows), 2) for k in ("speed_ratio","gap_pct")))
