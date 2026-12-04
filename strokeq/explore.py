"""The pilot's exploring student and the online-game collection CLI (Plan 2 Task 12; the pilot design R49).

    python -m strokeq.explore collect --model MODEL --wave pilot-x --seeds A-B [--workers 6] [--verify-sample 10]
                                      [--eps 0.10] [--allow-legacy] [--allow-smoke]
    python -m strokeq.explore collect --panel --model MODEL --wave pilot-panel-<ARM> --seeds A-B [--workers 6]
    python -m strokeq.explore cut --wave WAVE --subranges A-B[,C-D] [--dry-run]

ExploringStudent is W's deployed greedy policy (rollout.PlayStudent, setting B) with R49's exploration rule: at each
decision, with probability eps (0.10), the move is sampled from softmax(logits / temp) (temp 1.0) over W's topk (5)
highest-logit legal moves outside the point tools (light, roundabout, remove: never sampled; the top-5 is taken
after they are removed, so there are 5 candidates whenever 5 other moves are legal); otherwise the greedy move is
PlayStudent.act's, unchanged (a point tool included). Seeds with seed % 4 == 0 play pure greedy (eps 0). The rng is
default_rng([seed, 1, 17]), one draw per decision for the eps coin (none when eps is 0) and one for a sample. Top-k
ties go to the lower action index. last_info() gives explore (1 for a sampled decision, even when the sample equals
the argmax) and logp (the sent move's log-probability under the top-k softmax; 0.0 for a greedy decision); rollout_game
stores them as explore_B / behav_logp_B.

collect: each worker (a rollout.watched_pool process) loads the model on CPU (torch threads 1), plays
rollout.rollout_game(host, seed, ExploringStudent(...), labeller=None) and writes output/strokeq/games/<WAVE>/<seed>.npz
with gamefile.write_dagger_game, kind online (labeller "none", beta 0, round None, model and model_sha256 (train_q
checks --init-from against it), mode, and exploration = the student's parameters: eps and eps_effective, topk, temp,
rng_key, greedy_quarter, the sampling rule). One progress.jsonl row per game attempt in Task 2's schema (seed,
status, trips, seconds, terminated, rejected, commands) plus rollout_game's row (decisions, steps, kinds,
point_tool_frames, game_wall_s, ...), explored (sampled decisions), eps (effective), bytes and wall_s (the game and its
file), and verified / verify_s for the sampled games, so compare.load_run reads a wave folder directly. The wave
folder gets config.json (version, wave, mode, eps, topk, temp, rng_key, model and its sha256, encoder_hash, cap_s,
allow_legacy, the git head; a resume whose values differ is refused; --seeds and --workers are not compared) and
summary.json (dagger.summarize's statistics plus explored and explore_share).

Modes: without --panel the wave is pilot-x (the exploration pool X) and every seed must be in seeds.PILOT_EXPLORE;
eps defaults to 0.10. With --panel the wave is pilot-panel-<ARM> (ARM in [A-Za-z0-9._-], e.g. P, C, W, Cs1), every
seed must be in seeds.PILOT_PANEL (or, for a wave panel2-<ARM>, in seeds.PANEL2: R73; for panel3-<ARM>, in seeds.PANEL3: R76; for panel4-<ARM>, in seeds.PANEL4: R78), eps is 0 (any other --eps is refused) and no labeller runs. --allow-smoke (as
dagger: an addition for rehearsals and tests) lets an explore-mode run put SMOKE seeds into a wave named smoke-*,
and nothing else.

Watchdog, resume and disk guard as strokeq.dagger play: games run through rollout.watched_pool (stall 120 s,
backstop 1,800 s, a "stall" / "timeout" row); an exception in a game (HostError included) writes a "failed" row and
restarts that worker's host; a failed game is retried once, at once, in a one-worker pool beside the main pool; two
failed rows finish a seed for cut and resume. Resume skips seeds with an .npz (one without an ok row gets a
back-filled row from its meta) and removes stale .npz.tmp files. No game starts while the wave's disk has under 8 GB
free (exit 3). --verify-sample N replay-verifies the N lowest seeds still to play, less those already verified.

Refused (exit 2): seeds in DEV, HELDOUT, FINAL or an avoided block, always (cut's sub-ranges too); seeds outside the
mode's list; SMOKE seeds without --allow-smoke and a smoke-* wave; a non-panel run into a pilot-panel-* wave or into
any wave but pilot-x; a model of another version without --allow-legacy or with a wait setting other than B;
uncommitted changes under strokeq/; a resume with another config or at another git head. Exit 0 when every seed has
its .npz, 1 when some seed ended with two failed rows, 3 at the disk floor, 130 when interrupted.

cut: dagger.prefix_cut per machine sub-range (seed order only, never the outcome): the .npz files after a sub-range's
first gap move to <WAVE>-discard/. Games with point_tool_frames > 0 are held back from training by the pilot's
loader (R33); collect only records the count.
"""
from __future__ import annotations

