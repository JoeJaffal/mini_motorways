"""gp-10 Stage 0, S0.1 determinism (gp10-notes/2026-11-29-s0.1-setup.md). This is measurement tooling only and
changes no game code. Every game is played by agent.play_game's own loop, re-implemented here step for step
(`_loop`), so that a branch point can sit between two loop iterations. tests/test_s01.py checks that `_loop` plays
exactly agent.play_game's games.

Every game keeps an *event log*:
- the exact request sent before each 20-tick step (None for a wait);
- its accepted flag;
- an 8-byte BLAKE2b digest of every observation (step 0 is the reset observation).

`chain` is SHA-256 over those digests in order. `trace` is probe_gp8's SHA-256 over the recorded actions, so the
two tools can be compared directly.

  PY -m evolved_rules.ops.s01 play    --policy NAME=FILE [...] --cities A,B --seeds 1-75 --out DIR
                                      [--workers N] [--order forward|reverse|shuffle] [--snap-minutes 6,12,18]
                                      [--cap S] [--randomness keyed] [--resume]
      Plays the games with no cache, on long-lived per-worker hosts (production's evaluate._worker_host and pool
      initializer). Writes DIR/games.jsonl and DIR/steps/<key>.json.gz. With --snap-minutes it also pickles the
      policy-side state at the first loop iteration at or after each minute, into DIR/snaps/<key>_m<M>.pkl. That
      state is the GameSession without its host or caches, plus the EventTracker.
  PY -m evolved_rules.ops.s01 replay  --base DIR --out DIR2 [--workers N] [--resume]
      Policy-free replay. Resets, then re-sends every logged request with its 20-tick step and no policy. Every
      accepted flag and observation digest is compared with the base game's.
  PY -m evolved_rules.ops.s01 twin    --base DIR --mode refeed|playto --minutes 6,12,18 --policy NAME=FILE
                                      --out DIR2 [--only "12:1-25;18:3,7"] [--workers N] [--resume]
      Unchanged prefix twins. The continuation must reproduce the unbranched base game exactly.
      - refeed: re-send the base game's logged requests up to the branch iteration with no policy, unpickle the
        base game's snapshot, then continue with a freshly built policy.
      - playto: play the policy to the branch iteration, then pickle-round-trip the session and tracker (as a
        snapshot is), and continue on the copies with a freshly built policy and the same live host.
  PY -m evolved_rules.ops.s01 compare A_DIR B_DIR [--kind games|replay|twins] [--out FILE]
      - games: per-game comparison of two play outputs keyed by (policy, city, seed), for A/A or cross-machine use.
        The run conditions in meta.json must match: commit, clean tree, simulator, randomness, hash seed, cap and
        policies.
      - replay: a base play dir against its replay dir.
      - twins: a base play dir against its twin dir, including completeness against the twin run's expected job
        list.
      Every mismatch is reported with its first differing step. Exit 0 iff every expected game was measured and is
      identical.

Strict pass rule (setup default 4): a game is identical only if all of these agree: trips, seconds, commands,
rejected, terminated, steps, trace, chain, every per-step digest, every request and every accepted flag. An
errored, missing or unjustifiably skipped game fails.
"""
from __future__ import annotations

import argparse
import copy
import gzip
import hashlib
import json
import os
import pickle
import platform
import random
import subprocess
import sys
import time
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
from pathlib import Path

from evolved_rules.host import RANDOMNESS_ENV, check_randomness, check_scenario
from evolved_rules.session import Recorder

TICKS = 20
DIGEST_BYTES = 8
DEFAULT_CAP = 3600.0
HASH_SEED = "0"  # production's PYTHONHASHSEED (evaluate.py, remote.py, start_worker.ps1)
CONDITIONS = ("commit", "dirty", "simulator_version", "randomness", "pythonhashseed", "cap", "policies")
FIELDS = ("trips", "seconds", "commands", "rejected", "terminated", "steps", "trace", "chain")


def obs_digest(obs: dict) -> str:
    return hashlib.blake2b(json.dumps(obs, sort_keys=True, separators=(",", ":")).encode(),
                           digest_size=DIGEST_BYTES).hexdigest()


def chain_of(digests: list[str]) -> str:
    h = hashlib.sha256()
    for d in digests:
        h.update(d.encode())
    return h.hexdigest()[:16]


