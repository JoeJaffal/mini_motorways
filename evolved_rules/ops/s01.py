"""gp-10 Stage 0, S0.1 determinism (gp10-notes/2026-11-29-s0.1-setup.md). Measurement tooling only: no game
code is changed, and every game is played by agent.play_game's own loop, re-implemented here step for step
(`_loop`) so a branch point can be put between two loop iterations. tests/test_s01.py checks that `_loop`
plays exactly agent.play_game's games.

Every game keeps an *event log*: the exact request sent before each 20-tick step (None for a wait), its
accepted flag, and an 8-byte BLAKE2b digest of every observation (step 0 is the reset observation). `chain` is
SHA-256 over those digests in order, and `trace` is probe_gp8's SHA-256 over the recorded actions, so the two
tools can be compared directly.

  PY -m evolved_rules.ops.s01 play    --policy NAME=FILE --cities A,B --seeds 1-75 --out DIR
                                      [--workers N] [--order forward|reverse|shuffle] [--snap-minutes 6,12,18]
      Plays the games on long-lived per-worker hosts (production's evaluate._worker_host), with no cache.
      Writes DIR/games.jsonl and DIR/steps/<key>.json.gz. With --snap-minutes it also pickles the policy-side
      state (the GameSession without its host, and the EventTracker) at the first loop iteration at or after
      each minute: DIR/snaps/<key>_m<M>.pkl.
  PY -m evolved_rules.ops.s01 replay  --base DIR --out DIR2 [--workers N]
      Policy-free replay: reset, re-send every logged request with its 20-tick step, no policy, and compare
      every accepted flag and observation digest with the base game's.
  PY -m evolved_rules.ops.s01 twin    --base DIR --mode refeed|playto --minutes 6,12,18 --out DIR2 [--workers N]
      Unchanged prefix twins. refeed: re-send the base game's logged requests up to the branch iteration with no
      policy, restore the pickled policy-side state, then continue with a freshly built policy. playto: play
      the policy to the branch iteration, then hand over to a freshly built policy object. The continuation must
      reproduce the unbranched base game exactly.
  PY -m evolved_rules.ops.s01 compare A_DIR B_DIR [--out FILE]
      Per-game comparison of two play/replay/twin outputs, keyed by (policy, city, seed[, minute]). It reports
      the first differing step for every mismatch. Exit 0 iff every shared game is identical and both sides hold
      the same keys.

Strict pass rule (setup default 4): a game is identical only if trips, seconds, commands, rejected, trace,
chain, every per-step digest and every accepted flag agree.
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
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from evolved_rules.host import RANDOMNESS_ENV, check_randomness, check_scenario
from evolved_rules.session import Recorder

TICKS = 20
DIGEST_BYTES = 8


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


# --------------------------------------------------------------------------------------------------------
# Recorder with an event log (module level, so a pickled session restores it)
# --------------------------------------------------------------------------------------------------------

class HashRecorder(Recorder):
    """session.Recorder plus the exact requests, accepted flags and observation digests."""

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
# The game loop: agent.play_game's, with a hook between iterations
# --------------------------------------------------------------------------------------------------------

def _loop(session, tracker, policy, on_iter=None):
    """agent.play_game's while loop (ab4f135 agent.py:458-468) verbatim, plus on_iter(session, tracker) called at
    the top of every iteration before the tracker is asked. on_iter may return a replacement policy."""
    from evolved_rules import agent
    acts = getattr(policy, "acts", True)
    while not session.done:
        if on_iter is not None:
            new = on_iter(session, tracker)
            if new is not None:
                policy = new
                acts = getattr(policy, "acts", True)
        if acts and tracker.should_decide(session.state):
            agent.decide(session, policy)
        elif acts and tracker.placement_due(session.state):
            if not agent._place_one(session, policy, session.memory, bool(getattr(policy, "wants_globals", False))):
                session.wait()
        else:
            session.wait()


def _summary(session, policy_name: str, city: str, seed: int, wall: dict, extra: dict | None = None) -> dict:
    st, rec = session.state, session.recorder
    out = {"policy": policy_name, "city": city, "seed": seed, "trips": st.trips, "seconds": st.time,
           "commands": session.commands, "rejected": session.rejected, "terminated": session.terminated,
           "steps": len(rec.requests), "trace": trace_of(rec.actions), "chain": chain_of(rec.digests),
           "simulator_version": getattr(session.host, "simulator_version", None), "wall": wall,
           "machine": platform.node(), "arch": platform.machine(), "pid": os.getpid()}
    out.update(extra or {})
    return out


def _write_steps(path: Path, rec) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with gzip.open(tmp, "wt", encoding="utf-8") as f:
        json.dump({"requests": rec.requests, "accepted": rec.accepted, "digests": rec.digests}, f)
    os.replace(tmp, path)


def read_steps(path: Path) -> dict:
    with gzip.open(path, "rt", encoding="utf-8") as f:
        return json.load(f)


def _new_session(host, seed: int, city: str, cap_s: float):
    from evolved_rules.session import GameSession
    session = GameSession(host, seed, cap_s=cap_s, record=True, scenario=city)
    session.reset()
    session.recorder = HashRecorder(seed, city, session.raw)
    return session


def snapshot_bytes(session, tracker, minute: int) -> bytes:
    """The policy-side state between two loop iterations, without the host. Caches are dropped from the copy, so a
    restored game recomputes them (a cache that changes a decision fails S0.1)."""
    s = copy.deepcopy(session, memo={id(session.host): None})
    s.host = None
    m = s.memory
    m._net_key = m._net = m._state = m._analysis = None
    return pickle.dumps({"session": s, "tracker": copy.deepcopy(tracker), "minute": minute,
                         "step": len(session.recorder.requests), "time": session.state.time})


# --------------------------------------------------------------------------------------------------------
# Jobs (run in worker processes)
# --------------------------------------------------------------------------------------------------------

def _host():
    from evolved_rules import evaluate as ev
    return ev._worker_host()


def _close():
    from evolved_rules import evaluate as ev
    ev._close_host()


def _error_row(args, e: Exception) -> dict:
    """A game that raised (host timeout, crash): reported as not measured, never as identical."""
    names = {7: ("policy", None, "city", "seed"), 4: ("policy", "city", "seed"), 9: ("policy", None, "city", "seed")}
    row = {"error": f"{type(e).__name__}: {e}"[:2000], "machine": platform.node()}
    for i, k in enumerate(names.get(len(args), ())):
        if k:
            row[k] = args[i]
    if len(args) == 9:
        row["minute"] = args[5]
    return row


def _play_job(args) -> dict:
    name, text, city, seed, cap_s, out_dir, snap_minutes = args
    from evolved_rules import agent
    from evolved_rules.gp import TreePolicy
    try:
        t0 = time.perf_counter()
        policy = TreePolicy(text)
        session = _new_session(_host(), seed, city, cap_s)
        tracker = agent.EventTracker(kinds=agent.places(policy))
        pending = sorted(snap_minutes or [])
        snaps = {}

        def hook(sess, trk):
            while pending and sess.state.time >= pending[0] * 60.0:
                m = pending.pop(0)
                p = Path(out_dir) / "snaps" / f"{key_of(name, city, seed, m)}.pkl"
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(snapshot_bytes(sess, trk, m))
                snaps[m] = {"step": len(sess.recorder.requests), "time": sess.state.time}
            return None

        _loop(session, tracker, policy, hook if pending else None)
        _write_steps(Path(out_dir) / "steps" / f"{key_of(name, city, seed)}.json.gz", session.recorder)
        return _summary(session, name, city, seed, {"total": time.perf_counter() - t0}, {"snaps": snaps})
    except Exception as e:
        _close()
        return _error_row(args, e)


def _refeed(host, seed: int, city: str, steps: dict, upto: int) -> dict:
    """Reset and re-send steps['requests'][:upto] with their 20-tick steps, no policy. Returns the last reply's
    observation and the first mismatch (None if every accepted flag and digest agreed)."""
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


def _replay_job(args) -> dict:
    name, city, seed, base_dir = args
    try:
        t0 = time.perf_counter()
        steps = read_steps(Path(base_dir) / "steps" / f"{key_of(name, city, seed)}.json.gz")
        n = len(steps["requests"])
        r = _refeed(_host(), seed, city, steps, n)
        return {"policy": name, "city": city, "seed": seed, "steps": n, "mismatch": r["mismatch"],
                "chain": chain_of(steps["digests"]) if r["mismatch"] is None else None,
                "wall": {"total": time.perf_counter() - t0}, "machine": platform.node(), "arch": platform.machine()}
    except Exception as e:
        _close()
        return _error_row(args, e)


def _twin_job(args) -> dict:
    name, text, city, seed, cap_s, minute, mode, base_dir, out_dir = args
    from evolved_rules import agent
    from evolved_rules.gp import TreePolicy
    from evolved_rules.state import parse_observation
    k = key_of(name, city, seed, minute)
    try:
        t0 = time.perf_counter()
        host = _host()
        extra = {"minute": minute, "mode": mode}
        if mode == "refeed":
            sp = Path(base_dir) / "snaps" / f"{k}.pkl"
            if not sp.exists():
                return {"policy": name, "city": city, "seed": seed, **extra, "skipped": "base game ended before the minute"}
            snap = pickle.loads(sp.read_bytes())
            steps = read_steps(Path(base_dir) / "steps" / f"{key_of(name, city, seed)}.json.gz")
            r = _refeed(host, seed, city, steps, snap["step"])
            t1 = time.perf_counter()
            if r["mismatch"] is not None:
                return {"policy": name, "city": city, "seed": seed, **extra, "prefix_mismatch": r["mismatch"],
                        "wall": {"prefix": t1 - t0}, "machine": platform.node(), "arch": platform.machine()}
            session, tracker = snap["session"], snap["tracker"]
            session.host = host
            session.raw = r["obs"]
            session.state = parse_observation(r["obs"])
            policy = TreePolicy(text)
            _loop(session, tracker, policy)
            extra["branch"] = {"step": snap["step"], "time": snap["time"]}
            wall = {"prefix": t1 - t0, "rest": time.perf_counter() - t1}
        elif mode == "playto":
            policy = TreePolicy(text)
            session = _new_session(host, seed, city, cap_s)
            tracker = agent.EventTracker(kinds=agent.places(policy))
            fired = {}

            def hook(sess, trk):
                if not fired and sess.state.time >= minute * 60.0:
                    fired.update(step=len(sess.recorder.requests), time=sess.state.time, wall=time.perf_counter())
                    return TreePolicy(text)  # hand over to a fresh policy object
                return None

            _loop(session, tracker, policy, hook)
            extra["branch"] = {k2: v for k2, v in fired.items() if k2 != "wall"} or None
            if not fired:
                extra["skipped"] = "game ended before the minute"
            tw = fired.get("wall", time.perf_counter())
            wall = {"prefix": tw - t0, "rest": time.perf_counter() - tw}
        else:
            raise ValueError(f"mode must be refeed or playto, got {mode!r}")
        _write_steps(Path(out_dir) / "steps" / f"{k}.json.gz", session.recorder)
        return _summary(session, name, city, seed, wall, extra)
    except Exception as e:
        _close()
        return _error_row(args, e)


# --------------------------------------------------------------------------------------------------------
# Comparison
# --------------------------------------------------------------------------------------------------------

FIELDS = ("trips", "seconds", "commands", "rejected", "terminated", "steps", "trace", "chain")


def load_games(d: Path) -> dict[str, dict]:
    out = {}
    for line in (Path(d) / "games.jsonl").read_text(encoding="utf-8").splitlines():
        if line.strip():
            g = json.loads(line)
            out[key_of(g["policy"], g["city"], g["seed"], g.get("minute"))] = g
    return out


def first_diff(a: dict, b: dict) -> dict | None:
    """First step at which two event logs differ (digest, accepted flag or request), or None."""
    n = max(len(a["digests"]), len(b["digests"]))
    for i in range(n):
        da = a["digests"][i] if i < len(a["digests"]) else None
        db = b["digests"][i] if i < len(b["digests"]) else None
        if i >= 1:
            ra = (a["requests"][i - 1], a["accepted"][i - 1]) if i - 1 < len(a["requests"]) else None
            rb = (b["requests"][i - 1], b["accepted"][i - 1]) if i - 1 < len(b["requests"]) else None
            if ra != rb:
                return {"step": i, "what": "request or accepted flag", "a": ra, "b": rb}
        if da != db:
            return {"step": i, "what": "observation digest"}
    return None


def compare_dirs(a_dir: Path, b_dir: Path) -> dict:
    a, b = load_games(a_dir), load_games(b_dir)
    rows, bad = [], 0
    for k in sorted(set(a) | set(b)):
        if (a.get(k) or {}).get("error") or (b.get(k) or {}).get("error"):
            rows.append({"key": k, "ok": False, "why": "error", "detail": (a.get(k) or {}).get("error") or b[k].get("error")})
            bad += 1
            continue
        if k not in a or k not in b:
            rows.append({"key": k, "ok": False, "why": f"missing in {'A' if k not in a else 'B'}"})
            bad += 1
            continue
        ga, gb = a[k], b[k]
        if ga.get("prefix_mismatch") or gb.get("prefix_mismatch"):
            rows.append({"key": k, "ok": False, "why": "prefix mismatch",
                         "detail": ga.get("prefix_mismatch") or gb.get("prefix_mismatch")})
            bad += 1
            continue
        diffs = {f: (ga.get(f), gb.get(f)) for f in FIELDS if f in ga and f in gb and ga.get(f) != gb.get(f)}
        detail = None
        sa, sb = Path(a_dir) / "steps" / f"{k}.json.gz", Path(b_dir) / "steps" / f"{k}.json.gz"
        if sa.exists() and sb.exists():
            detail = first_diff(read_steps(sa), read_steps(sb))
        ok = not diffs and detail is None
        bad += not ok
        rows.append({"key": k, "ok": ok, "diffs": diffs, "first_diff": detail})
    return {"a": str(a_dir), "b": str(b_dir), "games": len(rows), "different": bad, "rows": rows}


def compare_replay(base_dir: Path, rep_dir: Path) -> dict:
    """A replay output against its base: every base game must be replayed with no mismatch."""
    base = load_games(base_dir)
    rep = load_games(rep_dir)
    rows, bad = [], 0
    for k in sorted(set(base) | set(rep)):
        g = rep.get(k)
        ok = g is not None and k in base and g.get("mismatch") is None and g.get("chain") == base[k]["chain"]
        bad += not ok
        rows.append({"key": k, "ok": ok, "mismatch": None if g is None else g.get("mismatch")})
    return {"a": str(base_dir), "b": str(rep_dir), "games": len(rows), "different": bad, "rows": rows}


def compare_twins(base_dir: Path, twin_dir: Path) -> dict:
    """Each twin (key with _m<M>) against its unbranched base game: same fields and the same event log."""
    base = load_games(base_dir)
    twins = load_games(twin_dir)
    rows, bad = [], 0
    skipped = errors = 0
    for k, t in sorted(twins.items()):
        if t.get("skipped"):
            skipped += 1
            continue
        if t.get("error"):
            errors += 1
            rows.append({"key": k, "ok": False, "why": "error", "detail": t["error"]})
            bad += 1
            continue
        bk = key_of(t["policy"], t["city"], t["seed"])
        g = base.get(bk)
        if g is None or t.get("prefix_mismatch"):
            rows.append({"key": k, "ok": False, "why": "no base game" if g is None else "prefix mismatch",
                         "detail": t.get("prefix_mismatch")})
            bad += 1
            continue
        diffs = {f: (g.get(f), t.get(f)) for f in FIELDS if g.get(f) != t.get(f)}
        detail = first_diff(read_steps(Path(base_dir) / "steps" / f"{bk}.json.gz"),
                            read_steps(Path(twin_dir) / "steps" / f"{k}.json.gz"))
        ok = not diffs and detail is None
        bad += not ok
        rows.append({"key": k, "ok": ok, "diffs": diffs, "first_diff": detail, "branch": t.get("branch")})
    return {"a": str(base_dir), "b": str(twin_dir), "games": len(rows), "different": bad, "skipped": skipped,
            "errors": errors, "rows": rows}


# --------------------------------------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------------------------------------

def _seeds(spec: str) -> list[int]:
    out = []
    for part in spec.split(","):
        lo, _, hi = part.partition("-")
        out.extend(range(int(lo), int(hi or lo) + 1))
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
    raise ValueError(f"--order must be forward, reverse or shuffle, got {order!r}")


def _run(fn, jobs, workers: int, out_dir: Path, meta: dict) -> int:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "meta.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    n = 0
    with ProcessPoolExecutor(workers) as ex, open(out_dir / "games.jsonl", "w", encoding="utf-8") as f:
        for r in ex.map(fn, jobs):
            f.write(json.dumps(r) + "\n")
            f.flush()
            n += 1
            print(f"[{n}/{len(jobs)}] {r['policy']} {r['city']} {r['seed']}"
                  + (f" m{r['minute']}" if "minute" in r else "")
                  + (f" trips={r['trips']}" if "trips" in r else "")
                  + (f" ERROR {r['error'][:200]}" if r.get("error") else "")
                  + (f" skipped" if r.get("skipped") else "")
                  + (f" MISMATCH {r.get('mismatch') or r.get('prefix_mismatch')}"
                     if r.get("mismatch") or r.get("prefix_mismatch") else ""), flush=True)
    return n


def _meta(a, extra: dict) -> dict:
    import subprocess
    root = Path(__file__).resolve().parents[2]
    commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=root, capture_output=True, text=True).stdout.strip()
    dirty = subprocess.run(["git", "status", "--porcelain", "--untracked-files=no"], cwd=root, capture_output=True,
                           text=True).stdout.strip()
    from evolved_rules.host import default_host_dll, simulator_version
    return {"argv": sys.argv, "commit": commit, "dirty": bool(dirty), "machine": platform.node(),
            "arch": platform.machine(), "python": sys.version, "randomness": os.environ.get(RANDOMNESS_ENV),
            "pythonhashseed": os.environ.get("PYTHONHASHSEED"), "host_dll": str(default_host_dll()),
            "simulator_version": simulator_version(), "started": time.strftime("%Y-%m-%dT%H:%M:%S%z"), **extra}


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    pp = sub.add_parser("play")
    pp.add_argument("--policy", action="append", required=True)
    pp.add_argument("--cities", required=True)
    pp.add_argument("--seeds", required=True)
    pp.add_argument("--snap-minutes", default="")
    pp.add_argument("--order", default="forward")
    for q in (pp, sub.add_parser("replay"), sub.add_parser("twin")):
        q.add_argument("--out", required=True)
        q.add_argument("--workers", type=int, default=3)
        q.add_argument("--randomness", default="keyed")
        q.add_argument("--cap", type=float, default=3600.0)
    rp, tp = sub.choices["replay"], sub.choices["twin"]
    rp.add_argument("--base", required=True)
    tp.add_argument("--base", required=True)
    tp.add_argument("--mode", required=True, choices=("refeed", "playto"))
    tp.add_argument("--minutes", required=True)
    tp.add_argument("--policy", action="append", required=True, help="NAME=FILE, as in the base run")
    tp.add_argument("--only", default="", help="minute:seed-range pairs to restrict jobs, e.g. 12:1-25")
    cp = sub.add_parser("compare")
    cp.add_argument("a")
    cp.add_argument("b")
    cp.add_argument("--kind", default="games", choices=("games", "replay", "twins"))
    cp.add_argument("--out", default="")
    a = p.parse_args(argv)

    if a.cmd == "compare":
        fn = {"games": compare_dirs, "replay": compare_replay, "twins": compare_twins}[a.kind]
        rep = fn(Path(a.a), Path(a.b))
        if a.out:
            Path(a.out).write_text(json.dumps(rep, indent=1), encoding="utf-8")
        for r in rep["rows"]:
            if not r["ok"]:
                print("DIFF", json.dumps(r))
        print(f"{rep['games']} games compared, {rep['different']} different"
              + (f", {rep['skipped']} skipped (game shorter than the minute)" if rep.get("skipped") else ""))
        return 0 if rep["different"] == 0 and rep["games"] > 0 else 1

    os.environ[RANDOMNESS_ENV] = check_randomness(a.randomness)
    out = Path(a.out)
    if a.cmd == "play":
        pols = [(n, Path(f).read_text(encoding="utf-8")) for n, f in (s.split("=", 1) for s in a.policy)]
        snaps = [int(m) for m in a.snap_minutes.split(",") if m]
        jobs = [(n, t, check_scenario(c), s, a.cap, str(out), snaps)
                for c in a.cities.split(",") for s in _seeds(a.seeds) for n, t in pols]
        jobs = _order(jobs, a.order)
        meta = _meta(a, {"policies": {n: hashlib.sha256(t.encode()).hexdigest()[:16] for n, t in pols}})
        _run(_play_job, jobs, a.workers, out, meta)
        return 0
    base = Path(a.base)
    games = load_games(base)
    if a.cmd == "replay":
        jobs = [(g["policy"], g["city"], g["seed"], str(base)) for g in games.values()]
        _run(_replay_job, jobs, a.workers, out, _meta(a, {"base": str(base)}))
        return 0
    pols = dict((n, Path(f).read_text(encoding="utf-8")) for n, f in (s.split("=", 1) for s in a.policy))
    base_meta = json.loads((base / "meta.json").read_text(encoding="utf-8"))
    for n, t in pols.items():
        if base_meta["policies"].get(n) != hashlib.sha256(t.encode()).hexdigest()[:16]:
            raise SystemExit(f"policy {n} is not the base run's policy text")
    only = {}
    for part in filter(None, a.only.split(",")):
        m, _, sr = part.partition(":")
        only.setdefault(int(m), set()).update(_seeds(sr))
    jobs = []
    for m in (int(x) for x in a.minutes.split(",")):
        for g in games.values():
            if m in only and g["seed"] not in only[m]:
                continue
            if only and m not in only:
                continue
            jobs.append((g["policy"], pols[g["policy"]], g["city"], g["seed"], a.cap, m, a.mode, str(base), str(out)))
    _run(_twin_job, jobs, a.workers, out, _meta(a, {"base": str(base), "mode": a.mode}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
