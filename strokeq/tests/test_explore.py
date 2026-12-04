"""The exploring student and the online-game collection CLI (strokeq.explore, Plan 2 Task 12): greedy play equals
strokeq.play, reproducible exploration, point tools never sampled, the greedy quarter (seed % 4 == 0), and the
collect / cut refusals.

strokeq.explore is imported inside each test, so a missing module fails every test without starting a host. Host
games run on SMOKE 60500-60503 only, with short caps; every CLI run writes under tmp_path (--out / --root)."""
import json
from pathlib import Path

import numpy as np
import pytest

torch = pytest.importorskip("torch")

from strokeq.actions import N_ACTIONS, OFF_GLOBAL, OFF_LIGHT  # noqa: E402
from strokeq.tests.conftest import skip_without_host_dll  # noqa: E402
from strokeq.tests.helpers import WORKTREE  # noqa: E402
from strokeq.tests.test_play import _save_student  # noqa: E402

T13 = WORKTREE / "output" / "strokeq" / "models" / "t13-main" / "model.pt"
GIT = "f" * 40
ROW_KEYS = {"seed", "status", "trips", "seconds", "terminated", "rejected", "commands", "decisions", "steps",
            "explored", "eps", "point_tool_frames", "bytes", "wall_s"}


def _explore(monkeypatch=None):
    from strokeq import explore
    if monkeypatch is not None:
        monkeypatch.setattr(explore, "git_state", lambda paths=("strokeq",): (GIT, False))
    return explore


def _collect_argv(games, model, wave, seeds, *extra):
    return ["collect", "--model", str(model), "--wave", wave, "--seeds", seeds, "--workers", "2",
            "--out", str(games), "--cap-s", "120", *extra]


def _rows(path: Path) -> list[dict]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def _arrays(path) -> dict:
    with np.load(path) as z:
        return {k: z[k] for k in z.files}


@pytest.fixture(scope="module")
def t13():
    if not T13.exists():
        pytest.skip(f"t13-main is not here ({T13})")
    from strokeq.rollout import PlayStudent
    return PlayStudent.load(T13, allow_legacy=True)


def test_explore_greedy_equals_play(host, t13):
    explore = _explore()
    from strokeq import play
    from strokeq.rollout import rollout_game
    cap = 600.0
    for seed in (60500, 60501, 60502, 60503):
        student = explore.ExploringStudent(t13.model, seed=seed, eps=0.0, flood=t13.flood)
        assert student.eps == 0.0 and student.setting == "B"
        row, rec, game = rollout_game(host, seed, student, None, cap_s=cap)
        ref_row, ref_rec = play.play_game(host, seed, play.Student(t13.model, t13.flood), "B", cap)
        assert rec["actions"] == ref_rec["actions"], seed
        assert row["trips"] == ref_row["trips"] and row["steps"] == ref_row["steps"], seed
        assert row["decisions"] == ref_row["decisions"] and row["kinds"] == ref_row["kinds"], seed
        assert np.all(game.explore == 0) and np.all(game.behav_logp == 0.0), seed
        assert student.last_info() == {"explore": 0, "logp": 0.0}


