"""The shadow teacher: the frozen gated cma-1 loop, run in a helper thread against the student's real game, labels
every primitive step the student plays.

The gated normal teacher (teacher.play_teacher_game, gate=True) is the loop tracker.should_decide(state) ->
begin_burst() + agent.decide(session, policy) -> else session.wait(). ShadowTeacher runs exactly that loop, with
the frozen EventTracker and decide, in a helper thread against a ProxySession that exposes the student's real
state, raw, done and memory (GameSession feeds its GameMemory every step and counts accepted upgrades, so it is
correct in a student-driven game). When the teacher calls proxy.command(request) or proxy.wait(), the proxy applies
the R9/R10 gate exactly as RecordingSession._act: a no-op draw returns at once, accepted, with no step; an offer
pending before a non-upgrade or a wait first yields teacher_offer_choice; a reverse duplicate is canonicalised. It
then publishes the canonical move as the label and blocks until the main thread has stepped the real game
(after_step). After the student's move:

- the student sent exactly the label (same flat index): the real outcome (accepted, new state);
- a command label and the student did something else: the stroke is held. After each held step, in this order:
  (1) an offer is pending: the label is teacher_offer_choice (forced_offers), the stroke stays held and the private
      tracker is not consulted on that step; after the offer step the private tracker's _road_stock is set to the
      post-step road stock (an instance attribute write; every offer carries roads, so a stale stock would re-plan
      on the next held step, and an offer never re-plans a hold);
  (2) the held stroke is re-canonicalised on the current frame: a no-op now (built by the student) returns accepted
      (so execute_route's _linked check continues the route); unaffordable, or masked with no legal reverse,
      returns not accepted (the route ends; route_breaks); otherwise its canonical index is the label;
  (3) the private EventTracker (the policy's kinds, primed with the state the held label was computed on) is
      consulted: a new building, a timer crossing, a road-stock rise or 10 s since the hold began raise a private
      Replan, which unwinds decide; the loop then runs begin_burst() + decide() at once (not through the outer
      tracker) and refreshes the outer tracker by calling should_decide(state) once; when that call returns False
      its _last_decision is set to the state's time, so the outer tracker's memory and _last_decision match a
      decision taken now (replans; replans_timer counts those fired by the 10 s fallback alone);
- a wait label: the new state after any student move.

Each completed hold appends its length in primitive steps (every step taken while the stroke was held, offer steps
included) to hold_lengths; held_steps counts the same steps. A student that follows the labels never holds, so the
shadow then sends exactly what the gated teacher sends. The helper ends by a private exception once the game is
done; it never calls the host (it only reads the real session between steps).
"""
from __future__ import annotations

import copy
import threading
import traceback

from evolved_rules.agent import FALLBACK_S, EventTracker, decide, places
from evolved_rules.candidates import Stroke, crossings, road_cost
from evolved_rules.executor import stroke_cells
from evolved_rules.session import _replayable
from strokeq.actions import GLOBALS, OFF_GLOBAL
from strokeq.teacher import (FrameMasks, RecordingSession, TeacherGame, _index, teacher_offer_choice)

WAIT_1 = OFF_GLOBAL + GLOBALS.index("WAIT_1")
SHADOW_VERSION = "shadow-v1"
JOIN_S = 10.0


class Replan(BaseException):
    """The private tracker fired during a hold: unwinds decide so the loop re-plans at once."""


class _Teardown(BaseException):
    """The game is over (or the shadow is closed): ends the helper thread."""


def _road_stock(state) -> int:
    return state.inventory[0] if state.inventory else 0


def _unaffordable(state, request: dict) -> bool:
    """executor.execute_route's stock check for a draw: it needs more roads or bridges than the stock holds."""
    if request["command"] != "draw":
        return False
    cells = stroke_cells(Stroke(request["x"], request["y"], request["toX"], request["toY"]))
    bridges = state.inventory[1] if len(state.inventory) > 1 else 0
    return road_cost(state, cells) > _road_stock(state) or crossings(state, cells) > bridges


class ProxySession:
    """What the frozen decide sees: the student's real session, read only, with command and wait routed through the
    shadow's gate."""

    def __init__(self, shadow: "ShadowTeacher", real):
        self._shadow = shadow
        self._real = real

    @property
    def state(self):
        return self._real.state

    @property
    def raw(self):
        return self._real.raw

    @property
    def done(self) -> bool:
        return self._real.done

    @property
    def memory(self):
        return self._real.memory

    def begin_burst(self) -> None:
        self._shadow._begin_burst()

    def command(self, request: dict):
        if not _replayable(request):
            raise ValueError(f"not a replayable agent command (draw, build Remove, upgrade): {request!r}")
        return self._shadow._act(request)

    def wait(self):
        return self._shadow._act(None)[1]