import argparse
import contextlib
import json
import os
import queue
import re
import shutil
import signal
import sys
import threading
import time
import traceback
from pathlib import Path

import numpy as np

from strokeq import dagger
from strokeq import seeds as seed_blocks
from strokeq.actions import OFF_GLOBAL, OFF_LIGHT
from strokeq.dagger import (EXIT_DISK, EXIT_INTERRUPTED, MIN_FREE_GB, GiB, Refused, parse_range,
                            parse_subranges, sha256_file)
from strokeq.runlog import git_state, repair_jsonl, write_json
from strokeq.version import STROKEQ_VERSION

GAMES_DIR = dagger.GAMES_DIR
EPS, TOPK, TEMP, RNG_KEY = 0.10, 5, 1.0, (1, 17)
EXPLORE_WAVE = "pilot-x"
PANEL_WAVE = re.compile(r"^pilot-panel-[A-Za-z0-9._-]+$")
PANEL2_WAVE = re.compile(r"^panel2-[A-Za-z0-9._-]+$")  # R73: --panel on seeds.PANEL2
PANEL3_WAVE = re.compile(r"^panel3-[A-Za-z0-9._-]+$")  # R76: --panel on seeds.PANEL3
PANEL4_WAVE = re.compile(r"^panel4-[A-Za-z0-9._-]+$")  # R78: --panel on seeds.PANEL4
SAMPLING = ("softmax(logits / temp) over the topk highest-logit legal moves outside the point tools (light, "
            "roundabout, remove), with probability eps per decision; else the greedy move; eps 0 when seed % 4 == 0; "
            "explore 1 for every sampled decision")
RESUME_KEYS = ("version", "wave", "mode", "eps", "topk", "temp", "rng_key", "model_sha256", "encoder_hash", "cap_s",
               "allow_legacy")
STALL_S, BACKSTOP_S = dagger.STALL_S, dagger.BACKSTOP_S
EXIT_REFUSED = dagger.EXIT_REFUSED


# --- the exploring student ----------------------------------------------------------------------------------------

def explore_move(logits, mask: np.ndarray, rng: np.random.Generator, topk: int = TOPK,
                 temp: float = TEMP) -> tuple[int | None, float]:
    """(move, log-probability) sampled from softmax(logits / temp) over the topk highest-logit legal moves outside
    the point tools (ties to the lower index); (None, 0.0) when no such move is legal."""
    if hasattr(logits, "detach"):
        logits = logits.detach().cpu().numpy()
    logits = np.asarray(logits, dtype=np.float64)
    allowed = np.array(mask, dtype=bool, copy=True)
    allowed[OFF_LIGHT:OFF_GLOBAL] = False
    idx = np.flatnonzero(allowed)
    if not len(idx):
        return None, 0.0
    cand = idx[np.argsort(-logits[idx], kind="stable")[:topk]]
    z = logits[cand] / temp
    z = z - z.max()
    logp = z - np.log(np.exp(z).sum())
    j = int(rng.choice(len(cand), p=np.exp(logp)))
    return int(cand[j]), float(logp[j])