def test_explore_reproducible(tmp_path, monkeypatch):
    """The CLI twice on the same seeds at eps 0.1 (two waves, spawned workers): identical game files; the wave reads
    in compare and resumes without playing again."""
    explore = _explore(monkeypatch)
    skip_without_host_dll()
    from strokeq import compare
    from strokeq.gamefile import read_game
    model = _save_student(tmp_path / "student")
    games = tmp_path / "games"
    seeds = "60501-60502"
    for wave in ("smoke-rep-a", "smoke-rep-b"):
        assert explore.main(_collect_argv(games, model, wave, seeds, "--allow-smoke", "--verify-sample", "1")) == 0
    for seed in (60501, 60502):
        a, b = _arrays(games / "smoke-rep-a" / f"{seed}.npz"), _arrays(games / "smoke-rep-b" / f"{seed}.npz")
        assert a.keys() == b.keys()
        for k in a:
            assert np.array_equal(a[k], b[k], equal_nan=a[k].dtype.kind == "f"), (seed, k)
        gf = read_game(games / "smoke-rep-a" / f"{seed}.npz")
        assert gf.meta["kind"] == "online" and gf.meta["labeller"] == "none" and gf.meta["beta"] == 0.0
        assert gf.meta["model_sha256"] == explore.sha256_file(model)
        x = gf.meta["exploration"]
        assert (x["eps"], x["eps_effective"], x["topk"], x["temp"], x["rng_key"]) == (0.1, 0.1, 5, 1.0, [1, 17])
        assert np.any(gf.explore == 1), seed  # eps 0.1 over a 120 s game explores somewhere
        assert np.all(gf.behav_logp[gf.explore == 0] == 0.0) and np.all(gf.behav_logp[gf.explore == 1] <= 0.0)
        assert np.all(gf.behav_logp[gf.explore == 1] >= np.log(1e-12))
        sent = gf.decisions["B"][:, 1]
        assert not np.any((sent[gf.explore == 1] >= OFF_LIGHT) & (sent[gf.explore == 1] < OFF_GLOBAL))
        assert np.all(gf.intended["B"] == -1) and np.all(gf.controller == 0)
    wave = games / "smoke-rep-a"
    rows = _rows(wave / "progress.jsonl")
    assert sorted(r["seed"] for r in rows) == [60501, 60502] and all(r["status"] == "ok" for r in rows)
    assert all(ROW_KEYS <= r.keys() for r in rows), ROW_KEYS - rows[0].keys()
    assert [(r["seed"], r["verified"]) for r in rows if "verified" in r] == [(60501, True)]
    assert {r["seed"]: r["explored"] for r in rows} == {s: int(read_game(wave / f"{s}.npz").explore.sum())
                                                       for s in (60501, 60502)}
    config = json.loads((wave / "config.json").read_text())
    assert config["mode"] == "explore" and config["eps"] == 0.1 and config["git"] == GIT
    summary = json.loads((wave / "summary.json").read_text())
    assert summary["n"] == 2 and summary["explored"] == sum(r["explored"] for r in rows)
    loaded = compare.load_run(wave)  # compare reads the wave folder directly (Task 2's schema)
    assert sorted(loaded) == [(60501, 0), (60502, 0)]
    assert {k[0]: v["trips"] for k, v in loaded.items()} == {r["seed"]: r["trips"] for r in rows}
    mtime = (wave / "60501.npz").stat().st_mtime_ns
    assert explore.main(_collect_argv(games, model, "smoke-rep-a", seeds, "--allow-smoke")) == 0  # resume: no game
    assert len(_rows(wave / "progress.jsonl")) == 2 and (wave / "60501.npz").stat().st_mtime_ns == mtime


class _Greedy:
    """A stand-in greedy student: always the same move."""

    def __init__(self, move):
        self.move = move

    def act(self, obs, mask):
        return self.move


def test_explore_never_samples_point_tools():
    explore = _explore()
    rng = np.random.default_rng(0)
    logits = rng.normal(size=N_ACTIONS).astype(np.float32)
    point = np.arange(OFF_LIGHT, OFF_GLOBAL)
    logits[point] += 50.0  # every point tool outranks every other move
    mask = np.zeros(N_ACTIONS, dtype=bool)
    legal = np.r_[rng.choice(OFF_LIGHT, 40, replace=False), point, OFF_GLOBAL + np.arange(6)]
    mask[legal] = True
    cand = [i for i in np.argsort(-logits.astype(np.float64), kind="stable")
            if mask[i] and not OFF_LIGHT <= i < OFF_GLOBAL][:5]
    z = logits[cand].astype(np.float64)
    logp_ref = dict(zip(cand, z - z.max() - np.log(np.exp(z - z.max()).sum())))

    student = explore.ExploringStudent(None, seed=60501, eps=1.0)  # every decision explores
    student._greedy = _Greedy(int(point[0]))
    student._logits = lambda obs: torch.from_numpy(logits)
    seen = {}
    for _ in range(3000):
        i = student.act(None, mask)
        info = student.last_info()
        assert not OFF_LIGHT <= i < OFF_GLOBAL and mask[i] and info["explore"] == 1
        assert info["logp"] == pytest.approx(logp_ref[i], abs=1e-9)
        seen[i] = seen.get(i, 0) + 1
    assert set(seen) == set(cand)  # exactly W's top-5 legal non-point moves are sampled
    for i, n in seen.items():
        assert n / 3000 == pytest.approx(np.exp(logp_ref[i]), abs=0.04)
    # eps 0: the greedy move is sent as it is, a point tool included
    greedy = explore.ExploringStudent(None, seed=60501, eps=0.0)
    greedy._greedy = _Greedy(int(point[0]))
    assert greedy.act(None, mask) == point[0] and greedy.last_info() == {"explore": 0, "logp": 0.0}
    # top-k ties are broken by the lower index
    flat = np.zeros(N_ACTIONS, dtype=np.float32)
    move, logp = explore.explore_move(flat, mask, np.random.default_rng(1), topk=5, temp=1.0)
    assert move in sorted(i for i in legal if not OFF_LIGHT <= i < OFF_GLOBAL)[:5]
    assert logp == pytest.approx(np.log(0.2))


