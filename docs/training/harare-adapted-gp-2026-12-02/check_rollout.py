"""Compare entire random rollouts with the released environment field by field."""
import os
from common import BENCH, CompetitionEnv, SPEC, config, np, save
from rollout import ArrayRollout


def run():
    os.chdir(BENCH)
    result = {}
    for layout in SPEC["layouts"]:
        env = CompetitionEnv(config(layout))
        fast = ArrayRollout(env)
        max_error = 0.
        steps = 0
        for seed in range(3):
            rng = np.random.default_rng(seed)
            a,b = env.reset(),fast.reset()
            done = False
            while True:
                for k,(x,y) in enumerate(zip(a,b)):
                    err = np.max(np.abs(np.asarray(x,dtype=float)-y))
                    if err > 1e-10:
                        raise AssertionError((layout,seed,steps,k,err))
                    max_error = max(max_error,err)
                if done:
                    break
                e = rng.choice(np.flatnonzero(a[4]))
                a,r,done,i = env.step(e)
                b,s,other,j = fast.step(e)
                assert done==other
                for x,y in [(r,s),*((i[k],j[k]) for k in i)]:
                    assert abs(x-y)<1e-10,(layout,seed,steps,x,y)
                    max_error=max(max_error,abs(x-y))
                steps+=1
        result[layout] = dict(steps=steps,max_error=float(max_error))
        print(layout,result[layout],flush=True)
    save("rollout-validation.json",result)


if __name__ == "__main__":
    run()
