"""Street-side route enumeration scored by the frozen C* policy."""
import hashlib

import numpy as np
from common import ROOT, SPEC
from evolved_rules.gp import PRIORITY7_TERMS, TreePolicy


class Adapter:
    def __init__(self, ranker):
        if ranker != "cstar":
            raise ValueError("Only the frozen C* scorer is supported")
        path = ROOT / "evolved_rules/final/gp8/challengers/cstar.txt"
        assert hashlib.sha256(path.read_bytes()).hexdigest() == SPEC["policy_sha256"]
        self.policy = TreePolicy(path.read_text())
        self.neutral = dict.fromkeys(PRIORITY7_TERMS, 0.)

    def __call__(self, graph, state, remaining):
        board = Board(graph, graph._get_edge_mask())
        choices = board.routes(remaining)
        rows = []
        for edges, nodes in sorted(choices.items()):
            cost = sum(board.weights[e] for e in edges)
            reached = set.union(set(), *(board.faces_at[n] for n in nodes))
            gain = len(reached & board.missing)
            delta = 0. if board.missing else board.shortcut_gain(edges)
            xy = board.xy[list(nodes)]
            vectors = np.diff(xy, axis=0)
            bends = sum(np.dot(a,b) < .70710678 * np.linalg.norm(a) * np.linalg.norm(b)
                        for a,b in zip(vectors, vectors[1:]))
            junctions = sum(int(board.degree[n] == 2) for n in (nodes[0], nodes[-1]))
            f = dict(self.neutral, tiles_needed=cost/board.unit, path_len=len(edges), turns=bends,
                     new_junctions=junctions, is_attach=int(bool(board.missing)),
                     is_direct=int(not board.missing), pair_connected=int(nodes[-1] in board.road),
                     shop_demand=gain, shop_houses=gain,
                     shop_unassigned=delta*len(board.faces)/board.unit,
                     unserved_shops=len(board.missing), shops=len(board.faces), road_stock=remaining)
            gp = self.policy.priority(f)
            rows.append((edges, gp, gain, delta))
        best = max(row[1] for row in rows)
        best_gp = [row for row in rows if abs(row[1] - best) <= 1.e-12]
        chosen = best_gp[0]
        return chosen[0][0], dict(route=chosen[0], gain=chosen[2], projected_ad_gain=chosen[3],
                candidates=len(rows), legal_first=len(board.legal), candidate_first=len({row[0][0] for row in rows}),
                top_routes=len(best_gp), top_first=len({row[0][0] for row in best_gp}),
                gp_first=best_gp[0][0][0],
                gp_min=min(row[1] for row in rows), gp_max=max(row[1] for row in rows),
                phase="access" if board.missing else "distance")


class Board:
    def __init__(self, g, mask):
        self.ends = g.edge_index
        self.weights = g.edge_length
        self.unit = np.median(self.weights)
        self.legal = set(map(int,np.flatnonzero(mask)))
        self.xy = np.array([(n.x,n.y) for n in g.node_list])
        self.road = set(g.road_nodes_idx)
        self.adj = [[] for n in g.node_list]
        self.degree = [0]*len(self.adj)
        built = set(g.road_edges)
        for e,(a,b) in enumerate(self.ends):
            if g.edge_list[e] in built:
                self.degree[a] += 1
                self.degree[b] += 1
            else:
                self.adj[a].append((b,e))
                self.adj[b].append((a,e))
        index = {n:i for i,n in enumerate(g.node_list)}
        self.faces = [[index[n] for n in f.nodes] for f in g.inner_facelist]
        self.missing = {i for i,f in enumerate(g.inner_facelist) if f in g.interior_parcels}
        self.faces_at = [set() for n in self.adj]
        for i,face in enumerate(self.faces):
            for n in face:
                self.faces_at[n].add(i)
        if not self.missing:
            self.dist = np.array(g.td_dict, dtype=float)
            self.ids = np.concatenate(self.faces)
            self.starts = np.cumsum([0]+list(map(len,self.faces[:-1])))
            self.before = self.mean_distance(self.dist, self.road)

    def mean_distance(self, dist, road):
        d = dist.copy()
        for n in range(len(d)):
            if n not in road:
                d[n,n] = 1000.
        f = np.minimum.reduceat(d[self.ids],self.starts,axis=0)
        ff = np.minimum.reduceat(f[:,self.ids],self.starts,axis=1)
        return float(ff.sum()/(len(ff)*(len(ff)-1)))

    def shortcut_gain(self, edges):
        d = self.dist
        road = self.road.copy()
        for e in edges:
            a,b = self.ends[e]
            road.update((a,b))
            via = d[:,a,None]+self.weights[e]+d[b,None,:]
            d = np.minimum(d,np.minimum(via,via.T))
        return max(0., self.before-self.mean_distance(d,road))

    def routes(self, remaining):
        choices = {}
        def visit(nodes, edges, missing, cap):
            n = nodes[-1]
            after = missing - self.faces_at[n]
            # Every endpoint on an as-yet unserved boundary grants access. In
            # distance mode a new boundary entrance or a return to road qualifies.
            if (self.missing and self.missing != after and self.faces_at[n] & missing
                or not self.missing and (n in self.road or self.faces_at[n])):
                choices.setdefault(edges,nodes)
            if len(edges)>=cap or n in self.road:
                return
            # When any road-adjacent edge touches an unserved boundary, the
            # release suppresses all other moves, including later route edges.
            preferred = bool(after) and any(self.faces_at[v] & after for u in self.road.union(nodes)
                                              for v,_ in self.adj[u])
            for v,e in self.adj[n]:
                if v not in nodes and (not preferred or self.faces_at[v] & after):
                    visit(nodes+(v,),edges+(e,),after,cap)
        for cap in range(min(3,remaining),remaining+1):
            for e in sorted(self.legal):
                a,b = self.ends[e]
                for u,v in ((a,b),(b,a)):
                    if u in self.road:
                        visit((u,v),(e,),self.missing,cap)
            if choices:
                break
        if not choices:  # No complete access route fits the remaining budget.
            for e in sorted(self.legal):
                a,b = self.ends[e]
                choices[(e,)] = (a,b) if a in self.road else (b,a)
        return choices
