"""Batch evaluation engine with a persistent result cache (Phase 2 Task 4).

    engine = Engine(workers=10, cap_s=3600.0, cache_path=RUNS / "cache.jsonl")
    results = engine.play([(text, seed), ...])   # one game summary per job, in job order
    engine.record(text, seed, path, verify=True)  # one recorded (and verified) game, for final evaluation

A job is (individual text, seed); its result is the game summary (GameResult.summary(), no recording) of
TreePolicy(text) with coverage targets (the evolved policies' setting) played to cap_s. A game is
deterministic, so a result is cached for good under the key (CODE_VERSION, canonical text, seed, cap_s) in an
append-only JSONL file: a cached job never plays again, in this process or the next one (resume). Duplicate
jobs in one batch play once. Results are returned as fresh JSON-decoded copies, so a cached result and a
freshly played one are equal and independent.

Workers. Each worker slot is a spawn-context ProcessPoolExecutor with exactly one process, set up by
evaluate.py's worker initializer (the parent watchdog: a worker exits when the parent dies) and keeping one
long-lived Host (evaluate._worker_host) across games. The engine hands a slot one game at a time, so every
game starts as soon as it is submitted and its wall-clock deadline (timeout_s, default 3600 s) is exact. One
process per executor is what makes a fault local: a timed-out worker is killed with its host (taskkill /T on
Windows) and a crashed one (BrokenProcessPool) is attributed to the one game it was playing; either way only
that slot is replaced. A shared pool can do neither: it cannot kill one worker, and a crash breaks every
pending future. Nothing is ever queued ahead of a worker, so evaluate.py's abort flag has nothing to skip
and is not used.

Sleep. Deadlines count awake time only. On Windows time.monotonic() includes time the machine spent suspended
(S3 or Modern Standby), so on waking every deadline would have passed and every running game would be killed
as hung. The parent therefore never blocks longer than POLL_S (5 s); each pass measures the time since the
previous one, and a gap more than SUSPEND_MARGIN_S (30 s) beyond the wait it asked for is taken as a
suspend: every running deadline moves back by the excess (one "suspend detected" line on stderr). A real hang
still times out after timeout_s of awake time. A parent busy for over 30 s in one pass (killing a worker) is
counted the same way, which only lengthens the running deadlines by that time. Results are unaffected.

Faults. A game that raises (the worker then closes its host, so the retry starts on a fresh one), times out
or crashes its worker is retried once; a second failure of the same game raises EngineError. Any error or
interrupt first caches every game that has already finished (including one that finished in the same instant
as the fatal failure, or while the parent was busy killing another worker), then kills the workers still
playing and propagates. So a rerun replays nothing that completed.

The cache is append-only and written by the parent only, one fsynced line per finished game. A torn last
line (a kill in the middle of a write) is skipped when the cache is loaded, and the next append starts on a
new line. One cache file must not be shared by two live engines.
"""
from __future__ import annotations

import functools
import json
import math
import os
import subprocess
import sys
import time
from collections import deque
from concurrent.futures import FIRST_COMPLETED, BrokenExecutor, ProcessPoolExecutor, wait
from pathlib import Path

from . import evaluate as ev
from .agent import play_game
from .gp import TreePolicy, individual_from_text, individual_text
from .host import CITY_SCENARIOS, RANDOMNESS_ENV, check_randomness, check_scenario, default_host_dll, simulator_version
from .power import SUSPEND_MARGIN_S, suspend_excess  # noqa: F401  (SUSPEND_MARGIN_S re-exported)
from .verify import build_verifier, verify_recording

# Bump whenever agent behaviour changes (agent, candidates, executor, features, gp, session, state, the
# simulator): it is part of every cache key, so results from older code are never reused.
CODE_VERSION = "gp82-v1"  # gp82-v1: end-of-game network fields in GameResult (houses connected, road/bridge/roundabout/light cells, roads drawn), objective82, git sync; gp9-v2: motorways read, crossed and built (place-tree motorway branch behind Space.motorways); gp9-v1: remove head + driveway turns behind Space.removes/turns, stub removal candidates, parcel race fix; gp8-v1: multi-city map ids and keyed randomness in the engine, placement-only checks (no decision), pl_placed, roundabout head; gp8-v0: --city in evaluate/battery7 (LosAngeles default, games unchanged); gp7-v2: gp-7-lite slots (cslot/tslot trailers, gate primitive, slot epochs); gp7-v1: flags/planner trailers, evolvable planner (moves=v7)
# gp6-v1: planner follows simulator f34 (road stock per paid link, bridge per crossing, water degree <= 2)
DEFAULT_TIMEOUT_S = 3600.0  # seconds of awake wall clock per game (a suspend does not count); gp-6: was 900, a game on battery can take over 15 min
KILL_TIMEOUT_S = 30.0
POLL_S = 5.0  # the parent's longest single wait, so a suspend is seen within one poll of waking
REMOTE_BASE = 1000  # gp-9: slot indices from here on are remote slots (evolved_rules.remote)
MP_CONTEXT = ev.MP_CONTEXT  # spawn, as evaluate.py


