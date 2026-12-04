"""Map-specific reproduction using the release's sampler and PPO optimizer."""
import argparse
import os
import random
import time
from pathlib import Path

from common import BENCH, OUT, CompetitionEnv, config, np, play, save
import torch
from road_planning.agents.road_planning_agent import RoadPlanningAgent, tensorfy


class Agent(RoadPlanningAgent):
    def setup_env(self):
        self.env = CompetitionEnv(self.cfg)
        self.numerical_feature_size = self.env.get_numerical_feature_size()
        self.node_dim = self.env.get_node_dim()


def run(layout, seed, episodes, iterations, minibatch, label, array_rollout):
    os.chdir(BENCH)
    random.seed(seed)
    torch.set_num_threads(1)
    np.random.seed(seed)
    torch.manual_seed(seed)
    cfg = config(layout, seed)
    cfg.num_episodes_per_iteration = episodes
    cfg.mini_batch_size = minibatch
    agent = Agent(cfg, torch.float32, torch.device("cpu"), num_threads=1, training=True)
    official = agent.env
    if array_rollout:
        from rollout import ArrayRollout
        agent.env = ArrayRollout(official)
    journal = []
    for iteration in range(iterations):
        start = time.monotonic()
        batch, log = agent.sample(episodes * cfg.max_sequence_length)
        agent.update_params(batch, iteration)
        journal.append(dict(iteration=iteration+1, episodes=log.num_episodes, steps=log.num_steps,
                            seconds=time.monotonic()-start))
        if iteration in (0, iterations-1):
            print(layout, seed, journal[-1], flush=True)
    agent.policy_net.eval()
    def choose(graph, state, remaining):
        with torch.no_grad():
            return int(agent.policy_net.select_action(tensorfy([state]), mean_action=True).item()), {}
    result = play(official, choose)
    target = OUT / "training" / f"{label}-{layout}-{seed}.pt"
    torch.save(agent.policy_net.state_dict(), target)
    import hashlib
    result.update(layout=layout, method="gnn", seed=seed, training=journal, minibatch=minibatch,
                  array_rollout=array_rollout, checkpoint_sha256=hashlib.sha256(target.read_bytes()).hexdigest())
    save(f"{label}-{layout}-{seed}.json", result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("layout")
    parser.add_argument("seed", type=int)
    parser.add_argument("--episodes", type=int, required=True)
    parser.add_argument("--iterations", type=int, required=True)
    parser.add_argument("--minibatch", type=int, required=True)
    parser.add_argument("--label", default="gnn")
    parser.add_argument("--array-rollout", action="store_true")
    args = parser.parse_args()
    run(args.layout, args.seed, args.episodes, args.iterations, args.minibatch, args.label, args.array_rollout)
