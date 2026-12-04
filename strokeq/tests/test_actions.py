"""Flat action index: encode/decode round-trips, index layout, request conversion, cma-1 draw coverage."""
import json
import random

import pytest

from evolved_rules.session import _replayable
from strokeq.actions import (GLOBALS, MAXLEN, N_ACTIONS, N_DRAW, OFF_GLOBAL, OFF_LIGHT, OFF_REMOVE, OFF_ROUND,
                             WAIT_STEPS, Action, decode, encode, from_request, split_long, to_request)
from strokeq.tests.helpers import eval_runs_dir


def test_constants():
    assert N_DRAW == 384000
    assert (OFF_ROUND - OFF_LIGHT, OFF_REMOVE - OFF_ROUND, OFF_GLOBAL - OFF_REMOVE) == (1500, 1500, 1500)
    assert N_ACTIONS == OFF_GLOBAL + len(GLOBALS) == 388506
    assert WAIT_STEPS == {"WAIT_1": 1, "WAIT_3": 3, "WAIT_10": 10, "WAIT_30": 30}


def test_roundtrip_all_kinds():
    rng = random.Random(0)
    probes = [0, N_DRAW - 1, OFF_LIGHT, OFF_REMOVE + 777, N_ACTIONS - 1]
    probes += [rng.randrange(N_ACTIONS) for _ in range(10_000)]
    for i in probes:
        assert encode(decode(i)) == i
    assert {decode(OFF_GLOBAL + k).kind for k in range(len(GLOBALS))} == {"upgrade", "wait"}
    assert decode(N_ACTIONS - 1) == Action("wait", wait_k=30)
    with pytest.raises(ValueError):
        decode(N_ACTIONS)
    with pytest.raises(ValueError):
        decode(-1)


def test_index_layout():
    assert encode(Action("draw", x=3, y=2, d=4, length=5)) == ((2 * 50 + 3) * 8 + 4) * 32 + 4
    assert encode(Action("light", x=3, y=2)) == OFF_LIGHT + 2 * 50 + 3
    assert encode(Action("round", x=3, y=2)) == OFF_ROUND + 2 * 50 + 3
    assert encode(Action("remove", x=3, y=2)) == OFF_REMOVE + 2 * 50 + 3
    assert encode(Action("upgrade", choice=1)) == OFF_GLOBAL + 1
    assert encode(Action("wait", wait_k=1)) == OFF_GLOBAL + 2
    # Out-of-range or non-canonical actions would alias another index: they are refused.
    for bad in (Action("draw", x=50, y=0, d=0, length=1), Action("draw", x=0, y=0, d=0, length=MAXLEN + 1),
                Action("draw", x=0, y=0, d=8, length=1), Action("light", x=0, y=30), Action("upgrade", choice=2),
                Action("wait", wait_k=2), Action("remove", x=1, y=1, length=3), Action("motorway", x=1, y=1)):
        with pytest.raises(ValueError):
            encode(bad)


def test_request_roundtrip():
    requests = [
        {"command": "draw", "x": 21, "y": 10, "toX": 18, "toY": 13},
        {"command": "build", "tool": "Remove", "x": 4, "y": 7},
        {"command": "build", "tool": "TrafficLight", "x": 12, "y": 3},
        {"command": "build", "tool": "Roundabout", "x": 30, "y": 20},
        {"command": "upgrade", "choice": 1},
    ]
    for r in requests:
        assert to_request(from_request(r)) == r
        assert _replayable(r)  # the gate GameSession.command applies before sending
    assert from_request(requests[0]) == Action("draw", x=21, y=10, d=3, length=3)
    assert to_request(Action("wait", wait_k=10)) is None
    for bad in ({"command": "draw", "x": 0, "y": 0, "toX": 2, "toY": 1},      # off-axis
                {"command": "draw", "x": 5, "y": 5, "toX": 5, "toY": 5},      # zero length
                {"command": "draw", "x": 0, "y": 0, "toX": 33, "toY": 0},     # longer than MAXLEN
                {"command": "build", "tool": "Road", "x": 1, "y": 1},
                {"command": "build", "tool": "Motorway", "x": 1, "y": 1},
                {"command": "wait"}):
        with pytest.raises(ValueError):
            from_request(bad)


def test_split_long():
    req = {"command": "draw", "x": 45, "y": 3, "toX": 5, "toY": 3}
    pieces = split_long(req)
    assert [(p["x"], p["y"], p["toX"], p["toY"]) for p in pieces] == [(45, 3, 13, 3), (13, 3, 5, 3)]
    assert [from_request(p) for p in pieces] == [Action("draw", x=45, y=3, d=4, length=32),
                                                 Action("draw", x=13, y=3, d=4, length=8)]
    assert split_long({"command": "draw", "x": 1, "y": 1, "toX": 33, "toY": 1}) == [
        {"command": "draw", "x": 1, "y": 1, "toX": 33, "toY": 1}]
    with pytest.raises(ValueError):
        split_long({"command": "draw", "x": 0, "y": 0, "toX": 40, "toY": 1})


def test_all_cma1_draws_encode():
    runs = eval_runs_dir()
    if runs is None:
        pytest.skip("no evolved_rules eval runs folder with c6-cma1-3tree")
    replays = sorted((runs / "c6-cma1-3tree" / "replays").glob("*.json"))
    assert replays
    draws = errors = splits = 0
    for path in replays:
        for a in json.loads(path.read_text(encoding="utf-8"))["actions"]:
            if a["command"] != "draw":
                continue
            draws += 1
            req = {k: a[k] for k in ("command", "x", "y", "toX", "toY")}
            try:
                pieces = split_long(req)
                splits += len(pieces) > 1
                for p in pieces:
                    act = from_request(p)
                    assert decode(encode(act)) == act
                    assert to_request(act) == p
            except ValueError:
                errors += 1
    assert (draws, errors, splits) == (73_549, 0, 0)


def test_numpy_and_torch_indices_give_json_requests():
    np = pytest.importorskip("numpy")
    torch = pytest.importorskip("torch")
    for k in (123457, OFF_ROUND + 2 * 50 + 3, OFF_GLOBAL + 1):  # a draw, a point and an upgrade
        for i in (np.int64(k), torch.tensor(k)):  # what mask.argmax() returns
            r = to_request(decode(i))
            assert json.loads(json.dumps(r)) == r == to_request(decode(k))
            assert encode(decode(i)) == k and type(encode(decode(i))) is int
    a = Action("draw", x=np.int64(3), y=np.int32(2), d=np.int64(4), length=np.int64(5))
    assert all(type(getattr(a, f)) is int for f in ("x", "y", "d", "length", "choice", "wait_k"))
    assert a == Action("draw", x=3, y=2, d=4, length=5)
    for bad in (lambda: Action("draw", x=3.0, y=2, d=4, length=5), lambda: decode(5.0)):
        with pytest.raises(TypeError):
            bad()
