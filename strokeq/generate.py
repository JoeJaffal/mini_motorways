"""Generate teacher game files: one gated teacher game per seed, written to output/strokeq/games/<wave>/<seed>.npz.

    python -m strokeq.generate --wave NAME --seeds A-B --kind clean|eps|weak --policy SPEC --workers 12
                               [--eps 0.15] [--teacher normal|markov] [--no-gate] [--cap-s 3600] [--verify]

The wave folder also gets config.json (the run's settings, the policy file's sha256 and, for eps waves, the
perturbation scheme of ruling R17) and progress.jsonl (one line per game: seed, trips, seconds, bytes, wall_s,
status, and the gate counters; failed games add error). A run resumes: seeds that already have an .npz are skipped,
stale .tmp files are removed, an .npz without an ok progress row (a game written just before a crash) gets one from
its meta (backfilled: true), and a run whose settings differ from the wave's config.json is refused (keys added
since, ADDITIVE_CONFIG_KEYS, may be missing from an old config.json). kind eps needs --eps != 0 and every other
kind --eps 0. A HostError (ScenarioRejected included) fails that game only, logs status "failed" and restarts that
worker's host; any other exception fails that game only too, with status "error" and its traceback in the row and
the log (after a MemoryError the worker waits 60-120 s before its next game). No game starts while the disk holding
the wave has less than 8 GB free. With --verify each game's AiReplay recording is replay-verified
(evolved_rules.verify) and the verdict is logged as verified. The machine is kept awake while the run plays
(evolved_rules.power.keep_awake).

Exit codes: 0 every game ok; 2 refused; 3 stopped at the disk floor; 4 (EXIT_GAMES_FAILED) the run finished but
some game failed or errored, so a launcher retries the wave (the failed seeds have no .npz and are played again).

Workers are spawned processes, one Host each; with --workers 1 the games run in this process. torch is never
imported.
"""
from __future__ import annotations

import argparse
import atexit
import hashlib
import json
import multiprocessing
import os
import random
import shutil
import sys
import tempfile
import threading
import time
import traceback
from concurrent.futures import FIRST_COMPLETED, Future, ProcessPoolExecutor, wait
from pathlib import Path

from evolved_rules.evaluate import make_policy, parse_seeds
from evolved_rules.host import Host, HostError
from evolved_rules.power import keep_awake
from strokeq.gamefile import KINDS, write_game
from strokeq.seeds import AVOID, FINAL
from strokeq.teacher import PERTURB_SCHEME, play_teacher_game
from strokeq.version import STROKEQ_VERSION

GAMES_DIR = Path("output") / "strokeq" / "games"
MIN_FREE_GB = 8
GiB = 1024 ** 3
MP_CONTEXT = multiprocessing.get_context("spawn")
COUNTERS = ("skipped_noops", "forced_offers", "reversed_draws", "mask_violations")
ADDITIVE_CONFIG_KEYS = ("policy_sha256",)  # config keys added after waves were started; an old config may lack them
EXIT_GAMES_FAILED = 4
MEMORY_BACKOFF_S = (60.0, 120.0)
_sleep = time.sleep  # the MemoryError back-off (tests replace it)


def policy_sha256(spec: str) -> str | None:
    """The sha256 of the file a policy spec names ("tree:<file>" and the like), None for a spec without a file."""
    _, _, rest = spec.partition(":")
    path = Path(rest) if rest else None
    if path is None or not path.is_file():
        return None
    return hashlib.sha256(path.read_bytes()).hexdigest()


class Worker:
    """Plays seeds on one long-lived host (restarted after a HostError) and writes their game files."""

    def __init__(self, config: dict, wave_dir: Path, host_factory=Host):
        self.config = config
        self.wave_dir = Path(wave_dir)
        self.host_factory = host_factory
        self.host = None
        self.policy = make_policy(config["policy"])

    def play(self, seed: int) -> dict:
        c = self.config
        start = time.monotonic()
        try:
            if self.host is None:
                self.host = self.host_factory()
            tg = play_teacher_game(self.host, seed, self.policy, teacher=c["teacher"], eps=c["eps"],
                                   cap_s=c["cap_s"], gate=c["gate"])
            meta = {"seed": seed, **{k: c[k] for k in ("policy", "kind", "teacher", "eps", "cap_s")},
                    "policy_sha256": c.get("policy_sha256")}
            n = write_game(self.wave_dir / f"{seed}.npz", tg, meta)
            row = {"seed": seed, "trips": tg.trips, "seconds": tg.seconds, "bytes": n,
                   "wall_s": round(time.monotonic() - start, 1), "status": "ok", "terminated": tg.terminated,
                   **{k: getattr(tg, k) for k in COUNTERS}}
            if tg.perturb is not None:
                row.update({k: v for k, v in tg.perturb.items() if k != "perturb_parts"})
            if c["verify"]:
                row["verified"] = self._verify(seed, tg.recording)
            return row
        except HostError as e:
            self.close()
            return {"seed": seed, "trips": None, "seconds": None, "bytes": 0,
                    "wall_s": round(time.monotonic() - start, 1), "status": "failed", "error": str(e)[:2000]}
        except Exception as e:  # noqa: BLE001 - one game's bug or MemoryError must not end the wave
            self.close()
            row = {"seed": seed, "trips": None, "seconds": None, "bytes": 0,
                   "wall_s": round(time.monotonic() - start, 1), "status": "error",
                   "error": traceback.format_exc()[-4000:]}
            if isinstance(e, MemoryError):
                _sleep(random.uniform(*MEMORY_BACKOFF_S))
            return row

    def _verify(self, seed: int, recording: dict) -> bool:
        from evolved_rules.verify import verify_recording
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / f"{seed}.json"
            path.write_text(json.dumps(recording), encoding="utf-8")
            passed, output = verify_recording(path)
        if not passed:
            (self.wave_dir / f"{seed}.verify.txt").write_text(output, encoding="utf-8")
        return passed

    def close(self) -> None:
        host, self.host = self.host, None
        if host is not None:
            try:
                host.close()
            except Exception:  # noqa: BLE001 - a broken host is dropped; the next game starts a new one
                pass


