"""The long-run launcher strokeq/train.ps1 (pre-Task-13 hardening item 4), driven with a stub python that fails a
given number of times, and dry runs of stop-night.ps1 and night-queue.ps1. (The make_sample error test lives in
test_train.py on main.)"""
import shutil
import subprocess
import sys

import pytest

from strokeq.tests.helpers import WORKTREE

SCRIPT = WORKTREE / "strokeq" / "train.ps1"
# A stand-in for python: logs its arguments and the thread variables, counts its calls, and exits with the code
# listed for that call (the last code repeats).
STUB = r"""@echo off
setlocal enabledelayedexpansion
set n=0
if exist "%~dp0count.txt" set /p n=<"%~dp0count.txt"
set /a n=n+1
echo !n!>"%~dp0count.txt"
>>"%~dp0calls.txt" echo call !n! args %* OPENBLAS=%OPENBLAS_NUM_THREADS% MKL=%MKL_NUM_THREADS% UNBUF=%PYTHONUNBUFFERED%
set i=0
set code=0
for %%c in (%STUB_CODES%) do (
    set /a i=i+1
    if !i! LEQ !n! set code=%%c
)
if "%STUB_WRITE_CONFIG%"=="1" echo {}>"%STUB_OUT%\config.json"
exit /b !code!
"""


def _run(tmp_path, codes, tries=4, write_config=False, extra=()):
    if sys.platform != "win32" or shutil.which("powershell") is None:
        pytest.skip("train.ps1 needs Windows PowerShell")
    stub_dir = tmp_path / "stub"
    stub_dir.mkdir(parents=True, exist_ok=True)
    stub = stub_dir / "py stub.cmd"  # a space in the path, as in the repo's own path
    stub.write_text(STUB, encoding="ascii")
    out = tmp_path / "run out"
    env = {**__import__("os").environ, "STUB_CODES": " ".join(map(str, codes)),
           "STUB_WRITE_CONFIG": "1" if write_config else "0", "STUB_OUT": str(out)}
    done = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(SCRIPT),
                           "-Out", str(out), "-TrainArgs", "--games g --steps 10", "-Tries", str(tries),
                           "-BackoffS", "0", "-Python", str(stub), "-NoKeepAwake", *extra],
                          capture_output=True, text=True, timeout=120, env=env)
    calls = (stub_dir / "calls.txt").read_text(encoding="ascii").splitlines() if (stub_dir / "calls.txt").exists() \
        else []
    log = (out / "launcher.log").read_text(encoding="ascii")
    return done, calls, log


def test_retries_until_success(tmp_path):
    """Two crashes, then success: three tries, each exit code logged; --resume only once config.json exists; the
    thread variables are set."""
    done, calls, log = _run(tmp_path, [1, 1, 0], write_config=True)
    assert done.returncode == 0, done.stdout + done.stderr
    assert len(calls) == 3
    assert "--resume" not in calls[0] and all("--resume" in c for c in calls[1:])
    assert all("-m strokeq.train_bc --games g --steps 10 --out" in c for c in calls)
    assert all("OPENBLAS=1 MKL=8 UNBUF=1" in c for c in calls)
    assert [line.split()[-1] for line in log.splitlines() if " exit " in line] == ["1", "1", "0"]
    assert log.rstrip().endswith("done")


def test_no_retry_on_refusal_or_nonfinite(tmp_path):
    for code in (2, 5):
        done, calls, log = _run(tmp_path / str(code), [code], tries=4)
        assert done.returncode == code and len(calls) == 1, (code, calls)
        assert "not retried" in log
        assert "--resume" not in calls[0]  # no config.json yet


def test_gives_up_after_tries(tmp_path):
    done, calls, log = _run(tmp_path, [1], tries=3)
    assert done.returncode == 1 and len(calls) == 3
    assert "gave up after 3 tries" in log


