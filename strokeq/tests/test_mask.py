"""Legality mask: exact DrawMayChange port checked against the host, teacher recall, random-probe precision,
offer and wait rules, speed."""
import dataclasses
import statistics
import time
import warnings

import numpy as np
import pytest

from evolved_rules.agent import EventTracker, decide, places
from evolved_rules.candidates import crossings, road_cost
from evolved_rules.session import GameSession
from evolved_rules.state import DIRS, parse_observation
from strokeq.actions import (GLOBALS, MAXLEN, N_ACTIONS, N_DRAW, OFF_GLOBAL, OFF_LIGHT, Action, decode, encode,
                             from_request, to_request)
from strokeq.frames import B_COLS, G_COLS, H, MAX_ENTRANCES, W, Frame, pack_frame
from strokeq.mask import draw_cost, draw_mask, legal_mask, may_change, reverse_duplicates

TEACHER = "tree:evolved_rules/seeds/gp7/cma1_3tree.txt"
ORACLE_SEEDS = range(60500, 60505)
RECALL_SEEDS = range(60505, 60510)
PROBE_SEEDS = range(60510, 60513)
CHECKPOINTS_S = (1.0, 300.0, 900.0)
N_RANDOM_STARTS = 40
SPEED_FROM_S, SPEED_EVERY_S = 300.0, 50.0
PROBE_EVERY = 5
G = {name: i for i, name in enumerate(G_COLS)}
UPGRADES = [OFF_GLOBAL + GLOBALS.index(f"UPGRADE_{i}") for i in range(2)]
WAITS = {name: OFF_GLOBAL + GLOBALS.index(name) for name in GLOBALS if name.startswith("WAIT_")}


@pytest.fixture(scope="module")
def teacher():
    from evolved_rules.evaluate import make_policy
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # cma warns that matplotlib is missing
        return make_policy(TEACHER)


def _frame(session: GameSession) -> Frame:
    return pack_frame(session.raw, {}, 0)  # the mask reads no demand average or trip count


def _no_offers(frame: Frame) -> Frame:
    """The frame with its pending offers hidden, so the draw and point parts of the mask can be read."""
    glob = frame.glob.copy()
    glob[G["n_offers"]] = 0
    return dataclasses.replace(frame, glob=glob)


def _reverse(a: Action) -> Action:
    ex, ey = a.end_cell()
    return Action("draw", x=ex, y=ey, d=(a.d + 4) % 8, length=a.length)


def _play_teacher(session: GameSession, policy, on_turn=None, stop=None) -> None:
    """The evolved_rules.agent.play_game loop (decide on tracker events, wait otherwise) until the game ends or
    stop(session) is true. on_turn(session) runs before every turn; it returns True when it took the turn itself."""
    tracker = EventTracker(kinds=places(policy))
    while not session.done and not (stop is not None and stop(session)):
        if on_turn is not None and on_turn(session):
            continue
        if tracker.should_decide(session.state):
            decide(session, policy)
        else:
            session.wait()


def _start_cells(frame: Frame, rng: np.random.Generator) -> list[tuple[int, int]]:
    """Every access cell, plus N_RANDOM_STARTS random playable cells that are not access cells."""
    access = []
    for row in frame.buildings:
        for i in range(MAX_ENTRANCES):
            x, y = int(row[B_COLS.index(f"e{i}_x")]), int(row[B_COLS.index(f"e{i}_y")])
            if x >= 0 and (x, y) not in access:
                access.append((x, y))
    x0, y0, x1, y1 = (int(frame.glob[G[k]]) for k in ("x_min", "y_min", "x_max", "y_max"))
    others = [(x, y) for y in range(y0, y1) for x in range(x0, x1) if (x, y) not in access]
    picks = rng.choice(len(others), size=min(N_RANDOM_STARTS, len(others)), replace=False)
    return access + [others[i] for i in picks]


