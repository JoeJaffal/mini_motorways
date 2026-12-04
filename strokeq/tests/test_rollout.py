"""The file-free rollout loop (strokeq.rollout.rollout_game) and the per-game watchdog (watched_pool). Host games run
on SMOKE seeds with short caps."""
import multiprocessing
import time

import numpy as np
import pytest

torch = pytest.importorskip("torch")

from evolved_rules.evaluate import make_policy  # noqa: E402
from strokeq import play  # noqa: E402
from strokeq.actions import GLOBALS, OFF_GLOBAL  # noqa: E402
from strokeq.env import StrokeEnv  # noqa: E402
from strokeq.rollout import PlayStudent, primitive_request, rollout_game, watched_pool  # noqa: E402
from strokeq.teacher import RecordingSession, play_teacher_game, teacher_label  # noqa: E402
from strokeq.tests.helpers import WORKTREE  # noqa: E402

POLICY = "tree:" + str(WORKTREE / "evolved_rules" / "seeds" / "gp7" / "cma1_3tree.txt")
T13 = WORKTREE / "output" / "strokeq" / "models" / "t13-main" / "model.pt"
WAIT_1 = OFF_GLOBAL + GLOBALS.index("WAIT_1")
WAIT_30 = OFF_GLOBAL + GLOBALS.index("WAIT_30")


@pytest.fixture(scope="module")
def teacher():
    return make_policy(POLICY)


@pytest.fixture(scope="module")
def t13():
    if not T13.exists():
        pytest.skip(f"t13-main is not here ({T13})")
    return PlayStudent.load(T13, allow_legacy=True)


class Waiter:
    """A stub student that always waits WAIT_k."""
    setting = "B"

    def __init__(self, i=WAIT_30):
        self.i = i

    def act(self, obs, mask):
        assert mask[self.i]
        return self.i


class LabelFollower:
    """A stub student that sends the current primitive label (rollout_game's observe_label hook)."""
    setting = "B"

    def observe_label(self, label):
        self.label = label

    def act(self, obs, mask):
        return self.label


def test_rollout_markov_label_equals_teacher_label(host, teacher, t13):
    seed = 60530
    _, _, game = rollout_game(host, seed, t13, "markov", policy=teacher, cap_s=600.0)
    n_steps = int(np.sum(game.decisions[:50, 2]))
    assert len(game.decisions) >= 50 and n_steps >= 50
    session = RecordingSession(host, seed, cap_s=600.0, record=False, gate=False)
    session.reset()
    for p in range(n_steps):
        assert game.step_label[p] == teacher_label(session.state, session.memory, teacher, session.frame,
                                                   masks=session.masks), p
        request = primitive_request(int(game.step_sent[p]))
        if request is None:
            session.wait()
        else:
            session.command(request)
    assert np.any(game.step_label[:n_steps] != WAIT_1)


def test_rollout_follows_labels_equals_teacher(host, teacher):
    seed, cap = 60530, 900.0
    row, rec, game = rollout_game(host, seed, LabelFollower(), "shadow", policy=teacher, cap_s=cap)
    ref = play_teacher_game(host, seed, teacher, "normal", eps=0.0, cap_s=cap, gate=True)
    assert rec["actions"] == ref.recording["actions"]
    assert row["trips"] == ref.trips
    assert row["commands"] == sum(r is not None for r in ref.requests)
    assert np.all(game.controller == 0) and row["deviations"] == 0 and row["label_violations"] == 0


def test_rollout_decisions_replay_in_env(host, teacher, t13):
    seed, cap = 60531, 600.0
    row, _, game = rollout_game(host, seed, t13, "shadow", policy=teacher, cap_s=cap)
    env = StrokeEnv(host, seed, "B", cap, record=False)
    env.reset()
    for d, (_, move, steps, dtrips) in enumerate(game.decisions):
        _, reward, _, info = env.step(int(move))
        assert (info["steps"], info["accepted"], reward) == (steps, bool(game.accepted[d]), dtrips), d
    assert env.session.done and env.session.state.trips == row["trips"] == game.trips
    assert int(game.decisions[:, 2].sum()) == len(game.step_sent) == row["steps"]
    assert np.any(game.decisions[:, 2] > 1)  # the labeller was advanced inside WAIT_k
    assert np.array_equal(np.diff(game.step_decision) >= 0, np.ones(len(game.step_decision) - 1, dtype=bool))