def trace_of(actions: list[dict]) -> str:
    """probe_gp8's trace: SHA-256 over json.dumps(action, sort_keys=True) of every recorded action."""
    h = hashlib.sha256()
    for a in actions:
        h.update(json.dumps(a, sort_keys=True).encode())
    return h.hexdigest()[:16]


def key_of(policy: str, city: str, seed: int, minute: int | None = None) -> str:
    return f"{policy}_{city}_{seed}" + ("" if minute is None else f"_m{minute}")


def row_key(r: dict) -> str:
    return key_of(r["policy"], r["city"], r["seed"], r.get("minute"))


class HashRecorder(Recorder):
    """session.Recorder, plus the exact requests, accepted flags and observation digests."""

    def __init__(self, seed: int, scenario: str, reset_obs: dict):
        super().__init__(seed, scenario)
        self.requests: list[dict | None] = []
        self.accepted: list[bool] = []
        self.digests: list[str] = [obs_digest(reset_obs)]

    def log(self, request, accepted, obs):
        super().log(request, accepted, obs)
        self.requests.append(None if request is None else dict(request))
        self.accepted.append(bool(accepted))
        self.digests.append(obs_digest(obs))


# --------------------------------------------------------------------------------------------------------
# The game loop: agent.play_game's loop, with a hook between iterations
# --------------------------------------------------------------------------------------------------------

STOP = object()


def _loop(session, tracker, policy, on_iter=None) -> bool:
    """agent.play_game's while loop (ab4f135 agent.py:458-468) verbatim, plus on_iter(session, tracker), which is
    called at the top of every iteration before the tracker is asked. If on_iter returns STOP the loop returns
    True at that boundary. Returns False when the game is over."""
    from evolved_rules import agent
    acts = getattr(policy, "acts", True)
    while not session.done:
        if on_iter is not None and on_iter(session, tracker) is STOP:
            return True
        if acts and tracker.should_decide(session.state):
            agent.decide(session, policy)
        elif acts and tracker.placement_due(session.state):
            if not agent._place_one(session, policy, session.memory, bool(getattr(policy, "wants_globals", False))):
                session.wait()
        else:
            session.wait()
    return False


def _worker_info() -> dict:
    return {"machine": platform.node(), "arch": platform.machine(), "pid": os.getpid(),
            "hashseed": os.environ.get("PYTHONHASHSEED"), "hash_randomization": sys.flags.hash_randomization}


def _summary(session, job: dict, wall: dict, extra: dict | None = None) -> dict:
    st, rec = session.state, session.recorder
    out = {"policy": job["policy"], "city": job["city"], "seed": job["seed"], "trips": st.trips, "seconds": st.time,
           "commands": session.commands, "rejected": session.rejected, "terminated": session.terminated,
           "steps": len(rec.requests), "trace": trace_of(rec.actions), "chain": chain_of(rec.digests),
           "simulator_version": getattr(session.host, "simulator_version", None), "wall": wall, **_worker_info()}
    if "minute" in job:
        out["minute"] = job["minute"]
    out.update(extra or {})
    return out


def _write_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def _write_steps(path: Path, rec) -> None:
    body = json.dumps({"requests": rec.requests, "accepted": rec.accepted, "digests": rec.digests})
    _write_atomic(path, gzip.compress(body.encode("utf-8")))


def read_steps(path: Path) -> dict:
    with gzip.open(path, "rt", encoding="utf-8") as f:
        return json.load(f)


def _new_session(host, seed: int, city: str, cap_s: float):
    from evolved_rules.ops.s01 import HashRecorder as HR  # real module path, so a snapshot unpickles anywhere
    from evolved_rules.session import GameSession
    session = GameSession(host, seed, cap_s=cap_s, record=True, scenario=city)
    session.reset()
    session.recorder = HR(seed, city, session.raw)
    return session


def snapshot_bytes(session, tracker, minute: int) -> bytes:
    """The policy-side state between two loop iterations, without the host. The caches are dropped from the copy,
    so a restored game recomputes them; a cache that changes a decision fails S0.1."""
    s = copy.deepcopy(session, memo={id(session.host): None})
    s.host = None
    m = s.memory
    m._net_key = m._net = m._state = m._analysis = None
    return pickle.dumps({"session": s, "tracker": copy.deepcopy(tracker), "minute": minute,
                         "step": len(session.recorder.requests), "time": session.state.time})


def _restore(snap: dict, host, obs: dict):
    from evolved_rules.state import parse_observation
    session, tracker = snap["session"], snap["tracker"]
    session.host = host
    session.raw = obs
    session.state = parse_observation(obs)
    return session, tracker


