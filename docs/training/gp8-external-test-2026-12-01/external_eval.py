"""Run the public S18-H held-out benchmark with a frozen GP8 route/hold adapter."""
import concurrent.futures
import hashlib
import itertools
import json
import os
import sys
from pathlib import Path

import numpy as np
from evolved_rules.gp import PRIORITY7_TERMS, TreePolicy

HERE = Path(__file__).resolve().parent
EXTERNAL = Path(os.environ["S18_ROOT"])
sys.path.insert(0, str(EXTERNAL / "research/hierarchical_planner/code"))
import world_model  # installs upstream Python path
import executor
import planner
from synthetic_rl import s13_baselines as benchmark
from run_baselines import TEST_SEEDS

policy_path = Path("evolved_rules/final/gp8/challengers/cstar.txt")
assert hashlib.sha256(policy_path.read_bytes()).hexdigest() == "7140f960fe396c30cd50a620deb98fade61f09bc82e3053bc02f4c1dbb5c6b10"
policy = TreePolicy(policy_path.read_text())
original_score = planner.score_all


def transfer_score(world, candidates, weights):
    original_score(world, candidates, weights)
    # Missing native features (vehicle states, upgrade inventory, etc.) stay zero.
    common = dict.fromkeys(PRIORITY7_TERMS, 0.0)
    common.update(road_stock=world.concrete, houses=len(world.houses), shops=len(world.dests),
                  unserved_houses=len(world.houses) - len(world.connected),
                  unserved_shops=len(world.unreached_dests()))
    threshold = policy.hold(common)
    for candidate in candidates:
        if candidate.kind == "REMOVE":
            candidate.score = -planner.INF  # no GP removal features in this port
        if candidate.kind != "CONNECT" or candidate.would_destroy_functional_connection or not candidate.confidence:
            continue
        if candidate.concrete_cost > world.concrete:
            candidate.score = -planner.INF
            continue
        path = candidate.path
        headings = [(b[0]-a[0], b[1]-a[1]) for a, b in zip(path, path[1:])]
        house = candidate.targets["house"]
        group = candidate.targets["group"]
        # The route ends in a component which serves this colour. Read visible pins.
        component = world.component(candidate.targets["goal"])
        destinations = [d for d in world.dests if d["group"] == group and
                        world.component(d["tiles"][0]) == component]
        features = dict(common, tiles_needed=candidate.concrete_cost, path_len=candidate.route_len,
                        turns=sum(a != b for a, b in zip(headings, headings[1:])),
                        shared_cells=candidate.reused_edges, house_served=int(house in world.connected),
                        shop_demand=max((d["demand"] for d in destinations), default=0))
        candidate.score = policy.priority(features) - threshold  # WAIT scores zero


def run(job):
    idx, rep, name = job
    seed = 7000 + 100 * idx + rep
    planner.score_all = transfer_score if name == "GP8 route+hold" else original_score
    weights = planner.Weights(greedy=name == "A greedy", serve_unreached_dests=name in ("B+", "GP8 route+hold"))
    controller = executor.Executor(weights)
    def act(env):
        action = controller.act(env)
        assert env.action_masks()[action]
        return action
    row = benchmark.episode(act, idx, seed)
    return dict(policy=name, idx=idx, seed=seed, **row)


if __name__ == "__main__":
    indices = [i for i,s in enumerate(benchmark.SC) if s["game_seed"] in TEST_SEEDS]
    assert len(indices) == 12
    names = ["GP8 route+hold", "B+", "B resource", "A greedy"]
    jobs = itertools.product(indices, range(3), names)
    with concurrent.futures.ProcessPoolExecutor(12) as pool:
        rows = list(pool.map(run, jobs))
    (HERE / "external.json").write_text(json.dumps(rows, indent=1, default=lambda x: x.item()) + "\n")
