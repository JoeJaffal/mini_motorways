"""Ten no-prediction trials following the road-graph robustness generator."""
import json
import os
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import connected_components, dijkstra
from evolved_rules.gp import TreePolicy, PRIORITY7_TERMS

path = Path(os.environ["ONLINE_ROOT"])/"road_graph/graph_0.txt"
arcs = np.loadtxt(path, skiprows=1, dtype=np.int64)
n = int(arcs[:,:2].max()+1)
# Replicate the authors' symmetric last-write edge matrix without allocating a dense graph.
weights = {}
for u,v,w in arcs:
    weights[min(u,v),max(u,v)] = w
r,c,length = zip(*[(i,j,w) for (u,v),w in weights.items() for i,j in ((u,v),(v,u))])
# A shortest path has fewer than n edges. Encode cost first, then minimum hop count.
graph = csr_matrix((np.array(length)*(n+1)+1,(r,c)),shape=(n,n))
assert connected_components(graph)[0] == 1
policy = TreePolicy(Path("evolved_rules/final/gp8/challengers/cstar.txt").read_text())
features = dict.fromkeys(PRIORITY7_TERMS, 0.0)
# With every other input zero, C* is linear in these two terms.
def score(cost, hops):
    return policy.priority(dict(features, tiles_needed=cost, path_len=hops))
intercept = score(0,0)
wc, wh = score(1,0)-intercept, score(0,1)-intercept


def trial(seed):
    terms = np.random.RandomState(seed).choice(n,2000,replace=False)
    totals = np.zeros(2,dtype=np.int64)
    different_cost = 0
    for idx in range(1,len(terms)):
        dist = dijkstra(graph,indices=terms[idx])[terms[:idx]].astype(np.int64)
        costs, hops = np.divmod(dist,n+1)
        best = np.argmax(intercept + wc*costs + wh*hops)
        assert np.isclose(score(costs[best],hops[best]),intercept+wc*costs[best]+wh*hops[best])
        totals += [costs[best],min(costs)]
        different_cost += int(costs[best]!=min(costs))
    return dict(seed=seed,terminals=len(terms),gp8=int(totals[0]),greedy=int(totals[1]),costlier_links=different_cost)


if __name__ == "__main__":
    with ProcessPoolExecutor(5) as pool:
        rows = list(pool.map(trial, range(10)))
    Path(__file__).with_name("online.json").write_text(json.dumps(rows,indent=1)+"\n")
