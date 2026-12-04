"""Build strokeq/tests/data/r35_review_50112_k27.npz: the setting-B frame of seed 50112 decision k=27 and the host's
verdicts on its R35-era equivalent_set (check_equivalent --probe 50112:27 at 59603d7, the R35 review's probe run).
Run from the repo root."""
import sys
sys.path.insert(0, ".")
import numpy as np
from strokeq.frames import stack
from strokeq.gamefile import read_game

I = 223616  # the teacher's draw (23,17) -> (22,17)
# (j, host network after j equals the network after i); the 8 long eastward strokes from (13..20, 17) were judged
# different (the host refuses the link (22,17)->(23,17) out of the empty bridge tile), 223617 equal.
HOST = [(220937, 0), (221192, 0), (221447, 0), (221702, 0), (221957, 0), (222212, 0), (222467, 0), (222722, 0),
        (223617, 1)]
g = read_game("output/strokeq/games/w1-clean/50112.npz")
assert int(g.intended["B"][27]) == I
frame = g.frame(int(g.decisions["B"][27, 0]))
np.savez_compressed("strokeq/tests/data/r35_review_50112_k27.npz", i=np.int64(I),
                    host=np.asarray(HOST, dtype=np.int64), **{"f_" + k: v for k, v in stack([frame]).items()})