class ExploringStudent:
    """W's greedy policy (rollout.PlayStudent) with R49's top-k softmax exploration; see the module doc."""

    def __init__(self, model, *, seed: int, eps: float = EPS, topk: int = TOPK, temp: float = TEMP,
                 rng_key=RNG_KEY, flood: bool = True):
        if not 0.0 <= eps <= 1.0:
            raise ValueError(f"eps {eps} is not in [0, 1]")
        if topk < 1 or not temp > 0.0:
            raise ValueError(f"topk {topk} must be >= 1 and temp {temp} > 0")
        self.seed = int(seed)
        self.eps_nominal = float(eps)
        self.eps = 0.0 if self.seed % 4 == 0 else float(eps)
        self.topk, self.temp, self.rng_key = int(topk), float(temp), tuple(int(k) for k in rng_key)
        self.setting = "B"
        self.model = model
        self.flood = bool(flood)
        self.rng = np.random.default_rng([self.seed, *self.rng_key])
        self._greedy = None
        if model is not None:
            from strokeq.rollout import PlayStudent
            self._greedy = PlayStudent(model, "B", self.flood)
        self._info = {"explore": 0, "logp": 0.0}

    def _logits(self, obs):
        """The model's logits at obs, as strokeq.play.Student computes them."""
        import torch
        from strokeq.encode import encode
        with torch.inference_mode():
            planes, glob = encode(obs.frame, obs.prev, self.flood)
            return self.model(torch.from_numpy(planes)[None], torch.from_numpy(glob)[None])["logits"][0].float()

    def act(self, obs, mask: np.ndarray) -> int:
        if self.eps > 0.0 and self.rng.random() < self.eps:
            move, logp = explore_move(self._logits(obs), mask, self.rng, self.topk, self.temp)
            if move is not None:
                self._info = {"explore": 1, "logp": logp}
                return move
        self._info = {"explore": 0, "logp": 0.0}
        return int(self._greedy.act(obs, mask))

    def last_info(self) -> dict:
        return dict(self._info)

    def exploration_meta(self) -> dict:
        return {"eps": self.eps_nominal, "eps_effective": self.eps, "topk": self.topk, "temp": self.temp,
                "rng_key": list(self.rng_key), "greedy_quarter": self.seed % 4 == 0, "sampling": SAMPLING}


# --- refusals and the wave config ---------------------------------------------------------------------------------

def _never(seeds: list[int]) -> str | None:
    for name in ("DEV", "HELDOUT", "FINAL"):
        block = getattr(seed_blocks, name)
        bad = [s for s in seeds if s in block]
        if bad:
            return f"seed {bad[0]} ({len(bad)} in all) is in {name} {block.start}-{block.stop - 1}: never played here"
    bad = [s for s in seeds if any(s in r for r in seed_blocks.AVOID)]
    if bad:
        return f"seed {bad[0]} ({len(bad)} in all) is in an avoided block (seeds.AVOID)"
    return None


def seed_refusal(wave: str, seeds: list[int], panel: bool, allow_smoke: bool) -> str | None:
    """Why collect may not put seeds into wave in this mode, or None."""
    why = _never(seeds)
    if why:
        return why
    smoke = seed_blocks.SMOKE
    if wave.startswith("smoke-"):
        if panel:
            return f"--panel writes a wave named pilot-panel-<ARM>, not {wave!r} (no smoke panel)"
        if not allow_smoke:
            return f"wave {wave!r} is a smoke wave: pass --allow-smoke"
        bad = [s for s in seeds if s not in smoke]
        if bad:
            return (f"seed {bad[0]} ({len(bad)} in all) is outside SMOKE {smoke.start}-{smoke.stop - 1}: a smoke-* "
                    "wave takes SMOKE seeds only")
        return None
    bad = [s for s in seeds if s in smoke]
    if bad:
        return f"seed {bad[0]} is in SMOKE: SMOKE seeds go only into a wave named smoke-* (with --allow-smoke)"
    panel_seeds = seed_blocks.PILOT_PANEL
    if panel and PANEL2_WAVE.match(wave):  # R73: a panel2-<ARM> wave takes seeds.PANEL2 only
        p2 = seed_blocks.PANEL2
        bad = [s for s in seeds if s not in p2]
        if bad:
            return f"seed {bad[0]} ({len(bad)} in all) is outside seeds.PANEL2 {p2.start}-{p2.stop - 1}"
        return None
    if panel and PANEL3_WAVE.match(wave):  # R76: a panel3-<ARM> wave takes seeds.PANEL3 only
        p3 = seed_blocks.PANEL3
        bad = [s for s in seeds if s not in p3]
        if bad:
            return f"seed {bad[0]} ({len(bad)} in all) is outside seeds.PANEL3 {p3.start}-{p3.stop - 1}"
        return None
    if panel and PANEL4_WAVE.match(wave):  # R78: a panel4-<ARM> wave takes seeds.PANEL4 only
        p4 = seed_blocks.PANEL4
        bad = [s for s in seeds if s not in p4]
        if bad:
            return f"seed {bad[0]} ({len(bad)} in all) is outside seeds.PANEL4 {p4.start}-{p4.stop - 1}"
        return None
    if panel:
        if not PANEL_WAVE.match(wave):
            return f"--panel writes a wave named pilot-panel-<ARM> ([A-Za-z0-9._-]), not {wave!r}"
        bad = [s for s in seeds if s not in panel_seeds]
        if bad:
            return (f"seed {bad[0]} ({len(bad)} in all) is outside seeds.PILOT_PANEL "
                    f"{panel_seeds.start}-{panel_seeds.stop - 1}")
        return None
    if wave.startswith(("pilot-panel-", "panel2-", "panel3-", "panel4-")):
        return f"wave {wave!r} is a panel wave: pass --panel (eps 0, PILOT_PANEL, PANEL2, PANEL3 or PANEL4 seeds)"
    if wave != EXPLORE_WAVE:
        return f"collect writes the exploration pool {EXPLORE_WAVE!r} (or a pilot-panel-* wave with --panel), not {wave!r}"
    bad = [s for s in seeds if s in panel_seeds or s in seed_blocks.PANEL2 or s in seed_blocks.PANEL3 or s in seed_blocks.PANEL4]
    if bad:
        return (f"seed {bad[0]} ({len(bad)} in all) is in seeds.PILOT_PANEL, PANEL2, PANEL3 or PANEL4 (scored only, never trained): only with "
                "--panel into a pilot-panel-* wave")
    explore_list = set(seed_blocks.PILOT_EXPLORE)
    bad = [s for s in seeds if s not in explore_list]
    if bad:
        return (f"seed {bad[0]} ({len(bad)} in all) is not on seeds.PILOT_EXPLORE (56100-57499, then "
                "50000-52199)")
    return None


