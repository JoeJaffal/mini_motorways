"""Reproduce the three cost-matched construction rankings on both Sioux Falls families."""
from pathlib import Path
import argparse
import contextlib
import io
import json
import math
import os
import subprocess
import sys

archive = Path(__file__).resolve().parent
repo = archive.parents[2]
upstream = repo / "generalization/upstream/DNDP-path"
sys.path.insert(0, str(repo))
sys.path.insert(0, str(repo / "generalization/dndp"))
from run import Network, candidate_inputs
from evolved_rules.gp import PRIORITY7_TERMS, TreePolicy


def design(net, method, policy):
    remaining = net.B
    built = []
    def score(link):
        if method == "cheapest":
            return -link.cost
        inputs = candidate_inputs(net, link, remaining)
        if method == "demand_per_cost":
            return inputs["shop_demand"] / link.cost
        features = dict.fromkeys(PRIORITY7_TERMS, 0.0)
        features.update(inputs)
        return policy.priority(features)
    while True:
        affordable = [a for a in net.links2 if a not in built and a.cost <= remaining]
        if not affordable:
            break
        best = max(affordable, key=score)
        built.append(best)
        remaining -= best.cost
    return built


def run(size, instance, method, policy):
    with contextlib.redirect_stdout(io.StringIO()):
        net = Network("SiouxFalls", f"SF_DNDP_{size}_{instance}", .25, 1, .001, 1)
        assert len(net.links2) == size
        links = design(net, method, policy)
        spent = sum(a.cost for a in links)
        assert spent <= net.B and len(set(links)) == len(links)
        assert all(a.cost > net.B-spent for a in net.links2 if a not in links)
        travel = net.tapas("UE", {a:int(a in links) for a in net.links2})
        assert math.isfinite(travel) and travel > 0
    return dict(projects=size, instance=instance, ranking=method, links=[a.id for a in links],
                cost=spent, budget=net.B, travel_time=travel, equilibrium_calls=1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=archive/"ranking-results.jsonl")
    output = parser.parse_args().output.resolve()
    revision = subprocess.check_output(["git","-C",str(upstream),"rev-parse","HEAD"], text=True).strip()
    assert revision == "1478f7d77a9514eec94d96c6d47c6460f5c219b4"
    os.chdir(upstream)
    policy = TreePolicy((repo/"evolved_rules/final/gp8/challengers/cstar.txt").read_text())
    with output.open("x") as stream:
        for size in (10, 20):
            for instance in range(1, 11):
                for method in ("gp8", "cheapest", "demand_per_cost"):
                    print(json.dumps(run(size, instance, method, policy)), file=stream, flush=True)