class EngineError(RuntimeError):
    """A game failed twice (raised, timed out or crashed its worker); the run cannot go on without it."""


def canonical_text(text: str) -> str:
    """The individual's canonical text (gp.individual_text): equal individuals share one cache key.

    ValueError for anything that is not an individual text.
    """
    if not isinstance(text, str):
        raise ValueError(f"an individual text is a str, got {type(text).__name__}")
    return individual_text(individual_from_text(text))


@functools.lru_cache(maxsize=None)
def _host_simulator_version(dll: str) -> str:
    return simulator_version(Path(dll))


def _simulator_version() -> str:
    """The simulatorVersion every game of this process reports: the host DLL's (asked once per DLL path and
    process), plus "-keyed" when RANDOMNESS_ENV is keyed (gp-8; the host then replies f35's keyed version)."""
    base = _host_simulator_version(str(default_host_dll()))
    keyed = check_randomness(os.environ.get(RANDOMNESS_ENV) or "stream") == "keyed"
    return base + "-keyed" if keyed else base


# gp-8: a job's "seed" is a map id, city index (CITY_SCENARIOS order) * MAP_STRIDE + scenario seed. Los Angeles is
# index 0, so an LA map id is its plain seed and every pre-gp-8 job and cache key is unchanged.
MAP_STRIDE = 1_000_000


def map_id(city: str, seed: int) -> int:
    if isinstance(seed, bool) or not isinstance(seed, int) or not 0 <= seed < MAP_STRIDE:
        raise ValueError(f"a scenario seed is an int in [0, {MAP_STRIDE}), got {seed!r}")
    return CITY_SCENARIOS.index(check_scenario(city)) * MAP_STRIDE + seed


def split_map(mid: int) -> tuple[str, int]:
    """(city, scenario seed) of a map id; ValueError outside the known cities."""
    k, seed = divmod(int(mid), MAP_STRIDE)
    if not 0 <= k < len(CITY_SCENARIOS):
        raise ValueError(f"map id {mid} names no city")
    return CITY_SCENARIOS[k], seed


def cache_version() -> str:
    """The version part of every cache key: "<CODE_VERSION>@<simulatorVersion>".

    gp-5: results depend on the simulator as much as on the agent, and the simulator changes on its own branch,
    so a game is only reused for the same agent code and the same simulator version.
    """
    return f"{CODE_VERSION}@{_simulator_version()}"


def check_simulator(result: dict, what: str, mid: int | None = None) -> None:
    """EngineError unless the game was played on the simulator version the cache key names and, given its map id,
    on that map's city and seed."""
    if mid is not None:
        city, seed = split_map(mid)
        if result.get("city", "LosAngeles") != city or result.get("scenario_seed", seed) != seed:
            raise EngineError(f"{what} should be {city} seed {seed}, but the game reports "
                              f"{result.get('city')!r} seed {result.get('scenario_seed')!r}")
    expected, got = _simulator_version(), result.get("simulator_version")
    if got != expected:
        raise EngineError(f"{what} was played on simulator {got!r}, but this engine keys results on {expected!r} "
                          f"(the host DLL changed while the engine was running?)")


def cache_key(text: str, seed: int, cap_s: float) -> tuple[str, str, int, float]:
    """(cache_version(), text, seed, cap_s) with text already canonical."""
    return (cache_version(), text, int(seed), float(cap_s))


# ---------------------------------------------------------------------------------------------------------
# Worker side (module level: pickled by reference into spawned workers)
# ---------------------------------------------------------------------------------------------------------