def wave_config(model, wave: str, mode: str, eps: float, cap_s: float, allow_legacy: bool) -> dict:
    """The wave settings a resume must match (RESUME_KEYS) plus the model path, as collect writes them."""
    from strokeq.model import encoder_hash
    return {"version": STROKEQ_VERSION, "wave": wave, "mode": mode, "eps": float(eps), "topk": TOPK, "temp": TEMP,
            "rng_key": list(RNG_KEY), "model": str(model), "model_sha256": sha256_file(model),
            "encoder_hash": encoder_hash(), "cap_s": float(cap_s), "allow_legacy": bool(allow_legacy)}


# --- collect: the worker side -------------------------------------------------------------------------------------

_CACHE: dict = {}


def _student(job: dict) -> ExploringStudent:
    factory = job.get("student_factory")
    if factory is not None:
        return factory(job)
    if _CACHE.get("path") != job["model"]:
        import torch
        from strokeq.rollout import PlayStudent
        torch.set_num_threads(1)
        _CACHE["greedy"] = PlayStudent.load(job["model"], allow_legacy=job["allow_legacy"])
        _CACHE["path"] = job["model"]
    w = _CACHE["greedy"]
    return ExploringStudent(w.model, seed=job["seed"], eps=job["eps"], flood=w.flood)


def collect_job(job: dict, heartbeat) -> dict:
    """One watched online game (module level: watched_pool spawns its workers)."""
    seed = job["seed"]
    wave_dir = Path(job["wave_dir"])
    free = shutil.disk_usage(wave_dir).free
    if free < MIN_FREE_GB * GiB:
        return {"status": "disk", "free_gb": round(free / GiB, 2)}
    start = time.monotonic()
    try:
        from strokeq import gamefile
        from strokeq.rollout import rollout_game
        host = dagger._host(job.get("host_factory") or dagger._default_host)
        student = _student(job)
        row, recording, dg = rollout_game(host, seed, student, None, cap_s=job["cap_s"], heartbeat=heartbeat)
        meta = {"seed": seed, "kind": "online", "round": None, "model": job["model"],
                "model_sha256": job["model_sha256"], "labeller": "none", "beta": 0.0, "mode": job["mode"],
                "exploration": student.exploration_meta()}
        size = gamefile.write_dagger_game(wave_dir / f"{seed}.npz", dg, meta)
    except Exception as e:  # noqa: BLE001 - a failed game is a row; it is retried once
        from evolved_rules.host import HostError
        dagger._drop_host()
        return {"status": "failed", "error_type": type(e).__name__, "host_error": isinstance(e, HostError),
                "error": traceback.format_exc()[-2000:], "wall_s": round(time.monotonic() - start, 1)}
    out = {"status": "ok", **row, "explored": int(np.sum(dg.explore)), "eps": student.eps, "bytes": int(size),
           "wall_s": round(time.monotonic() - start, 1)}
    if job.get("verify"):
        out["verified"], out["verify_s"] = dagger._verify(wave_dir, seed, recording, heartbeat)
    return out


