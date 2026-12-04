"""Check the HS port against Brelsford's original decision functions on Harare."""
import copy
import importlib.util
import json
import os
from pathlib import Path
import random
import subprocess
from common import BENCH, OUT, CompetitionEnv, config, np, save
from heuristic import Heuristic
from road_planning.envs import my_graph_helpers as released


def run():
    source = Path(os.environ["TOPOLOGY_ROOT"]).resolve()
    rev = subprocess.check_output(["git","-C",source,"rev-parse","HEAD"],text=True).strip()
    assert rev=="2232a3da3cfa7bbe3f4e5eb48049baac6e67f662"
    subprocess.run(["git","-C",source,"diff","--quiet","HEAD","--","my_graph_helpers.py"],check=True)
    spec = importlib.util.spec_from_file_location("brelsford_reference",source/"my_graph_helpers.py")
    original = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(original)
    os.chdir(BENCH)
    env = CompetitionEnv(config("Epworth_Demo"))
    Heuristic(0)
    states=paths_checked=draws=0
    for seed in range(3):
        trace=json.loads((OUT/f"hs-Epworth_Demo-{seed}.json").read_text())
        env.reset()
        for row in trace["actions"]:
            g=env._mg
            if g.interior_parcels:
                classes,_=original.form_equivalence_classes(g)
                local,_=released.form_equivalence_classes(g,only_k_max=False)
                assert classes==local
                fset=classes[row["depth"]]
                ids={e:i for i,e in enumerate(g.edge_list)}
                legal=set(np.flatnonzero(g._get_edge_mask()))
                pools=[]
                for module in (original,released):
                    holder=copy.copy(g)
                    holder.G=g.G.copy()
                    neighbors=holder.G.neighbors
                    holder.G.neighbors=lambda n:list(neighbors(n))
                    pool={}
                    for f in fset:
                        if f in g.interior_parcels:
                            pool.update(module.find_short_paths(holder,f,barriers=False))
                    pool={p:w for p,w in pool.items() if len(p)>1 and w>0 and ids[g.G[p[0]][p[1]]["myedge"]] in legal}
                    pools.append(pool)
                assert pools[0]==pools[1] and len(pools[0])==row["candidates"]
                assert row["route"] in [[ids[e] for e in released.ptup_to_mypath(g,p)] for p in pools[0]]
                for trial in range(3):
                    random.seed(trial)
                    ref=original.choose_path(g,pools[0],8)[0]
                    random.seed(trial)
                    assert ref==released.choose_path(g,pools[1],8)[0]
                    draws+=1
                paths_checked+=len(pools[0])
                states+=1
            env.step(row["edge"])
    save("hs-validation.json",dict(original_revision=rev,access_states=states,
         candidate_paths=paths_checked,identical_weighted_draws=draws))


if __name__=="__main__":
    run()
