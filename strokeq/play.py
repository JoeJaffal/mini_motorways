"""Student play: greedy games of a trained StrokeNet on a seed block, with AiReplay recordings and a summary.

    python -m strokeq.play --model output/strokeq/models/<name>/model.pt --seeds 60000-60199 --run <run>
                           [--workers 8] [--setting B] [--verify-sample 10] [--cap-s 3600] [--allow-block train]

Each worker loads the model on CPU (torch threads 1) and plays each seed in a StrokeEnv, taking the argmax of the
masked logits at every decision. The flood flag and the wait setting come from the model folder's config.json
(strokeq.train_bc); --setting overrides the setting. No planner runs and no teacher code is imported: the
process loads evolved_rules.features and candidates only because GameSession keeps a passive GameMemory, which
never sends anything to the host (ruling R16, test_play_is_teacher_free).

The run folder output/strokeq/runs/<run>/ gets config.json (the settings a resume must match), games.jsonl (one
line per game: seed, status, trips, seconds, decisions, steps, commands, rejected, noop_draws, the action-kind
histogram, terminated, the replay path and wall_s; replay-verified games add verified; failed games add error),
replays/<seed>.json and summary.json (over every ok game in games.jsonl). noop_draws are accepted draws that
changed no link bit of the frame. --verify-sample N replay-verifies N games spread evenly over the seed list
(evolved_rules.verify). A run resumes: seeds with an ok line in games.jsonl are skipped, failed ones are played
again, and a run whose settings differ from its config.json is refused, as is one whose code changed since it
last ran (another git HEAD, uncommitted changes under strokeq/, another encoder_hash) unless --allow-code-change is
given (each continuation is recorded in config.json's continues). A model whose encoder_hash differs from this
code's is refused; one saved before encoder hashes, or of an older version listed in version.LEGACY_MODEL_VERSIONS,
needs --allow-legacy (model.load_model, model.check_model_version). A games.jsonl whose last line an OS crash
truncated (or filled with NUL bytes) is rewritten without it, with a message; a bad line before the last one is
refused as corruption. Games are verified when they are played,
so a resume does not verify seeds played before it.

Seeds must lie in seeds.DEV or seeds.SMOKE; seeds.TRAIN and seeds.HELDOUT need --allow-block train / heldout
(recorded in config.json as allow_block); seeds.FINAL, the avoided blocks and seeds in no block are always refused.

Exit code: 0 when every game is ok and every verified replay passes, 1 otherwise, 2 for a refused run.
"""
from __future__ import annotations

import argparse
import atexit
import collections
import hashlib
import json
import multiprocessing
import os
import sys
import threading
import time
import traceback
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

import numpy as np
import torch

from evolved_rules.host import Host, HostError
from strokeq.actions import decode
from strokeq.encode import encode
from strokeq.env import StrokeEnv
from strokeq.model import check_encoder_hash, check_model_version, encoder_hash, load_model
from strokeq.runlog import git_state, read_jsonl, repair_jsonl
from strokeq import seeds as seed_blocks
from strokeq.version import STROKEQ_VERSION

RUNS_DIR = Path("output") / "strokeq" / "runs"
MP_CONTEXT = multiprocessing.get_context("spawn")
SURVIVAL_S = (300, 600, 900, 1200, 1500)
COLLAPSE_S = 600
# The seed blocks play may use: DEV and SMOKE by default, TRAIN and HELDOUT only behind --allow-block (recorded in
# config.json). FINAL is never played in Plan 1 (seeds.py: it stays untouched), nor are the avoided blocks or seeds
# in no block.
DEFAULT_BLOCKS = ("dev", "smoke")
OPTIONAL_BLOCKS = ("train", "heldout")


def parse_seeds(spec: str) -> list[int]:
    """"60000-60199" (inclusive) or one seed -> seeds in order; ValueError otherwise."""
    lo_text, sep, hi_text = spec.strip().partition("-")
    try:
        lo, hi = int(lo_text), int(hi_text) if sep else int(lo_text)
    except ValueError:
        raise ValueError(f"not a seed or an inclusive seed range A-B: {spec!r}") from None
    if lo > hi:
        raise ValueError(f"empty seed range {spec!r}")
    return list(range(lo, hi + 1))