def test_explore_greedy_quarter(host, tmp_path):
    explore = _explore()
    from strokeq.rollout import PlayStudent, rollout_game
    from strokeq.gamefile import read_game, write_dagger_game
    assert explore.ExploringStudent(None, seed=60500).eps == 0.0  # 60500 % 4 == 0
    assert explore.ExploringStudent(None, seed=60504, eps=0.3).eps == 0.0
    assert [explore.ExploringStudent(None, seed=s).eps for s in (60501, 60502, 60503)] == [0.1] * 3
    model = PlayStudent.load(_save_student(tmp_path / "student"))
    seed, cap = 60500, 300.0
    student = explore.ExploringStudent(model.model, seed=seed, flood=model.flood)  # default eps 0.10, forced to 0
    row, rec, game = rollout_game(host, seed, student, None, cap_s=cap)
    ref_row, ref_rec, _ = rollout_game(host, seed, model, None, cap_s=cap)
    assert rec["actions"] == ref_rec["actions"] and row["trips"] == ref_row["trips"]
    meta = {"seed": seed, "kind": "online", "round": None, "model": "random", "model_sha256": "0" * 64,
            "labeller": "none", "beta": 0.0, "exploration": student.exploration_meta()}
    write_dagger_game(tmp_path / f"{seed}.npz", game, meta)
    gf = read_game(tmp_path / f"{seed}.npz")
    assert len(gf.explore) == row["decisions"] > 0
    assert np.all(gf.explore == 0) and np.all(gf.behav_logp == 0.0)
    assert gf.meta["exploration"]["eps"] == 0.1 and gf.meta["exploration"]["eps_effective"] == 0.0


