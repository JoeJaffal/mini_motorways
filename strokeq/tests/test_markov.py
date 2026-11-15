"""The dry-run labeller (teacher_label), the Markov teacher and epsilon-perturbed games (PerturbingSession)."""
import copy

import numpy as np
import pytest

import strokeq.teacher as teacher_module
from evolved_rules.agent import EventTracker, decide, places
from evolved_rules.evaluate import make_policy
from strokeq.actions import GLOBALS, OFF_GLOBAL, encode, from_request
from strokeq.frames import frames_equal
from strokeq.mask import legal_mask
from strokeq.teacher import RecordingSession, play_teacher_game, teacher_label
from strokeq.tests.helpers import WORKTREE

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