@pytest.fixture(scope="module")
def oracle_runs(host, teacher):
    """Teacher games on seeds 60500-60504 to 900 s. At each checkpoint: the frame, the raw observation and the
    host's drawchoices rows for the start cells (a checkpoint is the first turn at or after its time; the teacher's
first decision takes several steps, so the first one lands a few seconds in); from 300 s on, a frame every ~50 s
for the speed test."""
    rng = np.random.default_rng(0)
    checks, speed_frames = [], []
    for seed in ORACLE_SEEDS:
        session = GameSession(host, seed, record=False)
        session.reset()
        pending = list(CHECKPOINTS_S)
        next_speed = [SPEED_FROM_S]

        def on_turn(s: GameSession) -> bool:
            if pending and s.state.time >= pending[0]:
                pending.pop(0)
                frame = _frame(s)
                rows = {}
                for x, y in _start_cells(frame, rng):
                    reply = host.call(command="drawchoices", x=x, y=y)
                    rows[(x, y)] = np.asarray(reply["possibleChanges"], dtype=bool).reshape(H, W)
                checks.append((seed, s.state.time, frame, s.raw, rows))
            if s.state.time >= next_speed[0]:
                speed_frames.append(_frame(s))
                next_speed[0] = s.state.time + SPEED_EVERY_S
            return False

        _play_teacher(session, teacher, on_turn, stop=lambda s: not pending)
    return checks, speed_frames


def test_may_change_matches_host_drawchoices(oracle_runs):
    checks, _ = oracle_runs
    assert len(checks) == len(ORACLE_SEEDS) * len(CHECKPOINTS_S)
    compared, mismatches = 0, []
    for seed, t, frame, _, rows in checks:
        mc = may_change(frame)
        assert mc.shape == (H, W, 8, MAXLEN) and mc.dtype == bool
        for (x, y), host_row in rows.items():
            for d, (dx, dy) in enumerate(DIRS):
                for length in range(1, MAXLEN + 1):
                    ex, ey = x + dx * length, y + dy * length
                    expected = bool(host_row[ey, ex]) if 0 <= ex < W and 0 <= ey < H else False
                    compared += 1
                    if bool(mc[y, x, d, length - 1]) != expected:
                        mismatches.append((seed, t, (x, y), d, length, expected))
    assert compared > 0
    if mismatches:
        seed, t, start, d, length, expected = mismatches[0]
        pytest.fail(f"{len(mismatches)} of {compared} strokes differ; first: seed {seed} t={t:.0f}s start {start} "
                    f"direction {d} {DIRS[d]} length {length}: host {expected}, may_change {not expected}")


def test_draw_cost_matches_candidates(oracle_runs):
    checks, _ = oracle_runs
    rng = np.random.default_rng(1)
    for seed, t, frame, raw, _ in checks:
        state = parse_observation(raw)
        roads, bridges = draw_cost(frame)
        assert roads.shape == bridges.shape == (H, W, 8, MAXLEN)
        mc = may_change(frame)
        legal = np.flatnonzero(mc)
        sample = np.concatenate([rng.choice(legal, size=min(300, len(legal)), replace=False),
                                 rng.integers(0, N_DRAW, 300)])
        for i in sample:
            a = decode(int(i))
            ex, ey = a.end_cell()
            if not (0 <= ex < W and 0 <= ey < H):
                continue
            cells = [(a.x + DIRS[a.d][0] * k, a.y + DIRS[a.d][1] * k) for k in range(a.length + 1)]
            got = (int(roads[a.y, a.x, a.d, a.length - 1]), int(bridges[a.y, a.x, a.d, a.length - 1]))
            assert got == (road_cost(state, cells), crossings(state, cells)), (seed, t, a)


class _ReplyHost:
    """Wraps the host for a GameSession and keeps the last command reply (message) and whether that command moved
    the host's networkVersion (TrafficWorld.Changed: a tile, link or driveway changed)."""

    def __init__(self, host):
        self._host = host
        self._version = None
        self.reply: dict | None = None
        self.changed = False

    def reset(self, *args, **kwargs):
        reply = self._host.reset(*args, **kwargs)
        self._version = reply["networkVersion"]
        return reply

    def call(self, **request):
        reply = self._host.call(**request)
        if request["command"] != "step":
            self.reply, self.changed = reply, reply["networkVersion"] != self._version
        self._version = reply["networkVersion"]
        return reply


