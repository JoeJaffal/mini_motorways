"""The off-trajectory harness (strokeq.offtraj): one roll clock and one student-move helper for arms S, T and M
(Review Focus 2), arm T's loop and feedback, the CLI's rep ledger and legacy flag, and Check 1's divergence report.
Host games run on SMOKE seeds with short caps."""
import json
from types import SimpleNamespace

import numpy as np
import pytest

torch = pytest.importorskip("torch")

from evolved_rules.evaluate import make_policy  # noqa: E402
from strokeq import offtraj  # noqa: E402
from strokeq.actions import GLOBALS, OFF_GLOBAL  # noqa: E402
from strokeq.model import load_model  # noqa: E402
from strokeq.offtraj import (Span, StudentPerturbingSession, identity_row, is_roll_point, play_S, play_T,  # noqa: E402
                             run_normal_loop)
from strokeq.teacher import play_teacher_game  # noqa: E402
from strokeq.tests.helpers import WORKTREE  # noqa: E402

POLICY = "tree:" + str(WORKTREE / "evolved_rules" / "seeds" / "gp7" / "cma1_3tree.txt")
T13 = WORKTREE / "output" / "strokeq" / "models" / "t13-main" / "model.pt"
WAIT_1 = OFF_GLOBAL + GLOBALS.index("WAIT_1")
DRAW = {"command": "draw", "x": 10, "y": 10, "toX": 12, "toY": 10}


@pytest.fixture(scope="module")
def teacher():
    return make_policy(POLICY)


@pytest.fixture(scope="module")
def t13():
    if not T13.exists():
        pytest.skip(f"t13-main is not here ({T13})")
    return load_model(T13, allow_legacy=True)


class FireAt:
    """An rng stand-in whose k-th draw fires (0.0) and every other one does not (1.0)."""

    def __init__(self, k):
        self.n, self.k = 0, k

    def random(self):
        self.n += 1
        return 0.0 if self.n == self.k else 1.0


def test_roll_points_definition():
    assert is_roll_point(DRAW, False, False, False) and is_roll_point(DRAW, True, False, False)
    assert is_roll_point(None, False, False, False)  # the first wait of a run
    assert not is_roll_point(None, True, False, False)  # a later wait of the run
    assert not is_roll_point(DRAW, False, True, False)  # a gate-skipped no-op draw
    assert not is_roll_point(DRAW, False, False, True) and not is_roll_point(None, False, False, True)  # in a span
    assert is_roll_point(5, True, False, False) and not is_roll_point(WAIT_1, True, False, False)  # flat indices

    # A synthetic stream through the Span clock at p_dev 0: cmd, wait, wait, cmd, wait, cmd, cmd, wait, wait, wait.
    stream = [DRAW, None, None, DRAW, None, DRAW, DRAW, None, None, None]
    span = Span(None, 60500, 0, 0.0)
    prev_wait = False
    for t, request in enumerate(stream):
        assert span.step(request, prev_wait, None, None, None, SimpleNamespace(time=float(t)), t) is None
        prev_wait = request is None
    assert span.rolls == 7 and span.fired == 0

    # A span that opens at the first roll covers 12 game-seconds: no roll inside it.
    span = Span(None, 60500, 0, 0.5)
    span.rng = FireAt(1)
    span._span_move = lambda frame, mask, prev, state: WAIT_1
    prev_wait = False
    moves = []
    for t in range(20):
        request = DRAW if t % 2 else None
        moves.append(span.step(request, prev_wait, None, None, None, SimpleNamespace(time=float(t)), t))
        prev_wait = request is None
    assert moves[:12] == [WAIT_1] * 12 and all(m is None for m in moves[12:])
    assert span.spans == 1 and span.deviations == 1 and span.deviated_spans == [True]
    assert span.rolls == 1 + 8  # after the span every step is a command or the first wait after one


