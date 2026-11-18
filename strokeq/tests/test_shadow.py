"""The shadow teacher (strokeq.shadow): identity to the gated normal teacher when its labels are followed, and the
hold / re-plan rules when they are not (Review Focus 1).

The hold tests drive a ShadowTeacher against a fake session with a scripted decide (shadow.decide is patched), so
each rule is hit exactly; the frozen EventTracker is used as it is. The identity and thread tests use the host."""
import os
import threading
from types import SimpleNamespace

import pytest

from evolved_rules.evaluate import make_policy
from strokeq import shadow
from strokeq.actions import GLOBALS, OFF_GLOBAL, encode, from_request
from strokeq.shadow import ShadowTeacher, play_shadow_game
from strokeq.teacher import play_teacher_game
from strokeq.tests.helpers import WORKTREE

POLICY = "tree:" + str(WORKTREE / "evolved_rules" / "seeds" / "gp7" / "cma1_3tree.txt")
WAIT_1 = OFF_GLOBAL + GLOBALS.index("WAIT_1")
UPGRADE_0 = OFF_GLOBAL + GLOBALS.index("UPGRADE_0")
# Identity games run to this cap here (STROKEQ_FULL_IDENTITY=1: the full 3600 s); Check 1 plays full games.
IDENTITY_CAP_S = 3600.0 if os.environ.get("STROKEQ_FULL_IDENTITY") else 1500.0

A = {"command": "draw", "x": 10, "y": 10, "toX": 13, "toY": 10}
B = {"command": "draw", "x": 20, "y": 5, "toX": 20, "toY": 8}
C = {"command": "draw", "x": 30, "y": 12, "toX": 33, "toY": 15}


def idx(request):
    return WAIT_1 if request is None else encode(from_request(request))


@pytest.fixture(scope="module")
def teacher():
    return make_policy(POLICY)


# --- fakes --------------------------------------------------------------------------------------------------------

def fake_state(time=0.0, stock=10, building_ids=(1, 2), offers=()):
    buildings = tuple(SimpleNamespace(id=i, upgraded=False, is_house=i % 2 == 1, overcrowded_for=0.0)
                      for i in building_ids)
    return SimpleNamespace(time=float(time), inventory=(stock, 0, 0, 0, 0), offers=tuple(offers),
                           buildings=buildings, shops=lambda b=buildings: tuple(x for x in b if not x.is_house))


def key(request):
    return tuple(sorted(request.items()))


class FakeMasks:
    def __init__(self, built=()):
        self.built = {key(r) for r in built}

    def noop(self, request):
        return key(request) in self.built

    def canonical(self, request):
        return request, None


class FakeSession:
    """state, raw, done, memory, frame and masks, as the shadow reads them; step() is the main thread's step."""

    def __init__(self, state, cap_s=1000.0):
        self.state = state
        self.raw = None
        self.memory = None
        self.frame = None
        self.masks = FakeMasks()
        self.cap_s = cap_s

    @property
    def done(self):
        return self.state.time >= self.cap_s

    def step(self, built=(), **changes):
        s = self.state
        fields = {"time": s.time + 1.0, "stock": s.inventory[0], "building_ids": tuple(b.id for b in s.buildings),
                  "offers": ()}
        fields.update(changes)
        self.state = fake_state(**fields)
        self.masks = FakeMasks(built)


@pytest.fixture
def scripted(monkeypatch):
    """Patches shadow.decide with a script: each decide call runs the next function of the list it returns (later
    calls run the last one); outcomes collects what each command returned. Offers always choose 0, and a draw is
    unaffordable when the stock is under 3."""
    calls, outcomes, script = [], [], []

    def fake_decide(session, policy):
        calls.append(session.state.time)
        script[min(len(calls), len(script)) - 1](session, outcomes)

    monkeypatch.setattr(shadow, "decide", fake_decide)
    monkeypatch.setattr(shadow, "teacher_offer_choice", lambda state, memory, policy: 0)
    monkeypatch.setattr(shadow, "_unaffordable", lambda state, request: state.inventory[0] < 3)
    return SimpleNamespace(calls=calls, outcomes=outcomes, script=script)


