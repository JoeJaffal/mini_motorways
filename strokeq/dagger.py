"""DAgger rounds (Plan 2 Task 7): parallel student rollouts labelled by the shadow (or Markov) teacher, the
outcome-independent prefix cut, and the round QA report of bar B8.

    python -m strokeq.dagger play --model MODEL --wave WAVE --seeds A-B --round N --workers 6
                                  --labeller shadow|markov [--beta 0] [--verify-sample 10] [--allow-legacy]
                                  [--allow-smoke]
    python -m strokeq.dagger cut --wave WAVE --subranges A-B[,C-D] [--dry-run]
    python -m strokeq.dagger qa --wave WAVE [--wave ...] --out JSON [--min-verify 10] [--min-fresh 300]
    python -m strokeq.dagger stage --wave WAVE [--wave ...] --set NAME --share DIR [--maskcache DIR]

play: each worker (a rollout.watched_pool process) loads the model on CPU (torch threads 1) as rollout.PlayStudent,
builds the teacher policy with make_policy("tree:evolved_rules/seeds/gp7/cma1_3tree.txt") (sha256 checked), plays
rollout.rollout_game(host, seed, student, labeller, policy=policy, beta=beta) and writes
output/strokeq/games/<WAVE>/<seed>.npz with gamefile.write_dagger_game (kind dagger; labeller "shadow-v1" or
"markov"). One progress.jsonl row per game attempt, in compare's schema (seed, status, trips, seconds, terminated,
rejected, commands) plus rollout_game's row (decisions, steps, agree_cmd / agree_wait, deviations, the labeller's
counters with label_violations, point_tool_frames, label_wall_s, game_wall_s) and censored_waits, wait_labels,
label_skips (decisions train_bc skips under SKIPS reason "label": a label outside the action index or one the
frame's setting-B mask forbids), label_wall_share, bytes, wall_s (the game and its file; replay verification is
apart, verify_s) and, for the sampled games, verified. --labeller is required and has no default.

The wave folder gets config.json (version, wave, labeller, beta, round, model and its sha256, encoder_hash, the
policy sha256, cap_s, allow_legacy, the git head; a resume whose values differ is refused; --seeds and --workers
are not compared, so one wave takes a machine's sub-ranges and a resume may add seeds) and summary.json (this
machine's rows: mean / median / best + n, status counts, wall max and p99, the g of bar B3 from busy worker-seconds
(workers x 3600 x n / sum wall_s) and from this run's wall time, label wall share, MB/game, agreement, deviation
rate, censored-wait share, label-skip share, label_violations, point-tool games, verifications).

Watchdog (Global Constraints): games run through rollout.watched_pool; a stall (no primitive step for 120 s) or a
backstop hit (1,800 s) kills the worker and writes a row with status "stall" or "timeout"; an exception in a game
(HostError included: error_type, host_error) writes status "failed" and restarts that worker's host. A failed game
is retried once, at once, in a one-worker watched pool beside the main pool (so the prefix moves past it within
about one game's time; it briefly runs workers + 1 processes). Two failed rows make a seed finished for cut and
for resume. Resume skips seeds with an .npz (an .npz without an ok row, written just before a crash, gets one from
its meta: backfilled) and removes stale .npz.tmp files. No game starts while the wave's disk has under 8 GB free
(the worker checks before each game; such a game writes no row, the run stops with exit 3). --verify-sample N
replay-verifies (evolved_rules.verify) the N lowest seeds still to play, less those this wave already verified, so
the sample lies in the kept prefix; a failed verification's output goes to <WAVE>-verify/<seed>.verify.txt.

Refused (exit 2): seeds in DEV, HELDOUT, FINAL or an avoided block, always; SMOKE seeds without --allow-smoke or
into a wave not named smoke-*, and a smoke-* wave with any seed outside SMOKE; any other wave whose
seeds.dagger_wave_range is None or does not hold every seed; a model of another version without --allow-legacy
(play.model_settings and model.load_model) or with a wait setting other than B; uncommitted changes under strokeq/;
a resume with another config or at another git head (no override flag exists). Exit 0 when every seed has its
.npz, 1 when some seed ended with two failed rows, 3 at the disk floor, 130 when interrupted (SIGINT or SIGTERM;
the in-flight games are killed and write no row; summary.json is still written).

cut: per sub-range keeps the longest prefix of seeds in which every seed has an .npz or two failed rows (in any
progress*.jsonl of the wave); the .npz files of the sub-range after its first gap move to <WAVE>-discard/. Seed
order only, never the outcome. Files outside the given sub-ranges are not touched. Mask caches of moved games
(output/strokeq/maskcache/<WAVE>/<seed>.npz) are left where they are.

qa: the B8 report over one round's waves (fresh dagger-rN and re-use dagger-rNx apart). It reads every
progress*.jsonl of each wave (progress.jsonl is machine "local", progress-<m>.jsonl machine <m>, e.g. the M4's
progress-m4.jsonl) and config*.json (all must agree), moves the games with point_tool_frames > 0 to <WAVE>-held/
(ruling R33), and counts only games whose .npz is in the wave folder (progress rows outlive the cut). Gates
(trainable; ruling R43c replaced B8's "label_violations = 0" term): illegal-label skips <= 1% of the round's
decisions (pooled over its waves; label_skips holds every decision train_bc skips under reason "label", so a
decision whose label is a label violation counts here); per
machine at least --min-verify replay verifications, all passing; consistent configs; an .npz without an ok row
is counted from its meta (trips, label_violations, point_tool_frames: it is held like the others) and warned about; with a fresh dagger wave in
the round, at least --min-fresh (300) fresh games (the 600 target's shortfall is reported). Exit 0 trainable, 1 not,
2 for a missing wave. label_violations is reported per round, per wave and per machine, never as a gate.

stage: copies a round's cut waves into a staged set on the share, in the layout strokeq/night-queue.ps1 pulls:
DIR/NAME/games/<wave>/ gets every .npz of the wave folder plus its config*.json, progress*.jsonl and summary.json
(nothing else: no -discard, -held or -verify folders, no .verify.txt), DIR/NAME/maskcache/<wave>/ the mask cache of
every game (maskcache.check: a missing or stale cache refuses the stage before anything is copied). Each copied
file is hashed after the copy and compared with its source. The LF manifest ("<sha256>  ./games/<wave>/<file>" and
"./maskcache/<wave>/<file>", sorted, no BOM) is written to DIR/NAME.sha256-manifest.tmp and renamed to
DIR/NAME.sha256-manifest last, so its presence means the set is complete. Refused (exit 2): an existing DIR/NAME or
manifest (staged sets are never modified; a fix gets a new name), a set or wave name outside [A-Za-z0-9._-], a
wave without .npz files or with stale .npz.tmp files, a game without a valid cache.

    python -m strokeq.dagger stage --wave WAVE [--wave ...] --set NAME --share DIR
                                   [--maskcache output/strokeq/maskcache]
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import queue
import shutil
import signal
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path

import numpy as np

from strokeq import seeds as seed_blocks
from strokeq.runlog import git_state, read_jsonl, repair_jsonl, write_json
from strokeq.version import STROKEQ_VERSION

GAMES_DIR = Path("output") / "strokeq" / "games"
REPO = Path(__file__).resolve().parents[1]
POLICY_FILE = REPO / "evolved_rules" / "seeds" / "gp7" / "cma1_3tree.txt"
POLICY_SHA256 = "4e946a5dd5149802d2978949f8e0201ef369af3b4bfc34192f97e3c981fa7c38"
LABELLER_META = {"shadow": "shadow-v1", "markov": "markov"}
RESUME_KEYS = ("version", "wave", "labeller", "beta", "round", "model_sha256", "encoder_hash", "policy_sha256",
               "cap_s", "allow_legacy")
QA_CONFIG_KEYS = ("version", "labeller", "beta", "round", "model_sha256", "encoder_hash", "policy_sha256", "git")
MIN_FREE_GB = 8
GiB = 1024 ** 3
STALL_S, BACKSTOP_S = 120.0, 1800.0
FAILED = ("failed", "stall", "timeout")  # statuses of a failed attempt (a disk-floor skip writes no row)
EXIT_REFUSED, EXIT_DISK, EXIT_INTERRUPTED = 2, 3, 130
FRESH_TARGET = 600


class Refused(ValueError):
    """An input the CLI will not use (exit 2)."""


# --- small helpers ------------------------------------------------------------------------------------------------

def sha256_file(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def parse_range(spec: str) -> tuple[int, int]:
    """An inclusive range "A-B" (or a single seed "A") as (A, B)."""
    lo_text, sep, hi_text = spec.strip().partition("-")
    try:
        lo, hi = int(lo_text), int(hi_text) if sep else int(lo_text)
    except ValueError:
        raise Refused(f"not an integer or an inclusive range A-B: {spec!r}") from None
    if lo > hi:
        raise Refused(f"empty range {spec!r}")
    return lo, hi


def parse_subranges(spec) -> list[tuple[int, int]]:
    """ "A-B,C-D" (or a list of such strings or of (A, B) pairs) as [(A, B), (C, D)]."""
    if isinstance(spec, str):
        spec = [s for s in spec.split(",") if s.strip()]
    out = [tuple(s) if isinstance(s, (tuple, list)) else parse_range(s) for s in spec]
    if not out:
        raise Refused("no sub-range given")
    return [(int(a), int(b)) for a, b in out]


def _status_rows(wave_dir: Path) -> dict[str, list[dict]]:
    """{progress file stem: its rows} for every progress*.jsonl of a wave (a crash tail is dropped, not rewritten)."""
    return {p.stem: read_jsonl(p, log=lambda m: print(m, file=sys.stderr))[0]
            for p in sorted(Path(wave_dir).glob("progress*.jsonl"))}


def _failed_attempts(rows) -> dict[int, int]:
    out: dict[int, int] = {}
    for r in rows:
        if r.get("status") in FAILED:
            out[int(r["seed"])] = out.get(int(r["seed"]), 0) + 1
    return out


def _stats(values) -> dict:
    v = np.asarray(list(values), dtype=float)
    if not len(v):
        return {"n": 0, "mean": None, "median": None, "best": None}
    return {"n": int(len(v)), "mean": float(v.mean()), "median": float(np.median(v)), "best": float(v.max())}


def _ratio(num, den):
    return float(num) / float(den) if den else None


def _mean_of(rows, key):
    vals = [r[key] for r in rows if r.get(key) is not None]
    return float(np.mean(vals)) if vals else None


def game_stats(ok: list[dict]) -> dict:
    """The per-game aggregates every report shows (ok rows only)."""
    trips = _stats(r["trips"] for r in ok)
    return {**trips,
            "decisions": int(sum(r.get("decisions") or 0 for r in ok)),
            "label_skips": int(sum(r.get("label_skips") or 0 for r in ok)),
            "label_skip_share": _ratio(sum(r.get("label_skips") or 0 for r in ok),
                                       sum(r.get("decisions") or 0 for r in ok)),
            "label_violations": int(sum(r.get("label_violations") or 0 for r in ok)),
            "agree_cmd": _mean_of(ok, "agree_cmd"), "agree_wait": _mean_of(ok, "agree_wait"),
            "deviation_rate": _ratio(sum(r.get("deviations") or 0 for r in ok), sum(r.get("steps") or 0 for r in ok)),
            "censored_wait_share": _ratio(sum(r.get("censored_waits") or 0 for r in ok),
                                          sum(r.get("wait_labels") or 0 for r in ok)),
            "label_wall_share": _ratio(sum(r.get("label_wall_s") or 0.0 for r in ok),
                                       sum(r.get("game_wall_s") or 0.0 for r in ok)),
            "mb_per_game": _mean_of([{"mb": r["bytes"] / 1e6} for r in ok if r.get("bytes")], "mb"),
            "point_tool_games": int(sum((r.get("point_tool_frames") or 0) > 0 for r in ok)),
            "rejected_rate": _ratio(sum(r.get("rejected") or 0 for r in ok), sum(r.get("commands") or 0 for r in ok))}


# --- play: refusals and the wave config ---------------------------------------------------------------------------

def seed_refusal(wave: str, seeds: list[int], allow_smoke: bool) -> str | None:
    """Why play may not put seeds into wave, or None."""
    for name in ("DEV", "HELDOUT", "FINAL"):
        block = getattr(seed_blocks, name)
        bad = [s for s in seeds if s in block]
        if bad:
            return (f"seed {bad[0]} ({len(bad)} in all) is in {name} {block.start}-{block.stop - 1}: never played "
                    "into a DAgger wave")
    bad = [s for s in seeds if any(s in r for r in seed_blocks.AVOID)]
    if bad:
        return f"seed {bad[0]} ({len(bad)} in all) is in an avoided block (seeds.AVOID)"
    smoke = seed_blocks.SMOKE
    if wave.startswith("smoke-"):
        if not allow_smoke:
            return f"wave {wave!r} is a smoke wave: pass --allow-smoke"
        bad = [s for s in seeds if s not in smoke]
        if bad:
            return (f"seed {bad[0]} ({len(bad)} in all) is outside SMOKE {smoke.start}-{smoke.stop - 1}: a smoke-* "
                    "wave takes SMOKE seeds only")
        return None
    bad = [s for s in seeds if s in smoke]
    if bad:
        return (f"seed {bad[0]} is in SMOKE: SMOKE seeds go only into a wave named smoke-* (with --allow-smoke), "
                f"not into {wave!r}")
    rng = seed_blocks.dagger_wave_range(wave)
    if rng is None:
        return (f"wave {wave!r} has no seeds.dagger_wave_range (DAgger waves: "
                f"{sorted({**seed_blocks.DAGGER_FRESH, **seed_blocks.DAGGER_REUSE_MAX})}, or smoke-*)")
    bad = [s for s in seeds if s not in rng]
    if bad:
        return (f"seed {bad[0]} ({len(bad)} in all) is outside seeds.dagger_wave_range({wave!r}) = "
                f"{rng.start}-{rng.stop - 1}")
    return None


def wave_config(model, wave: str, labeller: str, beta: float, round_: int, cap_s: float, allow_legacy: bool) -> dict:
    """The wave settings a resume must match (RESUME_KEYS) plus the model path, as play writes them."""
    from strokeq.model import encoder_hash
    return {"version": STROKEQ_VERSION, "wave": wave, "labeller": labeller, "beta": float(beta), "round": int(round_),
            "model": str(model), "model_sha256": sha256_file(model), "encoder_hash": encoder_hash(),
            "policy_sha256": POLICY_SHA256, "cap_s": float(cap_s), "allow_legacy": bool(allow_legacy)}


def _load_model_settings(model: Path, allow_legacy: bool) -> dict:
    from strokeq.model import load_model
    from strokeq.play import model_settings
    settings = model_settings(model, allow_legacy)
    load_model(model, allow_legacy=allow_legacy)
    return settings


# --- play: the worker side ----------------------------------------------------------------------------------------

_CACHE: dict = {}


def _policy():
    if "policy" not in _CACHE:
        from evolved_rules.evaluate import make_policy
        sha = sha256_file(POLICY_FILE)
        if sha != POLICY_SHA256:
            raise RuntimeError(f"{POLICY_FILE}: sha256 {sha} is not the teacher's {POLICY_SHA256}")
        _CACHE["policy"] = make_policy("tree:" + str(POLICY_FILE))
    return _CACHE["policy"]


def _student(job: dict):
    factory = job.get("student_factory")
    if factory is not None:
        return factory(job)
    if _CACHE.get("student_path") != job["model"]:
        import torch
        from strokeq.rollout import PlayStudent
        torch.set_num_threads(1)
        _CACHE["student"] = PlayStudent.load(job["model"], allow_legacy=job["allow_legacy"])
        _CACHE["student_path"] = job["model"]
    return _CACHE["student"]


def _default_host():
    from evolved_rules.host import Host
    return Host()


def _host(factory):
    if _CACHE.get("host") is None:
        _CACHE["host"] = factory()
    return _CACHE["host"]


def _drop_host() -> None:
    host = _CACHE.pop("host", None)
    if host is not None:
        try:
            host.close()
        except Exception:  # noqa: BLE001 - a broken host is dropped; the next game starts a new one
            pass


class MaskRecorder:
    """Wraps a rollout student and keeps, per student decision, the legality of its first-step label and of the
    wait actions under the setting-B mask rollout_game passes to act (the frame's legal mask), so label_skips needs
    no mask recomputation. Everything else is the wrapped student's."""

    def __init__(self, student):
        from strokeq.actions import GLOBALS, OFF_GLOBAL
        self._student = student
        self.setting = getattr(student, "setting", "B")
        self.wait_1 = OFF_GLOBAL + GLOBALS.index("WAIT_1")
        self.label = -1
        self.records: list[tuple[int, bool, np.ndarray]] = []

    def __getattr__(self, name):  # last_info etc., only when the wrapped student has them
        if name.startswith("_"):
            raise AttributeError(name)
        return getattr(self._student, name)

    def observe_label(self, label) -> None:
        self.label = int(label)
        if hasattr(self._student, "observe_label"):
            self._student.observe_label(label)

    def act(self, obs, mask) -> int:
        lab = self.label
        self.records.append((lab, bool(0 <= lab < len(mask) and mask[lab]), np.array(mask[self.wait_1:], copy=True)))
        return self._student.act(obs, mask)


def label_skips(intended: np.ndarray, dg, recorder: MaskRecorder) -> int:
    """The decisions train_bc's make_sample skips under reason "label": intended outside the action index or
    forbidden by the frame's setting-B legal mask."""
    from strokeq.actions import N_ACTIONS
    from strokeq.mask import legal_mask
    wait_1 = recorder.wait_1
    student = np.flatnonzero(np.asarray(dg.controller) == 0)
    if len(student) != len(recorder.records):
        raise RuntimeError(f"label_skips: {len(student)} student decisions, {len(recorder.records)} acts recorded")
    legal: dict[int, bool] = {}
    for d, (lab, lab_legal, waits) in zip(student, recorder.records):
        it = int(intended[d])
        if not 0 <= it < N_ACTIONS:
            legal[d] = False
        elif it >= wait_1:
            legal[d] = bool(waits[it - wait_1])
        elif it == lab:
            legal[d] = lab_legal
    skips = 0
    for d in range(len(intended)):
        if d not in legal:  # a labeller-controlled decision (beta), or a command label that is not the first-step one
            it = int(intended[d])
            legal[d] = 0 <= it < N_ACTIONS and bool(legal_mask(dg.frames[d], "B")[it])
        skips += not legal[d]
    return skips


def _verify(wave_dir: Path, seed: int, recording: dict, heartbeat) -> tuple[bool | None, float]:
    """Replay-verify a recording (the heartbeat keeps beating meanwhile: verification steps no game)."""
    from evolved_rules.verify import verify_recording
    done = threading.Event()

    def beat() -> None:
        while not done.wait(5.0):
            heartbeat()

    threading.Thread(target=beat, daemon=True).start()
    t0 = time.monotonic()
    try:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / f"{seed}.json"
            path.write_text(json.dumps(recording), encoding="utf-8")
            try:
                passed, output = verify_recording(path)
            except RuntimeError as e:  # a verifier fault, not a verdict
                passed, output = None, str(e)
    finally:
        done.set()
    if passed is not True:
        folder = wave_dir.parent / f"{wave_dir.name}-verify"
        folder.mkdir(exist_ok=True)
        (folder / f"{seed}.verify.txt").write_text(output, encoding="utf-8")
    return passed, round(time.monotonic() - t0, 1)


def play_job(job: dict, heartbeat) -> dict:
    """One watched game (module level: watched_pool spawns its workers)."""
    seed = job["seed"]
    wave_dir = Path(job["wave_dir"])
    free = shutil.disk_usage(wave_dir).free
    if free < MIN_FREE_GB * GiB:
        return {"status": "disk", "free_gb": round(free / GiB, 2)}
    start = time.monotonic()
    try:
        from strokeq import gamefile
        from strokeq.rollout import rollout_game
        host = _host(job.get("host_factory") or _default_host)
        student = MaskRecorder(_student(job))
        row, recording, dg = rollout_game(host, seed, student, job["labeller"], policy=_policy(), beta=job["beta"],
                                          cap_s=job["cap_s"], heartbeat=heartbeat)
        meta = {"seed": seed, "kind": "dagger", "round": job["round"], "model": job["model"],
                "model_sha256": job["model_sha256"], "labeller": LABELLER_META[job["labeller"]],
                "beta": job["beta"]}
        path = wave_dir / f"{seed}.npz"
        size = gamefile.write_dagger_game(path, dg, meta)
        with np.load(path) as z:
            intended, censored = z["intended_B"], z["wait_censored_B"]
        skips = label_skips(intended, dg, student)
        wait_labels = int(np.sum(intended >= student.wait_1))
    except Exception as e:  # noqa: BLE001 - a failed game is a row; it is retried once
        from evolved_rules.host import HostError
        _drop_host()
        return {"status": "failed", "error_type": type(e).__name__, "host_error": isinstance(e, HostError),
                "error": traceback.format_exc()[-2000:], "wall_s": round(time.monotonic() - start, 1)}
    out = {"status": "ok", **row, "censored_waits": int(np.sum(censored)), "wait_labels": wait_labels,
           "label_skips": int(skips),
           "label_wall_share": _ratio(row["label_wall_s"], row["game_wall_s"]), "bytes": int(size),
           "wall_s": round(time.monotonic() - start, 1)}
    if job.get("verify"):
        out["verified"], out["verify_s"] = _verify(wave_dir, seed, recording, heartbeat)
    return out


# --- play: the parent side ----------------------------------------------------------------------------------------

def backfill_rows(wave_dir: Path, rows: list[dict]) -> list[dict]:
    """Rows from the meta of .npz files that have no ok row (a game written just before a crash or a kill), neither
    in rows nor in any progress*.jsonl of the wave (so files copied in with another machine's progress-<m>.jsonl
    are never back-filled into this machine's progress.jsonl)."""
    ok = {int(r["seed"]) for r in rows if r.get("status") == "ok"}
    ok |= {int(r["seed"]) for rs in _status_rows(wave_dir).values() for r in rs if r.get("status") == "ok"}
    out = []
    for path in sorted(wave_dir.glob("*.npz")):
        if not path.stem.isdigit() or int(path.stem) in ok:
            continue
        with np.load(path) as z:
            meta = json.loads(z["meta"].tobytes().decode("utf-8"))
        counters = meta.get("counters") or {}
        out.append({"seed": int(path.stem), "status": "ok", "backfilled": True, "trips": meta.get("trips"),
                    "seconds": meta.get("seconds"), "terminated": meta.get("terminated"), "rejected": None,
                    "commands": None, "steps": meta.get("steps"), "point_tool_frames": meta.get("point_tool_frames"),
                    "label_violations": counters.get("label_violations"), "bytes": path.stat().st_size})
    return out


def summarize(rows: list[dict], workers: int, played: int = 0, run_wall_s: float | None = None) -> dict:
    """summary.json of one machine's progress rows (per seed its ok row; failed attempts counted apart)."""
    latest: dict[int, dict] = {}
    for r in rows:
        s = int(r["seed"])
        if r.get("status") == "ok" or s not in latest or latest[s].get("status") != "ok":
            latest[s] = r
    ok = [r for r in latest.values() if r.get("status") == "ok"]
    walls = np.array([r["wall_s"] for r in rows if r.get("wall_s") is not None], dtype=float)
    ok_walls = [r["wall_s"] for r in ok if r.get("wall_s") is not None and not r.get("backfilled")]
    verified = [r for r in rows if "verified" in r]
    out = {"version": STROKEQ_VERSION, **game_stats(ok),
           "seeds_failed_twice": sorted(s for s, n in _failed_attempts(rows).items()
                                        if n >= 2 and latest[s].get("status") != "ok"),
           "status_counts": {s: sum(r.get("status") == s for r in rows) for s in ("ok",) + FAILED},
           "wall_max_s": float(walls.max()) if len(walls) else None,
           "wall_p99_s": float(np.percentile(walls, 99)) if len(walls) else None,
           "sum_wall_s": float(sum(ok_walls)), "workers": workers,
           "g_worker_s": workers * 3600.0 * len(ok_walls) / sum(ok_walls) if ok_walls and sum(ok_walls) else None,
           "g_wall": played * 3600.0 / run_wall_s if run_wall_s and played else None,
           "verified": len(verified), "verify_failed": sorted(int(r["seed"]) for r in verified
                                                             if r["verified"] is not True)}
    return out


def _refuse(msg: str) -> int:
    print(f"refused: {msg}", file=sys.stderr)
    return EXIT_REFUSED


def _raise_interrupt(signum, frame):
    raise KeyboardInterrupt(f"signal {signum}")


def play(args, host_factory=None, student_factory=None) -> int:
    try:
        lo, hi = parse_range(args.seeds)
    except Refused as e:
        return _refuse(str(e))
    seeds = list(range(lo, hi + 1))
    wave = args.wave
    if not wave or wave != Path(wave).name or wave in (".", ".."):
        return _refuse(f"--wave {wave!r} is not a plain folder name")
    if args.workers < 1:
        return _refuse("--workers must be at least 1")
    if not 0.0 <= args.beta <= 1.0:
        return _refuse(f"--beta {args.beta} is not in [0, 1]")
    if args.verify_sample < 0:
        return _refuse("--verify-sample must be at least 0")
    why = seed_refusal(wave, seeds, args.allow_smoke)
    if why:
        return _refuse(why)
    model = Path(args.model)
    try:
        settings = _load_model_settings(model, args.allow_legacy)
    except (ValueError, OSError, KeyError) as e:
        return _refuse(f"{model}: {e}")
    if settings["setting"] != "B":
        return _refuse(f"{model}: the student's wait setting is {settings['setting']!r}, not 'B' (DAgger files are "
                       "setting B only)")
    config = wave_config(model, wave, args.labeller, args.beta, args.round, args.cap_s, args.allow_legacy)
    git, dirty = git_state(("strokeq",))
    if dirty:
        return _refuse("uncommitted changes under strokeq/: play runs only from a clean (pinned) checkout")
    wave_dir = Path(args.out) / wave
    config_path = wave_dir / "config.json"
    written = None
    if config_path.exists():
        written = json.loads(config_path.read_text(encoding="utf-8"))
        diff = {k: (written.get(k), config[k]) for k in RESUME_KEYS if written.get(k) != config[k]}
        if diff:
            return _refuse(f"{config_path} was written with other settings: "
                           + ", ".join(f"{k} {a!r} (now {b!r})" for k, (a, b) in diff.items()))
        if written.get("git") != git or written.get("git_dirty"):
            return _refuse(f"{wave_dir} would resume across a code change (wave at git "
                           f"{str(written.get('git'))[:12]}, now {git[:12]}); no override exists")

    wave_dir.mkdir(parents=True, exist_ok=True)
    started = time.strftime("%Y-%m-%dT%H:%M:%S")
    runs = (written or {}).get("runs", []) + [{"seeds": args.seeds, "workers": args.workers, "started": started}]
    write_json(config_path, {**config, "git": git, "git_dirty": dirty, "verify_sample": args.verify_sample,
                             "runs": runs})
    for stale in wave_dir.glob("*.npz.tmp"):
        stale.unlink()
    progress_path = wave_dir / "progress.jsonl"
    rows = repair_jsonl(progress_path)
    orphans = backfill_rows(wave_dir, rows)
    if orphans:
        with open(progress_path, "a", encoding="utf-8") as f:
            f.writelines(json.dumps(r) + "\n" for r in orphans)
        rows += orphans
        print(f"wave {wave}: back-filled progress rows for {len(orphans)} .npz file(s) without one: "
              f"{[r['seed'] for r in orphans][:20]}", flush=True)

    failed = _failed_attempts(rows)
    todo = [s for s in seeds if not (wave_dir / f"{s}.npz").exists() and failed.get(s, 0) < 2]
    need = max(0, args.verify_sample - sum("verified" in r for r in rows))
    verify = set(todo[:need])
    free = shutil.disk_usage(wave_dir).free
    if todo and free < MIN_FREE_GB * GiB:
        print(f"stopping: {free / GiB:.1f} GB free on the disk of {wave_dir} is under the {MIN_FREE_GB} GB floor",
              file=sys.stderr)
        return EXIT_DISK
    print(f"wave {wave}: {len(seeds) - len(todo)} of {len(seeds)} seeds finished, {len(todo)} to play on "
          f"{min(args.workers, max(len(todo), 1))} worker(s), labeller {args.labeller}, beta {args.beta}", flush=True)

    base = {"wave_dir": str(wave_dir), "model": str(model), "model_sha256": config["model_sha256"],
            "allow_legacy": bool(args.allow_legacy), "labeller": args.labeller, "beta": float(args.beta),
            "round": int(args.round), "cap_s": float(args.cap_s), "host_factory": host_factory,
            "student_factory": student_factory}
    jobs = [{**base, "seed": s, "attempt": failed.get(s, 0) + 1, "verify": s in verify} for s in todo]

    from strokeq.rollout import watched_pool
    old_hashseed = os.environ.get("PYTHONHASHSEED")
    os.environ["PYTHONHASHSEED"] = "0"  # as generate and evolved_rules.evaluate: inherited by the spawned workers
    lock = threading.Lock()
    stop, disk_hit = threading.Event(), threading.Event()
    retries: queue.Queue = queue.Queue()
    played = 0
    t0 = time.monotonic()
    interrupted = False
    main_thread = threading.current_thread() is threading.main_thread()
    old_handlers = {}
    if main_thread:
        old_handlers = {signal.SIGINT: signal.signal(signal.SIGINT, signal.default_int_handler),
                        signal.SIGTERM: signal.signal(signal.SIGTERM, _raise_interrupt)}

    with open(progress_path, "a", encoding="utf-8") as progress:
        def record(job: dict, result: dict) -> None:
            nonlocal played
            with lock:
                if stop.is_set():
                    return
                if result.get("status") == "disk":
                    if not disk_hit.is_set():
                        print(f"stopping: {result.get('free_gb')} GB free on the disk of {wave_dir} is under the "
                              f"{MIN_FREE_GB} GB floor; no new game starts", file=sys.stderr, flush=True)
                    disk_hit.set()
                    return
                row = {"seed": job["seed"], **result, "attempt": job["attempt"]}
                rows.append(row)
                progress.write(json.dumps(row) + "\n")
                progress.flush()
                played += row["status"] == "ok"
                print(f"{row['seed']} {row['status']} trips={row.get('trips')} decisions={row.get('decisions')} "
                      f"wall={row.get('wall_s')}s attempt={job['attempt']}"
                      + (f" verified={row['verified']}" if "verified" in row else "")
                      + (f" error={row.get('error', '')[-200:]!r}" if row["status"] != "ok" else ""), flush=True)
                if row["status"] != "ok" and job["attempt"] < 2:
                    retries.put({**job, "attempt": job["attempt"] + 1})

        def retry_loop() -> None:
            while True:
                job = retries.get()
                if job is None or stop.is_set():
                    return
                if disk_hit.is_set():
                    continue
                with contextlib.closing(watched_pool(play_job, [job], 1, stall_s=args.stall_s,
                                                     cap_s=args.backstop_s)) as pool:
                    for j, result in pool:
                        record(j, result)

        retry_thread = threading.Thread(target=retry_loop, name="dagger-retry", daemon=True)
        retry_thread.start()
        try:
            if jobs:
                with contextlib.closing(watched_pool(play_job, jobs, args.workers, stall_s=args.stall_s,
                                                     cap_s=args.backstop_s)) as pool:
                    for j, result in pool:
                        record(j, result)
            retries.put(None)
            retry_thread.join()
        except KeyboardInterrupt:
            interrupted = True
            stop.set()
            retries.put(None)
            print(f"wave {wave}: interrupted; the games in flight are dropped (no row)", file=sys.stderr, flush=True)
        finally:
            for sig, handler in old_handlers.items():
                signal.signal(sig, handler)
            if old_hashseed is None:
                os.environ.pop("PYTHONHASHSEED", None)
            else:
                os.environ["PYTHONHASHSEED"] = old_hashseed

    summary = summarize(rows, args.workers, played, time.monotonic() - t0)
    write_json(wave_dir / "summary.json", summary)
    print(f"wave {wave}: {json.dumps(summary)}", flush=True)
    if interrupted:
        return EXIT_INTERRUPTED
    if disk_hit.is_set():
        return EXIT_DISK
    return 0 if all((wave_dir / f"{s}.npz").exists() for s in seeds) else 1


# --- cut ----------------------------------------------------------------------------------------------------------

def prefix_cut(wave_dir, subranges, dry_run: bool = False) -> dict:
    """Per sub-range (inclusive (A, B) pairs or "A-B" strings), keep the longest prefix of seeds that each have an
    .npz in wave_dir or two failed rows in its progress*.jsonl; move the sub-range's .npz files after the first gap
    to <wave>-discard/ (dry_run: count only, touch nothing). Returns the counts per sub-range and in total."""
    wave_dir = Path(wave_dir)
    if not wave_dir.is_dir():
        raise Refused(f"{wave_dir}: no such wave folder")
    failed = _failed_attempts(r for rows in _status_rows(wave_dir).values() for r in rows)
    discard = wave_dir.parent / f"{wave_dir.name}-discard"
    out = {"wave": wave_dir.name, "dry_run": bool(dry_run), "kept": 0, "failed": 0, "discarded": 0, "subranges": {}}
    for lo, hi in parse_subranges(subranges):
        sub = {"kept": 0, "failed": 0, "discarded": 0, "first_gap": None}
        for s in range(lo, hi + 1):
            path = wave_dir / f"{s}.npz"
            if sub["first_gap"] is None:
                if path.exists():
                    sub["kept"] += 1
                elif failed.get(s, 0) >= 2:
                    sub["failed"] += 1
                else:
                    sub["first_gap"] = s
            elif path.exists():
                sub["discarded"] += 1
                if not dry_run:
                    discard.mkdir(exist_ok=True)
                    os.replace(path, discard / path.name)
        out["subranges"][f"{lo}-{hi}"] = sub
        for k in ("kept", "failed", "discarded"):
            out[k] += sub[k]
    return out


# --- qa -----------------------------------------------------------------------------------------------------------

def _machine(stem: str) -> str:
    return "local" if stem == "progress" else stem[len("progress-"):]


def _wave_kind(name: str) -> str:
    if name in seed_blocks.DAGGER_FRESH:
        return "fresh"
    if name in seed_blocks.DAGGER_REUSE_MAX:
        return "reuse"
    return "smoke" if name.startswith("smoke-") else "other"


def qa(waves, min_verify: int = 10, min_fresh: int = 300, max_skip_share: float = 0.01) -> dict:
    """Bar B8's report over one round's wave folders (and the R33 hold of point-tool games); see the module doc."""
    reasons: list[str] = []
    warnings: list[str] = []
    machines: dict[str, dict] = {}
    report_waves: dict[str, dict] = {}
    kept_all: list[dict] = []
    by_kind: dict[str, list[dict]] = {}
    held_total = 0
    configs_seen: dict[str, dict] = {}
    for wave_dir in map(Path, waves):
        if not wave_dir.is_dir():
            raise Refused(f"{wave_dir}: no such wave folder")
        name = wave_dir.name
        files = _status_rows(wave_dir)
        if not files:
            reasons.append(f"{name}: no progress*.jsonl")
        # configs: every config*.json of every wave of the round must agree on the labelling settings
        for cpath in sorted(wave_dir.glob("config*.json")):
            cfg = json.loads(cpath.read_text(encoding="utf-8"))
            configs_seen[f"{name}/{cpath.name}"] = {k: cfg.get(k) for k in QA_CONFIG_KEYS}
        # per machine: rows, failures, verifications
        seen_by: dict[int, str] = {}
        ok_rows: dict[int, dict] = {}
        for stem, rows in files.items():
            m = machines.setdefault(_machine(stem), {"rows": 0, "ok": 0, "failures": {"HostError": 0, "other": 0,
                                                                                     "stall": 0, "timeout": 0},
                                                     "seeds_failed_twice": 0, "verified": 0, "verify_failed": 0,
                                                     "label_violations": 0, "wall_max_s": None})
            clash = sorted({int(r["seed"]) for r in rows} & set(seen_by))
            if clash:
                reasons.append(f"{name}: {stem}.jsonl and {seen_by[clash[0]]}.jsonl share {len(clash)} seeds "
                               f"(first {clash[0]})")
            seen_by.update({int(r["seed"]): stem for r in rows})
            m["rows"] += len(rows)
            for r in rows:
                status = r.get("status")
                if status == "ok":
                    m["ok"] += 1
                    m["label_violations"] += int(r.get("label_violations") or 0)
                    ok_rows[int(r["seed"])] = r
                elif status in ("stall", "timeout"):
                    m["failures"][status] += 1
                elif r.get("host_error") or r.get("error_type") in ("HostError", "ScenarioRejected"):
                    m["failures"]["HostError"] += 1
                else:
                    m["failures"]["other"] += 1
                if "verified" in r:
                    m["verified"] += 1
                    m["verify_failed"] += r["verified"] is not True
                if r.get("wall_s") is not None:
                    m["wall_max_s"] = max(m["wall_max_s"] or 0.0, float(r["wall_s"]))
            m["seeds_failed_twice"] += sum(1 for s, n in _failed_attempts(rows).items()
                                           if n >= 2 and not any(int(r["seed"]) == s and r.get("status") == "ok"
                                                                 for r in rows))
        # .npz files without an ok row (written just before a kill): their meta stands in for the row
        for r in backfill_rows(wave_dir, list(ok_rows.values())):
            ok_rows[r["seed"]] = r
        # R33: games with point tools leave the wave
        held_dir = wave_dir.parent / f"{name}-held"
        for s, r in sorted(ok_rows.items()):
            path = wave_dir / f"{s}.npz"
            if (r.get("point_tool_frames") or 0) > 0 and path.exists():
                held_dir.mkdir(exist_ok=True)
                os.replace(path, held_dir / path.name)
        held = sorted(int(p.stem) for p in held_dir.glob("*.npz")) if held_dir.is_dir() else []
        held_total += len(held)
        present = sorted(int(p.stem) for p in wave_dir.glob("*.npz") if p.stem.isdigit())
        unlogged = [s for s in present if ok_rows[s].get("backfilled")]
        if unlogged:
            warnings.append(f"{name}: {len(unlogged)} .npz file(s) without an ok progress row (first "
                            f"{unlogged[0]}); trips, label_violations and point tools come from their meta, "
                            "their other game statistics are missing")
        kept = [ok_rows[s] for s in present]
        kind = _wave_kind(name)
        report_waves[name] = {"kind": kind, "games": len(present), "unlogged": len(unlogged), "held": len(held),
                              **game_stats(kept)}
        kept_all += kept
        by_kind.setdefault(kind, []).extend(kept)

    distinct = {json.dumps(v, sort_keys=True) for v in configs_seen.values()}
    if len(distinct) > 1:
        reasons.append(f"the waves' config files disagree: {configs_seen}")
    totals = game_stats(kept_all)
    # R43c: label violations are reported, never a gate; their decisions are illegal labels the trainer skips
    # (skipped_label), so they sit inside label_skips and the pooled bar below.
    share = totals["label_skip_share"]
    if share is not None and share > max_skip_share:
        reasons.append(f"illegal-label skips {totals['label_skips']} of {totals['decisions']} decisions "
                       f"({100 * share:.2f}%) > {100 * max_skip_share:g}%")
    for name, m in sorted(machines.items()):
        if m["verified"] < min_verify:
            reasons.append(f"machine {name}: {m['verified']} replay verifications, fewer than {min_verify}")
        if m["verify_failed"]:
            reasons.append(f"machine {name}: {m['verify_failed']} replay verification(s) failed")
    fresh = sum(w["games"] for w in report_waves.values() if w["kind"] == "fresh")
    has_fresh = any(w["kind"] == "fresh" for w in report_waves.values())
    if has_fresh and fresh < min_fresh:
        reasons.append(f"{fresh} fresh games, fewer than {min_fresh}: the round does not train tonight")
    return {"version": STROKEQ_VERSION, "trainable": not reasons, "reasons": reasons, "warnings": warnings,
            "fresh_games": fresh, "fresh_shortfall": max(0, FRESH_TARGET - fresh) if has_fresh else None,
            "point_tool_held": held_total, "label_skip_share": share, "label_skips": totals["label_skips"],
            "label_violations": totals["label_violations"],
            "trips_by_kind": {k: _stats(r["trips"] for r in rows) for k, rows in sorted(by_kind.items())},
            "totals": totals, "machines": machines, "waves": report_waves, "configs": configs_seen}


# --- stage --------------------------------------------------------------------------------------------------------

NAME_OK = __import__("re").compile(r"^[A-Za-z0-9._-]+$")
WAVE_EXTRAS = ("config*.json", "progress*.jsonl", "summary.json")


def stage(wave_dirs, set_name: str, share, maskcache_root, log=print) -> dict:
    """Copy the waves and their caches into share/set_name and write the manifest last (see the module doc)."""
    from strokeq import maskcache
    share, maskcache_root = Path(share), Path(maskcache_root)
    if not NAME_OK.match(set_name) or set_name in (".", ".."):
        raise Refused(f"set name {set_name!r} is not [A-Za-z0-9._-]+")
    set_dir = share / set_name
    manifest, tmp = share / f"{set_name}.sha256-manifest", share / f"{set_name}.sha256-manifest.tmp"
    for p in (set_dir, manifest, tmp):
        if p.exists():
            raise Refused(f"{p} exists: a staged set is never modified (stage a fix under a new name)")
    if not share.is_dir():
        raise Refused(f"{share}: no such share folder")
    plan: list[tuple[Path, str]] = []  # (source, relative path in the set)
    names = []
    for wave_dir in map(Path, wave_dirs):
        name = wave_dir.name
        if not wave_dir.is_dir():
            raise Refused(f"{wave_dir}: no such wave folder")
        if not NAME_OK.match(name) or name in names:
            raise Refused(f"wave name {name!r} is not [A-Za-z0-9._-]+ or is given twice")
        names.append(name)
        if list(wave_dir.glob("*.npz.tmp")):
            raise Refused(f"{wave_dir}: stale .npz.tmp files (is a run still writing this wave?)")
        games = sorted(wave_dir.glob("*.npz"))
        if not games:
            raise Refused(f"{wave_dir}: no .npz files")
        bad = maskcache.check_all(maskcache_root, games)
        if bad:
            raise Refused(f"{len(bad)} game(s) of {name} without a valid mask cache under {maskcache_root}: "
                          + "; ".join(f"{Path(g).name}: {why}" for g, why in bad[:3]))
        extras = sorted({p for pat in WAVE_EXTRAS for p in wave_dir.glob(pat) if p.is_file()})
        plan += [(p, f"games/{name}/{p.name}") for p in games + extras]
        plan += [(maskcache.cache_path(maskcache_root, g), f"maskcache/{name}/{g.name}") for g in games]
    lines = []
    for src, rel in plan:
        dst = set_dir / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        want = sha256_file(src)
        shutil.copyfile(src, dst)
        got = sha256_file(dst)
        if got != want:
            raise RuntimeError(f"copy of {src} to {dst} does not match (sha256 {got} != {want}); the set is "
                               "incomplete and has no manifest")
        lines.append(f"{got}  ./{rel}\n")
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.writelines(sorted(lines, key=lambda x: x[66:]))
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, manifest)
    games_n = sum(rel.startswith("games/") and rel.endswith(".npz") for _, rel in plan)
    log(f"staged {set_name}: {len(plan)} files ({games_n} games, waves {', '.join(names)}) in {set_dir}; manifest "
        f"{manifest}")
    return {"set": set_name, "files": len(plan), "games": games_n, "waves": names, "manifest": str(manifest)}


