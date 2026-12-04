"""The pilot's RL targets (strokeq.rl_targets, Plan 2 Task 13; R49): decision rewards with the fixed shaping Φ, the
time-based n-step window, the realised return.

Most tests use synthetic game files (exact numbers); the telescoping and trips tests also run on one real SMOKE online
file written under tmp_path. strokeq.rl_targets is imported inside each test, so a missing module fails each one."""
from types import SimpleNamespace

import numpy as np
import pytest

from strokeq.actions import GLOBALS, OFF_GLOBAL
from strokeq.tests.helpers import WORKTREE

T13 = WORKTREE / "output" / "strokeq" / "models" / "t13-main" / "model.pt"

WAIT = {k: OFF_GLOBAL + GLOBALS.index(f"WAIT_{k}") for k in (1, 3, 10, 30)}
DRAW = 1234


def _rl():
    from strokeq import rl_targets
    return rl_targets


def _game(steps, trips_at=(), dt=None, overcrowded=None, terminated=True, frame_step=None, frame_index=None):
    """A synthetic game file: decision k consumes steps[k] primitive steps; one trip at each primitive step in
    trips_at; dt[j] the length of primitive step j (default 1.0); overcrowded [P + 1, shops]."""
    steps = np.asarray(steps, dtype=np.int64)
    p = int(steps.sum())
    dt = np.ones(p) if dt is None else np.asarray(dt, dtype=float)
    time = np.r_[0.0, np.cumsum(dt)]
    dtrips = np.zeros(p, dtype=np.int64)
    for j in trips_at:
        dtrips[j] += 1
    trips = np.r_[0, np.cumsum(dtrips)]
    starts = np.r_[0, np.cumsum(steps)[:-1]]
    if frame_step is None:
        frame_step, frame_index = starts, np.arange(len(steps))
    moves = np.where(steps == 1, DRAW, WAIT[1])
    dec = np.stack([frame_index, moves, steps, [trips[s + n] - trips[s] for s, n in zip(starts, steps)]], 1)
    if overcrowded is None:
        overcrowded = np.zeros((p + 1, 2))
    return SimpleNamespace(
        meta={"kind": "online", "trips": int(trips[-1]), "seconds": float(time[-1]), "terminated": terminated},
        frame_step=np.asarray(frame_step, dtype=np.int32), decisions={"B": dec.astype(np.int32)},
        per_second={"time": time, "trips": trips, "shop_ids": np.arange(np.shape(overcrowded)[1]),
                    "overcrowded": np.asarray(overcrowded, dtype=np.float32)})


def _real_online(host, tmp_path):
    """One SMOKE online game of t13-main through the exploring student (eps 0.10), written under tmp_path."""
    if not T13.exists():
        pytest.skip(f"t13-main is not here ({T13})")
    from strokeq.explore import ExploringStudent
    from strokeq.gamefile import read_game
    from strokeq.rollout import PlayStudent
    from strokeq.tests.helpers import write_dagger_file
    w = PlayStudent.load(T13, allow_legacy=True)
    student = ExploringStudent(w.model, seed=60503, flood=w.flood)
    path, _ = write_dagger_file(host, 60503, tmp_path / "60503.npz", cap_s=400.0, kind="online", student=student)
    return read_game(path)


def _times(gf):
    d = gf.decisions["B"]
    t = gf.per_second["time"][gf.frame_step[d[:, 0]]]
    return t, float(gf.per_second["time"][-1])