class ShadowTeacher:
    """start(session) runs the gated teacher loop against session (anything with state, raw, done, memory, frame and,
    optionally, masks: the current frame's teacher.FrameMasks). Then, at every primitive step of the real game:
    label() (the flat label; blocks until the teacher has one), optionally label_request() and burst(), the main
    thread steps the real game, then after_step(sent, accepted). close() ends the helper thread."""

    def __init__(self, policy):
        self.policy = policy
        self.forced_offers = 0
        self.skipped_noops = 0
        self.reversed_draws = 0
        self.label_violations = 0
        self.held_steps = 0
        self.replans = 0
        self.replans_timer = 0
        self.hold_lengths: list[int] = []
        self.route_breaks = 0
        self._cv = threading.Condition()
        self._turn = "helper"
        self._closing = False
        self._finished = False
        self._error: str | None = None
        self._label: tuple[int, dict | None, int] | None = None
        self._outcome: tuple[dict | None, bool] | None = None
        self._burst = -1
        self._burst_open = False
        self._thread: threading.Thread | None = None
        self._real = None

    # --- main thread ------------------------------------------------------------------------------------------

    def start(self, session) -> None:
        if self._thread is not None:
            raise RuntimeError("ShadowTeacher.start: already started")
        self._real = session
        self._proxy = ProxySession(self, session)
        self._thread = threading.Thread(target=self._run, name="shadow-teacher", daemon=True)
        self._thread.start()

    def _await_label(self) -> tuple[int, dict | None, int]:
        with self._cv:
            while self._turn != "main" and not self._finished:
                self._cv.wait()
            if self._error is not None:
                raise RuntimeError(f"shadow teacher failed:\n{self._error}")
            if self._turn != "main":
                raise RuntimeError("shadow teacher: no label (the teacher loop ended)")
            return self._label

    def label(self) -> int:
        """The label of the current primitive step: its flat index, -1 for a command outside the action index."""
        return self._await_label()[0]

    def label_request(self) -> dict | None:
        """The label as a request (None for a wait)."""
        return self._await_label()[1]

    def burst(self) -> int:
        """The teacher decision (begin_burst counter) of the current label; -1 when the label is a wait."""
        return self._await_label()[2]

    def after_step(self, sent: dict | None, accepted: bool) -> None:
        """The main thread stepped the real game with sent (None for a wait), and the host said accepted."""
        with self._cv:
            if self._turn != "main":
                raise RuntimeError("ShadowTeacher.after_step without a pending label")
            self._outcome = (sent, bool(accepted))
            self._label = None
            self._turn = "helper"
            self._cv.notify_all()

    def close(self) -> None:
        """End the helper thread (it is a daemon; a teacher computation in progress ends at its next label)."""
        with self._cv:
            self._closing = True
            self._turn = "helper"
            self._cv.notify_all()
        if self._thread is not None:
            self._thread.join(JOIN_S)

    @property
    def alive(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def counters(self) -> dict:
        return {"forced_offers": self.forced_offers, "skipped_noops": self.skipped_noops,
                "reversed_draws": self.reversed_draws, "label_violations": self.label_violations,
                "held_steps": self.held_steps, "holds": len(self.hold_lengths),
                "holds_ge5": sum(n >= 5 for n in self.hold_lengths), "replans": self.replans,
                "replans_timer": self.replans_timer, "route_breaks": self.route_breaks,
                "hold_lengths": list(self.hold_lengths)}

    # --- helper thread ----------------------------------------------------------------------------------------

    def _run(self) -> None:
        try:
            with self._cv:
                if self._closing:
                    raise _Teardown
            proxy = self._proxy
            tracker = EventTracker(kinds=places(self.policy))
            acts = getattr(self.policy, "acts", True)
            while not proxy.done:
                if acts and tracker.should_decide(proxy.state):
                    while True:
                        proxy.begin_burst()
                        try:
                            decide(proxy, self.policy)
                            break
                        except Replan:
                            self.replans += 1
                            state = proxy.state
                            if not tracker.should_decide(state):
                                tracker._last_decision = state.time
                else:
                    proxy.wait()
        except _Teardown:
            pass
        except BaseException:  # noqa: BLE001 - re-raised in the main thread by label()
            self._error = traceback.format_exc()
        finally:
            with self._cv:
                self._finished = True
                self._cv.notify_all()

    def _begin_burst(self) -> None:
        self._burst += 1
        self._burst_open = True

    def _masks(self) -> FrameMasks:
        masks = getattr(self._real, "masks", None)
        return masks if masks is not None else FrameMasks(self._real.frame)

    def _publish(self, request: dict | None) -> tuple[dict | None, bool]:
        """Publish request as the label, wait for the main thread's step, and return (sent, accepted). Raises
        _Teardown when the shadow is closed or the game ended on that step."""
        i = WAIT_1 if request is None else _index(request)
        i = -1 if i is None else i
        burst = -1 if request is None else self._burst
        with self._cv:
            if self._closing:
                raise _Teardown
            self._label = (i, request, burst)
            self._outcome = None
            self._turn = "main"
            self._cv.notify_all()
            while self._turn != "helper":
                self._cv.wait()
            if self._closing or self._outcome is None:
                raise _Teardown
            sent, accepted = self._outcome
        if request is None:
            self._burst_open = False
        if self._real.done:
            raise _Teardown
        return sent, accepted

    @staticmethod
    def _same(sent: dict | None, label: dict | None) -> bool:
        """The student sent exactly the label: the same flat index (the same request for one outside the index)."""
        if sent is None or label is None:
            return sent is None and label is None
        a, b = _index(sent), _index(label)
        return a == b if a is not None and b is not None else sent == label

    def _forced_offer(self) -> None:
        """Publish the teacher's offer choice and let the main thread step."""
        real = self._real
        if not self._burst_open:
            self._begin_burst()
        self.forced_offers += 1
        self._publish({"command": "upgrade", "choice": teacher_offer_choice(real.state, real.memory, self.policy)})

    def _act(self, request: dict | None):
        """The gate (RecordingSession._act, rules (a)-(d)) with the label published in place of the host call."""
        real = self._real
        if real.done:
            raise _Teardown
        draw = request is not None and request["command"] == "draw"
        if draw and self._masks().noop(request):
            self.skipped_noops += 1
            return True, real.state
        if real.state.offers and (request is None or request["command"] != "upgrade"):
            while real.state.offers:
                self._forced_offer()
            if draw and self._masks().noop(request):
                self.skipped_noops += 1
                return True, real.state
        if request is None:
            self._publish(None)
            return True, real.state
        request, why = self._masks().canonical(request)
        if why == "reversed":
            self.reversed_draws += 1
        elif why == "violation":
            self.label_violations += 1
        primed = real.state
        sent, accepted = self._publish(request)
        if self._same(sent, request):
            return accepted, real.state
        return self._hold(request, primed)

    def _private_fires(self, tracker: EventTracker, state) -> bool:
        """The private tracker's verdict on state (step (3)); counts replans_timer when only the 10 s fallback
        fires."""
        timer = (tracker._last_decision is not None and state.time - tracker._last_decision >= FALLBACK_S
                 and _timer_only(tracker, state))
        fired = tracker.should_decide(state)
        if fired and timer:
            self.replans_timer += 1
        return fired

    def _end_hold(self, length: int) -> None:
        self.hold_lengths.append(length)

    def _hold(self, held: dict, primed):
        """The student did not send the command label held: hold it until it is sent, built, broken or re-planned."""
        real = self._real
        tracker = EventTracker(kinds=places(self.policy))
        tracker.should_decide(primed)  # the first call always fires; it primes the memory and the 10 s timer
        length = 1
        self.held_steps += 1
        while True:
            state = real.state
            if state.offers:  # (1)
                self._forced_offer()
                tracker._road_stock = _road_stock(real.state)
                length += 1
                self.held_steps += 1
                continue
            masks = self._masks()  # (2)
            if held["command"] == "draw" and masks.noop(held):
                self.skipped_noops += 1
                self._end_hold(length)
                return True, state
            request, why = masks.canonical(held)
            if why == "violation" or _unaffordable(state, held):
                self.route_breaks += 1
                self._end_hold(length)
                return False, state
            if self._private_fires(tracker, state):  # (3)
                self._end_hold(length)
                raise Replan
            if why == "reversed":
                self.reversed_draws += 1
            sent, accepted = self._publish(request)
            if self._same(sent, request):
                self._end_hold(length)
                return accepted, real.state
            held = request
            length += 1
            self.held_steps += 1


def _timer_only(tracker: EventTracker, state) -> bool:
    """True when tracker would fire on state only through the 10 s fallback: a copy is asked with its timer reset
    (should_decide rebinds the copy's attributes, so the tracker itself is not touched)."""
    probe = copy.copy(tracker)
    probe._last_decision = state.time
    return not probe.should_decide(state)


def play_shadow_game(host, seed: int, policy, cap_s: float = 3600.0) -> TeacherGame:
    """One game in which the main thread sends exactly the shadow's labels, on RecordingSession(gate=False); the
    identity test compares it with play_teacher_game(..., gate=True). The gate counters are the shadow's
    (mask_violations = label_violations)."""
    session = RecordingSession(host, seed, cap_s=cap_s, record=True, gate=False)
    session.reset()
    shadow = ShadowTeacher(policy)
    bursts: list[int] = []
    shadow.start(session)
    try:
        while not session.done:
            request = shadow.label_request()
            bursts.append(shadow.burst())
            if request is None:
                session.wait()
                accepted = True
            else:
                accepted, _ = session.command(request)
            shadow.after_step(request, accepted)
    finally:
        shadow.close()
    state = session.state
    failed_shop = None
    if session.terminated and state.shops():
        failed_shop = max(state.shops(), key=lambda s: (s.overcrowded_for, -s.id)).id
    return TeacherGame(
        frames=session.frames, requests=session.requests, intended=session.intended, accepted=session.accepted,
        interrupts=session.interrupts, bursts=bursts, per_second=session.per_second(), trips=state.trips,
        seconds=state.time, terminated=session.terminated, failed_shop=failed_shop,
        recording=session.recorder.recording(session.raw, f"{SHADOW_VERSION}:" + policy.name),
        gate=True, skipped_noops=shadow.skipped_noops, forced_offers=shadow.forced_offers,
        reversed_draws=shadow.reversed_draws, mask_violations=shadow.label_violations,
        simulator_version=getattr(host, "simulator_version", None))