def send(*requests):
    def run(session, outcomes):
        for r in requests:
            outcomes.append(session.command(r)[0])
    return run


def nothing(session, outcomes):
    pass


def start(session, policy=None):
    sh = ShadowTeacher(policy or SimpleNamespace(name="fake"))
    sh.start(session)
    return sh


def student_step(sh, session, sent, accepted=True, **changes):
    session.step(**changes)
    sh.after_step(sent, accepted)


# --- identity ------------------------------------------------------------------------------------------------------

def test_shadow_identity_to_gated_normal(host, teacher):
    for seed in (60530, 60531, 60532):
        sg = play_shadow_game(host, seed, teacher, cap_s=IDENTITY_CAP_S)
        ref = play_teacher_game(host, seed, teacher, "normal", eps=0.0, cap_s=IDENTITY_CAP_S, gate=True)
        assert sg.requests == ref.requests, seed
        assert sg.accepted == ref.accepted, seed
        assert sg.trips == ref.trips and sg.seconds == ref.seconds, seed
        assert sg.recording["actions"] == ref.recording["actions"], seed
        assert (sg.skipped_noops, sg.forced_offers, sg.reversed_draws, sg.mask_violations) == \
            (ref.skipped_noops, ref.forced_offers, ref.reversed_draws, ref.mask_violations), seed
        assert sg.bursts == ref.bursts, seed


# --- holds (fake session, scripted decide) ------------------------------------------------------------------------

def test_shadow_holds_pending_stroke(scripted):
    scripted.script[:] = [send(A), nothing]
    session = FakeSession(fake_state())
    sh = start(session)
    try:
        assert sh.label() == idx(A)
        student_step(sh, session, None)  # the student waits instead
        assert sh.label() == idx(A)  # held: still the label
        student_step(sh, session, A)  # now sent
        assert sh.label() == WAIT_1
        assert scripted.outcomes == [True]
        assert sh.held_steps == 1 and sh.hold_lengths == [1] and sh.replans == 0
    finally:
        sh.close()
    assert not sh.alive


def test_shadow_drops_built_stroke(scripted):
    scripted.script[:] = [send(A, C), nothing]
    session = FakeSession(fake_state())
    sh = start(session)
    try:
        assert sh.label() == idx(A)
        student_step(sh, session, B, built=[A])  # the student's move built A's links
        assert sh.label() == idx(C)  # A returned accepted without a step; the route continues
        assert scripted.outcomes == [True]
        assert sh.skipped_noops == 1 and sh.hold_lengths == [1] and sh.route_breaks == 0
    finally:
        sh.close()


def test_shadow_route_breaks_on_stock(scripted):
    scripted.script[:] = [send(A, C), nothing]
    session = FakeSession(fake_state(stock=10))
    sh = start(session)
    try:
        assert sh.label() == idx(A)
        student_step(sh, session, B, stock=1)  # the student spent the stock
        assert sh.label() == idx(C)
        assert scripted.outcomes == [False]
        assert sh.route_breaks == 1 and sh.hold_lengths == [1]
    finally:
        sh.close()


def test_shadow_offer_while_held(scripted):
    scripted.script[:] = [send(A), nothing]
    session = FakeSession(fake_state(stock=10))
    sh = start(session)
    try:
        assert sh.label() == idx(A)
        student_step(sh, session, None, offers=(SimpleNamespace(index=0),))  # an offer arrives during the hold
        assert sh.label() == UPGRADE_0
        student_step(sh, session, {"command": "upgrade", "choice": 0}, stock=13)  # taken: the road stock rises
        assert sh.label() == idx(A)  # right after the offer step
        student_step(sh, session, None)
        assert sh.label() == idx(A)  # and on the next held step
        student_step(sh, session, A)
        assert sh.label() == WAIT_1
        assert sh.replans == 0 and sh.forced_offers == 1 and scripted.outcomes == [True]
        assert sh.held_steps == 3 and sh.hold_lengths == [3]
    finally:
        sh.close()


