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

teacher_label is the dry-run labeller: the first primitive step the gated teacher would send if it decided in a
given state, computed without sending anything. MarkovTeacher plays a game by sending teacher_label at every
primitive step. PerturbingSession replaces the move of a teacher decision, with probability eps, by a random legal
move (ruling R18: once per decision, not per primitive step) and records the teacher's intended move next to the
move it sent.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from evolved_rules.agent import MAX_ROUTES_PER_DECISION, EventTracker, _finite_or, decide, places
from evolved_rules.candidates import (coverage_targets, crossings, house_reaches, road_cost, route_candidates,
                                      unserved_targets)
from evolved_rules.executor import _linked, stroke_cells
from evolved_rules.features import GameMemory, candidate_features, global_features, offer_features
from evolved_rules.host import Host
from evolved_rules.session import GameSession
from evolved_rules.state import CityState
from strokeq.actions import (GLOBALS, MAXLEN, N_DRAW, OFF_GLOBAL, Action, H, W, decode, encode, from_request,
                             split_long, to_request)
from strokeq.frames import Frame, ShopDemandAverager, TripWindow, pack_frame
from strokeq.interrupts import WAIT_MENU, interrupted
from strokeq.mask import NONE, _Map, legal_mask, may_change, reverse_duplicates

SETTINGS = tuple(WAIT_MENU)  # ("B", "A")
WAIT_1 = OFF_GLOBAL + GLOBALS.index("WAIT_1")
UPGRADES = tuple(OFF_GLOBAL + i for i, name in enumerate(GLOBALS) if name.startswith("UPGRADE_"))
# PerturbingSession's random move, by share: a legal draw starting on a road or access cell, a legal draw from any
# playable cell, or a single wait.
PERTURB_PARTS = ((0.5, "road_draw"), (0.2, "any_draw"), (0.3, "wait"))
# The perturbation scheme id every eps game file records (meta and config.json, ruling R17); train_bc refuses eps
# files without it. Change the id with any change to PerturbingSession's rule.
PERTURB_SCHEME = "per-decision-v1"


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


class FrameMasks:
    """One frame's flat may_change, reverse_duplicates and legal_mask(frame, "B"), each computed on first use, and
    the gate's verdicts on a command in that frame."""

    def __init__(self, frame: Frame):
        self.frame = frame
        self._cache: dict[str, np.ndarray] = {}

    def get(self, name: str) -> np.ndarray:
        if name not in self._cache:
            compute = {"may_change": lambda f: may_change(f).ravel(),
                       "reverse_duplicates": lambda f: reverse_duplicates(f).ravel(),
                       "legal": lambda f: legal_mask(f, "B")}[name]
            self._cache[name] = compute(self.frame)
        return self._cache[name]

    def noop(self, request: dict) -> bool:
        """True when may_change proves the draw changes nothing (strokes outside the action index, e.g. longer
        than MAXLEN, are never no-ops)."""
        i = _index(request)
        return i is not None and not self.get("may_change")[i]

    def legal(self, request: dict) -> bool:
        """True when legal_mask(frame, "B") allows the command (never for one outside the action index)."""
        i = _index(request)
        return i is not None and bool(self.get("legal")[i])

    def reverse_duplicate(self, request: dict) -> bool:
        """True when draw_mask drops the draw by reverse-duplicate removal alone (strokeq.mask.reverse_duplicates)."""
        i = _index(request)
        return i is not None and bool(self.get("reverse_duplicates")[i])

    def canonical(self, request: dict) -> tuple[dict, str | None]:
        """The command the gate sends for request, and why it differs: a legal command is sent as it is (None); a
        reverse-duplicate draw whose reverse is legal is sent reversed ("reversed", rule (c), ruling R10); any
        other masked command is sent as it is ("violation", rule (d))."""
        if self.legal(request):
            return request, None
        if request["command"] == "draw" and self.reverse_duplicate(request) and self.legal(_reversed(request)):
            return _reversed(request), "reversed"
        return request, "violation"


