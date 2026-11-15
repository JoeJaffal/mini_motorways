"""Teacher games recorded for StrokeQ: every primitive step's frame, request, accepted flag and interrupt flags.

RecordingSession is an evolved_rules GameSession that records each 20-tick step as it happens (GameSession.command
and wait both end in _act, so overriding _act sees every step the teacher sends). With gate=True it applies the
teacher gate of ruling R9, so the recorded data stays inside StrokeQ's action space:

    (a) a draw that may_change proves changes nothing is not sent: no host call and no step; it returns accepted
        with the unchanged state, records nothing and counts skipped_noops;
    (b) any other command but an upgrade, or a wait, while an offer is pending is preceded by the teacher's own
        offer choice (teacher_offer_choice) and its step, counted in forced_offers;
    (c) a draw that legal_mask(frame, "B") masks only by reverse-duplicate removal (strokeq.mask.reverse_duplicates:
        it passes every other draw rule in its own direction, is drawn backward, has no house end, and its
        reverse, the same cells drawn the other way, is legal) is sent reversed, counted in reversed_draws (two
        hosts in lockstep gave identical observations after all 95 reversed draws of two smoke games). A draw
        the strict rules or the stock reject in its own direction is never reversed: it falls under (d);
    (d) any other command that legal_mask(frame, "B") masks is still sent and counted in mask_violations.

With gate=False it is a plain GameSession that also records, so its games are exactly play_game's.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from evolved_rules.agent import EventTracker, _finite_or, decide, places
from evolved_rules.features import GameMemory, global_features, offer_features
from evolved_rules.host import Host
from evolved_rules.session import GameSession
from evolved_rules.state import CityState
from strokeq.actions import encode, from_request
from strokeq.frames import Frame, ShopDemandAverager, pack_frame
from strokeq.interrupts import WAIT_MENU, interrupted
from strokeq.mask import legal_mask, may_change, reverse_duplicates

SETTINGS = tuple(WAIT_MENU)  # ("B", "A")


def _reversed(request: dict) -> dict:
    """The same draw from its end cell back to its start cell."""
    return {"command": "draw", "x": request["toX"], "y": request["toY"], "toX": request["x"], "toY": request["y"]}


def _index(request: dict) -> int | None:
    """The flat action index of a command, None if it is outside the index."""
    try:
        return encode(from_request(request))
    except ValueError:
        return None


def teacher_offer_choice(state: CityState, memory: GameMemory, policy) -> int:
    """The offer index agent.decide takes in this state (evolved_rules/agent.py:116-123): the highest upgrade score,
    then the lower index; a non-finite score ranks lowest. Requires a pending offer."""
    if not state.offers:
        raise ValueError("teacher_offer_choice: no offer is pending")
    g = global_features(state, memory) if getattr(policy, "wants_globals", False) else {}
    best = max(state.offers, key=lambda o: (_finite_or(policy.upgrade({**offer_features(o, state), **g}),
                                                       -math.inf), -o.index))
    return best.index


@dataclass
class TeacherGame:
    """One recorded teacher game. Step j is the j-th primitive 20-tick step: frames[j] is the frame before it,
    requests[j] its command (None for a wait), accepted[j] the host's verdict (True for waits), interrupts[s][j]
    whether strokeq.interrupts.interrupted fires after it in wait setting s (ruling R5), and bursts[j] the
    teacher decision (agent.decide call) that sent it, -1 for waits. per_second holds one row per observation
    (row 0 the reset, row j + 1 after step j): time, trips, and overcrowded_for of every shop (columns shop_ids,
    in order of first appearance; NaN before a shop exists)."""
    frames: list[Frame]
    requests: list[dict | None]
    accepted: list[bool]
    interrupts: dict[str, list[bool]]
    bursts: list[int]
    per_second: dict[str, np.ndarray]
    trips: int
    seconds: float
    terminated: bool
    failed_shop: int | None
    recording: dict | None
    gate: bool
    skipped_noops: int
    forced_offers: int
    reversed_draws: int
    mask_violations: int
    simulator_version: str | None


class RecordingSession(GameSession):
    def __init__(self, host: Host, seed: int, cap_s: float = 3600.0, record: bool = True, *, policy=None,
                 gate: bool = False):
        if gate and policy is None:
            raise ValueError("RecordingSession: the gate needs the teacher policy (for its offer choice)")
        super().__init__(host, seed, cap_s, record)
        self.policy = policy
        self.gate = gate
        self._start_recording()

    def _start_recording(self) -> None:
        self.frames: list[Frame] = []
        self.requests: list[dict | None] = []
        self.accepted: list[bool] = []
        self.interrupts: dict[str, list[bool]] = {s: [] for s in SETTINGS}
        self.bursts: list[int] = []
        self.skipped_noops = self.forced_offers = self.reversed_draws = self.mask_violations = 0
        self._burst = -1
        self._burst_open = False
        self._averager = ShopDemandAverager()
        self._frame: Frame | None = None
        self._masks: dict[str, np.ndarray] = {}  # _mask's cache for _frame
        self._times: list[float] = []
        self._trips: list[int] = []
        self._crowd: list[dict[int, float]] = []

    @property
    def frame(self) -> Frame:
        """The frame of the current observation."""
        if self._frame is None:
            raise RuntimeError("call reset() first")
        return self._frame

    def reset(self) -> CityState:
        state = super().reset()
        self._start_recording()
        self._observed()
        return state

    def begin_burst(self) -> None:
        """Mark the start of a teacher decision: the commands that follow, up to the next wait, share a burst id."""
        self._burst += 1
        self._burst_open = True

    def _act(self, request: dict | None) -> tuple[bool, CityState]:
        if not self.gate or self.state is None or self.done:
            return self._step(request)  # GameSession raises before reset and after the game ends
        draw = request is not None and request["command"] == "draw"
        if draw and self._noop(request):
            return self._skip()
        if self.state.offers and (request is None or request["command"] != "upgrade"):
            if not self._burst_open:
                self.begin_burst()
            self.forced_offers += 1
            self._step({"command": "upgrade", "choice": teacher_offer_choice(self.state, self.memory, self.policy)})
            if self.done:
                return False, self.state  # the game ended on the offer's step; the command is never sent
            if draw and self._noop(request):
                return self._skip()
        if request is not None and not self._legal(request):
            if draw and self._reverse_duplicate(request) and self._legal(_reversed(request)):
                self.reversed_draws += 1
                request = _reversed(request)
            else:
                self.mask_violations += 1
        return self._step(request)

    def _skip(self) -> tuple[bool, CityState]:
        self.skipped_noops += 1
        return True, self.state

    def _noop(self, request: dict) -> bool:
        """True when may_change proves the draw changes nothing (strokes outside the action index, e.g. longer
        than MAXLEN, are never no-ops)."""
        i = _index(request)
        return i is not None and not self._mask("may_change")[i]

    def _legal(self, request: dict) -> bool:
        """True when legal_mask(frame, "B") allows the command (never for one outside the action index)."""
        i = _index(request)
        return i is not None and bool(self._mask("legal")[i])

    def _reverse_duplicate(self, request: dict) -> bool:
        """True when draw_mask drops the draw by reverse-duplicate removal alone (strokeq.mask.reverse_duplicates)."""
        i = _index(request)
        return i is not None and bool(self._mask("reverse_duplicates")[i])

    def _mask(self, name: str) -> np.ndarray:
        """The current frame's flat may_change, reverse_duplicates or legal_mask, computed once per frame."""
        if name not in self._masks:
            compute = {"may_change": lambda f: may_change(f).ravel(),
                       "reverse_duplicates": lambda f: reverse_duplicates(f).ravel(),
                       "legal": lambda f: legal_mask(f, "B")}[name]
            self._masks[name] = compute(self.frame)
        return self._masks[name]

    def _step(self, request: dict | None) -> tuple[bool, CityState]:
        """One primitive step through GameSession._act, recorded."""
        frame, before = self._frame, self.state
        accepted, state = super()._act(request)
        self.frames.append(frame)
        self.requests.append(request)
        self.accepted.append(accepted)
        if request is None:
            self.bursts.append(-1)
            self._burst_open = False
        else:
            self.bursts.append(self._burst)
        for s in SETTINGS:
            self.interrupts[s].append(interrupted(before, state, s))
        self._observed()
        return accepted, state

    def _observed(self) -> None:
        """Feed the new observation to the demand averager, pack its frame and add its per-second row."""
        self._averager.observe(self.raw)
        self._frame = pack_frame(self.raw, self._averager.averages())
        self._masks = {}
        self._times.append(float(self.state.time))
        self._trips.append(int(self.state.trips))
        self._crowd.append({s.id: float(s.overcrowded_for) for s in self.state.shops()})

    def per_second(self) -> dict[str, np.ndarray]:
        shop_ids: list[int] = []
        for row in self._crowd:
            shop_ids += [i for i in row if i not in shop_ids]
        crowd = np.full((len(self._crowd), len(shop_ids)), np.nan, dtype=np.float32)
        for r, row in enumerate(self._crowd):
            for c, i in enumerate(shop_ids):
                if i in row:
                    crowd[r, c] = row[i]
        return {"time": np.asarray(self._times, dtype=np.float64), "trips": np.asarray(self._trips, dtype=np.int32),
                "shop_ids": np.asarray(shop_ids, dtype=np.int32), "overcrowded": crowd}


