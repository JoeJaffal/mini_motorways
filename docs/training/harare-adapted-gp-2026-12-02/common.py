"""Load the pinned public release and share one evaluated transition contract."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
OUT = Path(os.getenv("HARARE_OUTPUT", ROOT / "output/harare-adapted"))
BENCH = Path(os.getenv("ZHENG_ROOT", ROOT.parent / "harare-zheng-benchmark")).resolve()
SPEC = json.loads((HERE / "protocol.json").read_text())
if subprocess.check_output(["git", "-C", BENCH, "rev-parse", "HEAD"], text=True).strip() != SPEC["benchmark"]:
    raise ValueError("Unexpected Zheng checkout revision")
subprocess.run(["git", "-C", BENCH, "diff", "--quiet", "HEAD", "--", "road_planning", "khrylib", "data"], check=True)
sys.path.insert(0, str(BENCH))

import numpy as np
import yaml
from road_planning.envs import my_graph
from road_planning.envs.road import RoadEnv
from road_planning.utils.config import Config

# The trusted release data were serialized with this pre-package module name.
sys.modules["my_graph"] = my_graph


def config(layout, seed=0):
    name = SPEC["layouts"][layout]
    data = yaml.safe_load((BENCH / "road_planning/cfg" / (name + ".yaml")).read_text())
    return Config(name, layout, seed, False, str(OUT / "training"), "rl-ngnn", cfg_dict=data)


class CompetitionEnv(RoadEnv):
    def save_step_data(self):
        # The upstream method writes to the authors' absolute workstation path.
        pass

    def step(self, action, logger=None):
        i = int(np.asarray(action).item())
        if not self._mg._get_edge_mask()[i]:
            raise ValueError(f"Illegal edge {i}")
        return super().step(i, logger)


def budget(graph):
    return (len(graph.edge_list) - len(graph.road_edges)) // 2 + 1


def play(env, chooser):
    state = env.reset()
    graph = env._mg
    limit = budget(graph)
    rows = []
    for step in range(limit):
        action, detail = chooser(graph, state, limit-step)
        state, _, done, _ = env.step(action)
        rows.append(dict(edge=int(action), cost=graph.total_cost(), inaccessible=len(graph.interior_parcels), **detail))
        assert done == (step+1 == limit)
    connected = not graph.interior_parcels
    return dict(connected=connected, ad=float(graph.face2face_avg()) if connected else None,
                cost=graph.total_cost(), segments=len(rows), first_access=graph.full_connected_road_num or None,
                actions=rows)


def save(name, data):
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / name
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, allow_nan=False, indent=1) + "\n")
    tmp.replace(path)
