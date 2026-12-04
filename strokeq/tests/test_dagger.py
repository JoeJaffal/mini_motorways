"""The DAgger rollout CLI (strokeq.dagger, Plan 2 Task 7): play's refusals, resume, failure handling, watchdog rows
and point-tool counts; the prefix cut; the round QA report (bar B8).

strokeq.dagger is imported inside each test, so a missing module fails every test without starting a host. The
host-playing tests run SMOKE seeds with short caps; their stub students and hosts are module-level factories,
because the game workers are spawned processes that unpickle them."""
import functools
import json
import sys
import time
from pathlib import Path

import numpy as np
import pytest

torch = pytest.importorskip("torch")

from strokeq.actions import GLOBALS, OFF_GLOBAL, OFF_LIGHT, OFF_REMOVE, OFF_ROUND  # noqa: E402
from strokeq.tests.conftest import skip_without_host_dll  # noqa: E402
from strokeq.tests.helpers import WORKTREE  # noqa: E402
from strokeq.tests.test_play import _save_student  # noqa: E402

T13 = WORKTREE / "output" / "strokeq" / "models" / "t13-main" / "model.pt"
WAIT_1 = OFF_GLOBAL + GLOBALS.index("WAIT_1")
WAIT_30 = OFF_GLOBAL + GLOBALS.index("WAIT_30")
GIT = "f" * 40
ROW_KEYS = {"seed", "status", "trips", "seconds", "terminated", "rejected", "commands", "decisions", "agree_cmd",
            "agree_wait", "deviations", "label_violations", "censored_waits", "wait_labels", "label_skips",
            "point_tool_frames", "label_wall_s", "label_wall_share", "bytes", "wall_s"}


def _dagger(monkeypatch=None):
    from strokeq import dagger
    if monkeypatch is not None:
        monkeypatch.setattr(dagger, "git_state", lambda paths=("strokeq",): (GIT, False))
    return dagger


def _play_argv(games, model, wave, seeds, *extra, labeller="markov"):
    return ["play", "--model", str(model), "--wave", wave, "--seeds", seeds, "--round", "0", "--workers", "2",
            "--labeller", labeller, "--out", str(games), "--cap-s", "60", *extra]


def _rows(path: Path) -> list[dict]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


# --- stubs (module level: the spawned workers unpickle them) --------------------------------------------------------

class Waiter:
    """Always WAIT_30 (setting B)."""
    setting = "B"

    def act(self, obs, mask):
        return WAIT_30


class Staller(Waiter):
    """Stops stepping: its first act never returns (the watchdog's stall)."""

    def act(self, obs, mask):
        time.sleep(3600)
        return WAIT_30


def stall_on_60531(job):
    return Staller() if job["seed"] == 60531 else Waiter()


class LightPlacer:
    """t13-main's moves, except: an offer of lights or roundabouts is always taken, and the first legal light or
    roundabout is placed (then never another one)."""
    setting = "B"

    def __init__(self, inner):
        self.inner = inner
        self.placed = False

    def act(self, obs, mask):
        from strokeq.frames import G_COLS
        glob = obs.frame.glob
        for i in range(2):
            col = G_COLS.index(f"offer{i}_type") if f"offer{i}_type" in G_COLS else None
            if col is not None and int(glob[col]) in (3, 4) and mask[OFF_GLOBAL + i]:
                return OFF_GLOBAL + i
        if not self.placed:
            point = np.flatnonzero(mask[OFF_LIGHT:OFF_REMOVE])
            if len(point):
                self.placed = True
                return OFF_LIGHT + int(point[0])
        return self.inner.act(obs, mask)


def light_placer(job):
    from strokeq.rollout import PlayStudent
    return LightPlacer(PlayStudent.load(T13, allow_legacy=True))