def _refuse_unlabelled(policy) -> None:
    if any(places(policy)) or getattr(policy, "removes", False):
        raise ValueError(f"teacher_label: policy {getattr(policy, 'name', policy)!r} places or removes, and "
                         "teacher_label labels only offers and routes")


def teacher_label(state: CityState, memory: GameMemory, policy, frame: Frame, *,
                  masks: FrameMasks | None = None) -> int:
    """The action index of the first primitive step the gated teacher (ruling R9) sends when it decides in this
    state, computed without sending anything; frame is the state's frame and masks, if given, its FrameMasks.

    With an offer pending: UPGRADE_i of teacher_offer_choice. Otherwise agent._build_routes is replayed on the
    unchanged state, with its targets, candidates, priority, hold, ties, stock checks, failure exclusions and route
    limit: the first stroke of the best candidate that may_change says changes the network is the label (a no-op
    stroke is skipped as the gate skips it, and the route goes on when its cells are already linked); a candidate
    that sends nothing excludes its house (or house-shop pairs) and the next best candidate that clears hold is
    tried. A reverse-duplicate stroke is returned as its reverse, as the gate sends it (ruling R10), and a stroke
    longer than MAXLEN as its first split_long piece that changes the network (a no-op piece would be skipped by
    the gate, and the Markov teacher would resend it forever). WAIT_1 when nothing is sent. Policies that place or remove
    are refused (their decisions go on after the routes)."""
    _refuse_unlabelled(policy)
    if state.offers:
        return encode(Action("upgrade", choice=teacher_offer_choice(state, memory, policy)))
    if not getattr(policy, "acts", True):
        return WAIT_1
    masks = masks if masks is not None else FrameMasks(frame)
    request = _first_route_stroke(state, memory, policy, masks)
    if request is None:
        return WAIT_1
    return _index(masks.canonical(request)[0])


def _changing_piece(request: dict, masks) -> dict | None:
    """The part of a draw request the label stands for: the request itself when it is in the action index and
    may_change says it changes the network; for a stroke longer than MAXLEN, its first split_long piece that
    changes the network; None when nothing changes."""
    if _index(request) is not None:
        return None if masks.noop(request) else request
    return next((piece for piece in split_long(request) if not masks.noop(piece)), None)


def _first_route_stroke(state: CityState, memory: GameMemory, policy, masks: FrameMasks) -> dict | None:
    """agent._build_routes on a state that no stroke changes until the first one may_change passes: that stroke's
    request, or None when the decision would send no stroke. The state stays the same throughout, so targets,
    candidates and their priorities are computed once and re-filtered by the exclusions."""
    coverage = bool(getattr(policy, "coverage", False))
    clean = bool(getattr(policy, "clean_routes", False))
    merge = bool(getattr(policy, "wants_globals", False))
    g = global_features(state, memory) if merge else {}
    targets = coverage_targets(state) if coverage else unserved_targets(state)
    scored: dict[tuple, list] = {}  # (house id, target shop ids) -> [(priority, candidate)], in candidate order
    excluded: set[int] = set()
    excluded_pairs: set[tuple[int, int]] = set()
    inventory = state.inventory
    bridge_stock = inventory[1] if len(inventory) > 1 else 0
    for _ in range(MAX_ROUTES_PER_DECISION):
        best = None
        for house, shops in targets:
            if coverage:
                shops = tuple(s for s in shops if (house.id, s.id) not in excluded_pairs)
                if not shops:
                    continue
            elif house.id in excluded:
                continue
            key = (house.id, tuple(s.id for s in shops))
            if key not in scored:
                cands = (route_candidates(state, house, shops, clean=True) if clean
                         else route_candidates(state, house, shops))
                scored[key] = [(float(policy.priority({**candidate_features(state, c, memory), **g})), c)
                               for c in cands]
            for p, cand in scored[key]:
                if math.isfinite(p) and (best is None or p > best[0]):
                    best = (p, cand, shops)
        if best is None:
            return None
        hold = float(policy.hold(g if merge else global_features(state, memory)))
        if not math.isfinite(hold) or best[0] < hold:
            return None
        _, cand, shops = best
        for stroke in cand.strokes:  # executor.execute_route, with the gate skipping no-op strokes
            cells = stroke_cells(stroke)
            if road_cost(state, cells) > inventory[0] or crossings(state, cells) > bridge_stock:
                break
            request = _changing_piece(stroke.request(), masks)
            if request is not None:
                return request
            if not all(_linked(state, a, b) for a, b in zip(cells, cells[1:])):
                break
        # The candidate sent nothing. _build_routes excludes a failed target and re-plans; a target it does not
        # exclude is re-planned the same way on the same state up to the route limit, which sends nothing.
        if coverage:
            if house_reaches(state, cand.house_id, shops):
                return None
            excluded_pairs.update((cand.house_id, s.id) for s in shops)
            continue
        house = next(b for b in state.buildings if b.id == cand.house_id)
        if state.house_connected(house) and any(state.shop_served(s) for s in shops):
            return None
        excluded.add(cand.house_id)
    return None


