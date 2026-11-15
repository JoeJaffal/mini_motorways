"""The dry-run labeller (teacher_label), the Markov teacher and epsilon-perturbed games (PerturbingSession)."""
import copy

import numpy as np
import pytest

import strokeq.teacher as teacher_module
from evolved_rules.agent import EventTracker, decide, places
from evolved_rules.evaluate import make_policy
from strokeq import gamefile
from strokeq.actions import GLOBALS, OFF_GLOBAL, encode, from_request
from strokeq.env import StrokeEnv
from strokeq.frames import frames_equal
from strokeq.mask import legal_mask
from strokeq.teacher import RecordingSession, play_teacher_game, teacher_label
from strokeq.tests.helpers import WORKTREE
from strokeq.version import STROKEQ_VERSION

POLICY = "tree:" + str(WORKTREE / "evolved_rules" / "seeds" / "gp7" / "cma1_3tree.txt")
WAIT_1 = OFF_GLOBAL + GLOBALS.index("WAIT_1")


@pytest.fixture(scope="module")
def teacher():
    return make_policy(POLICY)


def _index(request: dict | None) -> int:
    return WAIT_1 if request is None else encode(from_request(request))


@pytest.mark.parametrize("seed", [60560, 60561, 60562])
def test_label_matches_first_stroke(host, teacher, seed):
    """At every decision of a gated normal game, teacher_label on the decision's state is the first primitive
    step the teacher sends: its first recorded command (draw or upgrade) or, when it sends nothing, the wait."""
    session = RecordingSession(host, seed, record=False, policy=teacher, gate=True)
    session.reset()
    tracker = EventTracker(kinds=places(teacher))
    checked: dict[str, int] = {"draw": 0, "upgrade": 0, "wait": 0}
    mismatches = []
    while not session.done:
        if tracker.should_decide(session.state):
            label = teacher_label(session.state, session.memory, teacher, session.frame)
            start = len(session.requests)
            session.begin_burst()
            decide(session, teacher)
            first = session.requests[start] if len(session.requests) > start else None
            checked["wait" if first is None else first["command"]] += 1
            if label != _index(first):
                mismatches.append((session.state.time, label, first))
        else:
            session.wait()
    assert mismatches == []
    assert checked["draw"] >= 30, checked


class _RaisingHost:
    def call(self, **request):
        raise AssertionError(f"teacher_label sent a host call: {request}")

    def reset(self, *args, **kwargs):
        raise AssertionError("teacher_label reset the host")


def test_label_does_not_mutate(host, teacher):
    """teacher_label sends nothing and leaves the state, frame and memory as they were."""
    session = RecordingSession(host, 60563, cap_s=600.0, record=False, policy=teacher, gate=True)
    session.reset()
    tracker = EventTracker(kinds=places(teacher))
    labels = 0
    while not session.done:
        if tracker.should_decide(session.state):
            state, frame, memory = session.state, session.frame, session.memory
            conn, frame_copy = state.conn.copy(), type(frame)(**{k: v.copy() for k, v in vars(frame).items()})
            taken, demand = memory.offers_taken, copy.deepcopy(vars(memory.demand))
            session.host = _RaisingHost()
            try:
                teacher_label(state, memory, teacher, frame)
            finally:
                session.host = host
            labels += 1
            assert np.array_equal(state.conn, conn) and frames_equal(frame, frame_copy)
            assert memory.offers_taken == taken and vars(memory.demand) == demand
            assert session.state is state and session.frame is frame
            session.begin_burst()
            decide(session, teacher)
        else:
            session.wait()
    assert labels >= 20


def test_perturbing_records_intent(host, teacher, monkeypatch):
    """eps = 0.5 Markov game: the intended moves are exactly the labels the teacher asked for, the sent moves
    differ from them at about half of the steps, and every sent replacement is legal in its frame."""
    labels: list[int] = []
    real = teacher_module.teacher_label

    def spy(*args, **kwargs):
        labels.append(real(*args, **kwargs))
        return labels[-1]

    monkeypatch.setattr(teacher_module, "teacher_label", spy)
    tg = play_teacher_game(host, 60564, teacher, teacher="markov", eps=0.5, cap_s=400.0)
    n = len(tg.requests)
    assert n >= 100 and len(tg.intended) == len(tg.frames) == n
    assert [_index(r) for r in tg.intended] == labels
    differ = [j for j in range(n) if tg.requests[j] != tg.intended[j]]
    assert 0.4 <= len(differ) / n <= 0.6, (len(differ), n)
    assert all(legal_mask(tg.frames[j], "B")[_index(tg.requests[j])] for j in differ)
    assert tg.mask_violations == tg.skipped_noops == tg.forced_offers == 0


