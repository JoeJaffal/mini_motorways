"""The archived route adapter with a swappable route scorer and tie rule.

VariantAdapter reuses the archive's route generator (Board) and feature definitions unchanged. Only two things
can vary: how a route is scored, and which of the routes tied at the best score is built. With
scorer="cstar" or "simple" and tie="first" it is the archived Adapter (tests/test_variants.py checks this
edge by edge on all four maps).
"""
import os
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ARCHIVE = HERE.parent / "harare-adapted-gp-2026-12-02"
sys.path.insert(0, str(ARCHIVE))

from adapter import Adapter, Board  # noqa: E402
from common import BENCH, CompetitionEnv, config, play  # noqa: E402

LAYOUTS = ["Epworth_Demo", "CapeTown1", "CapeTown2", "india"]
FEATURES = ["tiles_needed", "path_len", "turns", "new_junctions", "coverage", "shop_unassigned", "pair_connected"]


def feature_value(f, name):
    """Value of a protocol feature in an adapter feature dict (coverage = shop_demand = shop_houses)."""
    return f["shop_demand"] if name == "coverage" else f[name]


class LinearScorer:
    """Score = sum of weights[k] * feature k, over the protocol features."""

    def __init__(self, weights):
        self.weights = {k: float(weights[k]) for k in FEATURES}

    def __call__(self, f, gain, delta, cost):
        return sum(w * feature_value(f, k) for k, w in self.weights.items())


class VariantAdapter(Adapter):
    def __init__(self, scorer, tie="first"):
        super().__init__("cstar")
        if tie not in ("first", "last"):
            raise ValueError(tie)
        if scorer == "cstar":
            scorer = lambda f, gain, delta, cost: self.policy.priority(f)  # noqa: E731
        elif scorer == "simple":
            scorer = lambda f, gain, delta, cost: (gain if f["is_attach"] else delta) / cost  # noqa: E731
        self.scorer, self.tie = scorer, tie

    def features(self, board, edges, nodes, remaining):
        """The archived adapter's feature dict for one route, plus (gain, delta, cost)."""
        cost = sum(board.weights[e] for e in edges)
        reached = set.union(set(), *(board.faces_at[n] for n in nodes))
        gain = len(reached & board.missing)
        delta = 0. if board.missing else board.shortcut_gain(edges)
        xy = board.xy[list(nodes)]
        vectors = np.diff(xy, axis=0)
        bends = sum(np.dot(a, b) < .70710678 * np.linalg.norm(a) * np.linalg.norm(b)
                    for a, b in zip(vectors, vectors[1:]))
        junctions = sum(int(board.degree[n] == 2) for n in (nodes[0], nodes[-1]))
        f = dict(self.neutral, tiles_needed=cost/board.unit, path_len=len(edges), turns=bends,
                 new_junctions=junctions, is_attach=int(bool(board.missing)),
                 is_direct=int(not board.missing), pair_connected=int(nodes[-1] in board.road),
                 shop_demand=gain, shop_houses=gain,
                 shop_unassigned=delta*len(board.faces)/board.unit,
                 unserved_shops=len(board.missing), shops=len(board.faces), road_stock=remaining)
        return f, gain, delta, cost

    def candidates(self, graph, remaining):
        """[(edges, f, gain, delta, cost)] for every proposed route, in the archive's sorted order."""
        board = Board(graph, graph._get_edge_mask())
        return board, [(edges, *self.features(board, edges, nodes, remaining))
                       for edges, nodes in sorted(board.routes(remaining).items())]

    def __call__(self, graph, state, remaining):
        board, rows = self.candidates(graph, remaining)
        scores = [self.scorer(f, gain, delta, cost) for _, f, gain, delta, cost in rows]
        best = max(scores)
        tied = [i for i, s in enumerate(scores) if abs(s - best) <= 1.e-12]
        i = tied[0] if self.tie == "first" else tied[-1]
        edges, f, gain, delta, cost = rows[i]
        return edges[0], dict(route=edges, gain=gain, projected_ad_gain=delta, score=scores[i],
                              tied_routes=len(tied), tied_first=len({rows[j][0][0] for j in tied}),
                              phase="access" if board.missing else "distance")


def run_variant(layout, adapter):
    """Play one full-budget episode in the official environment; adds unserved_area to the result."""
    os.chdir(BENCH)
    result = play(CompetitionEnv(config(layout)), adapter)
    result["unserved_area"] = sum(a["inaccessible"] for a in result["actions"])
    return result