# --------------------------------------------------------------------------------------------------------
# Jobs (run in worker processes). A job is a dict; a job that raises returns an error row.
# --------------------------------------------------------------------------------------------------------

def _host():
    from evolved_rules import evaluate as ev
    return ev._worker_host()


def _close():
    from evolved_rules import evaluate as ev
    ev._close_host()


def _error_row(job: dict, e: BaseException) -> dict:
    """A game that raised (host timeout, crash): reported as not measured, never as identical."""
    row = {k: job[k] for k in ("policy", "city", "seed", "minute", "mode") if k in job}
    row["error"] = f"{type(e).__name__}: {e}"[:2000]
    row.update(_worker_info())
    return row


def _guard(fn):
    def run(job):
        try:
            return fn(job)
        except Exception as e:
            _close()
            return _error_row(job, e)
    run.__name__ = run.__qualname__ = fn.__name__ + "_guarded"
    return run


def _play_job(job: dict) -> dict:
    return _guard(_play)(job)


def _play(job: dict) -> dict:
    from evolved_rules import agent
    from evolved_rules.gp import TreePolicy
    name, city, seed, out_dir = job["policy"], job["city"], job["seed"], Path(job["out"])
    t0 = time.perf_counter()
    policy = TreePolicy(job["text"])
    session = _new_session(_host(), seed, city, job["cap"])
    tracker = agent.EventTracker(kinds=agent.places(policy))
    pending = sorted(job["snaps"])
    snaps = {}

    def hook(sess, trk):
        while pending and sess.state.time >= pending[0] * 60.0:
            m = pending.pop(0)
            _write_atomic(out_dir / "snaps" / f"{key_of(name, city, seed, m)}.pkl", snapshot_bytes(sess, trk, m))
            snaps[str(m)] = {"step": len(sess.recorder.requests), "time": sess.state.time}
        return None

    _loop(session, tracker, policy, hook if pending else None)
    _write_steps(out_dir / "steps" / f"{key_of(name, city, seed)}.json.gz", session.recorder)
    return _summary(session, job, {"total": time.perf_counter() - t0}, {"snaps": snaps})


def _refeed(host, seed: int, city: str, steps: dict, upto: int) -> dict:
    """Reset, then re-send steps['requests'][:upto] with their 20-tick steps and no policy. Returns the last
    reply's observation and the first mismatch (None if every accepted flag and digest agreed)."""
    from evolved_rules.session import raise_if_rejected
    reply = host.reset(seed, city)
    obs = reply["observation"]
    if obs_digest(obs) != steps["digests"][0]:
        return {"obs": obs, "mismatch": {"step": 0, "what": "reset observation"}}
    for i in range(upto):
        req = steps["requests"][i]
        accepted = True
        if req is not None:
            r = host.call(**req)
            raise_if_rejected(r, req.get("command"), seed, city)
            accepted = bool(r["accepted"])
        st = host.call(command="step", ticks=TICKS)
        raise_if_rejected(st, "step", seed, city)
        obs = st["observation"]
        if accepted != steps["accepted"][i]:
            return {"obs": obs, "mismatch": {"step": i + 1, "what": "accepted flag"}}
        if obs_digest(obs) != steps["digests"][i + 1]:
            return {"obs": obs, "mismatch": {"step": i + 1, "what": "observation digest"}}
    return {"obs": obs, "mismatch": None}


def _replay_job(job: dict) -> dict:
    return _guard(_replay)(job)


def _replay(job: dict) -> dict:
    t0 = time.perf_counter()
    steps = read_steps(Path(job["base"]) / "steps" / f"{key_of(job['policy'], job['city'], job['seed'])}.json.gz")
    n = len(steps["requests"])
    r = _refeed(_host(), job["seed"], job["city"], steps, n)
    return {"policy": job["policy"], "city": job["city"], "seed": job["seed"], "steps": n,
            "mismatch": r["mismatch"], "replayed_chain": chain_of(steps["digests"]) if r["mismatch"] is None else None,
            "wall": {"total": time.perf_counter() - t0}, **_worker_info()}


def _twin_job(job: dict) -> dict:
    return _guard(_twin)(job)


