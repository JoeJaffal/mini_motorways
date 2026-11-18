"""sq1-v5 game files of kinds dagger and online (setting B only; Plan 2 Task 6, decision D2 and review focus 3):
write_dagger_game / read_game round trips, the hindsight wait targets (dagger_wait_targets), old versions still
read, setting A refused on a B-only file, the mask cache on a B-only file, and a file written from a real rollout."""
import json

import numpy as np
import pytest

torch = pytest.importorskip("torch")

from strokeq import gamefile, maskcache, train_bc  # noqa: E402
from strokeq.actions import GLOBALS, OFF_GLOBAL  # noqa: E402
from strokeq.frames import stack  # noqa: E402
from strokeq.labels import hazard_labels  # noqa: E402
from strokeq.tests.helpers import WORKTREE, write_dagger_file  # noqa: E402
from strokeq.version import STROKEQ_VERSION  # noqa: E402

POLICY = "tree:" + str(WORKTREE / "evolved_rules" / "seeds" / "gp7" / "cma1_3tree.txt")
T13 = WORKTREE / "output" / "strokeq" / "models" / "t13-main" / "model.pt"
WAIT = {k: OFF_GLOBAL + GLOBALS.index(f"WAIT_{k}") for k in (1, 3, 10, 30)}
WAIT_1 = WAIT[1]


@pytest.fixture(scope="module")
def dagger(host, tmp_path_factory):
    folder = tmp_path_factory.mktemp("g") / "smoke-test"
    folder.mkdir()
    return write_dagger_file(host, 60534, folder / "60534.npz", cap_s=150.0)


class _Explorer:
    """A stub exploring student: always waits WAIT_1 and reports explore 1 / logp -0.5 on every 3rd decision."""
    setting = "B"

    def __init__(self):
        self.n = 0

    def act(self, obs, mask):
        self.n += 1
        return WAIT_1

    def last_info(self):
        return {"explore": int(self.n % 3 == 0), "logp": -0.5 if self.n % 3 == 0 else 0.0}


def _expected_targets(dg):
    starts = np.concatenate([[0], np.cumsum(dg.decisions[:, 2])[:-1]]).astype(int)
    return starts, gamefile.dagger_wait_targets(dg.step_label == WAIT_1, dg.step_sent != WAIT_1, starts)


def test_dagger_roundtrip(dagger):
    path, dg = dagger
    gf = gamefile.read_game(path)
    n = len(dg.decisions)
    assert gf.settings == ("B",)
    assert gf.meta["version"] == STROKEQ_VERSION and gf.meta["kind"] == "dagger" and gf.meta["labeller"] == "markov"
    for key in ("seed", "round", "model", "model_sha256", "beta", "trips", "seconds", "terminated", "failed_shop",
                "counters", "point_tool_frames"):
        assert key in gf.meta, key
    assert gf.meta["trips"] == dg.trips and gf.meta["counters"] == dg.counters
    dec = gf.decisions["B"]
    assert dec.dtype == np.int32 and dec.shape == (n, 4)
    assert np.array_equal(dec, dg.decisions.astype(np.int32))
    assert int(dec[:, 2].sum()) == len(dg.step_sent)
    starts, targets = _expected_targets(dg)
    assert np.array_equal(gf.frame_step, starts)
    labels = dg.step_label[starts]
    intended, censored = gf.intended["B"], gf.wait_censored["B"]
    for d in range(n):
        if targets[d] is None:
            assert intended[d] == labels[d] and not censored[d]
        else:
            k, cens = targets[d]
            assert intended[d] == WAIT[k] and censored[d] == cens
    is_wait = intended >= WAIT_1
    assert censored.dtype == bool and not censored[~is_wait].any()
    assert censored[is_wait].any() and not censored[is_wait].all()  # the fixture holds both kinds of wait label
    assert np.array_equal(gf.perturbed["B"], dec[:, 1] != intended) and gf.perturbed["B"].any()
    assert (gf.burst_id["B"][is_wait] == -1).all() and (gf.burst_id["B"][~is_wait & (intended >= 0)] >= 0).all()
    assert np.array_equal(gf.accepted["B"], dg.accepted)
    assert gf.controller.dtype == np.uint8 and not gf.controller.any()
    assert not gf.explore.any() and not gf.behav_logp.any()
    assert len(gf.per_second["time"]) == len(dg.step_sent) + 1
    assert np.array_equal(gf.per_second["overcrowded"], dg.ps_overcrowded, equal_nan=True)
    want = stack(dg.frames)
    for key, arr in gf.frames.items():
        assert np.array_equal(arr, want[key]), key
    assert json.loads(gf.recording_json())["seed"] == 60534


def test_online_roundtrip(host, tmp_path):
    path, dg = write_dagger_file(host, 60535, tmp_path / "60535.npz", cap_s=40.0, kind="online", student=_Explorer())
    gf = gamefile.read_game(path)
    assert gf.settings == ("B",) and gf.meta["kind"] == "online" and gf.meta["labeller"] == "none"
    assert gf.meta["exploration"] == {"eps": 0.1, "topk": 5, "temp": 1.0}
    assert (gf.intended["B"] == -1).all() and not gf.wait_censored["B"].any() and not gf.perturbed["B"].any()
    assert gf.explore.dtype == np.uint8 and np.array_equal(gf.explore, dg.explore) and gf.explore.any()
    assert gf.behav_logp.dtype == np.float32 and np.array_equal(gf.behav_logp, dg.behav_logp)
    assert gf.behav_logp.min() == pytest.approx(-0.5)