def test_launcher_module_param(tmp_path):
    """A dry check of -Module (Plan 2 Task 15 Step 0): the default module is strokeq.train_bc; -Module
    strokeq.train_q is honoured, with the same arguments, --out and launcher log."""
    done, calls, log = _run(tmp_path / "default", [0])
    assert done.returncode == 0 and len(calls) == 1, done.stdout + done.stderr
    assert "-m strokeq.train_bc --games g --steps 10 --out" in calls[0]
    assert "module=strokeq.train_bc" in log
    done, calls, log = _run(tmp_path / "q", [0], extra=("-Module", "strokeq.train_q"))
    assert done.returncode == 0 and len(calls) == 1, done.stdout + done.stderr
    assert "-m strokeq.train_q --games g --steps 10 --out" in calls[0] and "strokeq.train_bc" not in calls[0]
    assert "module=strokeq.train_q" in log


# ---- stop-night.ps1 and night-queue.ps1 (Plan 2 Task 1), dry runs only ----

STOP_NIGHT = WORKTREE / "strokeq" / "stop-night.ps1"
NIGHT_QUEUE = WORKTREE / "strokeq" / "night-queue.ps1"
# Fake pids (multiples of 4, far above the pids Windows hands out in practice): an older start block, then the
# current one, and the queue's pid file.
OLD_TRAIN, OLD_AWAKE, TRAIN, AWAKE, QUEUE = 3999800, 3999804, 3999900, 3999904, 3999908


def _need_powershell():
    if sys.platform != "win32" or shutil.which("powershell") is None:
        pytest.skip("stop-night.ps1 / night-queue.ps1 need Windows PowerShell")


def _fake_run(tmp_path):
    """A run folder with launcher.log (two start blocks), ckpt.pt and metrics.jsonl, and a logs folder holding the
    queue's pid file."""
    out = tmp_path / "run dir" / "models" / "p2-c1"
    out.mkdir(parents=True)
    (out / "launcher.log").write_text(
        f"2026-11-18T21:30:00.0000000+02:00 pid {OLD_TRAIN} start: head x dirty=[] out=output\\strokeq\\models\\p2-c1\n"
        f"2026-11-18T21:30:00.1000000+02:00 keep-awake helper pid {OLD_AWAKE}\n"
        "2026-11-18T21:30:00.2000000+02:00 try 1 of 5 \n"
        f"2026-11-19T21:30:00.0000000+02:00 pid {TRAIN} start: head x dirty=[] out=output\\strokeq\\models\\p2-c1\n"
        f"2026-11-19T21:30:00.1000000+02:00 keep-awake helper pid {AWAKE}\n"
        "2026-11-19T21:30:00.2000000+02:00 try 1 of 5 --resume\n", encoding="ascii")
    (out / "ckpt.pt").write_bytes(b"not a checkpoint")
    (out / "metrics.jsonl").write_text('{"kind": "train", "step": 4200}\n')
    logs = tmp_path / "logs"
    logs.mkdir()
    (logs / "night-queue.pid").write_text(f"pid={QUEUE}\nnight=N19\n")
    return out, logs


def _stop_night(args, touch=None):
    """Run stop-night.ps1 -DryRun; when touch is a path, change its mtime once the script says it is waiting."""
    import os
    import time

    proc = subprocess.Popen(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(STOP_NIGHT),
                             *args, "-DryRun", "-PollS", "1", "-WaitS", "90", "-Python", "C:\\no\\python.exe"],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    head = []
    if touch is not None:
        for line in proc.stdout:
            head.append(line)
            if "waiting for" in line:
                break
        time.sleep(1.5)
        later = time.time() + 30
        os.utime(touch, (later, later))
    rest, _ = proc.communicate(timeout=120)
    return proc.returncode, "".join(head), rest


