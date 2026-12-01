"""Frozen C* priority transfer to published Sioux Falls designs."""
import argparse
import ast
import contextlib
import io
import json
import math
import operator
import os
import sys
from pathlib import Path
from time import perf_counter

from src.Network import Network

ROOT = Path(__file__).resolve().parent
REFERENCE = {1: 6219.7, 2: 6530.4}


def priority_tree():
    line = (ROOT / "cstar.txt").read_text().splitlines()[0]
    return ast.parse(line.removeprefix("priority: "), mode="eval").body


def evaluate(node, features):
    if isinstance(node, ast.Name):
        return features.get(node.id, 0.0)
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        return -evaluate(node.operand, features)
    operation = {"add": operator.add, "mul": operator.mul}[node.func.id]
    return operation(*(evaluate(arg, features) for arg in node.args))


def network(instance):
    return Network("SiouxFalls", f"SF_DNDP_10_{instance}", .25, 1, .001, 1)


def total_time(instance, selected):
    net = network(instance)
    decision = {link: int(link.id in selected) for link in net.links2}
    score = net.tapas("UE", decision)
    if not math.isfinite(score) or score <= 0:
        raise ValueError("Invalid equilibrium travel time")
    return score


def candidate_inputs(net, link, remaining):
    return {
        "tiles_needed": link.cost / 1000,
        "road_stock": remaining / 1000,
        "path_cost_s": link.t_ff,
        "is_direct": 1,
        "shop_demand": sum(zone.getDemand(link.end) for zone in net.zones),
    }


def gp8_design(net):
    repo = ROOT.parents[1]
    if str(repo) not in sys.path:
        sys.path.insert(0, str(repo))
    from evolved_rules.agent import accepts_build
    from evolved_rules.gp import GLOBAL_TERMS, PRIORITY7_TERMS, TreePolicy

    model = repo / "evolved_rules/final/gp8/challengers/cstar.txt"
    policy = TreePolicy(model.read_text(), name="gp8-cstar")
    remaining = net.B
    ids = []
    trace = []
    while True:
        affordable = [a for a in net.links2 if a.id not in ids and a.cost <= remaining]
        if not affordable:
            break
        globals_ = dict.fromkeys(GLOBAL_TERMS, 0.0)
        globals_["road_stock"] = remaining / 1000
        scores = []
        for link in affordable:
            inputs = dict.fromkeys(PRIORITY7_TERMS, 0.0)
            inputs.update(globals_)
            inputs.update(candidate_inputs(net, link, remaining))
            scores.append(policy.priority(inputs))
        best = scores.index(max(scores))
        hold = policy.hold(globals_)
        build = accepts_build(scores[best], hold)
        link = affordable[best]
        trace.append(dict(id=link.id, priority=scores[best], hold=hold, build=build))
        if not build:
            break
        ids.append(link.id)
        remaining -= link.cost
    return sorted(ids), net.B - remaining, net.B, trace


def design(instance, policy, score_design=total_time):
    net = network(instance)
    tree = priority_tree()
    remaining = net.B
    selected = set()
    while True:
        affordable = [a for a in net.links2 if a.id not in selected and a.cost <= remaining]
        if not affordable:
            break
        if policy == "greedy":
            current = score_design(instance, selected)
            scores = [(current - score_design(instance, selected | {a.id})) / a.cost for a in affordable]
            if max(scores) <= 0:
                break
        else:
            scores = [evaluate(tree, candidate_inputs(net, a, remaining)) for a in affordable]
        best = affordable[scores.index(max(scores))]
        selected.add(best.id)
        remaining -= best.cost
    return sorted(selected), net.B - remaining, net.B


def run(instance, policy):
    calls = 0

    def score_design(instance, selected):
        nonlocal calls
        calls += 1
        return total_time(instance, selected)

    start = perf_counter()
    with contextlib.redirect_stdout(io.StringIO()):
        if policy == "gp8":
            selected, cost, budget, trace = gp8_design(network(instance))
        else:
            selected, cost, budget = design(instance, policy, score_design)
        score = score_design(instance, selected)
    return dict(**({"decisions": trace} if policy == "gp8" else {}), instance=instance, policy=policy, links=selected, cost=cost, budget=budget,
                travel_time=score, equilibrium_calls=calls, seconds=perf_counter()-start,
                reference_gap_pct=100*(score/REFERENCE[instance]-1) if instance in REFERENCE else None)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--instances", nargs="+", type=int, choices=range(1, 11), default=[1, 2])
    parser.add_argument("--policies", nargs="+", choices=["cstar", "greedy", "gp8"], default=["cstar"])
    args = parser.parse_args()
    os.chdir(ROOT)
    for instance in args.instances:
        for policy in args.policies:
            print(json.dumps(run(instance, policy)), flush=True)