def test_offtraj_fired_rolls_equal(host, teacher, t13):
    seed, rep, p_dev, cap = 60530, 0, 0.07, 900.0
    _, s_span, _ = play_S(host, seed, teacher, t13, rep, p_dev, cap_s=cap, trace=True)
    _, t_session = play_T(host, seed, teacher, t13, rep, p_dev, cap_s=cap, trace=True)
    s_trace, t_trace = s_span.trace, t_session.span.trace
    # A span may deviate after its opening step: compare every fired roll up to and including the span in which the
    # first deviation happens (the games are identical until then).
    dev_span = s_span.deviated_spans.index(True)
    assert t_session.span.deviated_spans.index(True) == dev_span and len(t_trace) > dev_span
    for k in range(dev_span + 1):
        a, b = s_trace[k], t_trace[k]
        assert (a["step"], a["request"], a["move"]) == (b["step"], b["request"], b["move"]), k
        for x, y in zip(a["inputs"], b["inputs"]):
            assert np.array_equal(x, y), k
    assert s_span.deviations >= 1


def test_offtraj_T_loop_equals_play_teacher_game(host, teacher):
    seed, cap = 60530, 900.0
    session = StudentPerturbingSession(host, seed, cap, policy=teacher, gate=True, model=None, rep=0, p_dev=0.0)
    session.reset()
    run_normal_loop(session, teacher)
    ref = play_teacher_game(host, seed, teacher, "normal", eps=0.0, cap_s=cap, gate=True)
    assert session.requests == ref.requests and session.intended == ref.intended
    assert session.accepted == ref.accepted and session.state.trips == ref.trips
    assert session.span.rolls > 0 and session.span.fired == 0 and session.perturbed_steps == 0


def test_offtraj_T_feedback_is_sent_move(host, teacher, t13):
    seen = []

    class Spy(StudentPerturbingSession):
        def command(self, request):
            n = len(self.requests)
            accepted, state = super().command(request)
            seen.append((n, len(self.requests), request, accepted, state is self.state))
            return accepted, state

    session = Spy(host, 60530, 600.0, policy=teacher, gate=True, model=t13, rep=0, p_dev=0.07)
    session.reset()
    run_normal_loop(session, teacher)
    replaced = [(n, m, req, acc, same) for n, m, req, acc, same in seen
                if m > n and session.requests[m - 1] != session.intended[m - 1]]
    assert replaced, "no teacher command was replaced"
    for n, m, req, acc, same in replaced:
        assert acc == session.accepted[m - 1] and same  # the sent move's verdict and the true state
        assert session.intended[m - 1] is not None


def test_offtraj_span_timer_replan(host, teacher, t13):
    span = Span(t13, 60530, 0, 0.07)
    span.rng = FireAt(55)  # one span, at the 55th roll point (it holds a stroke for 10 s)
    row, span, _ = play_S(host, 60530, teacher, t13, 0, 0.07, cap_s=900.0, span=span)
    assert span.spans == 1 and row["spans"] == 1
    assert row["replans_timer"] >= 1 and row["replans"] >= row["replans_timer"]
    assert row["holds_ge5"] == sum(n >= 5 for n in row["hold_lengths"])
    assert {"terminated", "rejected", "commands", "trips", "seconds", "rolls", "deviations", "held_steps",
            "label_violations"} <= row.keys()
    assert row["label_violations"] == 0


def test_offtraj_dose_counters(host, teacher, t13):
    for arm in ("S", "T"):
        if arm == "S":
            row, _, _ = play_S(host, 60531, teacher, t13, 0, 0.07, cap_s=600.0)
        else:
            row, _ = play_T(host, 60531, teacher, t13, 0, 0.07, cap_s=600.0)
        assert 0 <= row["deviations"] <= row["spans"] <= row["rolls"], (arm, row)
        assert row["spans"] == row["fired"] and row["rolls"] > 0, (arm, row)