class FlakyHost:
    """A real Host whose reset raises HostError for seed 60532 always and for seed 60531 on its first attempt only
    (a marker file in folder remembers it across worker processes)."""

    def __init__(self, folder):
        from evolved_rules.host import Host
        self._host = Host()
        self._folder = Path(folder)

    def __getattr__(self, name):
        return getattr(self._host, name)

    def reset(self, seed, *args, **kwargs):
        from evolved_rules.host import HostError
        marker = self._folder / f"failed-{seed}"
        if seed == 60532 or (seed == 60531 and not marker.exists()):
            marker.touch()
            raise HostError(f"stub host error on seed {seed}")
        return self._host.reset(seed, *args, **kwargs)


# --- play ------------------------------------------------------------------------------------------------------------

def test_dagger_refusals(tmp_path, monkeypatch, capsys):
    dagger = _dagger(monkeypatch)
    model = _save_student(tmp_path / "student")
    games = tmp_path / "games"
    with pytest.raises(SystemExit) as e:  # --labeller is required and has no default
        dagger.main(["play", "--model", str(model), "--wave", "dagger-r1", "--seeds", "57500-57501", "--round", "1",
                     "--out", str(games)])
    assert e.value.code == 2 and "--labeller" in capsys.readouterr().err
    cases = [("dagger-r1", "60000-60001", (), "DEV"),
             ("dagger-r2", "59900-59901", (), "HELDOUT"),
             ("dagger-r1", "61000-61001", (), "FINAL"),
             ("smoke-x", "61000", ("--allow-smoke",), "FINAL"),
             ("dagger-r1", "10000-10001", (), "avoided"),
             ("dagger-r1", "58700-58701", (), "dagger_wave_range"),  # TRAIN, but dagger-r2's block
             ("dagger-r1x", "54300", (), "dagger_wave_range"),
             ("w2-clean", "52500-52501", (), "dagger_wave_range"),  # not a DAgger wave
             ("smoke-x", "60530-60531", (), "allow-smoke"),
             ("dagger-r1", "60530-60531", ("--allow-smoke",), "smoke-"),
             ("smoke-x", "57500-57501", ("--allow-smoke",), "SMOKE")]
    for wave, seeds, extra, word in cases:
        assert dagger.main(_play_argv(games, model, wave, seeds, *extra)) == 2, (wave, seeds)
        assert word in capsys.readouterr().err, (wave, seeds, word)
    assert dagger.main(_play_argv(games, model, "smoke-x", "60530", "--allow-smoke", "--beta", "1.5")) == 2
    assert not games.exists()  # nothing was written by a refused run

    if T13.exists():  # t13-main is a sq1-v4 model: legacy under sq1-v5
        assert dagger.main(_play_argv(games, T13, "smoke-x", "60530", "--allow-smoke")) == 2
        assert "allow-legacy" in capsys.readouterr().err and not games.exists()

    # A resume against another wave config or another commit is refused before any game starts.
    wave = games / "smoke-cfg"
    wave.mkdir(parents=True)
    config = dagger.wave_config(model, "smoke-cfg", "markov", 0.0, 0, 60.0, False)
    (wave / "config.json").write_text(json.dumps({**config, "git": GIT, "git_dirty": False}), encoding="utf-8")
    assert dagger.main(_play_argv(games, model, "smoke-cfg", "60530", "--allow-smoke", labeller="shadow")) == 2
    assert "labeller" in capsys.readouterr().err
    assert dagger.main(_play_argv(games, model, "smoke-cfg", "60530", "--allow-smoke", "--beta", "0.5")) == 2
    capsys.readouterr()
    (wave / "config.json").write_text(json.dumps({**config, "git": "a" * 40, "git_dirty": False}), encoding="utf-8")
    assert dagger.main(_play_argv(games, model, "smoke-cfg", "60530", "--allow-smoke")) == 2
    assert "code change" in capsys.readouterr().err
    monkeypatch.setattr(dagger, "git_state", lambda paths=("strokeq",): (GIT, True))
    (wave / "config.json").write_text(json.dumps({**config, "git": GIT, "git_dirty": False}), encoding="utf-8")
    assert dagger.main(_play_argv(games, model, "smoke-cfg", "60530", "--allow-smoke")) == 2  # uncommitted changes
    assert not list(wave.glob("*.npz")) and not (wave / "progress.jsonl").exists()


