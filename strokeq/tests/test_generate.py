"""The teacher-data generator: resume, host errors, other errors, orphan files, kind/eps checks, disk guard."""
import collections
import hashlib
import json

from evolved_rules.host import Host, HostError
from strokeq import generate
from strokeq.gamefile import read_game
from strokeq.tests.conftest import skip_without_host_dll
from strokeq.tests.helpers import WORKTREE

POLICY = "tree:" + str(WORKTREE / "evolved_rules" / "seeds" / "gp7" / "cma1_3tree.txt")
SEEDS = "60527-60529"
GiB = 1024 ** 3


def _argv(out, workers: int, cap_s: float = 150.0) -> list[str]:
    return ["--wave", "t", "--seeds", SEEDS, "--kind", "clean", "--policy", POLICY, "--workers", str(workers),
            "--out", str(out), "--cap-s", str(cap_s)]


def _progress(wave_dir) -> list[dict]:
    path = wave_dir / "progress.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def test_generator_resumes(tmp_path):
    skip_without_host_dll()
    wave = tmp_path / "t"
    assert generate.main(_argv(tmp_path, workers=2)) == 0  # the spawn pool
    assert sorted(p.name for p in wave.glob("*.npz")) == ["60527.npz", "60528.npz", "60529.npz"]
    first = _progress(wave)
    assert sorted(r["seed"] for r in first) == [60527, 60528, 60529]
    assert all(r["status"] == "ok" and r["bytes"] > 0 for r in first)
    config = json.loads((wave / "config.json").read_text())
    assert config["wave"] == "t" and config["kind"] == "clean" and config["gate"] is True
    sha = hashlib.sha256((WORKTREE / "evolved_rules" / "seeds" / "gp7" / "cma1_3tree.txt").read_bytes()).hexdigest()
    assert config["policy_sha256"] == sha and "perturb_scheme" not in config
    assert read_game(wave / "60527.npz").meta["policy_sha256"] == sha

    (wave / "60528.npz").unlink()
    (wave / "60529.npz.tmp").write_bytes(b"stale")
    assert generate.main(_argv(tmp_path, workers=1)) == 0
    assert [r["seed"] for r in _progress(wave)[3:]] == [60528]
    assert sorted(p.name for p in wave.iterdir() if p.suffix != ".jsonl" and p.suffix != ".json") == [
        "60527.npz", "60528.npz", "60529.npz"]
    gf = read_game(wave / "60528.npz")
    assert gf.meta["seed"] == 60528 and gf.meta["kind"] == "clean" and gf.meta["seconds"] >= 150.0

    # A resume with different settings is refused before any game is played.
    assert generate.main(_argv(tmp_path, workers=1, cap_s=200.0)) != 0
    assert len(_progress(wave)) == 4


class _Flaky:
    """Host factory whose hosts raise HostError on the 50th call of the 2nd game (counted across hosts)."""

    def __init__(self):
        self.games = 0
        self.hosts = 0

    def __call__(self):
        self.hosts += 1
        factory = self

        class FlakyHost(Host):
            def call(self, **request):
                if request["command"] == "reset":
                    factory.games += 1
                    self.n = 0
                self.n += 1
                if factory.games == 2 and self.n == 50:
                    raise HostError("injected")
                return super().call(**request)

        return FlakyHost()


def test_generator_survives_host_error(tmp_path):
    skip_without_host_dll()
    flaky = _Flaky()
    assert generate.main(_argv(tmp_path, workers=1), host_factory=flaky) == generate.EXIT_GAMES_FAILED == 4
    rows = {r["seed"]: r for r in _progress(tmp_path / "t")}
    assert rows[60528]["status"] == "failed" and "injected" in rows[60528]["error"]
    assert rows[60527]["status"] == rows[60529]["status"] == "ok"
    assert sorted(p.name for p in (tmp_path / "t").glob("*.npz")) == ["60527.npz", "60529.npz"]
    assert flaky.hosts == 2  # the worker's host was restarted after the failure


def test_generator_disk_guard(tmp_path, monkeypatch, capsys):
    usage = collections.namedtuple("usage", "total used free")
    monkeypatch.setattr(generate.shutil, "disk_usage", lambda path: usage(100 * GiB, 93 * GiB, 7 * GiB))

    def no_host():
        raise AssertionError("no game may start under the disk floor")

    assert generate.main(_argv(tmp_path, workers=1), host_factory=no_host) != 0
    assert "8 GB" in capsys.readouterr().err
    assert list((tmp_path / "t").glob("*.npz")) == []
    assert _progress(tmp_path / "t") == []