class _CheckedSession(GameSession):
    """A GameSession that logs, for every command, the frame before it, whether the host accepted it and whether
    it changed the network."""

    def __init__(self, host, seed):
        self.replies = _ReplyHost(host)
        super().__init__(self.replies, seed, record=False)
        self.log: list[tuple[Frame, dict, bool, bool]] = []

    def command(self, request):
        frame = _frame(self)
        accepted, state = super().command(request)
        self.log.append((frame, request, accepted, self.replies.changed))
        return accepted, state


def test_teacher_draws_are_legal(host, teacher):
    """Every teacher command that changed the network is legal in the state before it. Accepted draws that change
    nothing (strokes along road that is already linked: DrawRoad accepts them, DrawMayChange proves them no-ops)
    have no legal action and are only counted."""
    n_changed = n_noop = n_with_offer = 0
    illegal = []
    for seed in RECALL_SEEDS:
        session = _CheckedSession(host, seed)
        session.reset()
        _play_teacher(session, teacher)
        for frame, request, accepted, changed in session.log:
            a = from_request(request)
            if a.kind == "draw" and accepted and not changed:
                n_noop += 1
            if not changed:
                continue
            offers = int(frame.glob[G["n_offers"]])
            if a.kind == "upgrade":
                ok = bool(legal_mask(frame)[encode(a)])
            else:
                # The teacher keeps drawing when a weekly offer arrives mid-decision; the draw and point parts of
                # the mask are read without the offer rule (its count is reported below).
                mask = legal_mask(_no_offers(frame) if offers else frame)
                n_with_offer += offers > 0 and a.kind == "draw"
                ok = bool(mask[encode(a)]) or (a.kind == "draw" and bool(mask[encode(_reverse(a))]))
            n_changed += a.kind == "draw"
            if not ok:
                illegal.append((seed, float(frame.glob[G["time"]]), request, accepted))
    print(f"\nteacher recall: {n_changed} draws changed the network ({n_with_offer} with an offer pending), "
          f"{len(illegal)} masked; {n_noop} accepted draws changed nothing")
    assert n_changed > 0
    assert not illegal, f"{len(illegal)} network-changing teacher actions are masked; first: {illegal[0]}"


class _ProbeSession(_CheckedSession):
    """A _CheckedSession that sends a uniformly random legal draw before the teacher's step whenever PROBE_EVERY
    steps have passed since the last probe, so every PROBE_EVERY-th step is a probe and the teacher moves
    otherwise, also in the middle of a multi-step teacher decision.

    A step is one 20-tick primitive step, a command or a wait; GameSession.commands counts both (session.py
    _act). A due probe waits only while no draw is legal (an offer is pending). If a probe ends the game, the
    teacher's step is dropped, as the teacher would see a finished game at its next check.
    """

    def __init__(self, host, seed, rng: np.random.Generator):
        super().__init__(host, seed)
        self.rng = rng
        self.last_probe = -PROBE_EVERY
        self.gaps: list[int] = []
        self.probes: list[tuple] = []  # (time, probe, accepted, changed, roads, bridges, stock, host message)

    def _probe_if_due(self) -> None:
        if self.done or self.commands - self.last_probe < PROBE_EVERY:
            return
        frame = _frame(self)
        draws = np.flatnonzero(legal_mask(frame)[:N_DRAW])
        if len(draws) == 0:
            return
        if self.last_probe >= 0:
            self.gaps.append(self.commands - self.last_probe)
        self.last_probe = self.commands
        a = decode(int(self.rng.choice(draws)))
        accepted, _ = super().command(to_request(a))
        roads, bridges = draw_cost(frame)
        self.probes.append((float(frame.glob[G["time"]]), a, accepted, self.replies.changed,
                            int(roads[a.y, a.x, a.d, a.length - 1]), int(bridges[a.y, a.x, a.d, a.length - 1]),
                            tuple(int(v) for v in frame.glob[G["inv0"]:G["inv0"] + 2]), self.replies.reply["message"]))

    def command(self, request):
        self._probe_if_due()
        if self.done:
            return False, self.state
        return super().command(request)

    def wait(self):
        self._probe_if_due()
        if self.done:
            return self.state
        return super().wait()