# --- collect: the parent side -------------------------------------------------------------------------------------

def summarize(rows: list[dict], workers: int, played: int = 0, run_wall_s: float | None = None) -> dict:
    """dagger.summarize's statistics plus the exploration counts of the ok games (the last ok row per seed)."""
    out = dagger.summarize(rows, workers, played, run_wall_s)
    ok = {int(r["seed"]): r for r in rows if r.get("status") == "ok"}
    explored = sum(int(r.get("explored") or 0) for r in ok.values())
    decisions = sum(int(r.get("decisions") or 0) for r in ok.values())
    out.update({"explored": explored, "explore_share": explored / decisions if decisions else None,
                "greedy_quarter_games": sum(s % 4 == 0 for s in ok)})
    return out


def _refuse(msg: str) -> int:
    print(f"refused: {msg}", file=sys.stderr)
    return EXIT_REFUSED


def collect(args, host_factory=None, student_factory=None) -> int:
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
    if args.verify_sample < 0:
        return _refuse("--verify-sample must be at least 0")
    mode = "panel" if args.panel else "explore"
    eps = args.eps if args.eps is not None else (0.0 if args.panel else EPS)
    if not 0.0 <= eps <= 1.0:
        return _refuse(f"--eps {eps} is not in [0, 1]")
    if args.panel and eps != 0.0:
        return _refuse(f"--panel plays greedy: eps is forced to 0 (got --eps {eps})")
    why = seed_refusal(wave, seeds, args.panel, args.allow_smoke)
    if why:
        return _refuse(why)
    model = Path(args.model)
    try:
        settings = dagger._load_model_settings(model, args.allow_legacy)
    except (ValueError, OSError, KeyError) as e:
        return _refuse(f"{model}: {e}")
    if settings["setting"] != "B":
        return _refuse(f"{model}: the student's wait setting is {settings['setting']!r}, not 'B' (online files are "
                       "setting B only)")
    config = wave_config(model, wave, mode, eps, args.cap_s, args.allow_legacy)
    git, dirty = git_state(("strokeq",))
    if dirty:
        return _refuse("uncommitted changes under strokeq/: collect runs only from a clean (pinned) checkout")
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
    orphans = dagger.backfill_rows(wave_dir, rows)
    if orphans:
        with open(progress_path, "a", encoding="utf-8") as f:
            f.writelines(json.dumps(r) + "\n" for r in orphans)
        rows += orphans
        print(f"wave {wave}: back-filled progress rows for {len(orphans)} .npz file(s) without one: "
              f"{[r['seed'] for r in orphans][:20]}", flush=True)

    failed = dagger._failed_attempts(rows)
    todo = [s for s in seeds if not (wave_dir / f"{s}.npz").exists() and failed.get(s, 0) < 2]
    need = max(0, args.verify_sample - sum("verified" in r for r in rows))
    verify = set(todo[:need])
    free = shutil.disk_usage(wave_dir).free
    if todo and free < MIN_FREE_GB * GiB:
        print(f"stopping: {free / GiB:.1f} GB free on the disk of {wave_dir} is under the {MIN_FREE_GB} GB floor",
              file=sys.stderr)
        return EXIT_DISK
    print(f"wave {wave}: {len(seeds) - len(todo)} of {len(seeds)} seeds finished, {len(todo)} to play on "
          f"{min(args.workers, max(len(todo), 1))} worker(s), mode {mode}, eps {eps}", flush=True)

    base = {"wave_dir": str(wave_dir), "model": str(model), "model_sha256": config["model_sha256"],
            "allow_legacy": bool(args.allow_legacy), "mode": mode, "eps": float(eps), "cap_s": float(args.cap_s),
            "host_factory": host_factory, "student_factory": student_factory}
    jobs = [{**base, "seed": s, "attempt": failed.get(s, 0) + 1, "verify": s in verify} for s in todo]

    from strokeq.rollout import watched_pool
    old_hashseed = os.environ.get("PYTHONHASHSEED")
    os.environ["PYTHONHASHSEED"] = "0"  # as dagger: inherited by the spawned workers
    lock = threading.Lock()
    stop, disk_hit = threading.Event(), threading.Event()
    retries: queue.Queue = queue.Queue()
    played = 0
    t0 = time.monotonic()
    interrupted = False
    old_handlers = {}
    if threading.current_thread() is threading.main_thread():
        old_handlers = {signal.SIGINT: signal.signal(signal.SIGINT, signal.default_int_handler),
                        signal.SIGTERM: signal.signal(signal.SIGTERM, dagger._raise_interrupt)}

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
                      f"explored={row.get('explored')} wall={row.get('wall_s')}s attempt={job['attempt']}"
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
                with contextlib.closing(watched_pool(collect_job, [job], 1, stall_s=args.stall_s,
                                                     cap_s=args.backstop_s)) as pool:
                    for j, result in pool:
                        record(j, result)

        retry_thread = threading.Thread(target=retry_loop, name="explore-retry", daemon=True)
        retry_thread.start()
        try:
            if jobs:
                with contextlib.closing(watched_pool(collect_job, jobs, args.workers, stall_s=args.stall_s,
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

def cut(wave_dir, subranges, dry_run: bool = False) -> dict:
    """dagger.prefix_cut, after refusing any sub-range that touches DEV, HELDOUT, FINAL or an avoided block."""
    subs = parse_subranges(subranges)
    for lo, hi in subs:
        why = _never(list(range(lo, hi + 1)))
        if why:
            raise Refused(f"sub-range {lo}-{hi}: {why}")
    return dagger.prefix_cut(wave_dir, subs, dry_run)


# --- the CLI ------------------------------------------------------------------------------------------------------

def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m strokeq.explore", description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("collect", help="online games of the exploring student (or a greedy panel) into a wave")
    c.add_argument("--model", required=True, help="model.pt of W (or of a panel arm)")
    c.add_argument("--wave", required=True, help="pilot-x, or pilot-panel-<ARM> with --panel")
    c.add_argument("--seeds", required=True, help="inclusive range A-B")
    c.add_argument("--workers", type=int, default=6)
    c.add_argument("--verify-sample", type=int, default=10)
    c.add_argument("--panel", action="store_true", help="greedy power-panel games: PILOT_PANEL seeds, eps 0")
    c.add_argument("--eps", type=float, default=None, help=f"exploration rate (default {EPS}; 0 with --panel)")
    c.add_argument("--allow-legacy", action="store_true")
    c.add_argument("--allow-smoke", action="store_true")
    c.add_argument("--out", type=Path, default=GAMES_DIR, help=argparse.SUPPRESS)
    c.add_argument("--cap-s", type=float, default=3600.0, help=argparse.SUPPRESS)
    c.add_argument("--stall-s", type=float, default=STALL_S, help=argparse.SUPPRESS)
    c.add_argument("--backstop-s", type=float, default=BACKSTOP_S, help=argparse.SUPPRESS)
    ct = sub.add_parser("cut", help="the outcome-independent prefix cut of a wave (dagger.prefix_cut)")
    ct.add_argument("--wave", required=True)
    ct.add_argument("--subranges", required=True, help="A-B[,C-D]: this machine's sub-ranges of the wave")
    ct.add_argument("--dry-run", action="store_true")
    ct.add_argument("--root", type=Path, default=GAMES_DIR, help=argparse.SUPPRESS)
    return p


def main(argv: list[str] | None = None, host_factory=None, student_factory=None) -> int:
    args = _parser().parse_args(argv)
    if args.cmd == "collect":
        return collect(args, host_factory, student_factory)
    try:
        res = cut(args.root / args.wave, args.subranges, args.dry_run)
    except Refused as e:
        return _refuse(str(e))
    for sub, cnt in res["subranges"].items():
        print(f"{res['wave']} {sub}: kept {cnt['kept']} files, failed {cnt['failed']} (seeds with two failed rows), "
              f"discarded {cnt['discarded']}, first gap {cnt['first_gap']}")
    print(f"{res['wave']} total{' (dry run)' if args.dry_run else ''}: kept {res['kept']}, failed {res['failed']}, "
          f"discarded {res['discarded']}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