def _assert_names_pids_after_change(code, head, rest):
    assert code == 0, head + rest
    assert "waiting for" in head and "ckpt.pt changed" in rest, head + rest
    after = rest.split("ckpt.pt changed", 1)[1]
    pos = [after.find(f"pid {p}") for p in (QUEUE, TRAIN, AWAKE)]
    assert all(p >= 0 for p in pos) and pos == sorted(pos), after  # queue, train.ps1, keep-awake, in that order
    assert str(OLD_TRAIN) not in head + rest and str(OLD_AWAKE) not in head + rest  # only the last start block
    assert "would append" in after and "p2-c1 stopped at step ? (ckpt.pt unreadable; last logged step 4200" in after


def test_stop_night_dry_run(tmp_path):
    """-Out with a fake launcher.log: after ckpt.pt's mtime changes, -DryRun names the queue, train.ps1 and keep-awake
    pids of the last start block, in stop order, and writes nothing."""
    _need_powershell()
    out, logs = _fake_run(tmp_path)
    _assert_names_pids_after_change(*_stop_night(["-Out", str(out), "-Logs", str(logs)], touch=out / "ckpt.pt"))
    assert sorted(p.name for p in logs.iterdir()) == ["night-queue.pid"]  # no nights.md, nothing emptied


def test_stop_night_auto_dry_run(tmp_path):
    """-Auto: today's no-stop marker wins (no stopped marker either); otherwise it would write today's stopped
    marker first. An empty current-job.txt with no live queue means nothing running; with a live night-queue
    powershell (between jobs) it would stop that queue and log "stopped queue between jobs"; with a current job, -Out
    comes from current-job.txt and the pids are named after the mtime change. -DryRun writes and stops nothing.
    (Run it while no real night queue is running: a live one would be named in the nothing-running case.)"""
    import datetime

    _need_powershell()
    today = f"{datetime.date.today():%Y-%m-%d}"
    out, logs = _fake_run(tmp_path)
    (logs / "current-job.txt").write_text(f"out={out}\nname=p2-c1\nnight=N19\n")
    marker = logs / f"no-stop-{today}"
    marker.write_text("")
    code, _, text = _stop_night(["-Auto", "-Logs", str(logs)])
    assert code == 0 and "no-stop marker" in text and "not stopped" in text, text
    assert "waiting for" not in text and str(TRAIN) not in text and "stopped-" not in text
    marker.unlink()

    (logs / "current-job.txt").write_text("")
    code, _, text = _stop_night(["-Auto", "-Logs", str(logs)])
    assert code == 0 and "nothing running" in text and "waiting for" not in text, text
    assert f"would write marker {logs / ('stopped-' + today)}" in text, text
    assert "stopped queue between jobs" not in text

    # A live night-queue powershell between jobs: a stand-in whose command line names night-queue.ps1.
    queue = subprocess.Popen(["powershell", "-NoProfile", "-Command", "Start-Sleep -Seconds 120 # night-queue.ps1"])
    try:
        (logs / "night-queue.pid").write_text(f"pid={queue.pid}\nnight=N19\n")
        code, _, text = _stop_night(["-Auto", "-Logs", str(logs)])
        assert code == 0, text
        assert f"would stop night-queue powershell pid {queue.pid}" in text, text
        assert "stopped queue between jobs" in text and "would append" in text, text
        assert f"would write marker {logs / ('stopped-' + today)}" in text, text
        assert queue.poll() is None  # a dry run stops nothing
    finally:
        queue.kill()
        queue.wait(timeout=30)
    (logs / "night-queue.pid").write_text(f"pid={QUEUE}\nnight=N19\n")

    (logs / "current-job.txt").write_text(f"out={out}\nname=p2-c1\nnight=N19\n")
    _assert_names_pids_after_change(*_stop_night(["-Auto", "-Logs", str(logs)], touch=out / "ckpt.pt"))
    assert sorted(p.name for p in logs.iterdir()) == ["current-job.txt", "night-queue.pid"]  # no marker, no nights.md
    assert (logs / "current-job.txt").read_text().startswith("out=")


