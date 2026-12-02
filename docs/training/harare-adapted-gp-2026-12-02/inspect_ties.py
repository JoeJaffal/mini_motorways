"""Identify competing first segments at the top of the frozen tree ranking."""
import json
import os
from common import BENCH, OUT, SPEC, CompetitionEnv, budget, config, save
from adapter import Adapter, Board


def run():
    os.chdir(BENCH)
    summary={}
    for layout in SPEC["layouts"]:
        env=CompetitionEnv(config(layout))
        obs=env.reset()
        g=env._mg
        policy=Adapter("cstar")
        trace=json.loads((OUT/f"cstar-{layout}-0.json").read_text())
        cases=[]
        for i,row in enumerate(trace["actions"]):
            if row["top_first"]>1:
                left=budget(env._cmg)-i
                routes=sorted(Board(g,g._get_edge_mask()).routes(left))
                scores=[]
                score=policy.policy.priority
                def capture(features):
                    value=score(features)
                    scores.append(value)
                    return value
                policy.policy.priority=capture
                action,_=policy(g,obs,left)
                policy.policy.priority=score
                assert action==row["edge"]
                top=[r for r,s in zip(routes,scores,strict=True) if abs(s-max(scores))<=1e-12]
                assert len(top)==row["top_routes"]
                cases.append(dict(step=i+1,top_routes=top,
                             one_undirected_route=len({tuple(sorted(r)) for r in top})==1))
            obs,*_=env.step(row["edge"])
        summary[layout]=cases
    save("top-tie-routes.json",summary)


if __name__=="__main__":
    run()