def test_probe_precision(host, teacher):
    """Uniformly random legal draws, every PROBE_EVERY-th step (_ProbeSession), are accepted by the host."""
    rng = np.random.default_rng(2)
    sessions = []
    for seed in PROBE_SEEDS:
        session = _ProbeSession(host, seed, rng)
        session.reset()
        _play_teacher(session, teacher)
        sessions.append(session)
    probes = [(s.seed, *p) for s in sessions for p in s.probes]
    rejected = [p for p in probes if not p[3]]
    noop = sum(p[3] and not p[4] for p in probes)
    at_limit = sum(0 < p[5] == p[7][0] for p in probes)  # the probe's road cost is the whole road stock
    gaps = [g for s in sessions for g in s.gaps]
    steps = sum(s.commands for s in sessions)
    precision = 1 - len(rejected) / len(probes)
    on_time = sum(g == PROBE_EVERY for g in gaps)
    print(f"\nprobe precision: {len(probes) - len(rejected)}/{len(probes)} accepted ({precision:.4f}); "
          f"{noop} accepted probes changed nothing; {steps} steps, {on_time}/{len(gaps)} probe gaps exactly "
          f"{PROBE_EVERY} steps (longest {max(gaps)}); {at_limit} probes spent the whole road stock")
    for r in rejected:
        print("  rejected: seed {} t={:.0f}s {} accepted {} changed {} roads {} bridges {} stock {}: {}".format(*r))
    # Cadence: never early, late only while an offer is pending.
    assert min(gaps) == PROBE_EVERY
    assert on_time >= 0.95 * len(gaps)
    assert len(probes) >= 0.95 * steps / PROBE_EVERY
    assert len(probes) >= 200  # mid-decision probes break teacher routes, so the 3 games end sooner (~450 s)
    assert precision >= 0.98


def _synthetic_frame(inventory, offers) -> Frame:
    """An empty 50x30 land map, fully playable, one house at (10, 10) with driveway east, no roads."""
    z = np.zeros((H, W), dtype=np.int16)
    kinds, bcolors = z.copy(), np.full((H, W), -1, dtype=np.int16)
    kinds[10, 10], bcolors[10, 10] = 1, 0
    house = [0, 0, 1, 10, 10, 1, 1, 0, 10, 10, 0] + [-1] * 9 + [0, 0, 6, 0, 0, 0, 0, 0]
    offer_cols = [v for o in offers for v in o] + [-1, 0, 0] * (2 - len(offers))
    glob = [300, 15, 2, 0, 0] + list(inventory) + offer_cols + [len(offers), 0, 0, W, H]
    return Frame(terrain=z.copy(), infra=z.copy(), conn=z.copy(), pending=z.copy(), kinds=kinds, bcolors=bcolors,
                 buildings=np.asarray([house], dtype=np.float32), vehicles=np.zeros((0, 8), dtype=np.float32),
                 signals=np.zeros((0, 2), dtype=np.int16), roundabouts=np.zeros((0, 3), dtype=np.int16),
                 glob=np.asarray(glob, dtype=np.float32))


def test_offer_pending_only_upgrades():
    one = legal_mask(_synthetic_frame([20, 1, 0, 1, 1, 0], [(3, 1, 10)]))
    assert one.shape == (N_ACTIONS,) and one.dtype == bool
    assert np.flatnonzero(one).tolist() == UPGRADES[:1]
    two = legal_mask(_synthetic_frame([20, 1, 0, 1, 1, 0], [(3, 1, 10), (0, 15, 0)]), setting="A")
    assert np.flatnonzero(two).tolist() == UPGRADES
    # Without the offers the same map has draws and waits.
    free = legal_mask(_synthetic_frame([20, 1, 0, 1, 1, 0], []))
    assert free[:N_DRAW].any() and not free[UPGRADES].any()