@dataclass
class TeacherGame:
    """One recorded teacher game. Step j is the j-th primitive 20-tick step: frames[j] is the frame before it,
    requests[j] the command sent (None for a wait), intended[j] the teacher's own move for that step (requests[j]
    unless a PerturbingSession replaced it; BC targets use intended), accepted[j] the host's verdict on the sent
    command (True for waits), interrupts[s][j] whether strokeq.interrupts.interrupted fires after it in wait
    setting s (ruling R5), and bursts[j] the teacher decision that intended it, -1 when the teacher intended a
    wait. per_second holds one row per observation (row 0 the reset, row j + 1 after step j): time, trips, and
    overcrowded_for of every shop (columns shop_ids, in order of first appearance; NaN before a shop exists)."""
    frames: list[Frame]
    requests: list[dict | None]
    intended: list[dict | None]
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
    perturb: dict | None = None  # PerturbingSession's scheme and counters (eps games only)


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
        self.intended: list[dict | None] = []
        self.accepted: list[bool] = []
        self.interrupts: dict[str, list[bool]] = {s: [] for s in SETTINGS}
        self.bursts: list[int] = []
        self.skipped_noops = self.forced_offers = self.reversed_draws = self.mask_violations = 0
        self._burst = -1
        self._burst_open = False
        self._averager = ShopDemandAverager()
        self._trip_window = TripWindow()
        self._frame: Frame | None = None
        self._masks: FrameMasks | None = None  # of _frame
        self._times: list[float] = []
        self._trips: list[int] = []
        self._crowd: list[dict[int, float]] = []

    @property
    def frame(self) -> Frame:
        """The frame of the current observation."""
        if self._frame is None:
            raise RuntimeError("call reset() first")
        return self._frame

    @property
    def masks(self) -> FrameMasks:
        """The current frame's FrameMasks (shared with teacher_label, so no mask is computed twice)."""
        if self._masks is None:
            raise RuntimeError("call reset() first")
        return self._masks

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
        if draw and self.masks.noop(request):
            return self._skip()
        if self.state.offers and (request is None or request["command"] != "upgrade"):
            if not self._burst_open:
                self.begin_burst()
            self.forced_offers += 1
            self._step({"command": "upgrade", "choice": teacher_offer_choice(self.state, self.memory, self.policy)})
            if self.done:
                return False, self.state  # the game ended on the offer's step; the command is never sent
            if draw and self.masks.noop(request):
                return self._skip()
        if request is not None:
            request, why = self.masks.canonical(request)
            if why == "reversed":
                self.reversed_draws += 1
            elif why == "violation":
                self.mask_violations += 1
        return self._step(request)

    def _skip(self) -> tuple[bool, CityState]:
        self.skipped_noops += 1
        return True, self.state

    def _replace(self, request: dict | None) -> dict | None:
        """The move actually sent for the teacher's move request (PerturbingSession overrides this)."""
        return request

    def _step(self, request: dict | None) -> tuple[bool, CityState]:
        """One primitive step through GameSession._act, recorded: request is the teacher's move, _replace(request)
        the move sent."""
        frame, before = self._frame, self.state
        sent = self._replace(request)
        accepted, state = super()._act(sent)
        self.frames.append(frame)
        self.requests.append(sent)
        self.intended.append(request)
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
        """Feed the new observation to the demand averager and the trip window, pack its frame and add its
        per-second row."""
        self._averager.observe(self.raw)
        self._trip_window.observe(self.raw)
        self._frame = pack_frame(self.raw, self._averager.averages(), self._trip_window.count())
        self._masks = FrameMasks(self._frame)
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


