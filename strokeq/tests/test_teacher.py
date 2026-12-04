"""Teacher recording (RecordingSession, the R9 gate, play_teacher_game) and game files."""
import json

import numpy as np
import pytest

from evolved_rules.agent import EventTracker, decide, places, play_game
from evolved_rules.evaluate import make_policy
from evolved_rules.session import GameSession
from evolved_rules.state import DIRS
from strokeq import gamefile
from strokeq.actions import GLOBALS, N_DRAW, OFF_GLOBAL, W, H, Action, decode, encode, from_request, to_request
from strokeq.env import StrokeEnv
from strokeq.frames import G_COLS, frames_equal
from strokeq.gamefile import read_game, write_game
from strokeq.interrupts import WAIT_MENU
from strokeq.mask import draw_cost, legal_mask, may_change, reverse_duplicates
from strokeq.teacher import RecordingSession, play_teacher_game, teacher_offer_choice
from strokeq.tests.helpers import WORKTREE

POLICY = "tree:" + str(WORKTREE / "evolved_rules" / "seeds" / "gp7" / "cma1_3tree.txt")


@pytest.fixture(scope="module")
def teacher():
    return make_policy(POLICY)


def _meta(seed: int) -> dict:
    return {"seed": seed, "policy": POLICY, "kind": "clean"}


@pytest.mark.parametrize("seed", [60520, 60521, 60522])
def test_teacher_game_identical_to_play_game(host, teacher, seed):
    tg = play_teacher_game(host, seed, teacher, gate=False)
    ref = play_game(host, seed, teacher)
    assert tg.trips == ref.trips
    assert tg.seconds == ref.seconds
    assert tg.terminated == ref.terminated
    assert tg.failed_shop == ref.failed_shop
    assert tg.recording["actions"] == ref.recording["actions"]
    n = len(ref.recording["actions"])
    assert len(tg.frames) == len(tg.requests) == len(tg.accepted) == n
    assert [r is None for r in tg.requests] == [a["command"] == "wait" for a in ref.recording["actions"]]
    assert (tg.skipped_noops, tg.forced_offers, tg.reversed_draws, tg.mask_violations) == (0, 0, 0, 0)


class _OfferSpy(GameSession):
    """Checks every upgrade decide() sends against teacher_offer_choice on the state it was chosen from."""

    def __init__(self, *args, policy, **kwargs):
        super().__init__(*args, **kwargs)
        self.policy = policy
        self.pairs: list[tuple[int, int]] = []

    def command(self, request):
        if request["command"] == "upgrade":
            self.pairs.append((request["choice"], teacher_offer_choice(self.state, self.memory, self.policy)))
        return super().command(request)


def test_offer_choice_matches_decide(host, teacher):
    session = _OfferSpy(host, 60526, cap_s=1000.0, record=False, policy=teacher)
    session.reset()
    tracker = EventTracker(kinds=places(teacher))
    while not session.done:
        if tracker.should_decide(session.state):
            decide(session, teacher)
        else:
            session.wait()
    assert len(session.pairs) >= 5
    assert all(sent == helper for sent, helper in session.pairs), session.pairs


def _count_calls(host, monkeypatch) -> list[str]:
    calls: list[str] = []
    real = host.call

    def call(**request):
        calls.append(request["command"])
        return real(**request)

    monkeypatch.setattr(host, "call", call)
    return calls


def _noop_draw(frame) -> dict:
    """A draw request inside the grid that may_change proves changes nothing."""
    for i in np.flatnonzero(~may_change(frame).ravel()):
        a = decode(int(i))
        x, y = a.end_cell()
        if 0 <= x < W and 0 <= y < H:
            return to_request(a)
    raise AssertionError("no in-grid no-op draw")


