"""Audit the frozen candidate scoring on Harare's initial and first shortcut decisions."""
import json
import os
import random
from common import BENCH, OUT, CompetitionEnv, budget, config, save
from adapter import Adapter, Board


def run():
    os.chdir(BENCH)
    env=CompetitionEnv(config("Epworth_Demo"))
    state=env.reset()
    g=env._mg
    policy=Adapter("cstar")
    recorded=json.loads((OUT/"cstar-Epworth_Demo-0.json").read_text())
    out=[]
    for step,row in enumerate(recorded["actions"]):
        if step in (0,recorded["first_access"]):
            remaining=budget(env._cmg)-step
            board=Board(g,g._get_edge_mask())
            routes=board.routes(remaining)
            raw=[]
            original=policy.policy.priority
            def capture(features):
                score=original(features)
                raw.append((score,{k:float(v) for k,v in features.items() if v}))
                return score
            policy.policy.priority=capture
            e,detail=policy(g,state,remaining)
            policy.policy.priority=original
            assert e==row["edge"]
            candidates=[]
            for key,(score,features) in zip(sorted(routes),raw,strict=True):
                cost=sum(g.edge_length[k] for k in key)
                delta=0. if board.missing else board.shortcut_gain(key)
                candidates.append(dict(edges=key,gp=score,features=features))
            for seed in range(10):
                test=candidates.copy()
                random.Random(seed).shuffle(test)
                best=max(c["gp"] for c in test)
                win=min(c["edges"] for c in test if abs(c["gp"]-best)<=1e-12)
                assert win==tuple(row["route"])
            out.append(dict(after_builds=step,selected=e,candidates=candidates))
        state,*_=env.step(row["edge"])
    save("harare-candidate-scores.json",out)


if __name__=="__main__":
    run()