def test_night_queue_dry_run(tmp_path):
    """-DryRun prints, per job, the absolute train.ps1 of that job's own checkout with the absolute interpreter, then
    the copy to S:\\models\\<name>; the round job's poll comes before its job line; nothing is written. A bad jobs
    file is refused with exit 2."""
    import json

    _need_powershell()
    base = "C:\\Projects\\490 - Project"
    py = f"{base}\\mm-strokeq\\.venv\\Scripts\\python.exe"
    jobs = [{"name": "p2-c1", "checkout_sha7": "aaaaaaa", "train_args": "--games output\\strokeq\\games\\w1-clean --steps 10"},
            {"name": "p2-r1", "checkout_sha7": "bbbbbbb", "train_args": "--steps 20",
             "poll_manifest": "dagger-r1.sha256-manifest", "poll_until": "04:00",
             "no_round_marker": "dagger-r1.no-round", "closure_expect": "output\\strokeq\\logs\\R45a-closure.txt"},
            {"name": "pilot-P", "checkout_sha7": "ccccccc", "train_args": "--mode q", "module": "strokeq.train_q"}]
    logs = tmp_path / "logs"
    logs.mkdir()
    jobs_file = tmp_path / "N19.jobs.json"
    jobs_file.write_text(json.dumps(jobs))
    done = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(NIGHT_QUEUE),
                           "-Night", "N19", "-Jobs", str(jobs_file), "-Logs", str(logs), "-DryRun"],
                          capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stdout + done.stderr
    lines = [line for line in done.stdout.splitlines() if line.startswith("DRYRUN> ")]
    train = [i for i, line in enumerate(lines) if "\\strokeq\\train.ps1" in line]
    copies = [i for i, line in enumerate(lines) if line.startswith("DRYRUN> robocopy") and "S:\\models\\" in line]
    assert len(train) == 3 and len(copies) == 3, lines
    for k, (job, sha) in enumerate(zip(jobs, ("aaaaaaa", "bbbbbbb", "ccccccc"))):
        line = lines[train[k]]
        assert line.startswith(f'DRYRUN> & "{base}\\mm-run-{sha}\\strokeq\\train.ps1" -Python "{py}" '
                               f'-Out output\\strokeq\\models\\{job["name"]} -TrainArgs "{job["train_args"]}"'), line
        assert all(f"mm-run-{other}" not in line for other in ("aaaaaaa", "bbbbbbb", "ccccccc") if other != sha)
        nxt = train[k + 1] if k + 1 < len(train) else len(lines)
        assert train[k] < copies[k] < nxt, lines  # the copy follows its own job, before the next one
        assert f'"S:\\models\\{job["name"]}"' in lines[copies[k]]
    assert lines[train[2]].endswith(" -Module strokeq.train_q")
    stops = [i for i, line in enumerate(lines) if line.startswith("DRYRUN> if ") and "stopped-" in line]
    for k in range(3):  # today's stopped marker is checked right before each job line
        prev = train[k - 1] if k else -1
        assert any(prev < i < train[k] for i in stops), lines
    poll = [i for i, line in enumerate(lines) if line.startswith("DRYRUN> poll every") and "dagger-r1.sha256-manifest" in line]
    assert poll and copies[0] < poll[0] < train[1], lines
    assert any("maskcache verify" in line and "--sample 200" in line for line in lines[poll[0]:train[1]])
    assert any("strokeq.closure strokeq.train_bc" in line for line in lines[poll[0]:train[1]])
    assert list(logs.iterdir()) == []  # no nights.md, current-job.txt or pid file in a dry run

    jobs_file.write_text(json.dumps([{"name": "x", "checkout_sha7": "not-a-sha", "train_args": "--steps 1"}]))
    done = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(NIGHT_QUEUE),
                           "-Night", "N19", "-Jobs", str(jobs_file), "-Logs", str(logs), "-DryRun"],
                          capture_output=True, text=True, timeout=120)
    assert done.returncode == 2 and "bad checkout_sha7" in done.stdout, done.stdout + done.stderr