def test_explore_refusals(tmp_path, monkeypatch, capsys):
    explore = _explore(monkeypatch)
    model = _save_student(tmp_path / "student")
    games = tmp_path / "games"
    cases = [  # (wave, seeds, extra, a word of the refusal)
        ("pilot-x", "58700-58701", (), "PILOT_PANEL"),  # panel seeds without --panel
        ("pilot-x", "52200-52201", (), "PILOT_EXPLORE"),  # TRAIN, but not on the exploration list
        ("pilot-x", "57500", (), "PILOT_EXPLORE"),
        ("pilot-x", "57499-57500", (), "PILOT_EXPLORE"),  # straddles the list's end
        ("pilot-x", "52199-56100", (), "PILOT_EXPLORE"),  # both blocks, but not one range of the list
        ("pilot-x", "60000-60001", (), "DEV"),
        ("pilot-x", "59900", (), "HELDOUT"),
        ("pilot-x", "61000", (), "FINAL"),
        ("pilot-x", "10000", (), "avoided"),
        ("pilot-x", "60500", (), "SMOKE"),  # SMOKE only into smoke-* with --allow-smoke
        ("smoke-x", "60500", (), "allow-smoke"),
        ("smoke-x", "56100", ("--allow-smoke",), "SMOKE"),
        ("pilot-y", "56100", (), "pilot-x"),  # collect writes the exploration pool only
        ("pilot-panel-P", "56100", (), "--panel"),  # a panel wave without --panel
        ("pilot-x", "56100", ("--eps", "1.5"), "eps"),
        # --panel: PILOT_PANEL seeds only, eps 0, a pilot-panel-* wave, no smoke
        ("pilot-panel-P", "58700", ("--panel", "--eps", "0.1"), "eps"),
        ("pilot-x", "58700", ("--panel",), "pilot-panel-"),
        ("pilot-panel-", "58700", ("--panel",), "pilot-panel-"),
        ("pilot-panel-P", "56100", ("--panel",), "PILOT_PANEL"),
        ("pilot-panel-P", "59699-59700", ("--panel",), "PILOT_PANEL"),
        ("pilot-panel-P", "60000", ("--panel",), "DEV"),
        ("pilot-panel-P", "61000", ("--panel",), "FINAL"),
        ("pilot-panel-P", "59950", ("--panel",), "HELDOUT"),
        ("smoke-x", "60500", ("--panel", "--allow-smoke"), "pilot-panel-"),
    ]
    for wave, seeds, extra, word in cases:
        assert explore.main(_collect_argv(games, model, wave, seeds, *extra)) == 2, (wave, seeds, extra)
        assert word in capsys.readouterr().err, (wave, seeds, extra, word)
    assert not games.exists()  # nothing was written by a refused run
    if T13.exists():  # t13-main is a sq1-v4 model: legacy under sq1-v5
        assert explore.main(_collect_argv(games, T13, "pilot-x", "56100")) == 2
        assert "allow-legacy" in capsys.readouterr().err and not games.exists()

    # A resume with another exploration config, or at another commit, or from a dirty tree is refused.
    wave = games / "smoke-cfg"
    wave.mkdir(parents=True)
    config = explore.wave_config(model, "smoke-cfg", "explore", 0.1, 120.0, False)
    (wave / "config.json").write_text(json.dumps({**config, "git": GIT, "git_dirty": False}), encoding="utf-8")
    assert explore.main(_collect_argv(games, model, "smoke-cfg", "60500", "--allow-smoke", "--eps", "0.2")) == 2
    assert "eps" in capsys.readouterr().err
    (wave / "config.json").write_text(json.dumps({**config, "git": "a" * 40, "git_dirty": False}), encoding="utf-8")
    assert explore.main(_collect_argv(games, model, "smoke-cfg", "60500", "--allow-smoke")) == 2
    assert "code change" in capsys.readouterr().err
    monkeypatch.setattr(explore, "git_state", lambda paths=("strokeq",): (GIT, True))
    (wave / "config.json").write_text(json.dumps({**config, "git": GIT, "git_dirty": False}), encoding="utf-8")
    assert explore.main(_collect_argv(games, model, "smoke-cfg", "60500", "--allow-smoke")) == 2
    assert "uncommitted" in capsys.readouterr().err
    assert not list(wave.glob("*.npz")) and not (wave / "progress.jsonl").exists()

    # cut: dagger.prefix_cut on the wave; sub-ranges in DEV, HELDOUT, FINAL or AVOID are refused
    root = tmp_path / "cutroot"
    (root / "pilot-x").mkdir(parents=True)
    for s in (50000, 50001, 50003):
        (root / "pilot-x" / f"{s}.npz").write_bytes(b"")
    for sub in ("60000-60010", "59900-59901", "61000-61001", "10000-10001"):
        assert explore.main(["cut", "--wave", "pilot-x", "--subranges", sub, "--root", str(root)]) == 2, sub
        capsys.readouterr()
    assert explore.main(["cut", "--wave", "pilot-x", "--subranges", "50000-50005", "--root", str(root),
                         "--dry-run"]) == 0
    assert (root / "pilot-x" / "50003.npz").exists()
    assert explore.main(["cut", "--wave", "pilot-x", "--subranges", "50000-50005", "--root", str(root)]) == 0
    assert "kept 2" in capsys.readouterr().out
    assert not (root / "pilot-x" / "50003.npz").exists() and (root / "pilot-x-discard" / "50003.npz").exists()
