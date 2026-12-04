"""Evaluate accessibility, final network distance and construction cost on the four public settlement graphs."""
import importlib
import json
import os
from pathlib import Path
import pickle
import sys
import types

from evolved_rules.gp import PRIORITY7_TERMS, TreePolicy

root = Path(os.environ["PARCEL_ROOT"])
sys.path.insert(0, str(root))
# Import graph primitives directly without starting the package's RL training stack.
envs = types.ModuleType("road_planning.envs")
envs.__path__ = [str(root/"road_planning/envs")]
sys.modules[envs.__name__] = envs
graph_module = importlib.import_module("road_planning.envs.my_graph")
policy = TreePolicy(Path("evolved_rules/final/gp8/challengers/cstar.txt").read_text())


class GraphReader(pickle.Unpickler):
    def find_class(self, module, name):
        if module == "my_graph" and name in {"MyGraph", "MyNode", "MyEdge", "MyFace"}:
            return getattr(graph_module, name)
        allowed = {"numpy.core.multiarray": {"_reconstruct", "scalar"}, "numpy": {"ndarray", "dtype"},
                   "networkx.classes.graph": {"Graph"}, "networkx.classes.reportviews": {"EdgeView","NodeView"},
                   "networkx.classes.coreviews": {"AdjacencyView"}, "builtins": {"dict"}}
        if name in allowed.get(module, set()):
            return super().find_class(module, name)
        raise ValueError((module, name))


def test(path, method):
    with path.open("rb") as f:
        graph = GraphReader(f).load()
    graph.define_roads()
    graph.define_interior_parcels()
    graph.td_dict_init()
    graph.feature_init()
    limit = (len(graph.myedges()) - len(graph.road_edges)) // 2
    actions = []
    initial = len(graph.interior_parcels)
    features = dict.fromkeys(PRIORITY7_TERMS, 0.0)
    access = None
    while len(actions) <= limit:
        mask = graph._get_edge_mask()
        def score(i):
            cost = graph.edge_length[i]
            if method == "cheapest":
                return -cost
            nodes = graph.edge_list[i].nodes
            features.update(tiles_needed=cost, path_len=1, shared_cells=sum(n.road for n in nodes),
                            new_junctions=sum(graph.node_degree_road[n] == 2 for n in nodes))
            return policy.priority(features)
        choice = max((i for i, ok in enumerate(mask) if ok), key=score)
        graph.build_road_from_action(choice)
        actions.append(choice)
        if not graph.interior_parcels and access is None:
            access = (len(actions), graph.total_cost())
    assert access is not None
    return dict(layout=path.stem, method=method, initially_inaccessible=initial, remaining=len(graph.interior_parcels),
                final_segments=len(actions), segments=access[0], cost=access[1], final_cost=graph.total_cost(),
                final_distance=graph.face2face_avg(), actions=actions)


if __name__ == "__main__":
    rows = [test(p,m) for p in sorted((root/"data").glob("*.mg")) for m in ["GP8","cheapest"]]
    Path(__file__).with_name("parcels.json").write_text(json.dumps(rows,indent=1)+"\n")
