"""Probe frozen C* against the official road graph without imputing missing state."""
import argparse
import ast
import hashlib
import importlib
import json
import math
from pathlib import Path
import pickle
import subprocess
import sys
import types

import numpy as np

from evolved_rules.candidates import coverage_targets
from evolved_rules.gp import SCALE, TreePolicy

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PROTOCOL = json.loads((HERE / "protocol.json").read_text())
SHAPE_TERMS = ("path_len", "turns", "new_junctions")
WEIGHTS = (0.3561, -0.9594, -0.0515)


def write_json(path, data):
    path.write_text(json.dumps(data, indent=2, allow_nan=False) + "\n")


def champion():
    path = ROOT / PROTOCOL["policy"]
    assert hashlib.sha256(path.read_bytes()).hexdigest() == PROTOCOL["policy_sha256"]
    return TreePolicy(path.read_text())


def terminals(tree, head):
    expr = dict(line.split(": ", 1) for line in tree.text.splitlines())[head]
    return sorted({n.id for n in ast.walk(ast.parse(expr, mode="eval"))
                   if isinstance(n, ast.Name) and n.id in SCALE})


def graph_module(checkout):
    head = subprocess.check_output(["git", "-C", checkout, "rev-parse", "HEAD"], text=True).strip()
    assert head == PROTOCOL["benchmark_revision"]
    subprocess.run(["git", "-C", checkout, "diff", "--exit-code", "HEAD", "--", "data", "road_planning"], check=True)
    sys.path.insert(0, str(checkout))
    # Import only the released graph code. envs.__init__ otherwise imports PPO dependencies.
    envs = types.ModuleType("road_planning.envs")
    envs.__path__ = [str(checkout / "road_planning/envs")]
    sys.modules[envs.__name__] = envs
    return importlib.import_module("road_planning.envs.my_graph")


class GraphReader(pickle.Unpickler):
    """The archived .mg files name the upstream graph classes under 'my_graph'."""
    def __init__(self, stream, module):
        super().__init__(stream)
        self.module = module

    def find_class(self, module, name):
        if module == "my_graph" and name in {"MyGraph", "MyNode", "MyEdge", "MyFace"}:
            return getattr(self.module, name)
        allowed = {
            "numpy.core.multiarray": {"_reconstruct", "scalar"}, "numpy": {"ndarray", "dtype"},
            "networkx.classes.graph": {"Graph"}, "networkx.classes.reportviews": {"EdgeView", "NodeView"},
            "networkx.classes.coreviews": {"AdjacencyView"}, "builtins": {"dict"},
        }
        if name in allowed.get(module, set()):
            return super().find_class(module, name)
        raise ValueError((module, name))


def initial_graph(path, module):
    with path.open("rb") as stream:
        graph = GraphReader(stream, module).load()
    # Same four calls, same order as RoadEnv.load_graph.
    graph.define_roads()
    graph.define_interior_parcels()
    graph.td_dict_init()
    graph.feature_init()
    return graph


def missing_result(method, values):
    try:
        method(values)
    except KeyError as exc:
        return exc.args[0]
    raise AssertionError("Frozen scorer unexpectedly produced a complete score")


def missing_generator_input(graph):
    try:
        coverage_targets(graph)
    except AttributeError as exc:
        return exc.name
    raise AssertionError("Unexpected native house/shop targets on a parcel graph")


def snapshot(graph, tree, legal):
    _, _, edge_features, _, mask = graph.get_obs()
    assert legal == np.flatnonzero(mask).tolist()
    rows = []
    for i in legal:
        nodes = graph.edge_list[i].nodes
        degrees = [graph.node_degree_road[n] for n in nodes]
        evidence = dict(path_len=1, turns=0, new_junctions=degrees.count(2))
        # Just these additive terms survive the generous single-segment analogy.
        # No missing term is set to zero or passed to the native scorer as zero.
        contribution = sum(w * evidence[k] / SCALE[k] for k, w in zip(SHAPE_TERMS, WEIGHTS))
        rows.append(dict(edge=i, node_ids=graph.edge_index[i], xy=[list(n.loc) for n in nodes],
                         road_degree_before=degrees, official_edge_features=edge_features[i].tolist(),
                         structural_inputs=evidence, structural_contribution=contribution,
                         native_priority=None, missing_key=missing_result(tree.priority, evidence)))
    top = max(r["structural_contribution"] for r in rows)
    tied = [r["edge"] for r in rows if r["structural_contribution"] == top]
    # Replay the same candidates in reverse order through both interfaces.
    reverse = list(reversed(rows))
    for row in reverse:
        assert missing_result(tree.priority, row["structural_inputs"]) == row["missing_key"]
    forward_pick = max(rows, key=lambda r: r["structural_contribution"])["edge"]
    reverse_pick = max(reverse, key=lambda r: r["structural_contribution"])["edge"]
    assert (forward_pick, reverse_pick) == (tied[0], tied[-1])
    return dict(completed_builds=graph.build_road_num, cost=graph.total_cost(),
                inaccessible=len(graph.interior_parcels), legal_count=len(legal), candidates=rows,
                native_hold=None, hold_missing_key=missing_result(tree.hold, {}),
                native_action=None, missing_generator_input=missing_generator_input(graph), partial_top=tied, first_forward=forward_pick, first_reverse=reverse_pick)