# Worker processes (module level: workers are spawned).
_WORKER: Worker | None = None


def _exit_with_parent() -> None:
    """End this worker when its parent is gone; its host exits when its stdin closes."""
    parent = multiprocessing.parent_process()
    if parent is not None:
        parent.join()
        os._exit(1)


def _init_worker(config: dict, wave_dir: str, host_factory) -> None:
    global _WORKER
    _WORKER = Worker(config, Path(wave_dir), host_factory)
    atexit.register(_WORKER.close)
    threading.Thread(target=_exit_with_parent, daemon=True).start()


def _play(seed: int) -> dict:
    return _WORKER.play(seed)


class _InProcess:
    """The executor of --workers 1: plays each submitted seed at once, in this process."""

    def __init__(self, worker: Worker):
        self.worker = worker

    def submit(self, _fn, seed: int) -> Future:
        f: Future = Future()
        try:
            f.set_result(self.worker.play(seed))
        except BaseException as e:
            f.set_exception(e)
        return f

    def shutdown(self, wait: bool = True, cancel_futures: bool = False) -> None:
        self.worker.close()


def _disk_low(path: Path) -> str | None:
    free = shutil.disk_usage(path).free
    if free < MIN_FREE_GB * GiB:
        return f"stopping: {free / GiB:.1f} GB free on the disk of {path} is under the {MIN_FREE_GB} GB floor"
    return None


def _read_progress(path: Path) -> list[dict]:
    """The rows of a progress.jsonl; an unparseable line (a write cut short by a crash) is skipped."""
    if not path.exists():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return rows


def backfill_rows(wave_dir: Path) -> list[dict]:
    """Progress rows, from their meta, for the .npz files of wave_dir that have no ok row."""
    import numpy as np

    ok = {r.get("seed") for r in _read_progress(wave_dir / "progress.jsonl") if r.get("status") == "ok"}
    rows = []
    for path in sorted(wave_dir.glob("*.npz")):
        try:
            seed = int(path.stem)
        except ValueError:
            continue
        if seed in ok:
            continue
        with np.load(path) as z:
            meta = json.loads(z["meta"].tobytes().decode("utf-8"))
        rows.append({"seed": seed, "trips": meta.get("trips"), "seconds": meta.get("seconds"),
                     "bytes": path.stat().st_size, "wall_s": None, "status": "ok",
                     "terminated": meta.get("terminated"), **{k: meta.get(k) for k in COUNTERS},
                     "backfilled": True})
    return rows


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m strokeq.generate", description=__doc__.split("\n\n")[0])
    p.add_argument("--wave", required=True)
    p.add_argument("--seeds", required=True, help="inclusive range A-B (or one seed)")
    p.add_argument("--kind", required=True, choices=KINDS)
    p.add_argument("--policy", required=True, help="evolved_rules policy spec, e.g. tree:<file>")
    p.add_argument("--workers", type=int, default=12)
    p.add_argument("--eps", type=float, default=0.0)
    p.add_argument("--teacher", choices=("normal", "markov"), default="normal")
    p.add_argument("--no-gate", dest="gate", action="store_false", help="record the plain teacher (ruling R9 off)")
    p.add_argument("--cap-s", type=float, default=3600.0)
    p.add_argument("--verify", action="store_true", help="replay-verify every game's recording")
    p.add_argument("--out", type=Path, default=GAMES_DIR, help="folder of the waves")
    return p