def _play_job(text: str, seed: int, cap_s: float) -> dict:
    """Play one unrecorded game on this worker's long-lived host; returns its summary.

    An exception closes the host before it propagates (its reply stream may be out of step), so the next game
    on this worker, the retry included, starts on a fresh host.
    """
    try:
        city, s = split_map(seed)
        result = play_game(ev._worker_host(), s, TreePolicy(text), cap_s=cap_s, record=False, scenario=city)
        return result.summary()
    except BaseException:
        ev._close_host()
        raise


def _log_job(text: str, seed: int, cap_s: float, path: str) -> dict:
    """gp-7: play one unrecorded game with decision logging (agent._build_routes_v7) and write the records to
    `path` as gzipped JSONL (one line per decision). Returns the game summary."""
    import gzip
    try:
        policy = TreePolicy(text)
        policy.decision_log = []
        city, s = split_map(seed)
        result = play_game(ev._worker_host(), s, policy, cap_s=cap_s, record=False, scenario=city)
        out = Path(path)
        tmp = out.with_name(out.name + ".tmp")
        with gzip.open(tmp, "wt", encoding="utf-8") as f:
            for rec in policy.decision_log:
                f.write(json.dumps(rec) + "\n")
        os.replace(tmp, out)
        return result.summary()
    except BaseException:
        ev._close_host()
        raise


def _record_job(text: str, seed: int, cap_s: float, path: str, verify: bool) -> dict:
    """Play one recorded game, write the recording to path and, if asked, verify it.

    Returns the summary plus "verified" (None when not verifying). A rejected replay also gets
    <path stem>.verify.txt with the verifier's output, as evaluate.py; a verifier fault raises.
    """
    try:
        city, s = split_map(seed)
        result = play_game(ev._worker_host(), s, TreePolicy(text), cap_s=cap_s, record=True, scenario=city)
        out = Path(path)
        out.write_text(json.dumps(result.recording), encoding="utf-8")
        summary = result.summary()
        verified = None
        if verify:
            verified, output = verify_recording(out)
            if not verified:
                out.with_name(f"{out.stem}.verify.txt").write_text(output, encoding="utf-8")
        summary["verified"] = verified
        return summary
    except BaseException:
        ev._close_host()
        raise


# ---------------------------------------------------------------------------------------------------------
# Parent side
# ---------------------------------------------------------------------------------------------------------

def _make_worker():
    """One worker slot: a one-process spawn executor with evaluate.py's initializer (tests substitute this)."""
    return ProcessPoolExecutor(max_workers=1, mp_context=MP_CONTEXT, initializer=ev._init_worker,
                               initargs=(None,))


def _kill_worker(executor) -> None:
    """Stop a slot now: kill its process with its whole tree (the host), then drop the executor.

    On Windows a killed worker would leave a hung host running (only a host that reads its stdin sees the EOF),
    so taskkill /T takes the tree. An in-process substitute (no processes) is only shut down: its thread
    finishes its job and the result is ignored.
    """
    processes = list((getattr(executor, "_processes", None) or {}).values())
    for p in processes:
        if p.is_alive():
            if sys.platform == "win32":
                try:
                    subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True,
                                   timeout=KILL_TIMEOUT_S)
                except (OSError, subprocess.SubprocessError):
                    pass
            try:
                p.kill()
            except (OSError, ValueError, AttributeError):
                pass
    executor.shutdown(wait=False, cancel_futures=True)
    for p in processes:
        p.join(KILL_TIMEOUT_S)