def _strict_masked_draw(frame) -> Action | None:
    """A draw that the strict rules of the mask reject in its own direction while its reverse is legal: it may
    change the network, it is masked and not a reverse duplicate, and both directions cost the same stock (so the
    stock rule is not why it is masked)."""
    legal, change, dup = legal_mask(frame)[:N_DRAW], may_change(frame).ravel(), reverse_duplicates(frame).ravel()
    roads, bridges = (c.ravel() for c in draw_cost(frame))
    for i in np.flatnonzero(legal).tolist():
        a = decode(i)
        x, y = a.end_cell()
        r = encode(Action("draw", x=x, y=y, d=(a.d + 4) % 8, length=a.length))
        if change[r] and not legal[r] and not dup[r] and roads[r] == roads[i] and bridges[r] == bridges[i]:
            return decode(r)
    return None


def test_gate_rules(host, teacher, monkeypatch):
    session = RecordingSession(host, 60526, policy=teacher, gate=True)
    session.reset()
    calls = _count_calls(host, monkeypatch)
    remove_00 = {"command": "build", "tool": "Remove", "x": 0, "y": 0}

    # (a) a draw that may_change proves changes nothing: no host call, no step, nothing recorded.
    state = session.state
    accepted, after = session.command(_noop_draw(session.frame))
    assert accepted and after is state and calls == [] and session.requests == []
    assert session.skipped_noops == 1

    # (c) a draw masked only as the reverse duplicate of a legal draw is sent reversed.
    legal = legal_mask(session.frame)
    east = DIRS.index((1, 0))
    a = next(a for a in map(decode, np.flatnonzero(legal[:N_DRAW]).tolist())
             if a.d == east and session.frame.kinds[a.y, a.x] == 0
             and session.frame.kinds[a.end_cell()[1], a.end_cell()[0]] == 0)
    forward = to_request(a)
    backward = {"command": "draw", "x": forward["toX"], "y": forward["toY"], "toX": a.x, "toY": a.y}
    assert not legal[encode(from_request(backward))]
    session.command(backward)
    assert calls == ["draw", "step"] and session.requests == [forward]
    assert session.reversed_draws == 1 and session.mask_violations == 0

    # (d) any other masked command is still sent and counted. A draw the strict rules reject in its own direction
    # is sent unchanged even when its reverse is legal (the host's outcome depends on the direction).
    tracker = EventTracker(kinds=places(teacher))
    while (a := _strict_masked_draw(session.frame)) is None:
        assert not session.done and not session.state.offers
        if tracker.should_decide(session.state):
            session.begin_burst()
            decide(session, teacher)
        else:
            session.wait()
    reversed_draws, n = session.reversed_draws, len(session.requests)
    del calls[:]
    session.command(to_request(a))
    assert calls == ["draw", "step"] and session.requests[n:] == [to_request(a)]
    assert session.mask_violations == 1 and session.reversed_draws == reversed_draws
    # And a command that is not a draw: remove on a cell with no road.
    del calls[:]
    assert not legal_mask(session.frame)[encode(from_request(remove_00))]
    session.command(remove_00)
    assert calls == ["build", "step"] and session.mask_violations == 2

    # (b) play the teacher until an offer is pending between its decisions.
    while not session.state.offers:
        assert not session.done
        if tracker.should_decide(session.state):
            session.begin_burst()
            decide(session, teacher)
        else:
            session.wait()
    forced, violations, skipped = session.forced_offers, session.mask_violations, session.skipped_noops
    # A no-op draw is skipped before anything else, offer or not.
    del calls[:]
    session.command(_noop_draw(session.frame))
    assert calls == [] and session.skipped_noops == skipped + 1 and session.state.offers
    # A wait (or any command but an upgrade) sends the teacher's own offer choice first, with its own step.
    choice = teacher_offer_choice(session.state, session.memory, teacher)
    n = len(session.requests)
    session.wait()
    assert calls == ["upgrade", "step", "step"]
    assert session.requests[n:] == [{"command": "upgrade", "choice": choice}, None]
    assert session.forced_offers == forced + 1 and not session.state.offers
    assert session.mask_violations == violations