def main(argv: list[str] | None = None, host_factory=Host) -> int:
    args = _parser().parse_args(argv)
    seeds = parse_seeds([args.seeds])
    banned = [s for s in seeds if s in FINAL or any(s in r for r in AVOID)]
    if banned:
        print(f"refused: seeds {banned[0]}.. are in the final block or an avoided block", file=sys.stderr)
        return 2
    if args.workers < 1:
        print("refused: --workers must be at least 1", file=sys.stderr)
        return 2
    if (args.kind == "eps") != (args.eps != 0.0):
        print(f"refused: kind {args.kind} with --eps {args.eps} (kind eps needs --eps != 0, every other kind "
              "--eps 0)", file=sys.stderr)
        return 2
    wave_dir = args.out / args.wave
    wave_dir.mkdir(parents=True, exist_ok=True)
    config = {"version": STROKEQ_VERSION, "wave": args.wave, "kind": args.kind, "policy": args.policy,
              "teacher": args.teacher, "eps": args.eps, "gate": args.gate, "cap_s": args.cap_s,
              "verify": args.verify, "policy_sha256": policy_sha256(args.policy)}
    if args.eps != 0.0:
        config["perturb_scheme"] = PERTURB_SCHEME
    config_path = wave_dir / "config.json"
    if config_path.exists():
        old = json.loads(config_path.read_text(encoding="utf-8"))
        old.pop("seeds", None)
        now = {k: v for k, v in config.items() if k in old or k not in ADDITIVE_CONFIG_KEYS}
        if old != now:
            print(f"refused: {config_path} was written with other settings: {old} (now {now})", file=sys.stderr)
            return 2
    config_path.write_text(json.dumps({**config, "seeds": args.seeds}, indent=1), encoding="utf-8")
    for stale in wave_dir.glob("*.tmp"):
        stale.unlink()
    orphans = backfill_rows(wave_dir)
    if orphans:
        with open(wave_dir / "progress.jsonl", "a", encoding="utf-8") as progress:
            progress.writelines(json.dumps(r) + "\n" for r in orphans)
        print(f"wave {args.wave}: back-filled progress rows for {len(orphans)} .npz file(s) without one: "
              f"{[r['seed'] for r in orphans][:20]}", flush=True)

    todo = [s for s in seeds if not (wave_dir / f"{s}.npz").exists()]
    print(f"wave {args.wave}: {len(seeds) - len(todo)} of {len(seeds)} seeds done, {len(todo)} to play "
          f"on {args.workers} worker(s)", flush=True)
    if args.workers == 1:
        executor = _InProcess(Worker(config, wave_dir, host_factory))
    else:
        os.environ["PYTHONHASHSEED"] = "0"  # as evolved_rules.evaluate: inherited by the spawned workers
        executor = ProcessPoolExecutor(max_workers=args.workers, mp_context=MP_CONTEXT, initializer=_init_worker,
                                       initargs=(config, str(wave_dir), host_factory))

    start = time.monotonic()
    rows: list[dict] = []
    stopped = None
    queue = iter(todo)
    inflight: set[Future] = set()

    def fill() -> str | None:
        while len(inflight) < args.workers:
            low = _disk_low(wave_dir)
            if low:
                return low
            seed = next(queue, None)
            if seed is None:
                return None
            inflight.add(executor.submit(_play, seed))
        return None

    try:
        with keep_awake(), open(wave_dir / "progress.jsonl", "a", encoding="utf-8") as progress:
            stopped = fill()
            while inflight:
                done, _ = wait(inflight, return_when=FIRST_COMPLETED)
                for f in done:
                    inflight.remove(f)
                    row = f.result()
                    rows.append(row)
                    progress.write(json.dumps(row) + "\n")
                    progress.flush()
                    print(f"{row['seed']} {row['status']} trips={row['trips']} wall={row['wall_s']}s "
                          f"bytes={row['bytes']}" + (f" error={row['error'][:200]!r}" if "error" in row else ""),
                          flush=True)
                    if row["status"] == "error":
                        print(row["error"], flush=True)
                if stopped is None:
                    stopped = fill()
    finally:
        executor.shutdown(wait=True, cancel_futures=True)

    ok = [r for r in rows if r["status"] == "ok"]
    hours = (time.monotonic() - start) / 3600
    print(f"wave {args.wave}: {len(ok)} ok, {len(rows) - len(ok)} failed in {hours * 60:.1f} min"
          + (f", {len(ok) / hours:.0f} games/h, {sum(r['bytes'] for r in ok) / len(ok) / 1e6:.2f} MB/game"
             if ok and hours > 0 else ""), flush=True)
    if stopped:
        print(stopped, file=sys.stderr)
        return 3
    if len(ok) < len(rows):
        print(f"wave {args.wave}: {len(rows) - len(ok)} game(s) failed or errored; exit {EXIT_GAMES_FAILED} so the "
              "wave is retried", file=sys.stderr)
        return EXIT_GAMES_FAILED
    return 0


if __name__ == "__main__":
    sys.exit(main())
