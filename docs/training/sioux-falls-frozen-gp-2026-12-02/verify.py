"""Audit the complete score cache, frozen expressions and both policy replays."""
import ast
import csv
from concurrent.futures import ProcessPoolExecutor
import json

from experiment import CFG, OUTPUT, Evaluator, allocations, diagnostic, save
from evolved_rules.gp import PRIORITY7_TERMS, SCALE


def assigned_names(expr):
    tree = ast.parse(expr, mode="eval")
    return sorted({n.id for n in ast.walk(tree) if isinstance(n,ast.Name) and n.id in SCALE})


def tighter(job):
    seed, plan, original = job
    if seed not in evaluators:
        evaluators[seed] = Evaluator(seed)
    other = evaluators[seed].solve(plan, 1e-12)[0]
    return abs(original-other["hours"])


evaluators = {}


def main():
    with (OUTPUT / "allocations.csv").open() as f:
        values = {(int(r["demand_seed"]),tuple(int(r[f"p{i}"]) for i in range(1,6))):float(r["vehicle_hours"])
                  for r in csv.DictReader(f)}
    cases = json.loads((OUTPUT / "cases.json").read_text())
    assert set(values) == {(c["seed"],p) for c in cases for p in allocations(c["budget"])}
    with ProcessPoolExecutor(12) as pool:
        errors = list(pool.map(tighter, [(s,p,h) for (s,p),h in values.items()], chunksize=16))
    assert max(errors) < CFG["tie_vehicle_hours"]
    margins = {}
    for case in cases:
        ranked = sorted(values[case["seed"],p] for p in allocations(case["budget"]))
        margins[case["name"]] = ranked[1] - ranked[0]
        assert margins[case["name"]] > CFG["tie_vehicle_hours"] + 2*max(errors)
    tree, context = diagnostic()
    expressions = dict(line.split(": ",1) for line in tree.text.splitlines())
    names = {head:assigned_names(expressions[head]) for head in ("priority","hold")}
    assert set(names["priority"]) == set(PRIORITY7_TERMS) - {"driveway_turn"}
    assert set(context) >= set(PRIORITY7_TERMS)
    # Direct interface probe: even granting the three proxy measurements does
    # not produce a complete native argument vector. Never default missing keys.
    ev = Evaluator(0)
    proxy = dict(tiles_needed=1, road_stock=10, path_cost_s=ev.free[ev.pairs[0]].mean()*36)
    direct = {}
    for head in names:
        try:
            getattr(tree, head)(proxy)
        except KeyError as exc:
            direct[head] = dict(first_missing=exc.args[0], missing_used_inputs=sorted(set(names[head])-proxy.keys()))
        else:
            raise AssertionError(f"unexpected complete {head} interface")
    save("audit.json", dict(cache_entries=len(values), tighter_tolerance=1e-12,
                            max_abs_change_hours=max(errors), runner_up_minus_best_hours=margins,
                            expression_inputs=names, native_probe=direct))
    print("Verified",len(values),"allocations; max change",max(errors),"vehicle-hours")


if __name__ == "__main__":
    main()
