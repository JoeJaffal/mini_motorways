"""StrokeEnv: macro steps on a GameSession, PrevAction updates, game-over handling, replay verification."""
import collections
import dataclasses
import json

import numpy as np
import pytest

from evolved_rules.verify import verify_recording
from strokeq.actions import GLOBALS, N_ACTIONS, OFF_GLOBAL, OFF_LIGHT, OFF_REMOVE, OFF_ROUND, Action, decode
from strokeq.env import PREV0, PrevAction, StrokeEnv, prev_after
from strokeq.frames import B_COLS, ShopDemandAverager

WAIT_30 = OFF_GLOBAL + GLOBALS.index("WAIT_30")
WAIT_1 = OFF_GLOBAL + GLOBALS.index("WAIT_1")
COL = {name: i for i, name in enumerate(B_COLS)}
N_DECISIONS = 300


def test_prev_after():
    assert PREV0 == PrevAction(None, "none", False)
    draw = Action("draw", x=4, y=5, d=1, length=3)  # SE: ends at (7, 8)
    p = prev_after(PREV0, draw)
    assert p == PrevAction((7, 8), "draw", True)
    for kind in ("light", "round", "remove"):
        assert prev_after(p, Action(kind, x=1, y=2)) == PrevAction((7, 8), "point", True)
    assert prev_after(p, Action("upgrade", choice=1)) == PrevAction((7, 8), "upgrade", True)
    waited = prev_after(p, Action("wait", wait_k=10))
    assert waited == PrevAction((7, 8), "wait", False)
    assert prev_after(waited, Action("draw", x=9, y=9, d=4, length=2)) == PrevAction((7, 9), "draw", True)
    assert prev_after(PREV0, Action("wait", wait_k=1)) == PrevAction(None, "wait", False)
    with pytest.raises(dataclasses.FrozenInstanceError):
        p.tool = "wait"


def _spy_observations(host, monkeypatch) -> list[dict]:
    """Every observation the host sends back after a reset or a 20-tick step, in order."""
    seen: list[dict] = []
    real = host.call

    def call(**request):
        reply = real(**request)
        if request["command"] in ("reset", "step"):
            seen.append(reply["observation"])
        return reply

    monkeypatch.setattr(host, "call", call)
    return seen


# 3600: the game fails at 140.6 s, on a step that also sees offers pending. 50: the cap cuts the WAIT_30 begun at
# 40 s after 10 steps, with no interrupt (the next event on this seed comes at 57 s).
@pytest.mark.parametrize("cap_s", [3600.0, 50.0])
def test_wait_stops_at_game_over(host, monkeypatch, cap_s):
    seen = _spy_observations(host, monkeypatch)
    env = StrokeEnv(host, 60514, cap_s=cap_s, record=False)
    obs = env.reset()
    averager = ShopDemandAverager()
    averager.observe(seen[0])
    done, total_steps, n_seen = False, 0, 1
    while not done:
        trips = obs.state.trips
        obs, reward, done, info = env.step(WAIT_30)
        assert 1 <= info["steps"] <= 30 and info["accepted"]
        assert info["steps"] == 30 or info["interrupted"] or done  # a wait ends early only on an event or game over
        assert reward == obs.state.trips - trips
        assert obs.prev == PrevAction(None, "wait", False)
        # The averager is fed every primitive step, not just the last one of the wait.
        for raw in seen[n_seen:]:
            averager.observe(raw)
        n_seen = len(seen)
        avg = averager.averages()
        shops = obs.frame.buildings[obs.frame.buildings[:, COL["is_house"]] == 0]
        expected = [avg[int(i)] for i in shops[:, COL["id"]]]
        np.testing.assert_allclose(shops[:, COL["demand_avg60"]], expected, rtol=1e-6)
        total_steps += info["steps"]
    if cap_s < 3600.0:
        assert obs.state.time == cap_s and not obs.state.failed
        assert info["steps"] == 10 and not info["interrupted"]  # the game ended in the middle of the WAIT_30
    else:
        assert obs.state.failed
    assert total_steps == env.session.commands == len(seen) - 1
    sent = len(seen)
    with pytest.raises(RuntimeError, match="StrokeEnv"):
        env.step(WAIT_1)
    assert len(seen) == sent and env.session.commands == total_steps  # the env refused; the session sent nothing


