"""Use the release's topological classes, short paths and weighted sampler."""
import copy
import itertools
import random
import networkx as nx

from common import np
from road_planning.envs import my_graph_helpers as hs


class Heuristic:
    def __init__(self, seed):
        random.seed(seed)
        # Spelling removed in NetworkX 2.4, used by upstream weak_dual.
        if not hasattr(nx, "connected_component_subgraphs"):
            nx.connected_component_subgraphs = lambda g: (g.subgraph(c) for c in nx.connected_components(g))

    def __call__(self, g, state, remaining):
        legal = set(map(int,np.flatnonzero(g._get_edge_mask())))
        ids = {e:i for i,e in enumerate(g.edge_list)}
        if g.interior_parcels:
            classes,_ = hs.form_equivalence_classes(g,only_k_max=False)
            # Older NetworkX returned a sized neighbor list. The helper adds
            # and removes temporary centroid edges; isolate them from RoadEnv.
            tmp = copy.copy(g)
            tmp.G = g.G.copy()
            neighbors = tmp.G.neighbors
            tmp.G.neighbors = lambda n: list(neighbors(n))
            for depth in sorted(classes,reverse=True):
                paths = {}
                for f in classes[depth]:
                    if f in g.interior_parcels:
                        paths.update(hs.find_short_paths(tmp,f,barriers=False))
                paths = {p:w for p,w in paths.items() if len(p)>1 and w>0
                         and ids[g.G[p[0]][p[1]]["myedge"]] in legal}
                if paths:
                    p, edges = hs.choose_path(g,paths,alpha=8)
                    return ids[edges[0]], dict(mode="deepest", depth=depth,
                                                candidates=len(paths), route=[ids[e] for e in edges])
        else:
            # Normalized map units. Score actual road detours with no virtual
            # five-metre edges. Walk past pairs whose shortest path is built.
            def ratio(pair):
                i,j = pair
                return g.td_dict[i][j]/hs.distance(g.node_list[i],g.node_list[j])
            pairs = sorted(itertools.combinations(sorted(g.road_nodes_idx),2),key=ratio,reverse=True)
            for i,j in pairs:
                p = nx.shortest_path(g.G,g.node_list[i],g.node_list[j],weight="weight")
                edges = [ids[e] for e in hs.ptup_to_mypath(g,p)]
                for e in edges:
                    if e in legal:
                        return e, dict(mode="bisect", endpoints=[i,j], route=edges)
        return min(legal,key=lambda e:(g.edge_length[e],e)), dict(mode="cheapest-fallback")