def test_dagger_resumes(tmp_path, monkeypatch):
    dagger = _dagger(monkeypatch)
    skip_without_host_dll()
    from strokeq.gamefile import read_game
    model = _save_student(tmp_path / "student")
    games = tmp_path / "games"
    wave = games / "smoke-resume"
    argv = _play_argv(games, model, "smoke-resume", "60530-60531", "--allow-smoke", "--verify-sample", "1",
                      labeller="shadow")
    assert dagger.main(argv) == 0
    assert sorted(p.name for p in wave.glob("*.npz")) == ["60530.npz", "60531.npz"]
    rows = _rows(wave / "progress.jsonl")
    assert sorted(r["seed"] for r in rows) == [60530, 60531] and all(r["status"] == "ok" for r in rows)
    assert all(ROW_KEYS <= r.keys() for r in rows), ROW_KEYS - rows[0].keys()
    assert [(r["seed"], r["verified"]) for r in rows if "verified" in r] == [(60530, True)]
    assert all(r["label_violations"] == 0 and r["label_skips"] >= 0 for r in rows)
    gf = read_game(wave / "60530.npz")
    assert gf.meta["kind"] == "dagger" and gf.meta["labeller"] == "shadow-v1" and gf.meta["round"] == 0
    assert gf.meta["beta"] == 0.0 and gf.meta["model_sha256"] == dagger.sha256_file(model)
    config = json.loads((wave / "config.json").read_text())
    assert config["labeller"] == "shadow" and config["git"] == GIT and config["round"] == 0
    assert {"version", "model_sha256", "beta", "encoder_hash", "policy_sha256"} <= config.keys()
    summary = json.loads((wave / "summary.json").read_text())
    assert summary["n"] == 2 and {"mean", "median", "best", "g_worker_s", "label_wall_share"} <= summary.keys()

    mtime = (wave / "60530.npz").stat().st_mtime_ns
    assert dagger.main(_play_argv(games, model, "smoke-resume", "60530-60532", "--allow-smoke", "--verify-sample",
                                  "1", labeller="shadow")) == 0
    rows = _rows(wave / "progress.jsonl")
    assert sorted(r["seed"] for r in rows) == [60530, 60531, 60532]  # only the new seed was played
    assert (wave / "60530.npz").stat().st_mtime_ns == mtime
    assert sum("verified" in r for r in rows) == 1  # the sample was already verified
    assert dagger.main(_play_argv(games, model, "smoke-resume", "60530-60532", "--allow-smoke")) == 2  # markov now


def test_dagger_survives_host_error(tmp_path, monkeypatch):
    dagger = _dagger(monkeypatch)
    skip_without_host_dll()
    model = _save_student(tmp_path / "student")
    games = tmp_path / "games"
    wave = games / "smoke-hosterr"
    flaky = functools.partial(FlakyHost, str(tmp_path))
    argv = _play_argv(games, model, "smoke-hosterr", "60530-60533", "--allow-smoke")
    assert dagger.main(argv, host_factory=flaky) == 1  # 60532 failed twice: finished, but no file
    rows = _rows(wave / "progress.jsonl")
    by_seed = {s: [r["status"] for r in rows if r["seed"] == s] for s in range(60530, 60534)}
    assert by_seed == {60530: ["ok"], 60531: ["failed", "ok"], 60532: ["failed", "failed"], 60533: ["ok"]}
    assert all(r["error_type"] == "HostError" for r in rows if r["status"] == "failed")
    assert sorted(p.stem for p in wave.glob("*.npz")) == ["60530", "60531", "60533"]
    counts = dagger.prefix_cut(wave, [(60530, 60533)], dry_run=True)
    assert (counts["kept"], counts["failed"], counts["discarded"]) == (3, 1, 0)
    assert dagger.main(argv, host_factory=flaky) == 1  # a resume plays nothing: every seed is finished
    assert len(_rows(wave / "progress.jsonl")) == len(rows)