def test_nstep_window_ends_at_30s_or_32_decisions():
    rl = _rl()
    assert (rl.RL_TARGETS_VERSION, rl.GAMMA, rl.SHAPING_C, rl.NSTEP_SECONDS, rl.NSTEP_MAX) == ("rl1", 0.99, 0.5,
                                                                                            30.0, 32)
    g = rl.GAMMA
    # 1-s commands: the 30-s bound ends the window 30 decisions on (the 32-decision bound never binds at 1 s/step)
    gf = _game([1] * 100, trips_at=range(0, 100, 7), terminated=True)
    nt = rl.nstep_targets(gf)
    r = rl.decision_rewards(gf)
    t, _ = _times(gf)
    for k in range(70):
        assert nt["next_idx"][k] == k + 30 and not nt["done"][k] and nt["valid"][k]
        assert nt["disc"][k] == pytest.approx(g ** 30, abs=1e-12)
        assert nt["ret"][k] == pytest.approx(sum(g ** (t[i] - t[k]) * r[i] for i in range(k, k + 30)), abs=1e-9)
    for k in range(70, 100):  # the window reaches the death
        assert nt["next_idx"][k] == -1 and nt["done"][k]
        assert nt["ret"][k] == pytest.approx(sum(g ** (t[i] - t[k]) * r[i] for i in range(k, 100)), abs=1e-9)
    # waits: WAIT_30 alone spans 30 s; three WAIT_10 reach 30 s exactly; so do ten WAIT_3
    gf = _game([30, 10, 10, 10, 3] + [3] * 11 + [1], terminated=True)
    nt = rl.nstep_targets(gf)
    assert nt["next_idx"][0] == 1 and nt["disc"][0] == pytest.approx(g ** 30)
    assert nt["next_idx"][1] == 4 and nt["disc"][1] == pytest.approx(g ** 30)
    assert nt["next_idx"][4] == 14 and nt["disc"][4] == pytest.approx(g ** 30)  # 10 WAIT_3 = 30 s
    # sub-second steps: the 32-decision bound ends the window first
    gf = _game([1] * 80, dt=[0.5] * 80, terminated=True)
    nt = rl.nstep_targets(gf)
    assert nt["next_idx"][0] == 32 and nt["disc"][0] == pytest.approx(g ** 16)
    assert nt["next_idx"][46] == 78 and nt["next_idx"][47] == 79 and nt["next_idx"][48] == -1 and nt["done"][48]
    # a teacher-file layout: frames stored at the union of A and B boundaries; times come through frame_step
    steps = [1, 1, 10, 30, 1, 3]
    starts = np.r_[0, np.cumsum(steps)[:-1]]
    frame_step = np.sort(np.r_[starts, [5, 20, 33]])  # extra (setting A) frames inside the waits
    frame_index = np.searchsorted(frame_step, starts)
    gf = _game(steps, frame_step=frame_step, frame_index=frame_index, terminated=False)
    nt = rl.nstep_targets(gf)
    assert list(nt["next_idx"]) == [4, 4, 4, 4, 5, -1] and list(nt["valid"]) == [True] * 5 + [False]
    assert nt["disc"][0] == pytest.approx(g ** 42) and nt["disc"][3] == pytest.approx(g ** 30)
    assert nt["disc"][4] == pytest.approx(g) and not nt["done"].any()


def test_discount_exact_per_step():
    rl = _rl()
    g = rl.GAMMA
    # decision 1 is a WAIT_10 over steps 1..10 whose 4th step (step 4) and last step (step 10) bring a trip; the
    # last primitive step of the game is 0.35 s long
    dt = [1.0] * 12 + [0.35]
    gf = _game([1, 10, 1, 1], trips_at=(0, 4, 10, 12), dt=dt[:13], terminated=True)
    r = rl.decision_rewards(gf, c=0.0)
    assert r.dtype == np.float64 and r.shape == (4,)
    assert r[0] == 1.0 and r[1] == pytest.approx(g ** 3 + g ** 9, abs=1e-15) and r[2] == 0.0 and r[3] == 1.0
    # shaping: F_k = γ^(t_{k+1} - t_k)·Φ(s_{k+1}) - Φ(s_k), on the rows where the decisions start and end
    oc = np.zeros((14, 2))
    oc[:, 0] = np.linspace(0, 39, 14)
    oc[:7, 1] = np.nan  # the second shop appears at step 7
    gf.per_second["overcrowded"] = oc.astype(np.float32)
    rs = rl.decision_rewards(gf)
    ph = [rl.phi(gf.per_second["overcrowded"][j]) for j in (0, 1, 11, 12, 13)]
    t = [0.0, 1.0, 11.0, 12.0, 12.35]
    for k in range(4):
        assert rs[k] - r[k] == pytest.approx(g ** (t[k + 1] - t[k]) * ph[k + 1] - ph[k], abs=1e-12)
    nt = rl.nstep_targets(gf)
    assert nt["done"].all() and nt["disc"][0] == pytest.approx(g ** 12.35)
    assert nt["ret"][0] == pytest.approx(rs[0] + g * rs[1] + g ** 11 * rs[2] + g ** 12 * rs[3], abs=1e-12)


def test_death_freezes_phi():
    rl = _rl()
    g, sp = rl.GAMMA, lambda x: float(np.logaddexp(0.0, x))
    assert rl.phi(np.array([np.nan, 0.0])) == pytest.approx(-0.5 * sp(-4.0))
    assert rl.phi(np.array([np.nan, np.nan])) == 0.0
    assert rl.phi(np.array([50.0, 20.0, np.nan])) == pytest.approx(-0.5 * (sp(6.0) + sp(0.0)))
    # a death: the failing shop's timer reaches 50 s on the last row, which Φ reads as it is (not zeroed)
    n = 60
    oc = np.zeros((n + 1, 2))
    oc[:, 0] = np.r_[np.zeros(10), np.linspace(0.0, 50.075, n + 1 - 10)]
    oc[:20, 1] = np.nan
    gf = _game([1] * n, trips_at=(3, 9), dt=[1.0] * (n - 1) + [0.075], overcrowded=oc, terminated=True)
    oc = gf.per_second["overcrowded"]  # float32, as stored
    phi_last = rl.phi(oc[-1])
    assert phi_last == pytest.approx(-0.5 * (sp((50.075 - 20) / 5) + sp(-4.0)), abs=1e-6) and phi_last < -3.0
    r = rl.decision_rewards(gf)
    assert r[-1] == pytest.approx(g ** 0.075 * phi_last - rl.phi(oc[-2]), abs=1e-6)
    nt = rl.nstep_targets(gf)
    k = n - 5
    assert nt["done"][k] and nt["next_idx"][k] == -1 and nt["valid"][k]
    t, T = _times(gf)
    assert nt["ret"][k] == pytest.approx(sum(g ** (t[i] - t[k]) * r[i] for i in range(k, n)), abs=1e-9)
    G = rl.realised_return(gf)
    assert G[-1] == pytest.approx(r[-1]) and G[k] == pytest.approx(nt["ret"][k], abs=1e-9)
    # no trip after step 9: the return is the frozen death penalty, discounted, less Φ(s_k)
    assert G[k] == pytest.approx(g ** (T - t[k]) * phi_last - rl.phi(oc[k]), abs=1e-6)