# --- the CLI ------------------------------------------------------------------------------------------------------

def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m strokeq.dagger", description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    pl = sub.add_parser("play", help="student rollouts into a wave")
    pl.add_argument("--model", required=True, help="model.pt of the student")
    pl.add_argument("--wave", required=True)
    pl.add_argument("--seeds", required=True, help="inclusive range A-B")
    pl.add_argument("--round", type=int, required=True)
    pl.add_argument("--workers", type=int, default=6)
    pl.add_argument("--labeller", required=True, choices=sorted(LABELLER_META))
    pl.add_argument("--beta", type=float, default=0.0)
    pl.add_argument("--verify-sample", type=int, default=10)
    pl.add_argument("--allow-legacy", action="store_true")
    pl.add_argument("--allow-smoke", action="store_true")
    pl.add_argument("--out", type=Path, default=GAMES_DIR, help=argparse.SUPPRESS)
    pl.add_argument("--cap-s", type=float, default=3600.0, help=argparse.SUPPRESS)
    pl.add_argument("--stall-s", type=float, default=STALL_S, help=argparse.SUPPRESS)
    pl.add_argument("--backstop-s", type=float, default=BACKSTOP_S, help=argparse.SUPPRESS)
    ct = sub.add_parser("cut", help="the outcome-independent prefix cut of a wave")
    ct.add_argument("--wave", required=True)
    ct.add_argument("--subranges", required=True, help="A-B[,C-D]: this machine's sub-ranges of the wave")
    ct.add_argument("--dry-run", action="store_true")
    ct.add_argument("--root", type=Path, default=GAMES_DIR, help=argparse.SUPPRESS)
    q = sub.add_parser("qa", help="the round QA report (bar B8)")
    q.add_argument("--wave", action="append", required=True)
    q.add_argument("--out", type=Path, required=True, help="the JSON report")
    q.add_argument("--min-verify", type=int, default=10, help="replay verifications required per machine")
    q.add_argument("--min-fresh", type=int, default=300, help="fresh games required to train")
    q.add_argument("--root", type=Path, default=GAMES_DIR, help=argparse.SUPPRESS)
    st = sub.add_parser("stage", help="copy a round's cut waves and caches to the share as a staged set")
    st.add_argument("--wave", action="append", required=True)
    st.add_argument("--set", required=True, help="the set name: DIR/NAME and DIR/NAME.sha256-manifest")
    st.add_argument("--share", type=Path, required=True)
    st.add_argument("--maskcache", type=Path, default=Path("output") / "strokeq" / "maskcache")
    st.add_argument("--root", type=Path, default=GAMES_DIR, help=argparse.SUPPRESS)
    return p