class Engine:
    """Plays (individual text, seed) jobs on `workers` long-lived worker processes, caching every result.

    Counters (cumulative over the engine's life): games_played (games finished on a worker, every recorded
    game included, so it measures compute), cache_hits (jobs answered from the cache, duplicates in a batch
    counted once), retries (failed attempts retried).
    """

    def __init__(self, workers: int = 10, cap_s: float = ev.DEFAULT_CAP_S, cache_path: str | Path | None = None,
                 *, timeout_s: float = DEFAULT_TIMEOUT_S, clock=None, randomness: str | None = None,
                 listen: int | None = None) -> None:
        ev._check_cap(cap_s)
        if randomness is not None:  # gp-8: inherited by the spawned workers' hosts; part of every cache key
            os.environ[RANDOMNESS_ENV] = check_randomness(randomness)
        if not (isinstance(timeout_s, (int, float)) and math.isfinite(timeout_s) and timeout_s > 0):
            raise ValueError(f"timeout_s must be a finite number of seconds > 0, got {timeout_s!r}")
        self.workers = max(1, int(workers))
        self.cap_s = float(cap_s)
        self.timeout_s = float(timeout_s)
        self._clock = time.monotonic if clock is None else clock  # injectable for the suspend tests
        self.cache_path = Path(cache_path) if cache_path is not None else None
        self.games_played = self.cache_hits = self.retries = 0
        self._slots: list = []
        # gp-9: remote slots (evolved_rules.remote): other machines dial in on `listen`; slot index -> RemoteSlot
        self._remote: dict = {}
        self._next_remote = REMOTE_BASE
        self._listener = None
        if listen is not None:
            from . import remote
            self._listener = remote.Listener(int(listen), os.environ.get(remote.TOKEN_ENV, ""), cache_version(),
                                             remote._commit())
        self._cache: dict[tuple, dict] = {}
        self._torn_tail = False
        os.environ["PYTHONHASHSEED"] = "0"  # inherited by the spawned workers
        if self.cache_path is not None:
            self._load_cache()

    # --- cache ---------------------------------------------------------------------------------------------

    def _load_cache(self) -> None:
        """Read every well-formed line; keep those of this cache_version(). A torn line is skipped."""
        if not self.cache_path.exists():
            return
        data = self.cache_path.read_bytes()
        self._torn_tail = bool(data) and not data.endswith(b"\n")
        version = cache_version()
        for raw in data.decode("utf-8", errors="replace").splitlines():
            try:
                line = json.loads(raw)
                key = (line["version"], line["text"], int(line["seed"]), float(line["cap_s"]))
                result = line["result"]
            except (ValueError, KeyError, TypeError):
                continue
            if key[0] == version and isinstance(result, dict):
                self._cache[key] = result

    def _store(self, key: tuple, result: dict) -> dict:
        """Cache a finished game (in memory and, with a cache file, one fsynced JSONL line); returns a copy."""
        encoded = json.dumps(result)
        self._cache[key] = json.loads(encoded)
        if self.cache_path is not None:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            line = json.dumps({"version": key[0], "text": key[1], "seed": key[2], "cap_s": key[3],
                               "result": result})
            with open(self.cache_path, "a", encoding="utf-8", newline="\n") as f:
                if self._torn_tail:  # never glue a new line onto a torn one
                    f.write("\n")
                    self._torn_tail = False
                f.write(line + "\n")
                f.flush()
                os.fsync(f.fileno())
        return json.loads(encoded)

    def cached(self, text: str, seed: int) -> dict | None:
        """The cached result of (text, seed) at this engine's cap, or None; never plays."""
        result = self._cache.get(cache_key(canonical_text(text), seed, self.cap_s))
        return None if result is None else json.loads(json.dumps(result))

    # --- playing -------------------------------------------------------------------------------------------

    def play(self, jobs) -> list[dict]:
        """Results of (text, seed) jobs in job order: cached ones at once, the rest played once each.

        Every text is parsed before any game is played (ValueError for a bad one or a non-integer seed).
        """
        keys = []
        for job in jobs:
            text, seed = job
            if isinstance(seed, bool) or not isinstance(seed, int):
                raise ValueError(f"a seed is an int, got {seed!r}")
            keys.append(cache_key(canonical_text(text), seed, self.cap_s))
        todo: list[tuple] = []
        seen: set[tuple] = set()  # membership only; the order comes from `keys`
        for key in keys:
            if key in seen:
                continue
            seen.add(key)
            if key in self._cache:
                self.cache_hits += 1
            else:
                todo.append(key)
        if todo:
            def store(i: int, result: dict) -> None:
                self.games_played += 1
                check_simulator(result, f"seed {todo[i][2]}", todo[i][2])
                self._store(todo[i], result)

            tasks = [(f"seed {k[2]}", _play_job, (k[1], k[2], k[3]), self.timeout_s) for k in todo]
            self._run(tasks, store)
        return [json.loads(json.dumps(self._cache[key])) for key in keys]

    def play_logged(self, jobs, out_dir: str | Path) -> list[dict]:
        """gp-7: play (text, seed) jobs with decision logging, always (the records are the point), writing
        <out_dir>/<text hash>_<seed>.jsonl.gz per game. Results are cached like play()'s; a game already cached
        with a different summary raises EngineError (not deterministic). Returns the summaries in job order."""
        from .evolve import text_hash
        out_dir = Path(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        keys = []
        for text, seed in jobs:
            if isinstance(seed, bool) or not isinstance(seed, int):
                raise ValueError(f"a seed is an int, got {seed!r}")
            keys.append(cache_key(canonical_text(text), seed, self.cap_s))
        todo = list(dict.fromkeys(keys))
        got: dict[tuple, dict] = {}

        def store(i: int, result: dict) -> None:
            self.games_played += 1
            key = todo[i]
            check_simulator(result, f"seed {key[2]}", key[2])
            if key in self._cache:
                if json.loads(json.dumps(result)) != self._cache[key]:
                    raise EngineError(f"logged game seed {key[2]} differs from its cached result: not deterministic")
            else:
                self._store(key, result)
            got[key] = result

        tasks = [(f"logged seed {k[2]}", _log_job,
                  (k[1], k[2], k[3], str(out_dir / f"{text_hash(k[1])}_{k[2]}.jsonl.gz")), self.timeout_s)
                 for k in todo]
        if tasks:
            self._run(tasks, store)
        return [json.loads(json.dumps(self._cache[key])) for key in keys]

    def record(self, text: str, seed: int, path: str | Path, verify: bool = True) -> dict:
        """Play (text, seed) recorded, save the recording at path and verify it if asked; returns the summary.

        The summary carries "verified" (True/False, None without verify). The game is also cached; if the
        cache already held it with a different summary the game is not deterministic and EngineError is raised.
        The deadline is 2 x timeout_s when verifying (the verifier replays the whole game).
        """
        key = cache_key(canonical_text(text), seed, self.cap_s)
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        verify = bool(verify)
        if verify:
            build_verifier()  # once, in the parent: no first-build race between workers
        out: list[dict] = []
        timeout = self.timeout_s * (2 if verify else 1)
        self._run([(f"recorded seed {seed}", _record_job, (key[1], key[2], key[3], str(path), verify), timeout)],
                  lambda i, result: out.append(result))
        summary = out[0]
        self.games_played += 1  # a recorded game is always played, cached or not
        game = {k: v for k, v in summary.items() if k != "verified"}
        check_simulator(game, f"recorded seed {seed}", seed)
        if key in self._cache:
            if json.loads(json.dumps(game)) != self._cache[key]:
                raise EngineError(f"recorded game seed {seed} differs from its cached result: not deterministic "
                                  f"(or CODE_VERSION was not bumped after a behaviour change)")
        else:
            self._store(key, game)
        return summary

    def _absorb_remote(self) -> list[int]:
        """gp-9: register the remote slots that connected since the last call; returns their indices."""
        if self._listener is None:
            return []
        out = []
        for slot in self._listener.take_new():
            self._remote[self._next_remote] = slot
            out.append(self._next_remote)
            self._next_remote += 1
        return out

    def _slot(self, i: int):
        if i >= REMOTE_BASE:
            return self._remote[i]
        while len(self._slots) <= i:
            self._slots.append(None)
        if self._slots[i] is None:
            self._slots[i] = _make_worker()
        return self._slots[i]

    def _drop(self, i: int) -> None:
        if i >= REMOTE_BASE:  # gp-9: a remote slot is closed for good (its worker reconnects as a new slot)
            slot = self._remote.pop(i, None)
            if slot is not None:
                slot.shutdown()
            return
        executor, self._slots[i] = self._slots[i], None
        if executor is not None:
            _kill_worker(executor)

    def _run(self, tasks: list[tuple], on_result) -> None:
        """Run (label, fn, args, timeout_s) tasks on the slots, one at a time per slot; on_result(i, value).

        A failure (exception, timeout, crashed worker) puts the task back at the front of the queue once; the
        second failure raises EngineError. Any exception leaving this method first hands every game that has
        already finished successfully to on_result (fail() can raise while finished games are still waiting
        in `running`: later in the same done set, or done since wait() returned), then kills the workers still
        playing. Deadlines are suspend-aware (see the module docstring).
        """
        clock = self._clock
        pending = deque(range(len(tasks)))
        failures: dict[int, list[str]] = {}
        running: dict = {}  # future -> (slot, task index, deadline)
        free = deque(range(min(self.workers, len(tasks))))
        # gp-9: remote slots play plain games only; a batch with any other kind of task stays local
        use_remote = all(t[1] is _play_job for t in tasks)
        if use_remote:
            free.extend(i for i, s in sorted(self._remote.items()) if not s.dead)

        def fail(slot: int, i: int, why: str, replace: bool) -> None:
            if replace:
                self._drop(slot)
            if slot < REMOTE_BASE or slot in self._remote:
                free.append(slot)
            failures.setdefault(i, []).append(why)
            label = tasks[i][0]
            if len(failures[i]) >= 2:
                raise EngineError(f"game {label} failed twice:\n  1) {failures[i][0]}\n  2) {failures[i][1]}\n"
                                  f"individual:\n{tasks[i][2][0]}")
            self.retries += 1
            pending.appendleft(i)

        last, waited = clock(), 0.0  # the previous pass's end and the wait it asked for
        try:
            while pending or running:
                if use_remote:
                    free.extend(self._absorb_remote())
                while pending and free:
                    slot, i = free.popleft(), pending.popleft()
                    _, fn, args, timeout = tasks[i]
                    try:
                        future = self._slot(slot).submit(fn, *args)
                    except BrokenExecutor:  # the idle worker died: replace it (no game was lost)
                        self._drop(slot)
                        if slot >= REMOTE_BASE:  # gp-9: a closed remote slot is not replaced; requeue the game
                            pending.appendleft(i)
                            continue
                        future = self._slot(slot).submit(fn, *args)
                    running[future] = (slot, i, clock() + timeout)
                nearest = min(deadline for _, _, deadline in running.values())
                waited = min(POLL_S, max(0.0, nearest - clock()))
                done, _ = wait(list(running), timeout=waited, return_when=FIRST_COMPLETED)
                for future in sorted(done, key=lambda f: running[f][1]):  # task order: deterministic retries
                    slot, i, _ = running.pop(future)
                    if slot >= REMOTE_BASE and future.exception() is not None:
                        # gp-9: a remote fault never counts toward the twice-failed limit (a bad machine must not end
                        # the run): the remote slot is closed and the game goes back to the front of the queue
                        print(f"remote slot dropped ({future.exception()}); game requeued", file=sys.stderr,
                              flush=True)
                        self._drop(slot)
                        self.retries += 1
                        pending.appendleft(i)
                        continue
                    try:
                        value = future.result()
                    except BrokenExecutor as e:
                        fail(slot, i, f"worker crashed: {type(e).__name__}: {e}", replace=True)
                    except Exception as e:  # the worker closed its host; the slot stays
                        fail(slot, i, f"{type(e).__name__}: {e}", replace=False)
                    else:
                        free.append(slot)
                        on_result(i, value)
                now = clock()
                excess = suspend_excess(now - last, waited)
                last = now
                if excess and running:
                    for future, (slot, i, deadline) in list(running.items()):
                        running[future] = (slot, i, deadline + excess)
                    print(f"suspend detected: {excess:.0f} s; deadlines extended", file=sys.stderr, flush=True)
                for future, (slot, i, deadline) in sorted(running.items(), key=lambda kv: kv[1][1]):
                    if deadline <= now and not future.done():
                        del running[future]
                        if slot >= REMOTE_BASE:  # gp-9: as a remote fault above
                            self._drop(slot)
                            self.retries += 1
                            pending.appendleft(i)
                            continue
                        fail(slot, i, f"timed out after {tasks[i][3]:g} s wall clock", replace=True)
        except BaseException:
            try:
                for future, (slot, i, _) in sorted(running.items(), key=lambda kv: kv[1][1]):
                    if future.done() and not future.cancelled() and future.exception() is None:
                        del running[future]  # finished: its worker is idle and healthy, the slot stays
                        on_result(i, future.result())
            finally:
                for slot, _, _ in running.values():
                    self._drop(slot)
            raise

    # --- lifetime ------------------------------------------------------------------------------------------

    def close(self) -> None:
        """Shut the workers down (each closes its host at exit). The engine can be used again afterwards."""
        for i in list(self._remote):  # gp-9: remote slots and the listener
            self._drop(i)
        if self._listener is not None:
            self._listener.close()
            self._listener = None
        slots, self._slots = self._slots, []
        for executor in slots:
            if executor is not None:
                executor.shutdown(wait=True, cancel_futures=True)

    def __enter__(self) -> "Engine":
        return self

    def __exit__(self, *exc) -> None:
        self.close()


__all__ = ["CODE_VERSION", "cache_version", "check_simulator", "DEFAULT_TIMEOUT_S", "POLL_S", "SUSPEND_MARGIN_S", "Engine", "EngineError", "cache_key",
           "canonical_text", "suspend_excess"]