@pytest.mark.parametrize("seed,setting", [(60523, "B"), (60524, "B"), (60525, "A")])
def test_decisions_replay_in_env(host, teacher, tmp_path, seed, setting):
    tg = play_teacher_game(host, seed, teacher)
    assert tg.mask_violations == 0
    assert tg.skipped_noops > 0 and tg.reversed_draws > 0
    path = tmp_path / f"{seed}.npz"
    write_game(path, tg, _meta(seed))
    gf = read_game(path)
    dec, acc = gf.decisions[setting], gf.accepted[setting]

    env = StrokeEnv(host, seed, setting=setting, record=False)
    obs = env.reset()
    done = False
    for k, (fi, a, steps, dtrips) in enumerate(dec.tolist()):
        assert not done
        stored = gf.frame(fi)
        assert frames_equal(obs.frame, stored), f"decision {k}: env frame differs from the stored frame"
        assert legal_mask(stored, setting)[a], f"decision {k}: action {a} is masked in its stored frame"
        obs, reward, done, info = env.step(a)
        assert info["steps"] == steps, f"decision {k}"
        assert info["accepted"] == bool(acc[k]), f"decision {k}"
        assert reward == dtrips, f"decision {k}"
    assert done
    assert obs.state.trips == tg.trips == gf.meta["trips"]
    assert obs.state.time == tg.seconds


def test_gamefile_roundtrip(host, teacher, tmp_path, monkeypatch):
    tg = play_teacher_game(host, 60526, teacher, cap_s=300.0)
    path = tmp_path / "60526.npz"
    n = write_game(path, tg, _meta(60526))
    assert n == path.stat().st_size
    assert [p.name for p in tmp_path.iterdir()] == ["60526.npz"]

    gf = read_game(path)
    assert gf.meta["trips"] == tg.trips and gf.meta["seconds"] == tg.seconds and gf.meta["seed"] == 60526
    assert gf.meta["version"] == gamefile.STROKEQ_VERSION and gf.meta["kind"] == "clean"
    assert gf.meta["skipped_noops"] == tg.skipped_noops and gf.meta["gate"] is True
    assert tg.perturb is None and not any(k.startswith("perturb") for k in gf.meta)  # clean meta: no eps keys
    assert json.loads(gf.recording_json()) == tg.recording
    starts = set()
    for s in WAIT_MENU:
        dec = gf.decisions[s]
        assert len(dec) == len(gf.burst_id[s]) == len(gf.accepted[s])
        assert dec[:, 2].sum() == len(tg.requests)  # the decisions cover every primitive step once
        steps = gf.frame_step[dec[:, 0]]
        assert np.array_equal(steps[1:], steps[:-1] + dec[:-1, 2])
        for fi in dec[:, 0]:
            assert frames_equal(gf.frame(fi), tg.frames[gf.frame_step[fi]])
        starts |= set(steps.tolist())
        assert np.array_equal(gf.intended[s], dec[:, 1]) and not gf.perturbed[s].any()  # a clean game
        waits = gf.intended[s] >= OFF_GLOBAL + GLOBALS.index("WAIT_1")
        assert (gf.burst_id[s][waits] == -1).all() and (gf.burst_id[s][~waits] >= 0).all()
    assert sorted(starts) == gf.frame_step.tolist()  # frames only at the union of A and B boundaries
    ps = gf.per_second
    assert len(ps["time"]) == len(ps["trips"]) == len(ps["overcrowded"]) == len(tg.requests) + 1
    assert ps["overcrowded"].shape[1] == len(ps["shop_ids"]) > 0
    for k, v in tg.per_second.items():
        assert np.array_equal(ps[k], v, equal_nan=k == "overcrowded")
    # Each frame's trip count over the last 60 s: trips minus the trips at the latest observation at or before
    # time - 60 (the game start when there is none).
    counts = np.asarray([f.glob[G_COLS.index("trips_60s")] for f in tg.frames])
    starts = np.searchsorted(ps["time"], ps["time"][:-1] - 60.0, side="right") - 1
    assert np.array_equal(counts, ps["trips"][:-1] - ps["trips"][np.maximum(starts, 0)])
    assert counts.max() > 0 and (counts < ps["trips"][:-1]).any()  # the window does drop old trips

    monkeypatch.setattr(gamefile, "GAMEFILE_VERSIONS", frozenset({"sq-other"}))
    with pytest.raises(ValueError, match="version"):
        read_game(path)
