"""Build strokeq/tests/data/r21_pairs.npz from the R21 judged pairs (output/strokeq/r21/pairs.jsonl)."""
import json, sys
sys.path.insert(0, ".")
import numpy as np
from strokeq.frames import stack
from strokeq.gamefile import read_game
rows = [json.loads(l) for l in open("output/strokeq/r21/pairs.jsonl")]
rows = [r for r in rows if r["ok"]]
keys = sorted({(r["seed"], r["k"]) for r in rows})
games, frames = {}, []
for seed, k in keys:
    g = games.get(seed) or games.setdefault(seed, read_game(f"output/strokeq/games/w1-clean/{seed}.npz"))
    frames.append(g.frame(g.decisions["B"][k, 0]))
idx = {key: n for n, key in enumerate(keys)}
pairs = np.asarray([[idx[(r["seed"], r["k"])], r["i"], r["j"], int(r["equal"])] for r in rows], dtype=np.int64)
dec = np.asarray(keys, dtype=np.int64)
np.savez_compressed("strokeq/tests/data/r21_pairs.npz", decisions=dec, pairs=pairs,
                    **{"f_" + k: v for k, v in stack(frames).items()})
print(len(keys), len(pairs), int((pairs[:, 3] == 0).sum()))
