"""Replay the archived GP-8 choices and compare one-segment alternatives."""

import hashlib
from pathlib import Path
from statistics import median
import sys

import numpy as np

ARCHIVE = Path(__file__).resolve().parent
ADAPTER = ARCHIVE.parents[2] / "kdd_gp8"
sys.path.insert(0, str(ADAPTER))
from run import GLOBAL_TERMS, MODEL, PRIORITY7_TERMS, TreePolicy, accepts_build, routes
from benchmark import Episode, digest, read, write


def with_edge(distances, u, v, cost):
    forward = distances[:, u, None] + cost + distances[v, None, :]
    return np.minimum(distances, np.minimum(forward, forward.T))


def audit(scenario_file, result_file, policy):
    scenario = read(scenario_file)
    saved = read(result_file)
    assert saved["scenario_sha256"] == digest(scenario)
    assert saved["model_sha256"] == hashlib.sha256(MODEL.read_bytes()).hexdigest()
    episode = Episode(scenario)
    doors = {place: set(pair) for place, pair in saved["entrances"].items()}
    unit = median(edge["cost"] for edge in episode.edges.values())
    index = {node: i for i, node in enumerate(episode.nodes)}
    boundaries = [[index[n] for n in nodes] for nodes in episode.places.values()]
    upper = np.triu_indices(len(boundaries), k=1)
    distances = np.full((len(index), len(index)), np.inf)
    np.fill_diagonal(distances, 0)
    edges = {
        eid: (index[edge["u"]], index[edge["v"]], edge["cost"])
        for eid, edge in episode.edges.items()
    }
    for eid in episode.initial:
        distances = with_edge(distances, *edges[eid])

    road_audit = []
    for decision in saved["decisions"]:
        road_nodes = episode.road_nodes()
        unserved = set(episode.unserved())
        pending = [pair for pair in doors.values() if not road_nodes & pair]
        globals_ = dict.fromkeys(GLOBAL_TERMS, 0.0)
        globals_.update(road_stock=episode.budget-len(episode.actions),
                        unserved_shops=len(pending), shops=len(doors))

        def vertices(path):
            return {episode.edges[eid][end] for eid in path for end in ("u", "v")}

        def score(path):
            touched = vertices(path)
            features = dict.fromkeys(PRIORITY7_TERMS, 0.0)
            features.update(globals_, tiles_needed=len(path), path_len=len(path),
                            path_cost_s=sum(edges[e][2] for e in path) / unit,
                            shop_demand=sum(bool(touched & pair) for pair in pending),
                            is_direct=1)
            return policy.priority(features)

        proposals = routes(episode, doors)
        chosen = tuple(decision["proposed"])
        scores = {path: score(path) for path in proposals}
        assert max(scores, key=scores.get) == chosen
        assert np.isclose(scores[chosen], decision["priority"], atol=1e-12, rtol=0)
        hold = policy.hold(globals_)
        assert np.isclose(hold, decision["hold"], atol=1e-12, rtol=0)
        cost = sum(edges[e][2] for e in chosen)
        row = dict(step=len(episode.actions)+1, proposed=chosen,
                   built=decision["built"], candidates=len(proposals),
                   post_access=not unserved, proxy_pending=len(pending),
                   true_pending=len(unserved),
                   served_but_proxy_pending=sum(place not in unserved and not road_nodes & pair
                                                for place, pair in doors.items()),
                   max_proposal_cost=bool(np.isclose(cost, max(sum(edges[e][2] for e in path)
                                                              for path in proposals))),
                   max_same_length_cost=bool(np.isclose(
                       cost, max(sum(edges[e][2] for e in path)
                                 for path in proposals if len(path) == len(chosen)))),
                   chosen_cost=cost)

        if not unserved:
            to_parcel = np.stack([distances[:, nodes].min(axis=1) for nodes in boundaries], axis=1)
            # Two parcels may share an off-road junction. Exclude those junctions
            # from the current distance, but allow a candidate to activate one.
            active = {index[node] for node in road_nodes}
            between = np.stack([to_parcel[[n for n in nodes if n in active]].min(axis=0)
                                for nodes in boundaries])
            average = between[upper].mean()
            assert np.isclose(average, episode.metrics()["AD"], atol=1e-10, rtol=0)
            alternatives = []
            for eid in episode.legal_actions():
                u, v, edge_cost = edges[eid]
                forward = to_parcel[u, :, None] + edge_cost + to_parcel[v, None, :]
                updated = np.minimum(between, np.minimum(forward, forward.T))
                for node in (u, v):
                    # Parcels sharing a newly activated junction have distance zero.
                    if node not in active:
                        shares = to_parcel[node] == 0
                        updated[np.ix_(shares, shares)] = 0
                alternatives.append((float(average-updated[upper].mean()), eid, edge_cost))
            gain, eid, edge_cost = max(alternatives)
            # Independently verify the best candidate with the archived evaluator.
            episode.roads.add(eid)
            try:
                assert np.isclose(gain, average - episode.metrics()["AD"], atol=1e-10, rtol=0)
            finally:
                episode.roads.remove(eid)
            row.update(ad_before=float(average), best_single=eid,
                       best_single_gain=gain, best_single_cost=edge_cost)

        built = []
        if accepts_build(scores[chosen], hold):
            for eid in chosen:
                if eid not in episode.legal_actions():
                    break
                episode.step(eid)
                distances = with_edge(distances, *edges[eid])
                built.append(eid)
        assert built == decision["built"]
        row["new_access"] = len(unserved - set(episode.unserved()))
        if not unserved:
            row["chosen_gain"] = float(average-episode.metrics()["AD"])
            row["built_cost"] = sum(edges[e][2] for e in built)
            row["chosen_single_gain_verified"] = len(built) == 1 and bool(np.isclose(
                row["chosen_gain"], next(delta for delta, eid, _ in alternatives if eid == built[0]),
                atol=1e-10, rtol=0))
            assert len(built) != 1 or row["chosen_single_gain_verified"]
        road_audit.append(row)
    assert episode.actions == saved["actions"]
    assert episode.metrics() == saved["metrics"]
    return road_audit


if __name__ == "__main__":
    model = TreePolicy(MODEL.read_text())
    runs = {"harare": "result", "CapeTown1": "CapeTown1-result",
            "CapeTown2": "CapeTown2-result", "india": "india-result"}
    write(ARCHIVE / "decision-audit.json", {
        name: audit(ADAPTER / f"{name}.json", ARCHIVE / f"{result}.json", model)
        for name, result in runs.items()
    })