def _twin(job: dict) -> dict:
    from evolved_rules import agent
    from evolved_rules.gp import TreePolicy
    name, city, seed, m, mode = job["policy"], job["city"], job["seed"], job["minute"], job["mode"]
    k = key_of(name, city, seed, m)
    head = {"policy": name, "city": city, "seed": seed, "minute": m, "mode": mode}
    t0 = time.perf_counter()
    host = _host()
    if mode == "refeed":
        if str(m) not in job["base_snaps"]:
            return {**head, "skipped": "base game reached no loop iteration at or after the minute"}
        sp = Path(job["base"]) / "snaps" / f"{k}.pkl"
        if not sp.exists():
            raise FileNotFoundError(f"snapshot {sp.name} missing although the base row records it")
        snap = pickle.loads(sp.read_bytes())
        steps = read_steps(Path(job["base"]) / "steps" / f"{key_of(name, city, seed)}.json.gz")
        r = _refeed(host, seed, city, steps, snap["step"])
        t1 = time.perf_counter()
        if r["mismatch"] is not None:
            return {**head, "prefix_mismatch": r["mismatch"], "wall": {"prefix": t1 - t0}, **_worker_info()}
        session, tracker = _restore(snap, host, r["obs"])
        if session.cap_s != job["cap"]:
            raise ValueError(f"snapshot cap {session.cap_s} != run cap {job['cap']}")
        _loop(session, tracker, TreePolicy(job["text"]))
        branch = {"step": snap["step"], "time": snap["time"]}
    elif mode == "playto":
        policy = TreePolicy(job["text"])
        session = _new_session(host, seed, city, job["cap"])
        tracker = agent.EventTracker(kinds=agent.places(policy))
        if not _loop(session, tracker, policy, lambda s, t: STOP if s.state.time >= m * 60.0 else None):
            return {**head, "skipped": "game ended before the minute"}
        t1 = time.perf_counter()
        branch = {"step": len(session.recorder.requests), "time": session.state.time}
        snap = pickle.loads(snapshot_bytes(session, tracker, m))
        session, tracker = _restore(snap, host, session.raw)
        _loop(session, tracker, TreePolicy(job["text"]))
    else:
        raise ValueError(f"mode must be refeed or playto, got {mode!r}")
    _write_steps(Path(job["out"]) / "steps" / f"{k}.json.gz", session.recorder)
    return _summary(session, job, {"prefix": t1 - t0, "rest": time.perf_counter() - t1}, {"mode": mode, "branch": branch})


# --------------------------------------------------------------------------------------------------------
# Loading and comparison
# --------------------------------------------------------------------------------------------------------

def load_games(d: Path) -> dict[str, dict]:
    """games.jsonl as {key: row}. A torn last line (a killed run) is ignored; a duplicate key is an error."""
    out = {}
    p = Path(d) / "games.jsonl"
    if not p.exists():
        return out
    lines = p.read_text(encoding="utf-8").splitlines()
    for i, line in enumerate(lines):
        if not line.strip():
            continue
        try:
            g = json.loads(line)
        except json.JSONDecodeError:
            if i == len(lines) - 1:
                continue
            raise
        k = row_key(g)
        if k in out:
            raise ValueError(f"duplicate key {k} in {p}")
        out[k] = g
    return out


def load_meta(d: Path) -> dict:
    p = Path(d) / "meta.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def first_diff(a: dict, b: dict) -> dict | None:
    """The first step at which two event logs differ (digest, accepted flag or request), or None."""
    n = max(len(a["digests"]), len(b["digests"]))
    for i in range(n):
        if i >= 1:
            ra = (a["requests"][i - 1], a["accepted"][i - 1]) if i - 1 < len(a["requests"]) else None
            rb = (b["requests"][i - 1], b["accepted"][i - 1]) if i - 1 < len(b["requests"]) else None
            if ra != rb:
                return {"step": i, "what": "request or accepted flag", "a": ra, "b": rb}
        da = a["digests"][i] if i < len(a["digests"]) else None
        db = b["digests"][i] if i < len(b["digests"]) else None
        if da != db:
            return {"step": i, "what": "observation digest"}
    return None


def conditions_diff(ma: dict, mb: dict) -> dict:
    """Run conditions that differ between two meta.json files. A missing meta fails closed. A dirty tree on
    either side is a difference."""
    if not ma or not mb:
        return {"meta.json": ("present" if ma else "missing", "present" if mb else "missing")}
    d = {c: (ma.get(c), mb.get(c)) for c in CONDITIONS if ma.get(c) != mb.get(c)}
    if ma.get("dirty") or mb.get("dirty"):
        d["dirty"] = (ma.get("dirty"), mb.get("dirty"))
    return d