def main(argv: list[str] | None = None, host_factory=None, student_factory=None) -> int:
    args = _parser().parse_args(argv)
    if args.cmd == "play":
        return play(args, host_factory, student_factory)
    try:
        if args.cmd == "cut":
            res = prefix_cut(args.root / args.wave, args.subranges, args.dry_run)
            for sub, c in res["subranges"].items():
                print(f"{res['wave']} {sub}: kept {c['kept']} files, failed {c['failed']} (seeds with two failed rows), "
                      f"discarded {c['discarded']}, first gap {c['first_gap']}")
            print(f"{res['wave']} total{' (dry run)' if args.dry_run else ''}: kept {res['kept']}, failed "
                  f"{res['failed']}, discarded {res['discarded']}", flush=True)
            return 0
        if args.cmd == "stage":
            stage([args.root / w for w in args.wave], args.set, args.share, args.maskcache)
            return 0
        report = qa([args.root / w for w in args.wave], args.min_verify, args.min_fresh)
    except Refused as e:
        return _refuse(str(e))
    write_json(args.out, report)
    print(json.dumps({k: report[k] for k in ("trainable", "reasons", "warnings", "fresh_games", "point_tool_held",
                                             "label_skip_share")}), flush=True)
    for name, m in sorted(report["machines"].items()):
        print(f"machine {name}: {json.dumps(m)}")
    for name, w in report["waves"].items():
        print(f"wave {name}: {json.dumps(w)}")
    return 0 if report["trainable"] else 1


if __name__ == "__main__":
    sys.exit(main())
