"""Learning curve for the trained oracle judge: held-out within-type R2 when training on a fraction of the maps."""
import sys, random, numpy as np
sys.argv = [sys.argv[0], sys.argv[1] if len(sys.argv) > 1 else "10"]
src = open("gp10-night/trained_judge.py", encoding="utf-8").read().split("y = np.array")[0]
exec(src)
y = np.array([d["y"] for d in data], float); groups = [d["map"] for d in data]; cell = [(d["type"], d["city"]) for d in data]
X = design("oracle")
maps = sorted(set(groups))
for frac in (0.25, 0.5, 0.75, 1.0):
    rs = []
    for rep in range(10):
        rng = random.Random(rep); ms = maps[:]; rng.shuffle(ms)
        test = set(ms[:len(ms) // 5]); pool = ms[len(ms) // 5:]; train = set(pool[:int(len(pool) * frac)])
        tr = np.array([g in train for g in groups]); te = np.array([g in test for g in groups])
        mu, sd = X[tr].mean(0), X[tr].std(0); sd[sd == 0] = 1
        Z = (X[tr] - mu) / sd; ym = y[tr].mean()
        beta = np.linalg.solve(Z.T @ Z + 100 * np.eye(Z.shape[1]), Z.T @ (y[tr] - ym))
        p = ((X[te] - mu) / sd) @ beta + ym; yt = y[te]; ct = [c for c, t in zip(cell, te) if t]
        pc, yc = p.copy(), yt.copy()
        for c in set(ct):
            idx = [i for i, x in enumerate(ct) if x == c]
            pc[idx] -= p[idx].mean(); yc[idx] -= yt[idx].mean()
        r = np.corrcoef(pc, yc)[0, 1]; rs.append(max(r, 0) * r if r > 0 else 0.0)
    print(f"train on {frac:.0%} of training maps (~{int(tr.sum())} twins): within-type R2 {np.mean(rs):.3f} (10 splits)")
