"""Aggregate the Phase A results exactly as protocol.json specifies.

    python analyze.py        # writes measurements/summary.json and prints the tables

Lower is better for every metric. A missing value (no universal access) counts as infinitely bad.
"""
import json
import math
from statistics import mean

from variants import ARCHIVE, HERE, LAYOUTS

PROTOCOL = json.loads((HERE / "protocol.json").read_text())
METRICS = ["final_ad", "first_access", "unserved_area", "cost"]
NULLS = ["gauss", "perm"]
SEEDS = {"cstar": [0], "simple": [0], "greedy": [0], "hs": [0, 1, 2], "gnn": [0, 1, 2]}


def value(x):
    return math.inf if x is None else float(x)


def metrics_of(result):
    """Protocol metrics of an archive-format result (or a compact null record)."""
    if "actions" in result:
        return dict(final_ad=value(result["ad"]), first_access=value(result["first_access"]),
                    unserved_area=float(sum(a["inaccessible"] for a in result["actions"])),
                    cost=float(result["cost"]))
    return {m: value(result[m]) for m in METRICS}


def archive_metrics(method, layout):
    """Seed-mean protocol metrics of an archived method on one map."""
    runs = [metrics_of(json.loads((ARCHIVE / "measurements" / f"{method}-{layout}-{s}.json").read_text()))
            for s in SEEDS[method]]
    return {m: mean(r[m] for r in runs) for m in METRICS}


def percentile(target, draws):
    """(draws strictly worse than target + 0.5 * draws tied) / draws; lower values are better."""
    worse = sum(d > target for d in draws)
    tied = sum(d == target for d in draws)
    return (worse + 0.5 * tied) / len(draws)


def quantile(xs, q):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(q * (len(xs) - 1) + 0.5))]


def load_null(null, layout):
    path = HERE / "measurements" / "null" / f"{null}-{layout}.jsonl"
    return [metrics_of(json.loads(line)) for line in path.read_text().splitlines()]


def null_summary():
    cstar = {layout: archive_metrics("cstar", layout) for layout in LAYOUTS}
    hs = {layout: archive_metrics("hs", layout) for layout in LAYOUTS}
    table, verdicts = {}, {}
    for null in NULLS:
        for layout in LAYOUTS:
            draws = load_null(null, layout)
            for m in METRICS:
                xs = [d[m] for d in draws]
                table.setdefault(m, {}).setdefault(layout, {})[null] = dict(
                    cstar=cstar[layout][m], percentile=percentile(cstar[layout][m], xs),
                    median=quantile(xs, .5), p05=quantile(xs, .05), p95=quantile(xs, .95),
                    disconnected=sum(math.isinf(x) for x in xs))
            table.setdefault("beats_hsmc_final_ad", {}).setdefault(layout, {})[null] = \
                sum(d["final_ad"] < hs[layout]["final_ad"] for d in draws) / len(draws)
    for m in METRICS:
        maps = [layout for layout in LAYOUTS
                if all(table[m][layout][n]["percentile"] >= 0.95 for n in NULLS)]
        verdicts[m] = dict(maps_passing=maps, supported=len(maps) >= 3)
    return table, verdicts


def tie_summary():
    out = {}
    for method in ("cstar", "simple"):
        for layout in LAYOUTS:
            path = HERE / "measurements" / f"tie-last-{method}-{layout}.json"
            if path.exists():
                last = metrics_of(json.loads(path.read_text()))
                first = archive_metrics(method, layout)
                out.setdefault(method, {})[layout] = dict(first=first, last=last)
    return out


def main():
    table, verdicts = null_summary()
    summary = dict(protocol_draws=PROTOCOL["draws"], decision_rule=PROTOCOL["decision_rule"],
                   null=table, verdicts=verdicts, tie_test=tie_summary())
    (HERE / "measurements" / "summary.json").write_text(json.dumps(summary, indent=1) + "\n")
    for m in METRICS:
        print(f"\n{m}: supported={verdicts[m]['supported']} maps={verdicts[m]['maps_passing']}")
        for layout in LAYOUTS:
            row = table[m][layout]
            print(f"  {layout:13s} C*={row['gauss']['cstar']:.4f}  " + "  ".join(
                f"{n}: pct={row[n]['percentile']:.3f} med={row[n]['median']:.4f} "
                f"[{row[n]['p05']:.4f},{row[n]['p95']:.4f}]" for n in NULLS))


if __name__ == "__main__":
    main()
