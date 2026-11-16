"""Build strokeq/tests/data/r37_native_join_50710_k340.npz: the setting-B frame of seed 50710 decision k=340 and host
verdicts on R37-era (8003066) equivalent sets in it (R37).

    python strokeq/tests/data/make_r37_native_join.py [GAME_FILE]

GAME_FILE defaults to output/strokeq/games/w1-clean/50710.npz under the current directory; the fixture is written
next to this script.

host: the teacher's draw i and check_equivalent --probe 50710:340 at 8003066 (the R21 re-run on sq1-v4 had found the
same mismatch). loss: three more draws in the same frame, checked by a scratch replay (fresh reset and replay to the
decision's step, raw observation hash equal, then the draw; network after j compared with network after i)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
import numpy as np  # noqa: E402

from strokeq.frames import stack  # noqa: E402
from strokeq.gamefile import read_game  # noqa: E402

I = 87393  # the teacher's draw (41,6) -> (39,8), out of house 73 (driveway south)
# (j, host network after j equals the network after i): the reverse stroke (39,8) -> (41,6) builds a road tile at
# (40,7) before it reaches the house and turns its driveway; i turns the driveway first, which makes (40,7) a native
# join (the driveway ends of houses 73 and 74) that the host traverses without a tile.
HOST = [(112609, 0)]
# (i, j, equal) on row 6: house (37,6) faces east toward (38,6), a tileless native join (with house (38,5) facing
# south). A stroke eastward into (37,6) turns it west, so (38,6) stops being a join; a stroke that goes on to (38,6)
# builds a road tile there (the host's only difference in all three unequal pairs).
LOSS = [(84996, 84997, 0),                                                    # (32,6) length 5 vs 6
        (85761, 85762, 0), (85761, 86401, 1), (85761, 86402, 1), (85761, 86403, 1), (85761, 86404, 1),  # (35,6) 2
        (86016, 86017, 0), (86016, 86400, 1)]                                 # (36,6) length 1
game = sys.argv[1] if len(sys.argv) > 1 else "output/strokeq/games/w1-clean/50710.npz"
g = read_game(game)
assert int(g.meta["seed"]) == 50710 and int(g.intended["B"][340]) == I
frame = g.frame(int(g.decisions["B"][340, 0]))
np.savez_compressed(Path(__file__).resolve().parent / "r37_native_join_50710_k340.npz", i=np.int64(I),
                    host=np.asarray(HOST, dtype=np.int64), loss=np.asarray(LOSS, dtype=np.int64),
                    **{"f_" + k: v for k, v in stack([frame]).items()})
