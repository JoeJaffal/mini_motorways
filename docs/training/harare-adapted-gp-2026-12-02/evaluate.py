import argparse
import os
from common import BENCH, CompetitionEnv, config, np, play, save
from adapter import Adapter


def run(layout, method, seed):
    os.chdir(BENCH)
    env = CompetitionEnv(config(layout, seed))
    if method == "greedy":
        def choose(g, state, remaining):
            return min(np.flatnonzero(g._get_edge_mask()),key=lambda e:g.edge_length[e]), {}
    elif method == "hs":
        from heuristic import Heuristic
        choose = Heuristic(seed)
    else:
        choose = Adapter(method)
    result = play(env, choose)
    result.update(layout=layout, method=method, seed=seed)
    save(f"{method}-{layout}-{seed}.json",result)
    print(layout, method, seed, {k:v for k,v in result.items() if k!="actions"}, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("layout")
    parser.add_argument("method", choices=("cstar","hs","greedy"))
    parser.add_argument("seed",type=int, default=0,nargs="?")
    args = parser.parse_args()
    run(args.layout,args.method,args.seed)