class PerturbingSession(RecordingSession):
    """A RecordingSession that, with probability eps per teacher decision (ruling R18; rng default_rng([seed, 7]),
    restarted on every reset), sends a random legal move instead of the teacher's. A decision is each command step
    and the first step of each run of intended waits: epsilon is rolled there only, so a wait run is perturbed at
    most once and the steps after its first are sent as the teacher waits them.

    The random move is chosen by PERTURB_PARTS: 50% a draw starting on a road or access cell, 20% a draw from any
    playable cell, 30% a single wait, each legal under legal_mask(frame, "B"). A draw is never the teacher's own
    move. The wait share is a single wait (WAIT_1): on a teacher command it replaces the command; on a teacher wait
    it is the teacher's own move, so that share sends the wait unchanged (the teacher re-decides every primitive
    step, so no other single-step wait exists). A part with no legal move gives its share to the others; with an
    offer pending (only upgrades are legal) it is another offer, and with nothing else legal the teacher's move is
    sent. Both moves are recorded (requests and intended). Gate rules (a)-(d) apply to the teacher's move before the
    replacement, so a skipped no-op draw is no step, no decision and is never replaced.

    Counters (game meta, with perturb_scheme): perturb_rolls (decisions epsilon was rolled on), perturb_fired (rolls
    under eps), perturb_parts (fired rolls per part), perturbed_steps (steps whose sent move differs from the
    intended one) and perturb_draws (of those, the ones that sent a draw)."""

    def __init__(self, host: Host, seed: int, cap_s: float = 3600.0, record: bool = True, *, policy=None,
                 gate: bool = False, eps: float):
        if not 0.0 <= eps <= 1.0:
            raise ValueError(f"PerturbingSession: eps {eps} is not in [0, 1]")
        self.eps = eps
        super().__init__(host, seed, cap_s, record, policy=policy, gate=gate)

    def _start_recording(self) -> None:
        super()._start_recording()
        self.rng = np.random.default_rng([self.seed, 7])
        self._after_wait = False  # the previous recorded step's intended move was a wait
        self.perturb_rolls = self.perturb_fired = self.perturbed_steps = self.perturb_draws = 0
        self.perturb_parts = {name: 0 for _, name in PERTURB_PARTS} | {"upgrade": 0, "none": 0}

    def perturb_meta(self) -> dict:
        return {"perturb_scheme": PERTURB_SCHEME, "perturb_rolls": self.perturb_rolls,
                "perturb_fired": self.perturb_fired, "perturb_parts": dict(self.perturb_parts),
                "perturbed_steps": self.perturbed_steps, "perturb_draws": self.perturb_draws}

    def _replace(self, request: dict | None) -> dict | None:
        wait = request is None
        decision = not (wait and self._after_wait)
        self._after_wait = wait
        if not decision:
            return request
        self.perturb_rolls += 1
        if self.rng.random() >= self.eps:
            return request
        self.perturb_fired += 1
        sent, part = self._random_move(request)
        self.perturb_parts[part] += 1
        if sent != request:
            self.perturbed_steps += 1
            self.perturb_draws += sent is not None and sent["command"] == "draw"
        return sent

    def _random_move(self, request: dict | None) -> tuple[dict | None, str]:
        """The random move for a fired decision and the PERTURB_PARTS part it came from ("upgrade" with an offer
        pending, "none" when nothing else is legal and the teacher's move is sent)."""
        legal = self.masks.get("legal").copy()
        if request is not None:
            own = _index(request)
            if own is not None:
                legal[own] = False
        draws = legal[:N_DRAW].reshape(H, W, 8, MAXLEN)
        m = _Map(self._frame)
        on_road = (m.infra != NONE) | m.access
        moves = {"road_draw": np.flatnonzero(draws & on_road[:, :, None, None]),
                 "any_draw": np.flatnonzero(draws),
                 "wait": np.flatnonzero(legal[[WAIT_1]]) + WAIT_1}
        parts = [(share, name) for share, name in PERTURB_PARTS if len(moves[name])]
        if not parts:
            moves["upgrade"] = np.asarray([i for i in UPGRADES if legal[i]], dtype=np.int64)
            if not len(moves["upgrade"]):
                return request, "none"
            parts = [(1.0, "upgrade")]
        shares = np.asarray([share for share, _ in parts])
        name = parts[int(self.rng.choice(len(parts), p=shares / shares.sum()))][1]
        return to_request(decode(int(self.rng.choice(moves[name])))), name