def test_truncation_bootstraps():
    rl = _rl()
    g = rl.GAMMA
    # 3,600 s cap: the game ends alive (terminated False), so no window is done; the windows that would cross the
    # end bootstrap from the last stored decision, and that decision (no stored successor) has no target
    steps = [30] * 118 + [10] * 3 + [1] * 30
    assert sum(steps) == 3600
    gf = _game(steps, trips_at=range(0, 3600, 13), terminated=False)
    nt = rl.nstep_targets(gf)
    n = len(steps)
    assert not nt["done"].any()
    assert list(np.flatnonzero(~nt["valid"])) == [n - 1] and nt["next_idx"][n - 1] == -1
    t, _ = _times(gf)
    r = rl.decision_rewards(gf)
    for k in range(n - 30, n - 1):  # windows past the end: they bootstrap from decision n - 1
        assert nt["next_idx"][k] == n - 1 and nt["disc"][k] == pytest.approx(g ** (t[n - 1] - t[k]))
        assert nt["ret"][k] == pytest.approx(sum(g ** (t[i] - t[k]) * r[i] for i in range(k, n - 1)), abs=1e-9)
    assert nt["next_idx"][0] == 1 and nt["disc"][0] == pytest.approx(g ** 30)
    # the same trace as a death: those windows end done, with every reward to the end
    gf.meta["terminated"] = True
    nd = rl.nstep_targets(gf)
    assert nd["done"][n - 30:].all() and (nd["next_idx"][n - 30:] == -1).all() and nd["valid"].all()
    assert not nd["done"][:n - 30].any() and np.array_equal(nd["next_idx"][:n - 30], nt["next_idx"][:n - 30])


def test_shaping_telescopes(host, tmp_path):
    rl = _rl()
    g = rl.GAMMA
    rng = np.random.default_rng(3)
    p = 500
    oc = rng.uniform(0, 45, size=(p + 1, 4))
    oc[:100, 3] = np.nan
    steps = rng.choice([1, 1, 1, 3, 10, 30], size=60)
    steps = np.r_[steps[np.cumsum(steps) < p], 0]
    steps[-1] = p - steps[:-1].sum()
    synth = _game(steps, trips_at=range(0, p, 11), dt=np.r_[np.ones(p - 1), 0.4], overcrowded=oc)
    for gf in (synth, _real_online(host, tmp_path)):
        f = rl.decision_rewards(gf) - rl.decision_rewards(gf, c=0.0)
        t, T = _times(gf)
        ps_oc = gf.per_second["overcrowded"]
        lhs = float(np.sum(g ** (t - t[0]) * f))
        assert t[0] == 0.0
        assert lhs == pytest.approx(-rl.phi(ps_oc[0]) + g ** T * rl.phi(ps_oc[-1]), abs=1e-6)
        G = rl.realised_return(gf)
        assert G[0] == pytest.approx(float(np.sum(g ** (t - t[0]) * rl.decision_rewards(gf))), abs=1e-6)


def test_undiscounted_reward_sum_equals_trips(host, tmp_path):
    rl = _rl()
    synth = _game([1, 3, 10, 30, 1, 1, 10], trips_at=(0, 2, 3, 20, 40, 50, 51), terminated=True)
    real = _real_online(host, tmp_path)
    assert real.meta["trips"] > 0
    for gf in (synth, real):
        r = rl.decision_rewards(gf, gamma=1.0, c=0.0)
        assert r.sum() == gf.meta["trips"] and np.array_equal(r, gf.decisions["B"][:, 3])
        assert rl.realised_return(gf, gamma=1.0, c=0.0)[0] == gf.meta["trips"]
        oc = gf.per_second["overcrowded"]
        shaped = rl.decision_rewards(gf, gamma=1.0)
        assert shaped.sum() == pytest.approx(gf.meta["trips"] - rl.phi(oc[0]) + rl.phi(oc[-1]), abs=1e-9)