def _cli(tmp_path, run, reps, *extra):
    return ["--arm", "T", "--seeds", "60500", "--reps", reps, "--p-dev", "0.07", "--student", str(T13), "--run", run,
            "--workers", "1", "--cap-s", "20", "--out", str(tmp_path), *extra]


def test_offtraj_refuses_used_reps(tmp_path, monkeypatch, capsys, t13):
    # t13-main is a sq1-v4 model: legacy under sq1-v5 (Plan 2 Task 6), so every call passes --allow-legacy
    monkeypatch.setattr(offtraj, "git_state", lambda paths=("strokeq",): ("f" * 40, False))
    assert offtraj.main(_cli(tmp_path, "a", "0-1", "--allow-legacy")) == 0
    rows = [json.loads(x) for x in (tmp_path / "a" / "games.jsonl").read_text().splitlines()]
    assert sorted(r["rep"] for r in rows) == [0, 1] and all(r["status"] == "ok" for r in rows)
    ledger = [json.loads(x) for x in (tmp_path / offtraj.LEDGER).read_text().splitlines()]
    assert [(r["arm"], r["rep"], r["run"]) for r in ledger] == [("T", 0, "a"), ("T", 1, "a")]
    capsys.readouterr()
    assert offtraj.main(_cli(tmp_path, "b", "1-2", "--allow-legacy")) == 2  # rep 1 of arm T is taken
    assert "already" in capsys.readouterr().err and not (tmp_path / "b").exists()
    assert offtraj.main(_cli(tmp_path, "a", "0-1", "--allow-legacy")) == 0  # resuming the same run is not a re-use
    assert len((tmp_path / offtraj.LEDGER).read_text().splitlines()) == 2
    assert len((tmp_path / "a" / "games.jsonl").read_text().splitlines()) == 2  # nothing replayed
    summary = json.loads((tmp_path / "a" / "summary.json").read_text())
    assert summary["games"] == 2 and "mean_deviations" in summary and "wall_p99_s" in summary


def test_offtraj_student_legacy_flag(tmp_path, monkeypatch, capsys, t13):
    from strokeq import model
    monkeypatch.setattr(offtraj, "git_state", lambda paths=("strokeq",): ("f" * 40, False))
    monkeypatch.setattr(model, "STROKEQ_VERSION", "sq1-v5")
    monkeypatch.setattr(model, "LEGACY_MODEL_VERSIONS", frozenset({"sq1-v3", "sq1-v4"}))
    assert offtraj.main(_cli(tmp_path, "legacy", "0-0")) == 2
    err = capsys.readouterr().err
    assert "sq1-v4" in err and "allow-legacy" in err and not (tmp_path / "legacy").exists()
    assert offtraj.main(_cli(tmp_path, "legacy", "0-0", "--allow-legacy")) == 0
    config = json.loads((tmp_path / "legacy" / "config.json").read_text())
    assert config["allow_legacy"] is True


def test_offtraj_identity_mode_reports_divergence():
    ref = [{"command": "wait", "afterTrips": j} for j in range(12)]
    other = [dict(a) for a in ref]
    other[7] = {"command": "draw", "afterTrips": 7}
    row = identity_row(60530, {"actions": ref, "trips": 11}, {"S": {"actions": ref, "trips": 11},
                                                               "T": {"actions": other, "trips": 11}})
    assert row["first_divergent_step"] == {"S": None, "T": 7}
    assert row["identical"] == {"S": True, "T": False} and row["pass"] is False
    row = identity_row(60530, {"actions": ref, "trips": 11}, {"S": {"actions": ref[:9], "trips": 11}})
    assert row["first_divergent_step"] == {"S": 9} and row["pass"] is False
    row = identity_row(60530, {"actions": ref, "trips": 11}, {"S": {"actions": ref, "trips": 10}})
    assert row["first_divergent_step"] == {"S": None} and row["pass"] is False  # same steps, other trips