def _bad_state(g: dict) -> str | None:
    for f in ("error", "mismatch", "prefix_mismatch", "skipped"):
        if g.get(f):
            return f
    return None


def _steps_diff(sa: Path, sb: Path) -> dict | None:
    if not sa.exists() or not sb.exists():
        return {"what": "steps file missing", "a": sa.exists(), "b": sb.exists()}
    return first_diff(read_steps(sa), read_steps(sb))


def _expected_missing(meta: dict, have: dict) -> list[str]:
    exp = meta.get("expected")
    if exp is None:
        return ["<meta.json has no expected job list>"]
    return [k for k in exp if k not in have]


def compare_dirs(a_dir: Path, b_dir: Path, subset: bool = False) -> dict:
    """Two play outputs, for A/A or cross-machine use. With subset, B may hold a subset of A's games, as a
    cross-platform set against the main run does. Only B's expected keys are then compared, and each must be in A."""
    a, b = load_games(a_dir), load_games(b_dir)
    if subset:
        keep = set(load_meta(b_dir).get("expected") or b)
        a = {k: v for k, v in a.items() if k in keep}
    ma, mb = load_meta(a_dir), load_meta(b_dir)
    rows, bad = [], 0
    cond = conditions_diff(ma, mb)
    if cond:
        rows.append({"key": "<conditions>", "ok": False, "why": "run conditions differ", "detail": cond})
        bad += 1
    for side, meta, have in (("A", ma, a), ("B", mb, b)):
        if subset and side == "A":
            meta = {"expected": sorted(set(mb.get("expected") or b))}
        for k in _expected_missing(meta, have):
            rows.append({"key": k, "ok": False, "why": f"expected but missing in {side}"})
            bad += 1
    for k in sorted(set(a) | set(b)):
        ga, gb = a.get(k), b.get(k)
        if ga is None or gb is None:
            rows.append({"key": k, "ok": False, "why": f"missing in {'A' if ga is None else 'B'}"})
            bad += 1
            continue
        state = _bad_state(ga) or _bad_state(gb)
        if state:
            rows.append({"key": k, "ok": False, "why": state, "detail": ga.get(state) or gb.get(state)})
            bad += 1
            continue
        diffs = {f: (ga.get(f, "<missing>"), gb.get(f, "<missing>")) for f in FIELDS
                 if f not in ga or f not in gb or ga[f] != gb[f]}
        detail = _steps_diff(Path(a_dir) / "steps" / f"{k}.json.gz", Path(b_dir) / "steps" / f"{k}.json.gz")
        ok = not diffs and detail is None
        bad += not ok
        rows.append({"key": k, "ok": ok, "diffs": diffs, "first_diff": detail,
                     "machines": (ga.get("machine"), gb.get("machine"))})
    return {"a": str(a_dir), "b": str(b_dir), "games": sum(r["key"] != "<conditions>" for r in rows),
            "different": bad, "rows": rows}


def compare_replay(base_dir: Path, rep_dir: Path) -> dict:
    """A replay output against its base. Every expected base game must replay with no mismatch."""
    base, rep = load_games(base_dir), load_games(rep_dir)
    rows, bad = [], 0
    for k in _expected_missing(load_meta(rep_dir), rep):
        rows.append({"key": k, "ok": False, "why": "expected but missing"})
        bad += 1
    for k in sorted(set(base) | set(rep)):
        b, g = base.get(k), rep.get(k)
        if b is not None and b.get("error"):
            rows.append({"key": k, "ok": False, "why": "base error", "detail": b["error"]})
            bad += 1
            continue
        if b is None or g is None:
            rows.append({"key": k, "ok": False, "why": "no base game" if b is None else "not replayed"})
            bad += 1
            continue
        if b.get("error") or g.get("error"):
            rows.append({"key": k, "ok": False, "why": "base error" if b.get("error") else "error",
                         "detail": b.get("error") or g.get("error")})
            bad += 1
            continue
        ok = g.get("mismatch") is None and g.get("replayed_chain") == b.get("chain") and g.get("steps") == b.get("steps")
        bad += not ok
        rows.append({"key": k, "ok": ok, "mismatch": g.get("mismatch")})
    return {"a": str(base_dir), "b": str(rep_dir), "games": len(rows), "different": bad, "rows": rows}


