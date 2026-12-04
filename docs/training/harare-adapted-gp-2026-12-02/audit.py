"""Independently replay archived decisions and check complete proposed routes."""
import argparse
import copy
import json
import os
from pathlib import Path

from common import BENCH, HERE, OUT, SPEC, CompetitionEnv, budget, config, np, save

PAPER_GREEDY = {
    "Epworth_Demo": (11,.84,3.85), "CapeTown1": (14,1.81,7.23),
    "CapeTown2": (35,2.22,14.29), "india": (45,2.81,19.28),
}


def run(layout, source):
    env = CompetitionEnv(config(layout))
    env.reset()
    g = env._mg
    topology = dict(xy=[[n.x,n.y] for n in g.node_list],edges=g.edge_index,
                    weights=list(g.edge_length),initial_roads=[i for i,e in enumerate(g.edge_list) if e in g.road_edges],
                    parcels=len(g.inner_facelist), initially_inaccessible=len(g.interior_parcels))
    save(f"topology-{layout}.json",topology)
    summary = {}
    for method in ("cstar","hs","greedy","gnn"):
        for seed in (SPEC["seeds"] if method in ("hs","gnn") else [0]):
            name = f"{method}-{layout}-{seed}"
            p = source/(name+".json")
            recorded = json.loads(p.read_text())
            env.reset()
            g = env._mg
            max_err = 0.
            probes = route_edges = 0
            for i,row in enumerate(recorded["actions"]):
                if method == "cstar":
                    proposal = copy.deepcopy(g)
                    before = len(proposal.interior_parcels)
                    if not before:
                        ad = proposal.face2face_avg()
                    for e in row["route"]:
                        assert proposal._get_edge_mask()[e], (name,i,row["route"],e)
                        proposal.build_road_from_action(e)
                        route_edges += 1
                    assert len(row["route"])<=budget(env._cmg)-i
                    assert row["gain"]==before-len(proposal.interior_parcels)
                    if not before:
                        err = abs(ad-proposal.face2face_avg()-row["projected_ad_gain"])
                        max_err=max(max_err,err)
                        assert err<1e-9,(name,i,err)
                    probes+=1
                _,_,done,_ = env.step(row["edge"])
                assert done==(i+1==len(recorded["actions"]))
                assert len(g.interior_parcels)==row["inaccessible"]
                assert abs(g.total_cost()-row["cost"])<1e-10
            assert g.full_connected_road_num==recorded["first_access"]
            assert (len(g.interior_parcels)==0)==recorded["connected"]
            if recorded["connected"]:
                assert abs(g.face2face_avg()-recorded["ad"])<1e-10
            assert len(recorded["actions"])==recorded["segments"]==budget(env._cmg)
            assert abs(recorded["cost"]-g.total_cost())<1e-10
            if method=="greedy":
                assert (g.full_connected_road_num,round(g.face2face_avg(),2),round(g.total_cost(),2))==PAPER_GREEDY[layout]
            summary[name] = dict(replayed=recorded["segments"],complete_routes_probed=probes,
                                 projected_builds_checked=route_edges,max_ad_gain_error=max_err)
    save(f"audit-{layout}.json",summary)


if __name__ == "__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("layout",choices=SPEC["layouts"])
    parser.add_argument("--source",type=Path,default=OUT)
    args=parser.parse_args()
    os.chdir(BENCH)
    run(args.layout,args.source)
