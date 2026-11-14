"""The teacher-data generator: resume, host errors, disk guard."""
import collections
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
    assert generate.main(_argv(tmp_path, workers=1), host_factory=flaky) == 0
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
