"""strokeq/mac-watch.sh on a temporary share: a model whose files match its sha256 file is copied (and its waiting
job started), a model with a bad sha256 file is refused and logged; --dry-run writes nothing."""
import hashlib
import os
import shutil
import subprocess
import sys
import time

import pytest

from strokeq.tests.helpers import WORKTREE

SCRIPT = WORKTREE / "strokeq" / "mac-watch.sh"
FILES = {"model.pt": b"weights\x00\x01", "config.json": b"{}\n", "g0.json": b'{"top5": 0.9}\n',
         "metrics.jsonl": b'{"kind": "train", "step": 10}\n'}


def _model(share, name, corrupt=False):
    d = share / "models" / name
    d.mkdir(parents=True)
    lines = []
    for fname, data in FILES.items():
        (d / fname).write_bytes(data)
        digest = hashlib.sha256(data).hexdigest()
        if corrupt and fname == "model.pt":
            digest = "0" * 64
        lines.append(f"{digest}  {fname}\n")
    (d / f"{name}.sha256").write_bytes("".join(lines).encode())
    return d


def _run(env, *args):
    return subprocess.run(["bash", str(SCRIPT), *args], env=env, capture_output=True, text=True, timeout=60)


def test_mac_watch_once_dry_run(tmp_path):
    if sys.platform == "win32" or shutil.which("bash") is None or shutil.which("shasum") is None:
        pytest.skip("mac-watch.sh needs bash and shasum (Mac)")
    share, out = tmp_path / "share", tmp_path / "output" / "strokeq"
    _model(share, "good")
    _model(share, "bad", corrupt=True)
    (out / "logs" / "watch-jobs").mkdir(parents=True)
    ran = tmp_path / "job-ran.txt"
    (out / "logs" / "watch-jobs" / "good.sh").write_text(f"echo ran > '{ran}'\n")
    env = {**os.environ, "SQ_SHARE": str(share), "SQ_OUTPUT": str(out), "SQ_ROOT": str(tmp_path),
           "SQPY": "/nonexistent/python"}
    share_before = sorted((p.relative_to(share), p.read_bytes()) for p in share.rglob("*") if p.is_file())

    # --once --dry-run: prints what it would do, writes nothing (no copy, no log, no pid file, no job).
    done = _run(env, "--once", "--dry-run")
    assert done.returncode == 0, done.stderr
    assert "would copy good" in done.stdout and "would start watch job" in done.stdout
    assert "REFUSED bad: sha256 mismatch" in done.stdout
    assert not (out / "models").exists()
    assert sorted(p.name for p in (out / "logs").iterdir()) == ["watch-jobs"]

    # --once: the real verify and copy.
    done = _run(env, "--once")
    assert done.returncode == 0, done.stderr
    good = out / "models" / "good"
    assert {p.name: p.read_bytes() for p in good.iterdir()} == {
        **FILES, "good.sha256": (share / "models" / "good" / "good.sha256").read_bytes()}
    assert not (out / "models" / "bad").exists()
    log = (out / "logs" / "mac-watch.log").read_text()
    assert "copied good to" in log
    assert "REFUSED bad: sha256 mismatch" in log and "model.pt" in log.split("REFUSED bad:")[1].splitlines()[0]
    for _ in range(50):  # the waiting job is started detached
        if ran.exists():
            break
        time.sleep(0.1)
    assert ran.read_text().strip() == "ran"

    # A second pass handles nothing again and does not log the refusal twice; the share is never written.
    done = _run(env, "--once")
    assert done.returncode == 0, done.stderr
    log = (out / "logs" / "mac-watch.log").read_text()
    assert log.count("copied good") == 1 and log.count("REFUSED bad") == 1
    assert sorted((p.relative_to(share), p.read_bytes()) for p in share.rglob("*") if p.is_file()) == share_before

    # A destination file with other bytes is never overwritten.
    _model(share, "clash")
    (out / "models" / "clash").mkdir()
    (out / "models" / "clash" / "model.pt").write_bytes(b"local")
    done = _run(env, "--once")
    assert done.returncode == 0, done.stderr
    assert (out / "models" / "clash" / "model.pt").read_bytes() == b"local"
    assert "REFUSED clash:" in (out / "logs" / "mac-watch.log").read_text()