def _draw(x: int) -> dict:
    return {"command": "draw", "x": x, "y": 5, "toX": x + 1, "toY": 5}


def test_decisions_split_perturbed_steps():
    """A perturbed step is its own 1-step decision whose intended action is the teacher's move, so it cuts the
    wait run around it; the sent move stays the decision's action and the burst id follows the intended move."""
    d1, d2, d3 = _draw(5), _draw(10), _draw(15)
    n = 9
    sent = [None, None, None, None, None, None, d2, d3, None]
    own = [None, None, None, d1, None, None, None, d3, None]
    tg = teacher_module.TeacherGame(
        frames=[None] * n, requests=sent, intended=own, accepted=[True] * 7 + [False, True],
        interrupts={s: [False] * n for s in ("A", "B")}, bursts=[-1, -1, -1, 0, -1, -1, -1, 1, -1],
        per_second={"trips": np.asarray([0, 0, 1, 1, 2, 2, 2, 3, 3, 4])}, trips=4, seconds=9.0,
        terminated=False, failed_shop=None, recording=None, gate=True, skipped_noops=0, forced_offers=0,
        reversed_draws=0, mask_violations=0, simulator_version=None)
    w1, w3, i1, i2, i3 = WAIT_1, OFF_GLOBAL + GLOBALS.index("WAIT_3"), _index(d1), _index(d2), _index(d3)
    expected = [  # first step, action, steps, Δtrips, burst, accepted, intended, perturbed
        (0, w3, 3, 1, -1, True, w3, False),
        (3, w1, 1, 1, 0, True, i1, True),  # sent a wait where the teacher drew d1
        (4, w1, 1, 0, -1, True, w1, False),
        (5, w1, 1, 0, -1, True, w1, False),
        (6, i2, 1, 1, -1, True, w1, True),  # sent d2 where the teacher waited
        (7, i3, 1, 0, 1, False, i3, False),
        (8, w1, 1, 1, -1, True, w1, False),
    ]
    for s in ("A", "B"):
        assert gamefile.decisions(tg, s) == expected, s


def _per_step(gf, s: str, column: np.ndarray) -> list[int]:
    """Expand one action column of setting s to primitive steps: a k-step wait decision is k single waits."""
    out = []
    for (_, _, steps, _), a in zip(gf.decisions[s].tolist(), column.tolist()):
        out += [WAIT_1 if a >= WAIT_1 else a] * steps
    return out


def test_eps_game_file_keeps_intent(host, teacher, tmp_path):
    """An eps = 0.3 normal game written and read back: per setting the decisions' actions are the sent moves and
    intended_<s> the teacher's moves, step for step; perturbed marks exactly the steps where they differ, each a
    1-step decision; burst ids follow the intended move; and the sent actions replay in StrokeEnv."""
    tg = play_teacher_game(host, 60565, teacher, eps=0.3, cap_s=300.0)
    path = tmp_path / "60565.npz"
    gamefile.write_game(path, tg, {"seed": 60565, "policy": POLICY, "kind": "eps", "eps": 0.3})
    gf = gamefile.read_game(path)
    assert gf.meta["version"] == STROKEQ_VERSION
    sent = [_index(r) for r in tg.requests]
    own = [_index(r) for r in tg.intended]
    differ = sum(a != b for a, b in zip(sent, own))
    assert differ >= 20, differ
    for s in ("A", "B"):
        dec, intended, perturbed = gf.decisions[s], gf.intended[s], gf.perturbed[s]
        assert len(dec) == len(intended) == len(perturbed) == len(gf.burst_id[s])
        assert _per_step(gf, s, dec[:, 1]) == sent
        assert _per_step(gf, s, intended) == own
        assert np.array_equal(perturbed, dec[:, 1] != intended)
        assert perturbed.sum() == differ and (dec[perturbed, 2] == 1).all()
        assert np.array_equal(gf.burst_id[s] == -1, intended >= WAIT_1)

    env = StrokeEnv(host, 60565, setting="A", cap_s=300.0, record=False)
    obs = env.reset()
    for k, (fi, a, steps, dtrips) in enumerate(gf.decisions["A"].tolist()):
        assert frames_equal(obs.frame, gf.frame(fi)), f"decision {k}"
        obs, reward, done, info = env.step(a)
        assert info["steps"] == steps and reward == dtrips, f"decision {k}"
    assert done and obs.state.trips == tg.trips
