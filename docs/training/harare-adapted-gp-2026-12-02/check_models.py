"""Cold-load each local final policy and compare its greedy trajectory."""
import argparse
import hashlib
import json
import os
from common import BENCH, OUT, SPEC, config, play, save
from train_gnn import Agent, tensorfy, torch


def run(layout):
    os.chdir(BENCH)
    torch.set_num_threads(1)
    checks={}
    for seed in SPEC["seeds"]:
        name=f"gnn-{layout}-{seed}"
        result=json.loads((OUT/(name+".json")).read_text())
        model=OUT/"training"/(name+".pt")
        assert hashlib.sha256(model.read_bytes()).hexdigest()==result["checkpoint_sha256"]
        agent=Agent(config(layout,seed),torch.float32,torch.device("cpu"),num_threads=1,training=False)
        agent.policy_net.load_state_dict(torch.load(model,weights_only=True,map_location="cpu"))
        agent.policy_net.eval()
        def choose(g,state,remaining):
            with torch.no_grad():
                return int(agent.policy_net.select_action(tensorfy([state]),mean_action=True).item()),{}
        rerun=play(agent.env,choose)
        for key in rerun:
            assert rerun[key]==result[key],(name,key)
        checks[name]=dict(verified_steps=len(rerun["actions"]),checkpoint_sha256=result["checkpoint_sha256"])
    save(f"model-check-{layout}.json",checks)


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("layout",choices=SPEC["layouts"])
    run(p.parse_args().layout)
