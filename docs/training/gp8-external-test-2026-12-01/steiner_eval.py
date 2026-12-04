"""Project GP8 route priority onto the 200 actual PACE Track 1 inputs."""
import csv
import json
import os
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra
from evolved_rules.gp import PRIORITY7_TERMS, TreePolicy


HERE = Path(__file__).resolve().parent
policy = TreePolicy(Path("evolved_rules/final/gp8/challengers/cstar.txt").read_text())


def construct(graph, terminals, weights, method):
    tree = {min(terminals)}
    edges = []
    features = dict.fromkeys(PRIORITY7_TERMS, 0.0)
    while remaining := terminals - tree:
        distances, pred, _ = dijkstra(graph, indices=sorted(tree), min_only=True, return_predecessors=True)
        candidates = []
        for t in sorted(remaining):
            path = []
            v = t
            while v not in tree:
                prev = int(pred[v])
                assert prev >= 0
                path.append((min(v, prev), max(v, prev)))
                v = prev
            features.update(tiles_needed=distances[t], path_len=len(path))
            score = policy.priority(features) if method == "GP8" else -distances[t]
            candidates.append((score, -t, path))
        path = max(candidates)[2]
        edges.extend(path)
        tree.update(v for edge in path for v in edge)
    assert terminals <= tree and len(set(edges)) == len(edges) == len(tree)-1
    return sum(weights[e] for e in edges)


def solve_graph(name, optimum, graph_text):
    terminals, weights = set(), {}
    for line in graph_text.splitlines():
        parts = line.split()
        if parts[:1] == ["Nodes"]:
            n = int(parts[1])
        if parts[:1] == ["E"]:
            u, v, cost = map(int, parts[1:])
            edge = (min(u,v), max(u,v))
            weights[edge] = min(weights.get(edge, cost), cost)
        if parts[:1] == ["T"]:
            terminals.add(int(parts[1]))
    coords = [(u,v,c) for (a,b),c in weights.items() for u,v in [(a,b),(b,a)]]
    rows, cols, values = zip(*coords)
    graph = csr_matrix((values, (rows,cols)), shape=(n+1,n+1))
    costs = {m:construct(graph, terminals, weights, m) for m in ["GP8", "greedy"]}
    assert all(c >= optimum for c in costs.values())
    return dict(instance=name, optimum=optimum, **costs)


def solve(item):
    name, optimum = item
    path = Path(os.environ["PACE_ROOT"]) / "Track1" / name
    return solve_graph(name, optimum, path.read_text())


if __name__ == "__main__":
    ROOT = Path(os.environ["PACE_ROOT"])
    with (ROOT/"track1.csv").open() as f:
        cases = [(r["paceName"].strip(), int(r["opt"])) for r in csv.DictReader(f)]
    assert len(set(cases)) == len(cases) == 200
    with ProcessPoolExecutor(8) as pool:
        results = list(pool.map(solve, cases))
    (HERE/"steiner.json").write_text(json.dumps(results, indent=1)+"\n")