def test_dagger_counts_point_tools(tmp_path, monkeypatch):
    dagger = _dagger(monkeypatch)
    skip_without_host_dll()
    if not T13.exists():
        pytest.skip(f"t13-main is not here ({T13})")
    games = tmp_path / "games"
    wave = games / "smoke-pt"
    argv = _play_argv(games, T13, "smoke-pt", "60530", "--allow-smoke", "--allow-legacy", "--cap-s", "900")
    code = dagger.main(argv, student_factory=light_placer)
    rows = _rows(wave / "progress.jsonl")
    assert code == 0, [{k: r.get(k) for k in ("status", "error", "trips", "seconds", "kinds")} for r in rows]
    row = rows[0]
    assert row["status"] == "ok" and row["point_tool_frames"] > 0, {k: row.get(k) for k in ("seconds", "kinds")}
    report = dagger.qa([wave], min_verify=0)
    assert report["point_tool_held"] == 1, report and (games / "smoke-pt-held" / "60530.npz").exists()
    assert not (wave / "60530.npz").exists() and report["waves"]["smoke-pt"]["games"] == 0


def test_dagger_timeout_writes_failed_row(tmp_path, monkeypatch):
    dagger = _dagger(monkeypatch)
    skip_without_host_dll()
    model = _save_student(tmp_path / "student")
    games = tmp_path / "games"
    wave = games / "smoke-stall"
    argv = _play_argv(games, model, "smoke-stall", "60530-60533", "--allow-smoke", "--stall-s", "20")
    assert dagger.main(argv, student_factory=stall_on_60531) == 1
    rows = _rows(wave / "progress.jsonl")
    stalls = [r for r in rows if r["seed"] == 60531]
    assert [r["status"] for r in stalls] == ["stall", "stall"]  # the game and its one retry
    assert all(r["wall_s"] >= 20 for r in stalls)
    assert sorted(r["seed"] for r in rows if r["status"] == "ok") == [60530, 60532, 60533]
    counts = dagger.prefix_cut(wave, [(60530, 60533)], dry_run=False)
    assert (counts["kept"], counts["failed"], counts["discarded"]) == (3, 1, 0)
    summary = json.loads((wave / "summary.json").read_text())
    assert summary["status_counts"]["stall"] == 2 and summary["wall_max_s"] is not None


# --- cut ---------------------------------------------------------------------------------------------------------------

def _touch_games(wave: Path, seeds) -> None:
    wave.mkdir(parents=True, exist_ok=True)
    for s in seeds:
        (wave / f"{s}.npz").write_bytes(b"x")


