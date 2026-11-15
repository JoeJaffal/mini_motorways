"""The dry-run labeller (teacher_label), the Markov teacher and epsilon-perturbed games (PerturbingSession)."""
import copy

import numpy as np
import pytest

import strokeq.teacher as teacher_module
from evolved_rules.agent import EventTracker, decide, places
from evolved_rules.evaluate import make_policy
from strokeq import gamefile
from strokeq.actions import GLOBALS, N_ACTIONS, OFF_GLOBAL, encode, from_request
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


def _eligible(intended: list) -> list[int]:
    """The steps where ruling R18 rolls epsilon: every command step and the first step of each run of intended
    waits."""
    return [j for j, r in enumerate(intended) if r is not None or j == 0 or intended[j - 1] is not None]


def test_perturbing_records_intent(host, teacher, monkeypatch):
    """eps = 0.5 Markov game: the intended moves are exactly the labels the teacher asked for; epsilon is rolled once
    per teacher decision (each command step and the first step of each intended wait run, ruling R18), fires at
    about half of them, and the sent move differs from the intended one only at those steps, legal in its frame.
    The wait share is reachable: some commands are replaced by a wait, and some fired wait steps stay waits."""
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
    eligible = _eligible(tg.intended)
    differ = [j for j in range(n) if tg.requests[j] != tg.intended[j]]
    p = tg.perturb
    assert p["perturb_scheme"] == "per-decision-v1"
    assert p["perturb_rolls"] == len(eligible) < n
    assert 0.4 <= p["perturb_fired"] / p["perturb_rolls"] <= 0.6, p
    assert set(differ) <= set(eligible) and p["perturbed_steps"] == len(differ) <= p["perturb_fired"]
    assert p["perturb_draws"] == sum(tg.requests[j] is not None and tg.requests[j]["command"] == "draw"
                                     for j in differ)
    assert any(tg.requests[j] is None for j in differ), "no command was replaced by a wait"
    assert p["perturb_parts"]["wait"] > sum(tg.requests[j] is None for j in differ), p
    assert all(legal_mask(tg.frames[j], "B")[_index(tg.requests[j])] for j in differ)
    assert tg.mask_violations == tg.skipped_noops == tg.forced_offers == 0


class _StubMasks:
    def __init__(self, legal):
        self._legal = legal

    def get(self, name):
        assert name == "legal"
        return self._legal


class _StubMap:
    def __init__(self, _frame):
        self.infra = np.zeros((teacher_module.H, teacher_module.W), dtype=np.int8)
        self.access = np.ones((teacher_module.H, teacher_module.W), dtype=bool)  # every draw starts on a road


def _stub_session(monkeypatch, eps: float, legal: np.ndarray) -> teacher_module.PerturbingSession:
    """A PerturbingSession with no host: only _replace runs, on a fixed legal mask."""
    monkeypatch.setattr(teacher_module, "_Map", _StubMap)
    session = object.__new__(teacher_module.PerturbingSession)
    session.seed, session.eps = 60599, eps
    teacher_module.PerturbingSession._start_recording(session)
    session._masks = _StubMasks(legal)
    return session


def test_perturb_once_per_decision(monkeypatch):
    """With eps = 1, epsilon is rolled on every command step and on the first step of each intended wait run only,
    so a long wait run is perturbed at most once; a draw is never replaced by itself."""
    legal = np.zeros(N_ACTIONS, bool)
    a, b = _draw(5), _draw(10)
    legal[[_index(a), _index(b), WAIT_1]] = True
    session = _stub_session(monkeypatch, 1.0, legal)
    own = [None, None, None, a, a, None, None, None, None]
    sent = [session._replace(r) for r in own]
    assert session.perturb_rolls == session.perturb_fired == 4  # steps 0, 3, 4 and 5
    for j in (1, 2, 6, 7, 8):
        assert sent[j] is None  # inside a wait run the teacher's wait is sent as it is
    for j in (3, 4):
        assert sent[j] != a  # the teacher's own draw is never its replacement
    masks = session._masks
    session._start_recording()  # a reset starts a new game: its first step is a decision again
    session._masks = masks
    assert session.perturb_rolls == 0
    session._replace(None)
    assert session.perturb_rolls == 1


def test_perturb_wait_share_keeps_split(monkeypatch):
    """The 50/20/30 split holds on teacher waits too: the wait share is not empty when the teacher waits (it sends
    a single wait, which is the teacher's own move), so about 30% of fired teacher waits stay waits and 70% become
    draws. On a teacher draw the wait share replaces the draw by a single wait."""
    legal = np.zeros(N_ACTIONS, bool)
    a = _draw(5)
    legal[[_index(a), _index(_draw(10)), WAIT_1]] = True
    session = _stub_session(monkeypatch, 1.0, legal)
    waits = 0
    for _ in range(1000):
        waits += session._replace(None) is None
        session._replace(a)  # ends the wait run, so the next wait is a decision again
    assert 0.25 <= waits / 1000 <= 0.35, waits
    assert session.perturb_parts["wait"] >= 500  # teacher-wait and teacher-draw rolls together
    replaced_by_wait = sum(session._replace(a) is None for _ in range(1000))
    assert 0.25 <= replaced_by_wait / 1000 <= 0.35, replaced_by_wait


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
    """An eps = 0.8 normal game written and read back: per setting the decisions' actions are the sent moves and
    intended_<s> the teacher's moves, step for step; perturbed marks exactly the steps where they differ, each a
    1-step decision; burst ids follow the intended move; and the sent actions replay in StrokeEnv."""
    tg = play_teacher_game(host, 60565, teacher, eps=0.8, cap_s=300.0)  # per decision (R18): few in 300 s
    path = tmp_path / "60565.npz"
    gamefile.write_game(path, tg, {"seed": 60565, "policy": POLICY, "kind": "eps", "eps": 0.8})
    gf = gamefile.read_game(path)
    assert gf.meta["version"] == STROKEQ_VERSION
    sent = [_index(r) for r in tg.requests]
    own = [_index(r) for r in tg.intended]
    differ = sum(a != b for a, b in zip(sent, own))
    assert differ >= 15, differ
    eligible = set(_eligible(tg.intended))
    assert all(j in eligible for j in range(len(sent)) if sent[j] != own[j])  # once per decision (R18)
    assert gf.meta["perturb_scheme"] == "per-decision-v1"
    assert gf.meta["perturbed_steps"] == differ and gf.meta["perturb_rolls"] == len(eligible)
    assert gf.meta["perturb_fired"] >= differ and gf.meta["perturb_draws"] <= differ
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


class _NoopMasks:
    """FrameMasks stand-in: the given requests are no-ops, every other one changes the network."""

    def __init__(self, noops):
        self.noops = noops

    def noop(self, request):
        return request in self.noops


def test_long_stroke_label_skips_noop_pieces():
    """A stroke longer than MAXLEN is labelled as its first split_long piece that changes the network, so the
    Markov teacher never sends a piece the gate skips (which would repeat forever); all pieces no-ops -> None."""
    long = {"command": "draw", "x": 0, "y": 3, "toX": 45, "toY": 3}  # 45 cells: pieces of 32 and 13
    first, second = teacher_module.split_long(long)
    assert teacher_module._changing_piece(long, _NoopMasks([])) == first
    assert teacher_module._changing_piece(long, _NoopMasks([first])) == second
    assert teacher_module._changing_piece(long, _NoopMasks([first, second])) is None
    short = _draw(5)
    assert teacher_module._changing_piece(short, _NoopMasks([])) == short
    assert teacher_module._changing_piece(short, _NoopMasks([short])) is None