def play_teacher_game(host: Host, seed: int, policy, teacher: str = "normal", eps: float = 0.0,
                      cap_s: float = 3600.0, gate: bool = True) -> TeacherGame:
    """agent.play_game's loop (reset, EventTracker, decide or wait) on a RecordingSession, gated by default (R9)."""
    if teacher != "normal" or eps != 0.0:
        raise NotImplementedError(f"teacher={teacher!r} with eps={eps} is not implemented yet (Task 7)")
    session = RecordingSession(host, seed, cap_s=cap_s, policy=policy, gate=gate)
    session.reset()
    tracker = EventTracker(kinds=places(policy))
    acts = getattr(policy, "acts", True)
    while not session.done:
        if acts and tracker.should_decide(session.state):
            session.begin_burst()
            decide(session, policy)
        else:
            session.wait()

    state = session.state
    failed_shop = None
    if session.terminated:
        shops = state.shops()
        if shops:
            failed_shop = max(shops, key=lambda s: (s.overcrowded_for, -s.id)).id
    return TeacherGame(
        frames=session.frames, requests=session.requests, accepted=session.accepted,
        interrupts=session.interrupts, bursts=session.bursts, per_second=session.per_second(),
        trips=state.trips, seconds=state.time, terminated=session.terminated, failed_shop=failed_shop,
        recording=(session.recorder.recording(session.raw, "evolved-rules:" + policy.name)
                   if session.recorder is not None else None),
        gate=gate, skipped_noops=session.skipped_noops, forced_offers=session.forced_offers,
        reversed_draws=session.reversed_draws, mask_violations=session.mask_violations, simulator_version=getattr(host, "simulator_version", None))