class MarkovTeacher:
    """The Markov teacher: at every primitive step it sends teacher_label of the current state (WAIT_1 is one
    wait). Consecutive commands share a burst, as the commands of one agent.decide call do."""

    def __init__(self, policy):
        _refuse_unlabelled(policy)
        self.policy = policy

    def play(self, session: RecordingSession) -> None:
        """Play the reset session to its end."""
        while not session.done:
            i = teacher_label(session.state, session.memory, self.policy, session.frame, masks=session.masks)
            if i == WAIT_1:
                session.wait()
                continue
            if not session._burst_open:
                session.begin_burst()
            session.command(to_request(decode(i)))


def play_teacher_game(host: Host, seed: int, policy, teacher: str = "normal", eps: float = 0.0,
                      cap_s: float = 3600.0, gate: bool = True) -> TeacherGame:
    """One recorded teacher game, gated by default (R9), on a PerturbingSession when eps != 0. teacher "normal" runs
    agent.play_game's loop (reset, EventTracker, decide or wait); "markov" runs MarkovTeacher."""
    if teacher not in ("normal", "markov"):
        raise ValueError(f"teacher {teacher!r} is not 'normal' or 'markov'")
    if eps != 0.0:
        session = PerturbingSession(host, seed, cap_s=cap_s, policy=policy, gate=gate, eps=eps)
    else:
        session = RecordingSession(host, seed, cap_s=cap_s, policy=policy, gate=gate)
    session.reset()
    if teacher == "markov":
        MarkovTeacher(policy).play(session)
    else:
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
        frames=session.frames, requests=session.requests, intended=session.intended, accepted=session.accepted,
        interrupts=session.interrupts, bursts=session.bursts, per_second=session.per_second(),
        trips=state.trips, seconds=state.time, terminated=session.terminated, failed_shop=failed_shop,
        recording=(session.recorder.recording(session.raw, "evolved-rules:" + policy.name)
                   if session.recorder is not None else None),
        gate=gate, skipped_noops=session.skipped_noops, forced_offers=session.forced_offers,
        reversed_draws=session.reversed_draws, mask_violations=session.mask_violations,
        simulator_version=getattr(host, "simulator_version", None),
        perturb=session.perturb_meta() if isinstance(session, PerturbingSession) else None)