def _targets(labels_wait, student_cmd, starts):
    return gamefile.dagger_wait_targets(np.asarray(labels_wait, bool), np.asarray(student_cmd, bool), starts)


def test_dagger_wait_targets():
    # complete run 12: the label is a wait for 12 steps the student also waits, then a command
    assert _targets([1] * 12 + [0], [0] * 13, [0]) == [(10, False)]
    # run 45 across the student's WAIT_30 (steps 0-29) and its next decisions (30-39, 40-44); command at 45
    assert _targets([1] * 45 + [0], [0] * 46, [0, 30, 40, 45]) == [(30, False), (10, False), (3, False), None]
    # censored m = 5: four student waits under wait labels, then the student commands at a fifth wait label
    assert _targets([1] * 6, [0, 0, 0, 0, 1, 0], [0, 4, 5]) == [(3, True), (1, True), (1, False)]
    # m = 1 after an earlier decision: the student waited under a command label, then commands at a wait label
    assert _targets([0, 1, 0], [0, 1, 0], [0, 1, 2]) == [None, (1, True), None]
    # a student command at the very decision whose label is a wait
    assert _targets([1, 0], [1, 0], [0, 1]) == [(1, True), None]
    # a command label
    assert _targets([0, 0], [0, 1], [0, 1]) == [None, None]


def _old_file(path, version, seed=50000):
    meta = {"version": version, "seed": seed, "kind": "clean"}
    empty = {f"{k}_{s}": np.zeros((0, 4) if k == "decisions" else 0, np.int32)
             for k in ("decisions", "intended", "perturbed", "burst_id", "accepted") for s in ("A", "B")}
    np.savez(path, meta=np.frombuffer(json.dumps(meta).encode(), np.uint8), frame_step=np.zeros(0, np.int32), **empty)
    return path


def test_old_files_still_read(tmp_path):
    for version in ("sq1-v3", "sq1-v4"):
        gf = gamefile.read_game(_old_file(tmp_path / f"{version}.npz", version))
        assert gf.settings == ("B", "A") and len(gf.decisions["A"]) == 0
        assert not gf.wait_censored["B"].any()
    with pytest.raises(ValueError, match="game file version"):
        gamefile.read_game(_old_file(tmp_path / "v2.npz", "sq1-v2"))


def test_dagger_file_setting_a_refused(dagger):
    path, _ = dagger
    gf = gamefile.read_game(path)
    with pytest.raises(ValueError, match="setting"):
        gf.decisions["A"]
    with pytest.raises(ValueError, match="setting"):
        gf.intended["A"]
    with pytest.raises(ValueError, match="setting"):
        hazard_labels(gf, "A")
    with pytest.raises(ValueError, match="setting"):
        train_bc.index_games([path], "A")
    assert train_bc.index_games([path], "B")[0].kind == "dagger"


def test_write_game_refuses_dagger_kind(dagger, tmp_path):
    _, dg = dagger
    for kind in gamefile.DAGGER_KINDS:
        with pytest.raises(ValueError, match="kind"):
            gamefile.write_game(tmp_path / "t.npz", None, {"seed": 60534, "policy": POLICY, "kind": kind})
    with pytest.raises(ValueError, match="kind"):
        gamefile.write_dagger_game(tmp_path / "d.npz", dg, {"seed": 60534, "kind": "clean", "round": 0,
                                                            "model": "m", "model_sha256": "0" * 64,
                                                            "labeller": "markov", "beta": 0.0})
    assert not (tmp_path / "t.npz").exists() and not (tmp_path / "d.npz").exists()
    assert gamefile.KINDS == ("clean", "eps", "weak") and gamefile.DAGGER_KINDS == ("dagger", "online")
    assert gamefile.READ_KINDS == gamefile.KINDS + gamefile.DAGGER_KINDS


def test_maskcache_dagger_file(dagger, tmp_path):
    path, _ = dagger
    summary = maskcache.build([path], tmp_path / "cache", workers=1, log=lambda *_: None)
    assert summary["built"] == 1 and not summary["failed"]
    report = maskcache.verify([path], tmp_path / "cache", sample=60)
    assert report["missing_or_stale"] == 0 and report["mismatches"] == 0 and report["frames_checked"] > 0


def test_write_dagger_game_from_real_rollout(host, tmp_path):
    """The pin files' exact path (Task 6 Step 7): rollout_game with t13-main, the markov labeller and the cma-1
    policy on SMOKE 60532 -> write_dagger_game -> read_game -> hazard_labels."""
    if not T13.exists():
        pytest.skip(f"t13-main is not here ({T13})")
    from evolved_rules.evaluate import make_policy
    from strokeq.rollout import PlayStudent, rollout_game
    student = PlayStudent.load(T13, allow_legacy=True)
    row, _, dg = rollout_game(host, 60532, student, "markov", policy=make_policy(POLICY), cap_s=300.0)
    path = tmp_path / "smoke-pin" / "60532.npz"
    path.parent.mkdir()
    meta = {"seed": 60532, "kind": "dagger", "round": 0, "model": str(T13),
            "model_sha256": "0" * 64, "labeller": "markov", "beta": 0.0}
    assert gamefile.write_dagger_game(path, dg, meta) == path.stat().st_size
    gf = gamefile.read_game(path)
    hz = hazard_labels(gf, "B")
    assert len(hz["gameover"]) == len(gf.decisions["B"]) == row["decisions"]
    assert int(gf.decisions["B"][:, 2].sum()) == row["steps"]
    assert len(gf.per_second["time"]) == row["steps"] + 1
    assert gf.meta["counters"]["label_violations"] == 0