def test_generator_survives_other_errors(tmp_path, monkeypatch, capsys):
    """Any exception in a game (not only a HostError) fails that game only: status "error" with the traceback in
    the progress row and the log, the other games are played, and the run exits EXIT_GAMES_FAILED."""
    real = generate.play_teacher_game

    def broken(host, seed, *args, **kwargs):
        if seed == 60528:
            raise ValueError("injected bug")
        return real(host, seed, *args, **kwargs)

    monkeypatch.setattr(generate, "play_teacher_game", broken)
    monkeypatch.setattr(generate, "_sleep", lambda s: (_ for _ in ()).throw(AssertionError("no back-off")))
    assert generate.main(_argv(tmp_path, workers=1, cap_s=30.0), host_factory=_host_or_skip) == 4
    rows = {r["seed"]: r for r in _progress(tmp_path / "t")}
    assert rows[60528]["status"] == "error" and "ValueError: injected bug" in rows[60528]["error"]
    assert "Traceback" in rows[60528]["error"]
    assert rows[60527]["status"] == rows[60529]["status"] == "ok"
    assert "Traceback" in capsys.readouterr().out


def _host_or_skip():
    skip_without_host_dll()
    return Host()


def test_generator_memory_error_backs_off(tmp_path, monkeypatch):
    """A MemoryError fails the game like any error, and the worker waits 60-120 s before its next game."""
    def oom(*args, **kwargs):
        raise MemoryError("injected")

    slept = []
    monkeypatch.setattr(generate, "play_teacher_game", oom)
    monkeypatch.setattr(generate, "_sleep", slept.append)

    class NoHost:
        def close(self):
            pass

    assert generate.main(_argv(tmp_path, workers=1), host_factory=NoHost) == 4
    rows = _progress(tmp_path / "t")
    assert [r["status"] for r in rows] == ["error"] * 3 and all("MemoryError" in r["error"] for r in rows)
    assert len(slept) == 3 and all(60 <= s <= 120 for s in slept)


def test_generator_backfills_orphans(tmp_path, monkeypatch):
    """At start-up every .npz without an ok progress row gets one from its meta (backfilled: true), and it is not
    played again."""
    skip_without_host_dll()
    assert generate.main(_argv(tmp_path, workers=1, cap_s=30.0)) == 0
    wave = tmp_path / "t"
    rows = _progress(wave)
    kept = [r for r in rows if r["seed"] != 60528]
    (wave / "progress.jsonl").write_text("".join(json.dumps(r) + "\n" for r in kept))

    def no_game(*args, **kwargs):
        raise AssertionError("an orphan .npz was played again")

    monkeypatch.setattr(generate, "play_teacher_game", no_game)
    assert generate.main(_argv(tmp_path, workers=1, cap_s=30.0)) == 0
    after = _progress(wave)
    assert len(after) == 3
    back = after[-1]
    assert back["seed"] == 60528 and back["status"] == "ok" and back["backfilled"] is True
    meta = read_game(wave / "60528.npz").meta
    assert back["trips"] == meta["trips"] and back["bytes"] == (wave / "60528.npz").stat().st_size
    assert back["skipped_noops"] == meta["skipped_noops"]


def test_generator_kind_eps_cross_check(tmp_path, capsys):
    """kind eps needs eps != 0 and every other kind eps == 0; refused before anything is written."""
    def no_host():
        raise AssertionError("refused runs start no host")

    argv = _argv(tmp_path, workers=1)
    eps_zero = [a if a != "clean" else "eps" for a in argv]
    assert generate.main(eps_zero, host_factory=no_host) == 2
    assert generate.main(argv + ["--eps", "0.15"], host_factory=no_host) == 2
    assert "eps" in capsys.readouterr().err
    assert not (tmp_path / "t").exists()


def test_generator_eps_config_records_scheme(tmp_path):
    """An eps wave's config.json and game meta record perturb_scheme (ruling R17); a config.json written before
    the scheme existed is refused, while a clean config.json without the additive policy_sha256 key resumes."""
    skip_without_host_dll()
    argv = [a if a != "clean" else "eps" for a in _argv(tmp_path, workers=1, cap_s=20.0)] + ["--eps", "0.15",
                                                                                              "--seeds", "60527"]
    assert generate.main(argv) == 0
    wave = tmp_path / "t"
    config = json.loads((wave / "config.json").read_text())
    assert config["perturb_scheme"] == "per-decision-v1" and config["kind"] == "eps"
    assert read_game(wave / "60527.npz").meta["perturb_scheme"] == "per-decision-v1"
    old = {k: v for k, v in config.items() if k != "perturb_scheme"}
    (wave / "config.json").write_text(json.dumps(old))
    assert generate.main(argv) == 2

    clean = tmp_path / "c"
    clean_argv = _argv(tmp_path, workers=1, cap_s=20.0) + ["--seeds", "60527"]
    clean_argv[1] = "c"
    assert generate.main(clean_argv) == 0
    old = {k: v for k, v in json.loads((clean / "config.json").read_text()).items() if k != "policy_sha256"}
    (clean / "config.json").write_text(json.dumps(old))
    assert generate.main(clean_argv) == 0