def test_setting_a_has_no_wait_30(host):
    env = StrokeEnv(host, 60514, setting="A", record=False)
    env.reset()
    assert not env.mask()[WAIT_30]
    with pytest.raises(ValueError):
        env.step(WAIT_30)
    assert env.session.commands == 0


KIND_WEIGHTS = {"draw": 0.55, "light": 0.05, "round": 0.05, "remove": 0.1, "upgrade": 0.25, "wait": 0.25}
KIND_START = ((0, "draw"), (OFF_LIGHT, "light"), (OFF_ROUND, "round"), (OFF_REMOVE, "remove"),
              (OFF_GLOBAL, "upgrade"), (OFF_GLOBAL + GLOBALS.index("WAIT_1"), "wait"), (N_ACTIONS, ""))


def _random_legal(mask: np.ndarray, rng: np.random.Generator) -> int:
    """A legal index: first a kind among those with a legal action (KIND_WEIGHTS), then one of its legal actions."""
    groups = {kind: lo + np.flatnonzero(mask[lo:hi]) for (lo, kind), (hi, _) in zip(KIND_START, KIND_START[1:])}
    names = [kind for kind, g in groups.items() if len(g)]
    p = np.array([KIND_WEIGHTS[kind] for kind in names])
    group = groups[names[rng.choice(len(names), p=p / p.sum())]]
    return int(group[rng.integers(len(group))])


def test_env_recording_verifies(host, tmp_path):
    """300 random legal decisions on seed 60513, plus one masked command at the start of each game.

    Random play loses a Los Angeles game in well under 300 decisions (it fails at about 150 s of game time, and a
    decision takes at least one second), so the decisions run over consecutive games of the seed, each reset at
    its game over; every game's recording must verify, the last one cut off mid-game.
    """
    env = StrokeEnv(host, 60513)
    rng = np.random.default_rng(60513)
    kinds = collections.Counter()
    decisions = 0
    paths = []
    while decisions < N_DECISIONS:
        obs = env.reset()
        trips0 = obs.state.trips
        # A command the mask forbids is still sent: the host rejects it, it costs its step and is counted.
        removes = np.flatnonzero(~env.mask()[OFF_REMOVE:OFF_GLOBAL])
        obs, reward, done, info = env.step(OFF_REMOVE + int(removes[0]))
        assert info == {"steps": 1, "accepted": False, "interrupted": False}
        assert env.session.rejected == 1 and obs.state.time == 1.0
        steps, rejected, reward_sum = 1, 1, reward
        while not done and decisions < N_DECISIONS:
            i = _random_legal(env.mask(), rng)
            kinds[decode(i).kind] += 1
            obs, reward, done, info = env.step(i)
            decisions += 1
            steps += info["steps"]
            rejected += not info["accepted"]
            reward_sum += reward
        rec = env.recording()
        assert len(rec["actions"]) == steps == env.session.commands  # one recorded action per primitive step
        assert sum(not a["accepted"] for a in rec["actions"]) == rejected == env.session.rejected
        assert rec["score"] == obs.state.trips == trips0 + reward_sum
        paths.append(tmp_path / f"strokeq-60513-game{len(paths)}.json")
        paths[-1].write_text(json.dumps(rec), encoding="utf-8")
    assert len(paths) > 1 and sum(kinds.values()) == N_DECISIONS
    assert {"draw", "wait", "upgrade", "remove"} <= set(kinds) and {"light", "round"} & set(kinds), kinds
    for path in paths:
        passed, out = verify_recording(path)
        assert passed, f"{path.name}: {out}"
