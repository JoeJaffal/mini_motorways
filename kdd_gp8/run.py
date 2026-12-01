"""Frozen GP-8 construction transfer on the published Epworth graph."""
import argparse
import hashlib
import heapq
import itertools
import math
from pathlib import Path
from statistics import median
import sys

from benchmark import Episode, digest, read, write

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from evolved_rules.agent import accepts_build
from evolved_rules.gp import GLOBAL_TERMS, PRIORITY7_TERMS, TreePolicy

MODEL = HERE.parent / "evolved_rules/final/gp8/challengers/cstar.txt"


def entrances(ep):
    # Widest-separated boundary pair; stable IDs resolve equal distances.
    result = {}
    for place, nodes in ep.places.items():
        pairs = itertools.combinations(sorted(nodes), 2)
        result[place] = max(pairs, key=lambda pair: math.dist(
            ep.nodes[pair[0]]["xy"], ep.nodes[pair[1]]["xy"]))
    return result


def routes(ep, doors):
    roads = ep.road_nodes()
    targets = {n for pair in doors.values() for n in pair}
    remaining = ep.budget - len(ep.actions)
    legal = ep.legal_actions()
    adjacency = {n: [] for n in ep.nodes}
    for eid, edge in sorted(ep.edges.items()):
        if eid in ep.roads or edge["barrier"]:
            continue
        u, v = edge["u"], edge["v"]
        adjacency[u].append((v, eid, edge["cost"]))
        adjacency[v].append((u, eid, edge["cost"]))
    proposals = {(eid,) for eid in legal}
    # For each legal first step, find least-cost extensions to entrances or
    # reconnections. All unbuilt graph links are available to this search.
    for eid in legal:
        edge = ep.edges[eid]
        for start, end in ((edge["u"], edge["v"]), (edge["v"], edge["u"])):
            if start not in roads or end in roads:
                continue
            queue = [(edge["cost"], (eid,), end)]
            seen = {start}
            while queue:
                cost, path, node = heapq.heappop(queue)
                if node in seen:
                    continue
                seen.add(node)
                if node in targets or node in roads:
                    proposals.add(path)
                if node in roads or len(path) >= remaining:
                    continue
                for nxt, link, weight in adjacency[node]:
                    if nxt not in seen:
                        heapq.heappush(queue, (cost + weight, path + (link,), nxt))
    return sorted(proposals)


def play(map_path=HERE / "harare.json"):
    scenario = read(map_path)
    ep = Episode(scenario)
    doors = entrances(ep)
    unit = median(e["cost"] for e in ep.edges.values())
    policy = TreePolicy(MODEL.read_text(), name="gp8-kdd")
    decisions = []
    while ep.legal_actions():
        road_nodes = ep.road_nodes()
        pending = [set(pair) for pair in doors.values() if not road_nodes.intersection(pair)]
        globals_ = dict.fromkeys(GLOBAL_TERMS, 0.0)
        globals_.update(road_stock=ep.budget-len(ep.actions), unserved_shops=len(pending),
                        shops=len(doors))
        def priority(path):
            vertices = {ep.edges[e][side] for e in path for side in ("u", "v")}
            features = dict.fromkeys(PRIORITY7_TERMS, 0.0)
            features.update(globals_)
            features.update(tiles_needed=len(path), path_len=len(path),
                            path_cost_s=sum(ep.edges[e]["cost"] for e in path)/unit,
                            shop_demand=sum(bool(vertices & pair) for pair in pending),
                            is_direct=1)
            return policy.priority(features)
        proposals = routes(ep, doors)
        path = max(proposals, key=priority)
        score, hold = priority(path), policy.hold(globals_)
        applied = []
        decisions.append(dict(proposed=path, priority=score, hold=hold, built=applied))
        if not accepts_build(score, hold):
            break
        for eid in path:
            if eid not in ep.legal_actions():
                break
            ep.step(eid)
            applied.append(eid)
    return dict(scenario_sha256=digest(scenario), model_sha256=hashlib.sha256(MODEL.read_bytes()).hexdigest(),
                entrances=doors, decisions=decisions, actions=ep.actions, metrics=ep.metrics())


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=HERE/"result.json")
    parser.add_argument("--map", type=Path, default=HERE/"harare.json")
    args = parser.parse_args()
    result = play(args.map)
    write(args.output, result)
    print(result["metrics"])