def test_shadow_replans_on_event(scripted):
    scripted.script[:] = [send(A), send(C), nothing]
    session = FakeSession(fake_state())
    sh = start(session)
    try:
        assert sh.label() == idx(A)
        student_step(sh, session, None, building_ids=(1, 2, 3))  # a new building during the hold
        assert sh.label() == idx(C)  # re-planned at once
        assert sh.replans == 1 and sh.replans_timer == 0 and sh.hold_lengths == [1]
        assert len(scripted.calls) == 2
    finally:
        sh.close()

    scripted.calls.clear()
    scripted.script[:] = [send(A), send(C), nothing]
    session = FakeSession(fake_state())
    sh = start(session)
    try:
        assert sh.label() == idx(A)
        for _ in range(9):
            student_step(sh, session, None)
            assert sh.label() == idx(A)
        student_step(sh, session, None)  # 10 s since the hold began, no event
        assert sh.label() == idx(C)
        assert sh.replans == 1 and sh.replans_timer == 1 and sh.hold_lengths == [10] and sh.held_steps == 10
    finally:
        sh.close()


def test_shadow_replan_bypasses_outer_tracker(scripted, monkeypatch):
    trackers = []

    class Recorded(shadow.EventTracker):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            trackers.append(self)

    monkeypatch.setattr(shadow, "EventTracker", Recorded)
    scripted.script[:] = [send(A, B), send(C), nothing]
    session = FakeSession(fake_state(stock=10))
    sh = start(session)
    try:
        assert sh.label() == idx(A)
        student_step(sh, session, A, stock=5)  # followed: the burst spends 5
        assert sh.label() == idx(B)
        student_step(sh, session, None, stock=7)  # held; the stock rises with no offer
        assert sh.label() == idx(C)  # the private tracker fired and a new decision started at once
        assert sh.replans == 1 and sh.replans_timer == 0 and len(scripted.calls) == 2
        assert scripted.outcomes == [True] and sh.hold_lengths == [1]
        # The outer tracker alone would not have fired (stock 7 < its 10, 2 s, no event) ...
        alone = shadow.EventTracker()
        alone.should_decide(fake_state(stock=10))
        assert not alone.should_decide(session.state)
        # ... and after the refresh its memory and _last_decision match a decision taken now.
        outer = trackers[0]
        assert outer._last_decision == session.state.time == 2.0 and outer._road_stock == 7
    finally:
        sh.close()


def test_shadow_exits_at_game_over(host, teacher, monkeypatch):
    before = {t.ident for t in threading.enumerate()}
    with monkeypatch.context() as m:
        m.setattr(shadow, "decide", lambda session, policy: send(A)(session, []))
        m.setattr(shadow, "_unaffordable", lambda state, request: False)
        session = FakeSession(fake_state(), cap_s=3.0)
        sh = start(session)
        for _ in range(3):
            assert sh.label() == idx(A)
            student_step(sh, session, None)  # the third step reaches time 3.0 during the hold: game over
        assert session.done
        sh.close()
        assert not sh.alive and sh._error is None

        session = FakeSession(fake_state())  # closed in the middle of a game, with a label pending
        sh = start(session)
        sh.label()
        sh.close()
        assert not sh.alive and sh._error is None

    sg = play_shadow_game(host, 60533, teacher, cap_s=120.0)  # a real game to its cap
    assert sg.seconds >= 120.0 or sg.terminated
    assert [t for t in threading.enumerate() if t.ident not in before] == []


def test_shadow_no_host_calls_from_thread(host, teacher, monkeypatch):
    threads = []
    real_call = host.call

    def call(**request):
        threads.append(threading.current_thread() is threading.main_thread())
        return real_call(**request)

    monkeypatch.setattr(host, "call", call)
    sg = play_shadow_game(host, 60534, teacher, cap_s=150.0)
    assert len(threads) >= len(sg.requests) > 0 and all(threads)