def compare_twins(base_dir: Path, twin_dir: Path) -> dict:
    """Each twin (key with _m<M>) against its unbranched base game: the same fields and the same event log. Base
    games that errored, expected twins that are missing, and skips the base row does not justify all fail."""
    base, twins = load_games(base_dir), load_games(twin_dir)
    bmeta, tmeta = load_meta(base_dir), load_meta(twin_dir)
    rows, bad, skipped = [], 0, 0
    for k in _expected_missing(tmeta, twins):
        rows.append({"key": k, "ok": False, "why": "expected twin missing"})
        bad += 1
    for k in tmeta.get("base_errors", []):
        rows.append({"key": k, "ok": False, "why": "base game errored (not measured)"})
        bad += 1
    for k, t in sorted(twins.items()):
        bk = key_of(t["policy"], t["city"], t["seed"])
        g = base.get(bk)
        if g is None or g.get("error"):
            rows.append({"key": k, "ok": False, "why": "no base game" if g is None else "base error"})
            bad += 1
            continue
        if t.get("skipped"):
            m = t["minute"]
            # The base row records which snap minutes its loop reached. For other minutes, only a base game that
            # ended before the minute justifies a skip. That fails closed when the last loop iteration fell before
            # the minute but the game ended after it.
            if m in bmeta.get("snap_minutes", []):
                justified = str(m) not in (g.get("snaps") or {})
            else:
                justified = t.get("mode") == "playto" and g["seconds"] < m * 60.0
            if justified:
                skipped += 1
                rows.append({"key": k, "ok": True, "skipped": t["skipped"]})
            else:
                rows.append({"key": k, "ok": False, "why": "unjustified skip", "detail": t["skipped"]})
                bad += 1
            continue
        state = _bad_state(t)
        if state:
            rows.append({"key": k, "ok": False, "why": state, "detail": t.get(state)})
            bad += 1
            continue
        diffs = {f: (g.get(f, "<missing>"), t.get(f, "<missing>")) for f in FIELDS
                 if f not in g or f not in t or g[f] != t[f]}
        detail = _steps_diff(Path(base_dir) / "steps" / f"{bk}.json.gz", Path(twin_dir) / "steps" / f"{k}.json.gz")
        ok = not diffs and detail is None
        bad += not ok
        rows.append({"key": k, "ok": ok, "diffs": diffs, "first_diff": detail, "branch": t.get("branch")})
    return {"a": str(base_dir), "b": str(twin_dir), "games": len(rows) - skipped, "different": bad,
            "skipped": skipped, "rows": rows}


# --------------------------------------------------------------------------------------------------------
# Running
# --------------------------------------------------------------------------------------------------------

def _seeds(spec: str) -> list[int]:
    out = []
    for part in spec.split(","):
        lo, _, hi = part.partition("-")
        out.extend(range(int(lo), int(hi or lo) + 1))
    if len(set(out)) != len(out):
        raise SystemExit(f"duplicate seed in {spec!r}")
    return out


def _order(jobs: list, order: str) -> list:
    if order == "forward":
        return jobs
    if order == "reverse":
        return jobs[::-1]
    if order == "shuffle":
        j = list(jobs)
        random.Random(20261129).shuffle(j)
        return j
    raise SystemExit(f"--order must be forward, reverse or shuffle, got {order!r}")