def test_rollout_ps_rows_every_primitive_step(host):
    row, _, game = rollout_game(host, 60532, Waiter(), None, cap_s=60.0)
    assert len(game.ps_time) == len(game.ps_trips) == len(game.ps_overcrowded) == row["steps"] + 1
    session = RecordingSession(host, 60532, cap_s=60.0, record=False, gate=False)
    session.reset()
    reset_row = session.per_second()
    assert game.ps_time[0] == reset_row["time"][0] and game.ps_trips[0] == reset_row["trips"][0]
    diffs = np.diff(game.ps_time)
    # One primitive step is one game-second; only the step that ends the game may be shorter.
    assert np.all(diffs[:-1] == 1.0) and 0.0 < diffs[-1] <= 1.0
    assert game.ps_overcrowded.shape[1] == len(game.ps_shop_ids)


def test_rollout_labeller_none(host):
    row, _, game = rollout_game(host, 60533, Waiter(), None, cap_s=60.0)
    assert len(game.step_label) == row["steps"] > 0
    assert np.all(game.step_label == -1) and np.all(game.burst == -1)
    assert row["labeller"] is None and row["deviations"] == 0
    with pytest.raises(ValueError):
        rollout_game(host, 60533, Waiter(), None, beta=0.5, cap_s=10.0)
    with pytest.raises(ValueError):
        rollout_game(host, 60533, Waiter(), "markov", cap_s=10.0)  # no policy


def test_rollout_override_executes_move(host, teacher):
    seen = []

    def override(ctx):
        seen.append(ctx)
        if 20 <= ctx.step < 25:
            return WAIT_1
        return None

    row, _, game = rollout_game(host, 60534, None, "markov", policy=teacher, beta=1.0, cap_s=120.0,
                                override=override)
    assert len(seen) == len(game.step_sent) == len(game.decisions) and np.all(game.controller == 1)
    assert [c.step for c in seen] == list(range(len(seen)))
    assert np.all(game.step_sent[20:25] == WAIT_1)
    rest = np.r_[0:20, 25:len(game.step_sent)]
    assert np.array_equal(game.step_sent[rest], game.step_label[rest])
    assert np.any(game.step_label[:200] != WAIT_1)
    c = seen[21]
    assert c.label == game.step_label[21] and c.mask.dtype == bool and c.frame is not None
    assert c.prev.tool == "wait" and c.state is not None and isinstance(c.prev_was_wait, bool)


def test_beta_zero_all_student(host, teacher):
    row, _, game = rollout_game(host, 60535, Waiter(OFF_GLOBAL + GLOBALS.index("WAIT_10")), "markov",
                                policy=teacher, cap_s=90.0)
    assert len(game.controller) == len(game.decisions) > 0 and np.all(game.controller == 0)
    assert np.all(game.step_sent == WAIT_1) and len(game.step_label) == row["steps"]
    assert np.all(game.explore == 0) and np.all(game.behav_logp == 0.0)


def test_rollout_student_equals_play(host, t13):
    cap = 600.0
    for seed in (60500, 60501, 60502, 60503):
        row, rec, game = rollout_game(host, seed, t13, None, cap_s=cap)
        ref_row, ref_rec = play.play_game(host, seed, play.Student(t13.model, t13.flood), "B", cap)
        assert rec["actions"] == ref_rec["actions"], seed
        assert row["trips"] == ref_row["trips"] and row["steps"] == ref_row["steps"], seed
        assert row["decisions"] == ref_row["decisions"] and row["kinds"] == ref_row["kinds"], seed
        assert row["commands"] == ref_row["commands"] and row["rejected"] == ref_row["rejected"], seed


# --- watched_pool (module-level jobs: the workers are spawned) ------------------------------------------------------

def _stub_job(job, heartbeat):
    kind = job["kind"]
    if kind == "ok":
        heartbeat(1)
        return {"status": "ok", "value": job["value"]}
    if kind == "stall":
        heartbeat(1)
        time.sleep(60)
    if kind == "slow":
        for i in range(600):
            heartbeat(i)
            time.sleep(0.1)
    return {"status": "ok", "value": None}


def test_watched_pool_stall_and_cap():
    jobs = [{"kind": "stall"}, {"kind": "slow"}, {"kind": "ok", "value": 7}]
    start = time.monotonic()
    out = {job["kind"]: result for job, result in watched_pool(_stub_job, jobs, 3, stall_s=2.0, cap_s=6.0,
                                                                  poll_s=0.2)}
    assert time.monotonic() - start < 40
    assert out["ok"] == {"status": "ok", "value": 7}
    assert out["stall"]["status"] == "stall" and 2.0 <= out["stall"]["wall_s"] < 6.0
    assert out["slow"]["status"] == "timeout" and out["slow"]["wall_s"] >= 6.0
    assert multiprocessing.active_children() == []