def test_prefix_cut(tmp_path, capsys):
    dagger = _dagger()
    wave = tmp_path / "w"
    _touch_games(wave, [0, 1, 2, 4, 5, 7, 8, 9, 20, 21, 22])
    rows = [{"seed": 3, "status": "failed"}, {"seed": 3, "status": "timeout"}, {"seed": 6, "status": "stall"}]
    (wave / "progress.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    dry = dagger.prefix_cut(wave, [(0, 9), (20, 22)], dry_run=True)
    assert (dry["kept"], dry["failed"], dry["discarded"]) == (8, 1, 3)
    assert dry["subranges"]["0-9"]["first_gap"] == 6 and dry["subranges"]["20-22"]["first_gap"] is None
    assert len(list(wave.glob("*.npz"))) == 11 and not (tmp_path / "w-discard").exists()
    out = dagger.prefix_cut(wave, [(0, 9), (20, 22)], dry_run=False)
    assert {k: out[k] for k in ("kept", "failed", "discarded")} == {k: dry[k] for k in ("kept", "failed", "discarded")}
    assert sorted(int(p.stem) for p in wave.glob("*.npz")) == [0, 1, 2, 4, 5, 20, 21, 22]
    assert sorted(int(p.stem) for p in (tmp_path / "w-discard").glob("*.npz")) == [7, 8, 9]
    # the CLI: a second cut finds nothing more to move
    assert dagger.main(["cut", "--wave", "w", "--subranges", "0-9,20-22", "--root", str(tmp_path)]) == 0
    printed = capsys.readouterr().out
    assert "kept 8" in printed and "failed 1" in printed and "discarded 0" in printed


# --- qa ----------------------------------------------------------------------------------------------------------------

def _qa_row(seed, status="ok", **extra):
    row = {"seed": seed, "status": status, "trips": 400 + seed % 100, "seconds": 900.0, "terminated": True,
           "rejected": 0, "commands": 50, "decisions": 200, "agree_cmd": 0.8, "agree_wait": 0.9, "deviations": 20,
           "steps": 1000, "label_violations": 0, "censored_waits": 3, "wait_labels": 100, "label_skips": 0,
           "point_tool_frames": 0, "label_wall_s": 10.0, "game_wall_s": 100.0, "label_wall_share": 0.1,
           "bytes": 300_000, "wall_s": 101.0}
    if status != "ok":
        row = {"seed": seed, "status": status, "wall_s": 30.0}
    row.update(extra)
    return row


def _qa_wave(root: Path, name: str, files: dict[str, list[dict]], configs=("config.json",)) -> Path:
    wave = root / name
    wave.mkdir(parents=True)
    for fname, rows in files.items():
        (wave / fname).write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        _touch_games(wave, sorted({r["seed"] for r in rows if r["status"] == "ok"}))
    cfg = {"version": "sq1-v5", "wave": name, "labeller": "shadow", "beta": 0.0, "round": 1,
           "model_sha256": "0" * 64, "encoder_hash": "e" * 64, "policy_sha256": "p" * 64, "git": GIT}
    for c in configs:
        (wave / c).write_text(json.dumps(cfg), encoding="utf-8")
    return wave


def test_qa_flags_illegal_share(tmp_path):
    dagger = _dagger()
    rows = [_qa_row(s, verified=True, label_skips=3) for s in range(60500, 60510)]  # 30 of 2,000: 1.5%
    wave = _qa_wave(tmp_path, "smoke-ill", {"progress.jsonl": rows})
    report = dagger.qa([wave], min_verify=10)
    assert report["label_skip_share"] == pytest.approx(0.015)
    assert report["trainable"] is False and any("illegal" in r for r in report["reasons"])
    rows = [_qa_row(s, verified=True, label_skips=1) for s in range(60500, 60510)]  # 0.5%
    wave = _qa_wave(tmp_path, "smoke-ok", {"progress.jsonl": rows})
    report = dagger.qa([wave], min_verify=10)
    assert report["trainable"] is True, report["reasons"]
    out = tmp_path / "qa.json"
    assert dagger.main(["qa", "--wave", "smoke-ill", "--out", str(out), "--root", str(tmp_path)]) == 1
    assert json.loads(out.read_text())["trainable"] is False


def test_qa_reads_all_progress_files(tmp_path):
    dagger = _dagger()
    local = [_qa_row(s, **({"verified": True} if s < 60510 else {})) for s in range(60500, 60512)]
    m4 = ([_qa_row(s, **({"verified": True} if s < 60530 else {})) for s in range(60520, 60532)]
          + [_qa_row(60532, "stall"), _qa_row(60532, verified=False)]
          + [_qa_row(60533, "failed", error_type="HostError"), _qa_row(60533, "timeout")])
    wave = _qa_wave(tmp_path, "smoke-two", {"progress.jsonl": local, "progress-m4.jsonl": m4},
                    configs=("config.json", "config-m4.json"))
    report = dagger.qa([wave], min_verify=10)
    machines = report["machines"]
    assert set(machines) == {"local", "m4"}
    assert machines["local"]["ok"] == 12 and machines["m4"]["ok"] == 13
    assert machines["local"]["verified"] == 10 and machines["local"]["verify_failed"] == 0
    assert machines["m4"]["verified"] == 11 and machines["m4"]["verify_failed"] == 1
    assert machines["m4"]["failures"] == {"HostError": 1, "other": 0, "stall": 1, "timeout": 1}
    assert report["waves"]["smoke-two"]["games"] == 25 and report["trainable"] is False
    assert any("m4" in r and "verif" in r for r in report["reasons"])


def test_qa_reads_unlogged_files(tmp_path):
    """An .npz without an ok row (written just before a kill) counts from its meta and is held for point tools."""
    dagger = _dagger()
    rows = [_qa_row(s, verified=True) for s in range(60500, 60510)]
    wave = _qa_wave(tmp_path, "smoke-unlogged", {"progress.jsonl": rows})
    for seed, ptf, viol in ((60510, 0, 0), (60511, 2, 0), (60512, 0, 1)):
        meta = {"seed": seed, "kind": "dagger", "trips": 300, "seconds": 900.0, "terminated": True, "steps": 1000,
                "point_tool_frames": ptf, "counters": {"label_violations": viol}}
        meta_bytes = np.frombuffer(json.dumps(meta).encode("utf-8"), dtype=np.uint8)
        with open(wave / f"{seed}.npz", "wb") as f:
            np.savez(f, meta=meta_bytes)
    report = dagger.qa([wave], min_verify=10)
    assert report["point_tool_held"] == 1 and (tmp_path / "smoke-unlogged-held" / "60511.npz").exists()
    w = report["waves"]["smoke-unlogged"]
    assert w["games"] == 12 and w["unlogged"] == 2 and report["warnings"]
    assert report["totals"]["label_violations"] == 1  # reported, never a gate (R43c)


class BlockingHost:
    """A host that never finishes starting; after a second it sends SIGINT to the parent (the 19:00 kill -INT)."""

    def __init__(self):
        import os
        import signal
        time.sleep(1.0)
        os.kill(os.getppid(), signal.SIGINT)
        time.sleep(3600)


@pytest.mark.skipif(sys.platform == "win32", reason="os.kill(pid, SIGINT) terminates the parent outright on Windows (POSIX-only test)")
def test_dagger_interrupt_drops_inflight(tmp_path, monkeypatch):
    """SIGINT (the cut's kill -INT): exit 130, no row for the game in flight, summary.json written, no worker left,
    PYTHONHASHSEED and the SIGINT handler restored. No simulator is started."""
    import multiprocessing
    import os
    import signal
    dagger = _dagger(monkeypatch)
    model = _save_student(tmp_path / "student")
    games = tmp_path / "games"
    monkeypatch.delenv("PYTHONHASHSEED", raising=False)
    handler = signal.getsignal(signal.SIGINT)
    argv = _play_argv(games, model, "smoke-int", "60530", "--allow-smoke") + ["--workers", "1"]
    assert dagger.main(argv, host_factory=BlockingHost) == 130
    wave = games / "smoke-int"
    assert (wave / "progress.jsonl").read_text() == "" and not list(wave.glob("*.npz"))
    assert json.loads((wave / "summary.json").read_text())["status_counts"]["ok"] == 0
    assert multiprocessing.active_children() == []
    assert "PYTHONHASHSEED" not in os.environ and signal.getsignal(signal.SIGINT) is handler


def test_backfill_skips_other_machines_files(tmp_path):
    """After the M4's files and progress-m4.jsonl are copied in, a resume back-fills only this machine's orphans."""
    dagger = _dagger()
    wave = _qa_wave(tmp_path, "smoke-bf", {"progress.jsonl": [_qa_row(60500)],
                                           "progress-m4.jsonl": [_qa_row(60520), _qa_row(60521)]})
    meta = {"seed": 60501, "kind": "dagger", "trips": 300, "seconds": 900.0, "terminated": True, "steps": 10,
            "point_tool_frames": 0, "counters": {"label_violations": 0}}
    with open(wave / "60501.npz", "wb") as f:
        np.savez(f, meta=np.frombuffer(json.dumps(meta).encode("utf-8"), dtype=np.uint8))
    local = _rows(wave / "progress.jsonl")
    assert [r["seed"] for r in dagger.backfill_rows(wave, local)] == [60501]


# --- R43c: label violations are reported, and count as illegal-label skips ----------------------------------------

def test_qa_label_violations_reported_not_gated(tmp_path):
    dagger = _dagger()
    local = [_qa_row(s, verified=True, label_violations=2 if s == 60500 else 0, label_skips=2 if s == 60500 else 0)
             for s in range(60500, 60510)]
    m4 = [_qa_row(s, verified=True, label_violations=1 if s == 60520 else 0, label_skips=1 if s == 60520 else 0)
          for s in range(60520, 60530)]
    wave = _qa_wave(tmp_path, "smoke-viol", {"progress.jsonl": local, "progress-m4.jsonl": m4},
                    configs=("config.json", "config-m4.json"))
    report = dagger.qa([wave], min_verify=10)
    assert report["trainable"] is True, report["reasons"]
    assert not any("violation" in r for r in report["reasons"])
    assert report["label_violations"] == 3 and report["totals"]["label_violations"] == 3
    assert report["machines"]["local"]["label_violations"] == 2 and report["machines"]["m4"]["label_violations"] == 1
    assert report["waves"]["smoke-viol"]["label_violations"] == 3


class _ViolatingMarkov:
    """Installed in the worker by violating_student: every 4th Markov label is replaced by an illegal remove (a
    label violation, counted as the Markov labeller counts its own)."""

    @staticmethod
    def install():
        from strokeq import rollout
        from strokeq.actions import decode, to_request
        if getattr(rollout._MarkovLabeller, "_violating", False):
            return
        original = rollout._MarkovLabeller.label

        def label(self):
            out = original(self)
            self._calls = getattr(self, "_calls", 0) + 1
            if self._calls % 4:
                return out
            legal = self._session.masks.get("legal")
            bad = np.flatnonzero(~legal[OFF_REMOVE:OFF_GLOBAL])
            if not len(bad):
                return out
            i = OFF_REMOVE + int(bad[0])
            self.label_violations += 1
            self._burst += 1
            self._open = True
            return i, to_request(decode(i)), self._burst

        rollout._MarkovLabeller.label = label
        rollout._MarkovLabeller._violating = True


class Wait1(Waiter):
    """Always WAIT_1: every primitive step is a decision, so every label violation is a decision's label."""

    def act(self, obs, mask):
        return WAIT_1


def violating_student(job):
    _ViolatingMarkov.install()
    return Wait1()


def test_label_skips_match_trainer(tmp_path, monkeypatch):
    """label_skips counts exactly the decisions train_bc's make_sample skips under reason "label", label violations
    included (R43c)."""
    dagger = _dagger(monkeypatch)
    skip_without_host_dll()
    from strokeq import train_bc
    model = _save_student(tmp_path / "student")
    games = tmp_path / "games"
    wave = games / "smoke-viol"
    argv = _play_argv(games, model, "smoke-viol", "60530-60531", "--allow-smoke", "--cap-s", "120")
    assert dagger.main(argv, student_factory=violating_student) == 0
    rows = {r["seed"]: r for r in _rows(wave / "progress.jsonl")}
    for seed, row in rows.items():
        g = train_bc._Game(str(wave / f"{seed}.npz"), "B")
        n = len(g.gf.intended["B"])
        trainer = sum(train_bc.make_sample(g, k, "B", True)[1] == "label" for k in range(n))
        assert row["label_skips"] == trainer, (seed, row["label_skips"], trainer)
        assert row["label_violations"] > 0 and trainer > 0, (seed, row["label_violations"], trainer)
    report = dagger.qa([wave], min_verify=0)
    assert report["label_violations"] == sum(r["label_violations"] for r in rows.values())
    assert not any("violation" in r for r in report["reasons"])


# --- stage ------------------------------------------------------------------------------------------------------------

PIN = WORKTREE / "output" / "strokeq" / "games" / "smoke-pin"
PIN_CACHE = WORKTREE / "output" / "strokeq" / "maskcache" / "smoke-pin"
NQ_LINE = __import__("re").compile(r"^([0-9a-fA-F]{64})  (.+)$")
NQ_REL = __import__("re").compile(r"^(games|maskcache)/([A-Za-z0-9._-]+)/[^/]+$")


def _night_queue_layout(manifest: Path, set_dir: Path) -> list[str]:
    """The training queue's manifest checks (layout before the pull, then every hash), and robocopy /E's view:
    every file of the set is in the manifest. Returns the games waves."""
    import hashlib
    data = manifest.read_bytes()
    assert b"\r" not in data and not data.startswith(b"\xef\xbb\xbf") and data.endswith(b"\n")
    lines = [x for x in data.decode("utf-8").split("\n") if x.strip()]
    assert lines
    waves, listed = [], set()
    for line in lines:
        m = NQ_LINE.match(line)
        assert m, line
        rel = m.group(2)
        assert rel.startswith("./"), rel
        rel = rel[2:]
        r = NQ_REL.match(rel)
        assert r and ".." not in rel, rel
        if r.group(1) == "games" and r.group(2) not in waves:
            waves.append(r.group(2))
        assert hashlib.sha256((set_dir / rel).read_bytes()).hexdigest() == m.group(1).lower(), rel
        listed.add(rel)
    on_disk = {p.relative_to(set_dir).as_posix() for p in set_dir.rglob("*") if p.is_file()}
    assert on_disk == listed, on_disk ^ listed
    assert waves
    return waves


def _pin_wave(root: Path, name: str, n: int = 3) -> list[str]:
    if not PIN.is_dir() or not PIN_CACHE.is_dir():
        pytest.skip(f"smoke-pin games or caches are not here ({PIN})")
    import shutil
    stems = sorted(p.stem for p in PIN.glob("*.npz"))[:n]
    (root / "games" / name).mkdir(parents=True)
    (root / "maskcache" / name).mkdir(parents=True)
    for s in stems:
        shutil.copy2(PIN / f"{s}.npz", root / "games" / name / f"{s}.npz")
        shutil.copy2(PIN_CACHE / f"{s}.npz", root / "maskcache" / name / f"{s}.npz")
    for extra in ("progress.jsonl", "summary.json"):
        shutil.copy2(PIN / extra, root / "games" / name / extra)
    (root / "games" / name / "config.json").write_text("{}", encoding="utf-8")
    (root / "games" / name / "config-m4.json").write_text("{}", encoding="utf-8")
    (root / "games" / name / "progress-m4.jsonl").write_text("", encoding="utf-8")
    (root / "games" / name / "60999.verify.txt").write_text("not staged", encoding="utf-8")
    return stems


def test_stage_builds_night_queue_set(tmp_path, capsys):
    dagger = _dagger()
    root, share = tmp_path / "out", tmp_path / "share"
    share.mkdir()
    stems_a = _pin_wave(root, "smoke-a")
    stems_b = _pin_wave(root, "smoke-b", 2)
    argv = ["stage", "--wave", "smoke-a", "--wave", "smoke-b", "--set", "set-1", "--share", str(share),
            "--maskcache", str(root / "maskcache"), "--root", str(root / "games")]
    assert dagger.main(argv) == 0
    set_dir, manifest = share / "set-1", share / "set-1.sha256-manifest"
    assert manifest.exists() and not (share / "set-1.sha256-manifest.tmp").exists()
    assert _night_queue_layout(manifest, set_dir) == ["smoke-a", "smoke-b"]
    for wave, stems in (("smoke-a", stems_a), ("smoke-b", stems_b)):
        names = {p.name for p in (set_dir / "games" / wave).iterdir()}
        assert names == {f"{s}.npz" for s in stems} | {"progress.jsonl", "progress-m4.jsonl", "summary.json",
                                                        "config.json", "config-m4.json"}
        assert {p.name for p in (set_dir / "maskcache" / wave).iterdir()} == {f"{s}.npz" for s in stems}
    capsys.readouterr()
    assert dagger.main(argv) == 2  # staged sets are never modified
    assert "exists" in capsys.readouterr().err

    (root / "maskcache" / "smoke-b" / f"{stems_b[0]}.npz").unlink()
    argv2 = [a if a != "set-1" else "set-2" for a in argv]
    assert dagger.main(argv2) == 2  # a game without its cache
    assert "cache" in capsys.readouterr().err
    assert not (share / "set-2").exists() and not list(share.glob("set-2.sha256-manifest*"))