def _git(*args) -> str | None:
    try:
        out = subprocess.run(["git", *args], cwd=Path(__file__).resolve().parents[2], capture_output=True,
                             text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() if out.returncode == 0 else None


def _meta(a, argv, extra: dict) -> dict:
    from evolved_rules.host import default_host_dll, simulator_version
    dll = default_host_dll()
    status = _git("status", "--porcelain", "--untracked-files=no")
    try:
        dll_sha = hashlib.sha256(dll.read_bytes()).hexdigest()[:16]
    except OSError:
        dll_sha = None
    import numpy
    return {"args": {k: v for k, v in vars(a).items()}, "argv": list(argv), "commit": _git("rev-parse", "--short", "HEAD"),
            "dirty": None if status is None else bool(status), "machine": platform.node(), "arch": platform.machine(),
            "python": sys.version, "numpy": numpy.__version__, "randomness": os.environ.get(RANDOMNESS_ENV),
            "pythonhashseed": os.environ.get("PYTHONHASHSEED"), "host_dll": str(dll), "host_dll_sha": dll_sha,
            "simulator_version": simulator_version(), "started": time.strftime("%Y-%m-%dT%H:%M:%S%z"), **extra}


def _run(fn, jobs: list[dict], workers: int, out_dir: Path, meta: dict, resume: bool) -> int:
    """Run the jobs and write a row per game as it finishes. Returns the number of error rows. Refuses an existing
    out dir unless resuming. A resume keeps rows without errors and re-runs the rest."""
    from evolved_rules import evaluate as ev
    keys = [row_key(j) for j in jobs]
    if len(set(keys)) != len(keys):
        raise SystemExit("duplicate (policy, city, seed[, minute]) job")
    if not jobs:
        raise SystemExit("no jobs")
    meta = {**meta, "expected": keys, "n_jobs": len(jobs)}
    games = out_dir / "games.jsonl"
    if out_dir.exists() and any(out_dir.iterdir()):
        if not resume:
            raise SystemExit(f"{out_dir} exists and is not empty; pass --resume to continue it")
        old = load_meta(out_dir)
        for c in CONDITIONS + ("expected",):
            if old.get(c) != meta.get(c):
                raise SystemExit(f"--resume: {c} differs from the existing run ({old.get(c)!r} != {meta.get(c)!r})")
        done = {k: r for k, r in load_games(out_dir).items() if not r.get("error")}
        # rewrite games.jsonl without error rows or a torn line, then append
        games.write_text("".join(json.dumps(r) + "\n" for r in done.values()), encoding="utf-8")
        jobs = [j for j in jobs if row_key(j) not in done]
        meta["resumed_at"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "meta.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    n = errors = 0
    with ProcessPoolExecutor(max_workers=workers, mp_context=ev.MP_CONTEXT, initializer=ev._init_worker) as ex, \
            open(games, "a", encoding="utf-8") as f:
        pending = {ex.submit(fn, j) for j in jobs}
        while pending:
            finished, pending = wait(pending, return_when=FIRST_COMPLETED)
            for fut in finished:
                r = fut.result()
                f.write(json.dumps(r) + "\n")
                f.flush()
                n += 1
                errors += bool(r.get("error"))
                flag = r.get("error") or r.get("mismatch") or r.get("prefix_mismatch") or r.get("skipped")
                print(f"[{n}/{len(jobs)}] {row_key(r)}" + (f" trips={r['trips']}" if "trips" in r else "")
                      + (f" !! {str(flag)[:200]}" if flag else ""), flush=True)
    meta.update(finished=time.strftime("%Y-%m-%dT%H:%M:%S%z"), n_done=n, n_errors=errors)
    (out_dir / "meta.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    print(f"{n} games, {errors} errors")
    return errors


def _policies(specs: list[str]) -> dict[str, str]:
    pols = {}
    for s in specs:
        n, f = s.split("=", 1)
        if n in pols:
            raise SystemExit(f"duplicate --policy name {n!r}")
        pols[n] = Path(f).read_text(encoding="utf-8")
    return pols


def _hashes(pols: dict[str, str]) -> dict[str, str]:
    return {n: hashlib.sha256(t.encode()).hexdigest()[:16] for n, t in pols.items()}


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else list(argv)
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    pp, rp, tp = sub.add_parser("play"), sub.add_parser("replay"), sub.add_parser("twin")
    pp.add_argument("--policy", action="append", required=True)
    pp.add_argument("--cities", required=True)
    pp.add_argument("--seeds", required=True)
    pp.add_argument("--snap-minutes", default="")
    pp.add_argument("--order", default="forward")
    pp.add_argument("--randomness", default="keyed")
    pp.add_argument("--cap", type=float, default=DEFAULT_CAP)
    for q in (pp, rp, tp):
        q.add_argument("--out", required=True)
        q.add_argument("--workers", type=int, default=3)
        q.add_argument("--resume", action="store_true")
    for q in (rp, tp):
        q.add_argument("--base", required=True)
    tp.add_argument("--mode", required=True, choices=("refeed", "playto"))
    tp.add_argument("--minutes", required=True)
    tp.add_argument("--policy", action="append", required=True, help="NAME=FILE, as in the base run")
    tp.add_argument("--only", default="", help='minute:seeds groups separated by ";", e.g. "12:1-25;18:3,7"')
    cp = sub.add_parser("compare")
    cp.add_argument("a")
    cp.add_argument("b")
    cp.add_argument("--kind", default="games", choices=("games", "replay", "twins"))
    cp.add_argument("--out", default="")
    cp.add_argument("--subset", action="store_true", help="games only: B is a subset of A (a cross-platform set)")
    a = p.parse_args(argv)

    if a.cmd == "compare":
        fn = {"games": compare_dirs, "replay": compare_replay, "twins": compare_twins}[a.kind]
        if a.subset and a.kind != "games":
            raise SystemExit("--subset applies to --kind games only")
        rep = fn(Path(a.a), Path(a.b), subset=True) if a.subset else fn(Path(a.a), Path(a.b))
        if a.out:
            Path(a.out).write_text(json.dumps(rep, indent=1), encoding="utf-8")
        for r in rep["rows"]:
            if not r["ok"]:
                print("DIFF", json.dumps(r)[:1000])
        print(f"{rep['games']} games compared, {rep['different']} different"
              + (f", {rep['skipped']} skipped (game ended before the minute)" if rep.get("skipped") else ""))
        return 0 if rep["different"] == 0 and rep["games"] > 0 else 1

    # Production's hash seed, inherited by the spawned workers. Set it on purpose to test hash-seed independence.
    os.environ.setdefault("PYTHONHASHSEED", HASH_SEED)
    out = Path(a.out)
    if a.cmd == "play":
        os.environ[RANDOMNESS_ENV] = check_randomness(a.randomness)
        pols = _policies(a.policy)
        snaps = sorted({int(m) for m in a.snap_minutes.split(",") if m})
        jobs = [{"policy": n, "text": t, "city": check_scenario(c), "seed": s, "cap": a.cap, "out": str(out),
                 "snaps": snaps} for c in a.cities.split(",") for s in _seeds(a.seeds) for n, t in pols.items()]
        meta = _meta(a, argv, {"policies": _hashes(pols), "cap": a.cap, "snap_minutes": snaps})
        return 1 if _run(_play_job, _order(jobs, a.order), a.workers, out, meta, a.resume) else 0

    base = Path(a.base)
    bmeta, games = load_meta(base), load_games(base)
    if not bmeta:
        raise SystemExit(f"{base} has no meta.json")
    os.environ[RANDOMNESS_ENV] = check_randomness(bmeta["randomness"])  # the base run's settings, always
    cap = float(bmeta["cap"])
    base_errors = sorted(k for k, g in games.items() if g.get("error"))
    ok_games = [g for g in games.values() if not g.get("error")]
    common = {"base": str(base), "cap": cap, "base_errors": base_errors, "policies": bmeta.get("policies")}
    if a.cmd == "replay":
        jobs = [{"policy": g["policy"], "city": g["city"], "seed": g["seed"], "base": str(base)} for g in ok_games]
        return 1 if _run(_replay_job, jobs, a.workers, out, _meta(a, argv, common), a.resume) else 0

    pols = _policies(a.policy)
    for n, h in _hashes(pols).items():
        if bmeta.get("policies", {}).get(n) != h:
            raise SystemExit(f"policy {n} is not the base run's policy text")
    minutes = [int(x) for x in a.minutes.split(",")]
    if a.mode == "refeed" and not set(minutes) <= set(bmeta.get("snap_minutes", [])):
        raise SystemExit(f"refeed minutes {minutes} must be among the base run's --snap-minutes "
                         f"{bmeta.get('snap_minutes')}")
    only: dict[int, set[int]] = {}
    for part in filter(None, (x.strip() for x in a.only.split(";"))):
        m, _, sr = part.partition(":")
        only.setdefault(int(m), set()).update(_seeds(sr))
    if set(only) - set(minutes):
        raise SystemExit(f"--only names minutes not in --minutes: {sorted(set(only) - set(minutes))}")
    jobs = []
    for m in minutes:
        for g in ok_games:
            if g["policy"] not in pols:
                continue
            if only and (m not in only or g["seed"] not in only[m]):
                continue
            jobs.append({"policy": g["policy"], "text": pols[g["policy"]], "city": g["city"], "seed": g["seed"],
                         "cap": cap, "minute": m, "mode": a.mode, "base": str(base), "out": str(out),
                         "base_snaps": sorted((g.get("snaps") or {}).keys())})
    meta = _meta(a, argv, {**common, "mode": a.mode, "minutes": minutes,
                           "only": {str(k): sorted(v) for k, v in only.items()}})
    return 1 if _run(_twin_job, jobs, a.workers, out, meta, a.resume) else 0


if __name__ == "__main__":
    sys.exit(main())