def inventory(graph, path):
    obs = graph.get_obs()
    return dict(file=path.name, missing_generator_input=missing_generator_input(graph),
                sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                places=len(graph.inner_facelist), segments=len(graph.edge_list),
                inaccessible=len(graph.interior_parcels), existing_roads=len(graph.road_edges),
                legal=len(np.flatnonzero(obs[-1])), obs_shapes=[list(np.shape(a)) for a in obs],
                rescale_vector=np.asarray(graph.rescale_vector).tolist())


def draw(graph, built, first_roads, out):
    from matplotlib import pyplot as plt
    from matplotlib.collections import LineCollection

    initial = set(first_roads)
    additions = set(built)
    fig, ax = plt.subplots(figsize=(7, 5.4))
    for label, color, width, ids in [
        ("Parcel boundary", "#bdc5c9", 0.9, set(range(len(graph.edge_list))) - initial - additions),
        ("Starting road", "#263d4a", 2.5, initial),
        ("Witness construction", "#b54717", 2.8, additions),
    ]:
        lines = [[n.loc for n in graph.edge_list[i].nodes] for i in sorted(ids)]
        ax.add_collection(LineCollection(lines, colors=color, linewidths=width, label=label))
    ax.autoscale()
    ax.set_aspect("equal")
    ax.set_axis_off()
    ax.set_title("Harare at first universal access\nShortest eligible edge at each step")
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, 0), ncol=3, frameon=False, fontsize=9)
    fig.tight_layout()
    fig.savefig(out, dpi=150)
    plt.close(fig)


def probe(checkout, out):
    tree = champion()
    module = graph_module(checkout)
    path = checkout / "data/Epworth_Demo.mg"
    assert hashlib.sha256(path.read_bytes()).hexdigest() == PROTOCOL["harare_sha256"]
    graph = initial_graph(path, module)
    maps = [inventory(graph, path)]
    initial = {i for i, e in enumerate(graph.edge_list) if e.road}
    actions, snapshots = [], []
    while True:
        legal = np.flatnonzero(graph._get_edge_mask()).tolist()
        if len(actions) in (0, 1, 3, 5) or not graph.interior_parcels:
            snapshots.append(snapshot(graph, tree, legal))
        if not graph.interior_parcels:
            break
        edge = min(legal, key=lambda i: (graph.edge_length[i], i))
        cost = graph.edge_length[edge]
        before = graph.total_cost()
        graph.build_road_from_action(edge)
        assert math.isclose(graph.total_cost() - before, cost)
        actions.append(dict(step=len(actions)+1, edge=edge, weight=cost, cost=graph.total_cost(),
                            inaccessible_after=len(graph.interior_parcels)))
    ad = graph.face2face_avg()
    assert all(graph.td_dict_face[a][b] < 1000 for a in graph.inner_facelist for b in graph.inner_facelist)
    assert math.isclose(sum(r["weight"] for r in actions), graph.total_cost())
    draw(graph, [r["edge"] for r in actions], initial, out / "witness-map.png")
    for other in sorted((checkout / "data").glob("*.mg")):
        if other != path:
            maps.append(inventory(initial_graph(other, module), other))
    schema = {head:terminals(tree, head) for head in ("priority", "hold")}
    assert set(SHAPE_TERMS) <= set(schema["priority"])
    write_json(out / "probe.json", dict(
        maps=maps, native_terminals=schema, native_divisors={k:SCALE[k] for k in schema["priority"]},
        missing_priority=sorted(set(schema["priority"])-set(SHAPE_TERMS)), missing_hold=schema["hold"],
        official_edge_feature_order=["is_road","weight","interior_face_fraction","average_distance_feature","distance_ratio"],
        snapshots=snapshots, witness_actions=actions,
        witness_final=dict(connected=True, ad=ad, cost=graph.total_cost(), segments=len(actions))))
    print("Witness", len(actions), graph.total_cost(), ad)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path)
    parser.add_argument("--out", type=Path, default=ROOT / "output/harare-transfer")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    probe(args.checkout.resolve(), args.out)