def test_mask_never_empty():
    frame = _synthetic_frame([0, 0, 0, 0, 0, 0], [])
    for setting, wait30 in (("A", False), ("B", True)):
        mask = legal_mask(frame, setting=setting)
        assert mask.any()
        assert all(mask[WAITS[w]] for w in ("WAIT_1", "WAIT_3", "WAIT_10"))
        assert bool(mask[WAITS["WAIT_30"]]) == wait30
        assert not mask[UPGRADES].any() and not mask[OFF_LIGHT:OFF_GLOBAL].any()
        # No road stock: no stroke that needs a paid link. A link that touches a building is free, so what is
        # left are the 8 one-cell strokes out of the house, the 8 into it, and the 4 two-cell strokes through it
        # (forward direction only: neither end is a house cell, so the reverse is a duplicate).
        drawn = [decode(int(i)) for i in np.flatnonzero(mask[:N_DRAW])]
        through = [a for a in drawn if a.length == 2]
        assert len(drawn) == 20 and len(through) == 4
        assert all((10, 10) in ((a.x, a.y), a.end_cell()) for a in drawn if a.length == 1)
        assert all((a.x + DIRS[a.d][0], a.y + DIRS[a.d][1]) == (10, 10) and a.d < 4 for a in through)
    with pytest.raises(ValueError):
        legal_mask(frame, setting="C")


def test_reverse_duplicates():
    """reverse_duplicates holds exactly the strokes draw_mask drops by reverse-duplicate removal alone: legal before
    reduction, drawn backward, no house end, reverse legal. A stroke the strict rules reject in its own direction
    is not one of them, even when its reverse is legal."""
    frame = _synthetic_frame([0, 0, 0, 0, 0, 0], [])
    dup, legal = reverse_duplicates(frame), draw_mask(frame)
    assert dup.shape == legal.shape and dup.dtype == bool
    # No road stock: the 4 forward two-cell strokes through the house are legal, their 4 reverses are duplicates.
    dropped = sorted(encode(_reverse(decode(int(i)))) for i in np.flatnonzero(legal.ravel())
                     if decode(int(i)).length == 2)
    assert len(dropped) == 4 and np.flatnonzero(dup.ravel()).tolist() == dropped

    # Unbuilt water at (12, 10) next to a road tile at (11, 10), with road and bridge stock.
    frame = _synthetic_frame([20, 1, 0, 0, 0, 0], [])
    frame.terrain[10, 12] = 1
    frame.infra[10, 11] = 1
    dup, legal = reverse_duplicates(frame).ravel(), draw_mask(frame).ravel()
    west = DIRS.index((-1, 0))
    out_of_water = Action("draw", x=12, y=10, d=west, length=1)  # backward; DrawRoad builds no bridge first
    assert may_change(frame).ravel()[encode(out_of_water)]
    assert legal[encode(_reverse(out_of_water))] and not legal[encode(out_of_water)]
    assert not dup[encode(out_of_water)]
    # Every duplicate's reverse is legal, and no duplicate is legal itself.
    assert dup.any() and not (dup & legal).any()
    assert all(legal[encode(_reverse(decode(int(i))))] for i in np.flatnonzero(dup))


@pytest.mark.speed
def test_mask_speed(oracle_runs):
    _, frames = oracle_runs
    assert len(frames) >= 50
    legal_mask(frames[0])  # warm-up
    times = []
    for frame in frames[:50]:
        t0 = time.perf_counter()
        legal_mask(frame)
        times.append(time.perf_counter() - t0)
    median_ms = 1000 * statistics.median(times)
    print(f"\nlegal_mask median {median_ms:.2f} ms over {len(times)} states")
    assert median_ms <= 15.0
