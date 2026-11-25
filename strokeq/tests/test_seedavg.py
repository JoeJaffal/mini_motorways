"""strokeq.seedavg (R76-P): one pair equals compare.paired; the pooled mean is the mean of the pair means; the
per-map unit is the mean over the pairs; differing map sets are refused unless intersect."""
from pathlib import Path

import numpy as np
import pytest

from strokeq.compare import Refused, load_run, paired
from strokeq.seedavg import seed_averaged

GAMES = Path(__file__).resolve().parents[2] / "output" / "strokeq" / "games"


def _run(trips: dict[int, int]) -> dict:
    return {(s, 0): {"trips": t, "seconds": 600.0 + t, "terminated": True, "rejected": 0, "commands": 10}
            for s, t in trips.items()}


def test_one_pair_is_compare_paired():
    rng = np.random.default_rng(0)
    a = _run({s: int(rng.integers(300, 900)) for s in range(100)})
    b = _run({s: int(rng.integers(300, 900)) for s in range(100)})
    res = seed_averaged([(a, b)], resamples=2000)
    ref = paired(a, b, resamples=2000)
    assert res["pooled"]["diff"] == ref["diff"] and res["maps"] == 100


def test_pooled_unit_is_mean_over_pairs():
    rng = np.random.default_rng(1)
    runs = [_run({s: int(rng.integers(300, 900)) for s in range(50)}) for _ in range(4)]
    res = seed_averaged([(runs[0], runs[1]), (runs[2], runs[3])], resamples=2000)
    d = [np.mean([runs[0][(s, 0)]["trips"] - runs[1][(s, 0)]["trips"],
                  runs[2][(s, 0)]["trips"] - runs[3][(s, 0)]["trips"]]) for s in range(50)]
    assert res["pooled"]["diff"]["mean"] == pytest.approx(np.mean(d))
    assert res["pooled"]["n"] == 50 and res["pooled"]["pairs"] == 100
    assert res["seed_spread"]["mean"] == pytest.approx(np.mean(d))
    assert len(res["seed_spread"]["t_ci"]) == 2


def test_map_sets_must_match():
    a, b = _run({1: 5, 2: 6}), _run({1: 4, 2: 3})
    c, d = _run({1: 5, 3: 6}), _run({1: 4, 3: 3})
    with pytest.raises(Refused):
        seed_averaged([(a, b), (c, d)])
    assert seed_averaged([(a, b), (c, d)], intersect=True, resamples=100)["maps"] == 1


@pytest.mark.skipif(not (GAMES / "panel2-R2").is_dir() or not (GAMES / "panel2-C2").is_dir(),
                    reason="PANEL2 waves not on this machine")
def test_reproduces_panel2_r2_c2():
    """The R73 read-out R2 - C2 on PANEL2: +55.695 [31.24, 79.97] (runs/desc-p2-R2-C2_panel2.json)."""
    res = seed_averaged([(load_run(GAMES / "panel2-R2"), load_run(GAMES / "panel2-C2"))])
    d = res["pooled"]["diff"]
    assert d["mean"] == pytest.approx(55.695) and d["ci"][0] == pytest.approx(31.2389, abs=1e-3)
    assert d["ci"][1] == pytest.approx(79.9661, abs=1e-3)