def block_of(seed: int) -> str | None:
    """The name of the seed block seed lies in ("train", "heldout", "dev", "smoke", "final", "avoid"), or None."""
    for name in ("train", "heldout", "dev", "smoke", "final"):
        if seed in getattr(seed_blocks, name.upper()):
            return name
    return "avoid" if any(seed in r for r in seed_blocks.AVOID) else None


def refused_seeds(seeds: list[int], allow_blocks=()) -> list[tuple[int, str | None]]:
    """(seed, block) of every seed play may not use: allowed are DEFAULT_BLOCKS plus those of allow_blocks (a subset
    of OPTIONAL_BLOCKS)."""
    allowed = set(DEFAULT_BLOCKS) | (set(allow_blocks) & set(OPTIONAL_BLOCKS))
    return [(s, b) for s in seeds if (b := block_of(s)) not in allowed]


def verify_sample(seeds: list[int], n: int) -> set[int]:
    """n seeds spread evenly over the seed list (all of them when n >= len(seeds))."""
    n = min(max(n, 0), len(seeds))
    return {seeds[i * len(seeds) // n] for i in range(n)}


def model_settings(model_path, allow_legacy: bool = False) -> dict:
    """flood and setting of a trained model, from config.json next to its model.pt; ValueError for a model folder
    of another STROKEQ_VERSION (an older one in version.LEGACY_MODEL_VERSIONS passes only with allow_legacy;
    model.check_model_version), or whose encoder_hash differs from this code's (one without an encoder_hash, from
    before the hash existed, passes only with allow_legacy; model.check_encoder_hash)."""
    config_path = Path(model_path).with_name("config.json")
    config = json.loads(config_path.read_text(encoding="utf-8"))
    check_model_version(config.get("version"), config_path, allow_legacy)
    check_encoder_hash(config.get("encoder_hash"), config_path, allow_legacy)
    return {"flood": bool(config["args"]["flood"]), "setting": str(config["args"]["setting"])}


def _git() -> tuple[str, bool]:
    """(HEAD, whether strokeq/ has uncommitted changes)."""
    return git_state(("strokeq",))


class Student:
    """The greedy policy: encode the observation, run the model, take the argmax of the masked logits."""

    def __init__(self, model: torch.nn.Module, flood: bool):
        self.model = model
        self.flood = flood

    @torch.inference_mode()
    def act(self, obs, mask: np.ndarray) -> int:
        planes, glob = encode(obs.frame, obs.prev, self.flood)
        logits = self.model(torch.from_numpy(planes)[None], torch.from_numpy(glob)[None])["logits"][0].float()
        return int(logits.masked_fill(~torch.from_numpy(mask), float("-inf")).argmax())


def play_game(host: Host, seed: int, student: Student, setting: str, cap_s: float) -> tuple[dict, dict]:
    """One greedy game. Returns (its games.jsonl fields, its AiReplay recording)."""
    env = StrokeEnv(host, seed, setting, cap_s, record=True)
    obs = env.reset()
    kinds: collections.Counter[str] = collections.Counter()
    steps = noop_draws = 0
    while not env.session.done:
        i = student.act(obs, env.mask())
        kind = decode(i).kind
        links_before = obs.frame.conn
        obs, _, _, info = env.step(i)
        kinds[kind] += 1
        steps += info["steps"]
        if kind == "draw" and info["accepted"] and np.array_equal(links_before, obs.frame.conn):
            noop_draws += 1
    decisions = sum(kinds.values())
    row = {"trips": int(obs.state.trips), "seconds": float(obs.state.time), "decisions": decisions, "steps": steps,
           "commands": decisions - kinds["wait"], "rejected": env.session.rejected, "noop_draws": noop_draws,
           "kinds": dict(sorted(kinds.items())), "terminated": env.session.terminated}
    return row, env.recording()


def _write_json(path: Path, obj) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(obj), encoding="utf-8")
    os.replace(tmp, path)


class Worker:
    """Plays seeds on one long-lived host (restarted after a failed game), saves their replays and verifies the
    sampled ones."""

    def __init__(self, config: dict, run_dir: Path, verify: set[int], host_factory=Host):
        torch.set_num_threads(1)
        self.config = config
        self.run_dir = Path(run_dir)
        self.verify = verify
        self.host_factory = host_factory
        self.host = None
        self.student = Student(load_model(config["model"], allow_legacy=config.get("allow_legacy", False)),
                               config["flood"])

    def play(self, seed: int) -> dict:
        c = self.config
        start = time.monotonic()
        replay = self.run_dir / "replays" / f"{seed}.json"
        try:
            if self.host is None:
                self.host = self.host_factory()
            fields, recording = play_game(self.host, seed, self.student, c["setting"], c["cap_s"])
            _write_json(replay, recording)
        except Exception as e:  # noqa: BLE001 - a failed game is logged and played again on resume
            self.close()
            error = str(e) if isinstance(e, HostError) else traceback.format_exc()
            return {"seed": seed, "status": "failed", "error": error[-2000:],
                    "wall_s": round(time.monotonic() - start, 1)}
        row = {"seed": seed, "status": "ok", **fields, "replay": str(replay)}
        if seed in self.verify:
            row["verified"] = self._verify(seed, replay)
        row["wall_s"] = round(time.monotonic() - start, 1)
        return row

    def _verify(self, seed: int, replay: Path) -> bool | None:
        """The verifier's verdict on the replay; None when the verifier itself faulted (no verdict)."""
        from evolved_rules.verify import verify_recording
        try:
            passed, output = verify_recording(replay)
        except RuntimeError as e:
            passed, output = None, str(e)
        if not passed:
            (self.run_dir / "replays" / f"{seed}.verify.txt").write_text(output, encoding="utf-8")
        return passed

    def close(self) -> None:
        host, self.host = self.host, None
        if host is not None:
            host.close()


# Worker processes (module level: workers are spawned).
_WORKER: Worker | None = None


def _exit_with_parent() -> None:
    """End this worker when its parent is gone; its host exits when its stdin closes."""
    parent = multiprocessing.parent_process()
    if parent is not None:
        parent.join()
        os._exit(1)


def _init_worker(config: dict, run_dir: str, verify: set[int], host_factory) -> None:
    global _WORKER
    _WORKER = Worker(config, Path(run_dir), verify, host_factory)
    atexit.register(_WORKER.close)
    threading.Thread(target=_exit_with_parent, daemon=True).start()


def _play(seed: int) -> dict:
    return _WORKER.play(seed)


def _rows(path: Path) -> list[dict]:
    """games.jsonl's rows; a crash-truncated or NUL-filled last line is dropped (runlog.read_jsonl), a corrupt line
    before it raises."""
    return read_jsonl(path)[0]


def summarize(rows: list[dict]) -> dict:
    """Score table of the ok games (the last ok line per seed): games, mean / median / best / worst trips, the share
    alive at each SURVIVAL_S second, collapses (terminated before COLLAPSE_S s), rejected commands per command,
    no-op draws per draw decision, action kinds, and the replay-verification counts."""
    ok = {r["seed"]: r for r in rows if r.get("status") == "ok"}
    games = [ok[s] for s in sorted(ok)]
    failed = sorted({r["seed"] for r in rows if r.get("status") != "ok"} - ok.keys())
    out: dict = {"version": STROKEQ_VERSION, "games": len(games), "failed_seeds": failed}
    if not games:
        return out
    trips = np.array([g["trips"] for g in games], dtype=float)
    seconds = np.array([g["seconds"] for g in games], dtype=float)
    terminated = np.array([g["terminated"] for g in games], dtype=bool)
    kinds: collections.Counter[str] = collections.Counter()
    for g in games:
        kinds.update(g["kinds"])
    commands = sum(g["commands"] for g in games)
    verified = [g for g in games if "verified" in g]
    out.update({
        "mean": float(trips.mean()), "median": float(np.median(trips)), "best": int(trips.max()),
        "worst": int(trips.min()), "mean_seconds": float(seconds.mean()),
        "alive_at": {str(t): float(np.mean(~terminated | (seconds >= t))) for t in SURVIVAL_S},
        f"collapses_before_{COLLAPSE_S}s": int(np.sum(terminated & (seconds < COLLAPSE_S))),
        "decisions": sum(g["decisions"] for g in games), "commands": commands,
        "rejected": sum(g["rejected"] for g in games),
        "rejected_rate": sum(g["rejected"] for g in games) / commands if commands else None,
        "noop_draws": sum(g["noop_draws"] for g in games), "draws": kinds["draw"],
        "noop_draw_rate": sum(g["noop_draws"] for g in games) / kinds["draw"] if kinds["draw"] else None,
        "kinds": dict(sorted(kinds.items())),
        "verified": sum(g["verified"] is True for g in verified),
        "verify_failed": [g["seed"] for g in verified if g["verified"] is False],
        "verify_faults": [g["seed"] for g in verified if g["verified"] is None],
    })
    return out


def _model_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m strokeq.play", description=__doc__.split("\n\n")[0])
    p.add_argument("--model", required=True, type=Path, help="model.pt of a strokeq.train_bc run")
    p.add_argument("--seeds", required=True, help="inclusive range A-B (or one seed)")
    p.add_argument("--run", required=True)
    p.add_argument("--workers", type=int, default=8)
    p.add_argument("--setting", choices=("A", "B"), default=None, help="wait setting (default: the model's)")
    p.add_argument("--verify-sample", type=int, default=0, help="replay-verify this many games")
    p.add_argument("--cap-s", type=float, default=3600.0)
    p.add_argument("--out", type=Path, default=RUNS_DIR, help="folder of the runs")
    p.add_argument("--allow-block", action="append", choices=OPTIONAL_BLOCKS, default=None,
                   help="also allow seeds of this block (repeatable); recorded in config.json")
    p.add_argument("--allow-legacy", action="store_true",
                   help="play a model saved before encoder hashes or of a version in LEGACY_MODEL_VERSIONS "
                        "(model.load_model), with a warning")
    p.add_argument("--allow-code-change", action="store_true",
                   help="continue a run across a git HEAD, dirty strokeq/ or encoder change (recorded)")
    return p


def main(argv: list[str] | None = None, host_factory=Host) -> int:
    args = _parser().parse_args(argv)
    seeds = parse_seeds(args.seeds)
    allow_block = sorted(set(args.allow_block or ()))
    banned = refused_seeds(seeds, allow_block)
    if banned:
        seed, block = banned[0]
        print(f"refused: seed {seed} ({len(banned)} seed(s) in all) is in block {block or 'none'}; play takes "
              f"{' and '.join(DEFAULT_BLOCKS)} by default, {' or '.join(OPTIONAL_BLOCKS)} only with --allow-block, "
              "never final or an avoided block", file=sys.stderr)
        return 2
    if args.workers < 1:
        print("refused: --workers must be at least 1", file=sys.stderr)
        return 2
    model_path = args.model.resolve()
    try:
        settings = model_settings(model_path, args.allow_legacy)
    except ValueError as e:
        print(f"refused: {e}", file=sys.stderr)
        return 2
    config = {"version": STROKEQ_VERSION, "model": str(model_path), "model_sha256": _model_sha256(model_path),
              "setting": args.setting or settings["setting"], "model_setting": settings["setting"],
              "flood": settings["flood"], "cap_s": args.cap_s}
    git, dirty = _git()
    enc = encoder_hash()
    run_dir = args.out / args.run
    config_path = run_dir / "config.json"
    continues: list[dict] = []
    if config_path.exists():
        written = json.loads(config_path.read_text(encoding="utf-8"))
        old = {k: written.get(k) for k in config}
        if old != config:
            print(f"refused: {config_path} was written with other settings: {old} (now {config})", file=sys.stderr)
            return 2
        continues = list(written.get("continues", []))
        last = continues[-1] if continues else written
        problems = ([f"git HEAD {git[:12] or '?'} is not the run's {str(last.get('git'))[:12]}"]
                    * (git != last.get("git")) + ["strokeq/ has uncommitted changes"] * dirty
                    + [f"encoder_hash {enc[:12]}.. is not the run's {str(last.get('encoder_hash'))[:12]}"]
                    * (enc != last.get("encoder_hash")))
        if problems and not args.allow_code_change:
            print(f"refused: {run_dir} would continue across a code change: {'; '.join(problems)} (pass "
                  "--allow-code-change to continue anyway; it is recorded in config.json)", file=sys.stderr)
            return 2
        continues.append({"git": git, "git_dirty": dirty, "encoder_hash": enc,
                          "allow_code_change": bool(problems), "code_changes": problems})
    config["allow_legacy"] = bool(args.allow_legacy)  # read by the workers; not compared on a continuation
    (run_dir / "replays").mkdir(parents=True, exist_ok=True)
    first = json.loads(config_path.read_text(encoding="utf-8")) if config_path.exists() else {}
    _write_json(config_path, {**config, "seeds": args.seeds, "workers": args.workers,
                              "verify_sample": args.verify_sample, "allow_block": allow_block,
                              "git": first.get("git", git), "git_dirty": first.get("git_dirty", dirty),
                              "encoder_hash": first.get("encoder_hash", enc), "continues": continues})
    for stale in (run_dir / "replays").glob("*.tmp"):
        stale.unlink()

    games_path = run_dir / "games.jsonl"
    # Rewrite games.jsonl without a crash tail before appending, so no new row glues onto it.
    done = {r["seed"] for r in repair_jsonl(games_path) if r.get("status") == "ok"}
    todo = [s for s in seeds if s not in done]
    verify = verify_sample(seeds, args.verify_sample)
    print(f"run {args.run}: {len(seeds) - len(todo)} of {len(seeds)} seeds done, {len(todo)} to play on "
          f"{min(args.workers, max(len(todo), 1))} worker(s); setting {config['setting']}, flood {config['flood']}",
          flush=True)

    start = time.monotonic()
    new_rows: list[dict] = []
    with open(games_path, "a", encoding="utf-8") as games:
        def record(row: dict) -> None:
            new_rows.append(row)
            games.write(json.dumps(row) + "\n")
            games.flush()
            print(f"{row['seed']} {row['status']} trips={row.get('trips')} seconds={row.get('seconds')} "
                  f"wall={row['wall_s']}s" + (f" verified={row['verified']}" if "verified" in row else "")
                  + (f" error={row['error'][-200:]!r}" if "error" in row else ""), flush=True)

        if todo and args.workers == 1:
            worker = Worker(config, run_dir, verify, host_factory)
            try:
                for seed in todo:
                    record(worker.play(seed))
            finally:
                worker.close()
        elif todo:
            with ProcessPoolExecutor(max_workers=min(args.workers, len(todo)), mp_context=MP_CONTEXT,
                                     initializer=_init_worker,
                                     initargs=(config, str(run_dir), verify, host_factory)) as executor:
                for future in as_completed([executor.submit(_play, s) for s in todo]):
                    record(future.result())

    summary = summarize(_rows(games_path))
    _write_json(run_dir / "summary.json", summary)
    print(f"run {args.run}: {len(new_rows)} games in {(time.monotonic() - start) / 60:.1f} min; {summary['games']} "
          f"ok in total" + (f", mean {summary['mean']:.1f} / median {summary['median']:.1f} / best "
                            f"{summary['best']}" if summary["games"] else ""), flush=True)
    bad = [r for r in new_rows if r["status"] != "ok" or r.get("verified", True) is not True]
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
