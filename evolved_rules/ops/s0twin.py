"""gp-10 Stage 0 twins after S0.1: null nudges, a fixed formula edit, edit-then-undo, and trip series.

Measurement tooling only (plan: evolved_rules/plans/2026-11-29-gp10-stage0-machines.md). It branches S0.1's
recorded base games (evolved_rules/ops/s01.py `play --snap-minutes`) at a minute and plays on with one change.
It changes no game code and no s01.py format; it reuses s01's refeed, restore and game loop.

  PY -m evolved_rules.ops.s0twin twin   --base DIR --policy f0=FILE --minutes 5,10,15 --variants V[,V...]
                                        [--edit-tree upgrade --edit-from FILE] [--seeds 1-25] [--cities A,B]
                                        --out DIR [--workers N] [--resume]
  PY -m evolved_rules.ops.s0twin series --base DIR --out DIR [--workers N] [--resume]
  PY -m evolved_rules.ops.s0twin check  BASE_DIR TWIN_DIR      # every "inert" twin must equal its base game

Variants (each played from the base game's snapshot at the minute to the end of the game):
  inert     the policy wrapped in the instrumentation proxy, nothing changed: must reproduce the base exactly
  nullK     null perturbation: at the K-th near-tie route decision after the branch, the runner-up route is built
            instead of the best one (K = 1, 2, ... gives independent perturbations at the same onset)
  edit      the fixed formula edit (--edit-tree of the policy replaced by the same tree from --edit-from) from the
            branch to the end of the game
  editnullK the edit plus the K-th null perturbation
  undoW     the edit for W game-minutes, then the unchanged policy to the end of the game

Near tie (fixed before any Stage 0 twin was played): a route-building pass whose best finite candidate and best
finite candidate with different features (a different route) have priorities p1 >= p2 that satisfy p1 >= hold and (p1 - p2) <= TIE_REL * max(|p1|, 1). Only passes that start at or after
the branch count, up to NUDGE_HORIZON_S game-seconds after it; with no K-th near tie in that span the twin is
recorded as skipped. A nudge is found by a probe pass (the unchanged game played from the same snapshot) and then
applied in a second pass by lifting the runner-up's priority just above p1, so the decision builds it instead.

Every twin row records `series`: cumulative trips at the first loop iteration at or after each whole game-minute
from the branch on; `state`: the policy's global game-state inputs at those moments (features.global_features
read without the per-game memory); and `spawns`: the buildings that appeared since the previous record (the first
record lists every building present). Both are read-only: the game plays exactly as without them. `series` rows from the `series` command give the same for the whole base game, from a
policy-free replay of its recorded commands.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import pickle
import sys
import time
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
from pathlib import Path

from evolved_rules.ops import s01

TIE_REL = 0.05
NUDGE_HORIZON_S = 300.0
TREES = ("priority", "hold", "upgrade")


# --------------------------------------------------------------------------------------------------------
# The instrumentation proxy
# --------------------------------------------------------------------------------------------------------

class Proxy:
    """Wraps a TreePolicy. Forwards every attribute; counts loop iterations, route passes and priority calls.

    mode "inert": changes nothing. mode "probe": records near ties and asks the loop to stop at the K-th.
    mode "nudge": at target = (iteration, pass, call), returns lift instead of the runner-up's priority."""

    def __init__(self, inner, mode: str = "inert", k: int = 0, target: dict | None = None):
        self._inner, self._mode, self._k, self._target = inner, mode, k, target
        self._it = -1
        self._pass = 0
        self._calls: list[float] = []
        self._sigs: list[int] = []
        self._t0 = None
        self._time = 0.0
        self.ties = 0
        self.found: dict | None = None
        self.fired = False

    def __getattr__(self, name):
        return getattr(self._inner, name)

    def tick(self, session) -> None:
        """Called at the top of every loop iteration."""
        self._it += 1
        self._pass = 0
        self._calls = []
        self._sigs = []
        self._time = float(session.state.time)
        if self._t0 is None:
            self._t0 = self._time

    def priority(self, f):
        p = self._inner.priority(f)
        i = len(self._calls)
        self._calls.append(float(p))
        if self._mode == "probe":
            self._sigs.append(hash(tuple(sorted(f.items()))))
        t = self._target
        if (self._mode == "nudge" and not self.fired and t is not None and self._it == t["it"]
                and self._pass == t["pass"] and i == t["call"]):
            self.fired = True
            return t["lift"]
        return p

    def hold(self, g):
        h = self._inner.hold(g)
        if self._mode == "probe" and self.found is None:
            self._check_tie(float(h))
        self._pass += 1
        self._calls = []
        self._sigs = []
        return h

    def _check_tie(self, hold: float) -> None:
        if self._t0 is None or self._time - self._t0 > NUDGE_HORIZON_S:
            return
        fin = [(p, i) for i, p in enumerate(self._calls) if math.isfinite(p)]
        if len(fin) < 2 or not math.isfinite(hold):
            return
        # the agent's rule: strict > keeps the earliest maximum
        best_i = max(range(len(fin)), key=lambda j: (fin[j][0], -fin[j][1]))
        p1, i1 = fin[best_i]
        # the runner-up must be a different route: candidates whose features equal the best one's are skipped
        rest = [x for j, x in enumerate(fin) if j != best_i and self._sigs[x[1]] != self._sigs[i1]]
        if not rest:
            return
        p2, i2 = max(rest, key=lambda x: (x[0], -x[1]))
        if p1 < hold or (p1 - p2) > TIE_REL * max(abs(p1), 1.0):
            return
        self.ties += 1
        if self.ties == self._k:
            lift = p1 + max(1e-9, 1e-9 * abs(p1))
            self.found = {"it": self._it, "pass": self._pass, "call": i2, "best_call": i1, "p1": p1, "p2": p2,
                          "hold": hold, "lift": lift, "time": self._time, "after_branch_s": self._time - self._t0}


# --------------------------------------------------------------------------------------------------------
# Jobs
# --------------------------------------------------------------------------------------------------------

def edited_text(text: str, tree: str, donor: str) -> str:
    """The policy text with one tree line replaced by the donor's line for the same tree."""
    if tree not in TREES:
        raise ValueError(f"--edit-tree must be one of {TREES}")
    line = next((l for l in donor.splitlines() if l.startswith(tree + ":")), None)
    if line is None:
        raise ValueError(f"donor has no {tree} tree")
    lines = text.splitlines()
    idx = [i for i, l in enumerate(lines) if l.startswith(tree + ":")]
    if len(idx) != 1:
        raise ValueError(f"policy must have exactly one {tree} tree")
    if lines[idx[0]] == line:
        raise ValueError("the donor tree equals the policy's: the edit would change nothing")
    lines[idx[0]] = line
    return "\n".join(lines) + ("\n" if text.endswith("\n") else "")


def row_key(r: dict) -> str:
    return f"{s01.key_of(r['policy'], r['city'], r['seed'], r['minute'])}_{r['variant']}"


def _parse_variant(v: str) -> tuple[str, int]:
    v = v.split("@", 1)[0]  # gp-10 judge redo: "edit@m2041" tags a variant with its mutant (keys stay unique)
    for kind in ("editnull", "null", "undo"):
        if v.startswith(kind) and v[len(kind):].isdigit() and int(v[len(kind):]) > 0:
            return kind, int(v[len(kind):])
    if v in ("inert", "edit"):
        return v, 0
    raise SystemExit(f"unknown variant {v!r}: inert, nullK, edit, editnullK or undoW")


def _restored(job: dict, host):
    """Refeed the base game's commands to the snapshot's step and restore the policy-side state."""
    k = s01.key_of(job["policy"], job["city"], job["seed"], job["minute"])
    snap = pickle.loads((Path(job["base"]) / "snaps" / f"{k}.pkl").read_bytes())
    steps = s01.read_steps(Path(job["base"]) / "steps" / f"{s01.key_of(job['policy'], job['city'], job['seed'])}.json.gz")
    r = s01._refeed(host, job["seed"], job["city"], steps, snap["step"])
    if r["mismatch"] is not None:
        return None, None, snap, r["mismatch"]
    session, tracker = s01._restore(snap, host, r["obs"])
    if session.cap_s != job["cap"]:
        raise ValueError(f"snapshot cap {session.cap_s} != run cap {job['cap']}")
    return session, tracker, snap, None


def minute_record(state, seen: set, rec: dict, m: int) -> None:
    """At a minute boundary: the policy's global game-state inputs (features.global_features without the per-game
    memory, so it reads the state only) and the buildings that appeared since the last record (S0.2)."""
    from evolved_rules.features import global_features
    rec.setdefault("state", {})[str(m)] = {k: round(float(v), 4) for k, v in global_features(state, None).items()}
    new = [[int(b.is_house), b.cell[0], b.cell[1], b.color] for b in state.buildings if b.id not in seen]
    seen.update(b.id for b in state.buildings)
    rec.setdefault("spawns", {})[str(m)] = new


def fine_record(state, rec: dict, key_s: int) -> None:
    """gp-10 judge redo: a reading every --fine-step seconds: the 16 global signals, cumulative trips and, per shop,
    [id, colour, waiting pins, dispatched cars, capacity, overload seconds] (read-only; as gp10-pins cc6b507)."""
    from evolved_rules.features import global_features
    rec.setdefault("fine", {})[str(key_s)] = {
        "g": {k: round(float(v), 4) for k, v in global_features(state, None).items()},
        "trips": int(state.trips),
        "shops": [[int(x.id), int(x.color), int(x.demand), int(x.reserved), int(x.capacity),
                   round(float(x.overcrowded_for), 2)] for x in state.shops()]}


def _fine_marks(step: float | None):
    """Closure state for fine readings at multiples of step seconds (None/0 = off)."""
    return {"step": float(step or 0.0), "next": None}


def _fine_due(fm: dict, t: float):
    """The mark to record at time t (a multiple of the step), or None; advances past t."""
    if not fm["step"]:
        return None
    if fm["next"] is None:
        fm["next"] = math.ceil(t / fm["step"]) * fm["step"]
    if t < fm["next"]:
        return None
    mark = fm["next"]
    while fm["next"] <= t:
        fm["next"] += fm["step"]
    return int(round(mark))


def _series_hook(series: dict, proxy=None, stop_at_s: float | None = None, stop_on_found: bool = False,
                 rec: dict | None = None, seen: set | None = None, fine_step: float | None = None):
    fm = _fine_marks(fine_step)

    def hook(session, tracker):
        if proxy is not None:
            if stop_on_found and proxy.found is not None:
                return s01.STOP
            proxy.tick(session)
        t = session.state.time
        m = int(t // 60)
        if str(m) not in series:
            series[str(m)] = int(session.state.trips)
            if rec is not None:
                minute_record(session.state, seen, rec, m)
        mark = _fine_due(fm, t)
        if mark is not None and rec is not None:
            fine_record(session.state, rec, mark)
        if stop_at_s is not None and t >= stop_at_s:
            return s01.STOP
        return None
    return hook


def _twin(job: dict) -> dict:
    from evolved_rules.gp import TreePolicy
    head = {k: job[k] for k in ("policy", "city", "seed", "minute", "variant")}
    kind, n = _parse_variant(job["variant"])
    t0 = time.perf_counter()
    host = s01._host()
    session, tracker, snap, mismatch = _restored(job, host)
    if mismatch is not None:
        return {**head, "prefix_mismatch": mismatch, **s01._worker_info()}
    base_text, edit = job["text"], job.get("edit_text")
    extra = {"branch": {"step": snap["step"], "time": snap["time"]}}
    series: dict[str, int] = {}
    rec: dict = {}
    seen: set = set()

    if kind in ("null", "editnull"):
        # probe: the same game from the same snapshot, unchanged except for the edit (editnull), to find the tie
        probe = Proxy(TreePolicy(edit if kind == "editnull" else base_text), mode="probe", k=n)
        s01._loop(session, tracker, probe, _series_hook({}, probe, stop_on_found=True))
        if probe.found is None:
            return {**head, "skipped": f"no near tie number {n} within {NUDGE_HORIZON_S:.0f} s of the branch",
                    "ties_seen": probe.ties, **s01._worker_info()}
        extra["nudge"] = probe.found
        session, tracker, snap, mismatch = _restored(job, host)
        if mismatch is not None:
            return {**head, "prefix_mismatch": mismatch, "pass": "nudge", **s01._worker_info()}
        pol = Proxy(TreePolicy(edit if kind == "editnull" else base_text), mode="nudge", target=probe.found)
        s01._loop(session, tracker, pol, _series_hook(series, pol, rec=rec, seen=seen, fine_step=job.get("fine_step")))
        if not pol.fired:
            raise RuntimeError("the nudge target was not reached on the second pass (non-determinism?)")
    elif kind == "inert":
        pol = Proxy(TreePolicy(base_text))
        s01._loop(session, tracker, pol, _series_hook(series, pol, rec=rec, seen=seen, fine_step=job.get("fine_step")))
    elif kind == "edit":
        pol = Proxy(TreePolicy(edit))
        s01._loop(session, tracker, pol, _series_hook(series, pol, rec=rec, seen=seen, fine_step=job.get("fine_step")))
    elif kind == "undo":
        pol = Proxy(TreePolicy(edit))
        stop = snap["time"] + 60.0 * n
        if s01._loop(session, tracker, pol, _series_hook(series, pol, stop_at_s=stop, rec=rec, seen=seen, fine_step=job.get("fine_step"))):
            extra["undone_at"] = float(session.state.time)
            pol = Proxy(TreePolicy(base_text))
            s01._loop(session, tracker, pol, _series_hook(series, pol, rec=rec, seen=seen, fine_step=job.get("fine_step")))
    else:
        raise ValueError(kind)
    if job.get("write_steps"):
        s01._write_steps(Path(job["out"]) / "steps" / f"{row_key(head)}.json.gz", session.recorder)
    out = s01._summary(session, job, {"total": time.perf_counter() - t0}, extra)
    out.update(variant=job["variant"], series=series, **rec)
    return out


def _series(job: dict) -> dict:
    """Policy-free replay of a base game, recording cumulative trips at each whole game-minute."""
    from evolved_rules.session import raise_if_rejected
    t0 = time.perf_counter()
    host = s01._host()
    steps = s01.read_steps(Path(job["base"]) / "steps" / f"{s01.key_of(job['policy'], job['city'], job['seed'])}.json.gz")
    from evolved_rules.state import parse_observation
    obs = host.reset(job["seed"], job["city"])["observation"]
    series: dict[str, int] = {}
    rec: dict = {}
    seen: set = set()
    mismatch = None
    if s01.obs_digest(obs) != steps["digests"][0]:
        mismatch = {"step": 0}
    fm = _fine_marks(job.get("fine_step"))
    for i, req in enumerate(steps["requests"]):
        if mismatch is not None:
            break
        m = str(int(float(obs["time"]) // 60))
        if m not in series:
            series[m] = int(obs["tripsCompleted"])
            minute_record(parse_observation(obs), seen, rec, int(m))
        mark = _fine_due(fm, float(obs["time"]))
        if mark is not None:
            fine_record(parse_observation(obs), rec, mark)
        if req is not None:
            r = host.call(**req)
            raise_if_rejected(r, req.get("command"), job["seed"], job["city"])
        s = host.call(command="step", ticks=s01.TICKS)
        raise_if_rejected(s, "step", job["seed"], job["city"])
        obs = s["observation"]
        if s01.obs_digest(obs) != steps["digests"][i + 1]:
            mismatch = {"step": i + 1}
    return {"policy": job["policy"], "city": job["city"], "seed": job["seed"], "minute": None, "variant": "series",
            "series": series, **rec, "final_trips": int(obs["tripsCompleted"]), "mismatch": mismatch,
            "wall": {"total": time.perf_counter() - t0}, **s01._worker_info()}


def _guard(fn):
    def run(job):
        try:
            return fn(job)
        except Exception as e:
            s01._close()
            row = {k: job.get(k) for k in ("policy", "city", "seed", "minute", "variant")}
            row["error"] = f"{type(e).__name__}: {e}"[:2000]
            return {**row, **s01._worker_info()}
    run.__name__ = run.__qualname__ = fn.__name__ + "_guarded"
    return run


def _twin_job(job: dict) -> dict:
    return _guard(_twin)(job)


def _series_job(job: dict) -> dict:
    return _guard(_series)(job)


# --------------------------------------------------------------------------------------------------------
# Running, loading, checking
# --------------------------------------------------------------------------------------------------------

def load_rows(d: Path) -> dict[str, dict]:
    out = {}
    p = d / "games.jsonl"
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue  # a torn last line
            out[row_key(r)] = r
    return out


def _run(fn, jobs: list[dict], workers: int, out_dir: Path, meta: dict, resume: bool) -> int:
    from evolved_rules import evaluate as ev
    keys = [row_key(j) for j in jobs]
    if len(set(keys)) != len(keys):
        raise SystemExit("duplicate job")
    if not jobs:
        raise SystemExit("no jobs")
    meta = {**meta, "expected": keys, "n_jobs": len(jobs)}
    games = out_dir / "games.jsonl"
    if out_dir.exists() and any(out_dir.iterdir()):
        if not resume:
            raise SystemExit(f"{out_dir} exists and is not empty; pass --resume to continue it")
        old = s01.load_meta(out_dir)
        for c in s01.CONDITIONS + ("expected",):
            if old.get(c) != meta.get(c):
                raise SystemExit(f"--resume: {c} differs from the existing run ({old.get(c)!r} != {meta.get(c)!r})")
        done = {k: r for k, r in load_rows(out_dir).items() if not r.get("error")}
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
                print(f"[{n}/{len(jobs)}] {row_key(r)}" + (f" !! {str(flag)[:200]}" if flag else ""), flush=True)
    meta.update(finished=time.strftime("%Y-%m-%dT%H:%M:%S%z"), n_done=n, n_errors=errors)
    (out_dir / "meta.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    print(f"{n} rows, {errors} errors")
    return errors


def check(base_dir: Path, twin_dir: Path) -> int:
    """Every inert twin must equal its base game in every s01 field; every other row must not have errored or
    had a prefix mismatch. Prints a summary and returns the number of failures."""
    base = s01.load_games(base_dir)
    bad = n_inert = 0
    for k, r in sorted(load_rows(twin_dir).items()):
        if r.get("error") or r.get("prefix_mismatch") or r.get("mismatch"):
            print("FAIL", k, (r.get("error") or r.get("prefix_mismatch") or r.get("mismatch")))
            bad += 1
            continue
        if r.get("variant") != "inert":
            continue
        n_inert += 1
        g = base.get(s01.key_of(r["policy"], r["city"], r["seed"]))
        diff = [f for f in s01.FIELDS if g is None or g.get(f) != r.get(f)]
        if diff:
            print("FAIL inert twin differs from its base game:", k, diff)
            bad += 1
    print(f"{n_inert} inert twins checked, {bad} failures")
    return bad


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else list(argv)
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    tp, sp, cp = sub.add_parser("twin"), sub.add_parser("series"), sub.add_parser("check")
    for q in (tp, sp):
        q.add_argument("--base", required=True)
        q.add_argument("--out", required=True)
        q.add_argument("--workers", type=int, default=3)
        q.add_argument("--resume", action="store_true")
        q.add_argument("--seeds", default="")
        q.add_argument("--cities", default="")
        q.add_argument("--fine-step", type=float, default=0.0, help="gp-10: also log state every N seconds (0 = off)")
    tp.add_argument("--policy", required=True, help="NAME=FILE, as in the base run")
    tp.add_argument("--minutes", required=True)
    tp.add_argument("--variants", required=True)
    tp.add_argument("--edit-tree", default="")
    tp.add_argument("--edit-from", default="")
    tp.add_argument("--write-steps", action="store_true", help="also write step files (for s01 compare)")
    cp.add_argument("base")
    cp.add_argument("twins")
    a = p.parse_args(argv)
    if a.cmd == "check":
        return 1 if check(Path(a.base), Path(a.twins)) else 0

    os.environ.setdefault("PYTHONHASHSEED", s01.HASH_SEED)
    base, out = Path(a.base), Path(a.out)
    bmeta, games = s01.load_meta(base), s01.load_games(base)
    if not bmeta:
        raise SystemExit(f"{base} has no meta.json")
    os.environ[s01.RANDOMNESS_ENV] = s01.check_randomness(bmeta["randomness"])
    cap = float(bmeta["cap"])
    seeds = set(s01._seeds(a.seeds)) if a.seeds else None
    cities = set(a.cities.split(",")) if a.cities else None
    ok = [g for g in games.values() if not g.get("error") and (seeds is None or g["seed"] in seeds)
          and (cities is None or g["city"] in cities)]
    common = {"base": str(base), "cap": cap, "policies": bmeta.get("policies"), "tool": "s0twin",
              "tie_rel": TIE_REL, "nudge_horizon_s": NUDGE_HORIZON_S}
    if a.cmd == "series":
        jobs = [{"policy": g["policy"], "city": g["city"], "seed": g["seed"], "minute": None, "variant": "series",
                 "base": str(base), "fine_step": a.fine_step} for g in ok]
        return 1 if _run(_series_job, jobs, a.workers, out, s01._meta(a, argv, common), a.resume) else 0

    name, _, f = a.policy.partition("=")
    text = Path(f).read_text(encoding="utf-8")
    if bmeta.get("policies", {}).get(name) != hashlib.sha256(text.encode()).hexdigest()[:16]:
        raise SystemExit(f"policy {name} is not the base run's policy text")
    variants = [v for v in a.variants.split(",") if v]
    kinds = {_parse_variant(v)[0] for v in variants}
    edit = None
    if kinds & {"edit", "editnull", "undo"}:
        if not (a.edit_tree and a.edit_from):
            raise SystemExit("edit variants need --edit-tree and --edit-from")
        donor = Path(a.edit_from).read_text(encoding="utf-8")
        edit = edited_text(text, a.edit_tree, donor)
        from evolved_rules.gp import TreePolicy
        TreePolicy(edit)  # parses under the same flags and planner, or fails here
        common.update(edit_tree=a.edit_tree, edit_from=a.edit_from,
                      edit_sha=hashlib.sha256(edit.encode()).hexdigest()[:16])
    minutes = [int(x) for x in a.minutes.split(",")]
    if not set(minutes) <= set(bmeta.get("snap_minutes", [])):
        raise SystemExit(f"minutes {minutes} must be among the base run's snap minutes {bmeta.get('snap_minutes')}")
    jobs = [{"policy": name, "text": text, "edit_text": edit, "city": g["city"], "seed": g["seed"], "cap": cap,
             "minute": m, "variant": v, "base": str(base), "out": str(out), "write_steps": a.write_steps, "fine_step": a.fine_step}
            for m in minutes for g in ok if g["policy"] == name and str(m) in (g.get("snaps") or {})
            for v in variants]
    meta = s01._meta(a, argv, {**common, "minutes": minutes, "variants": variants})
    return 1 if _run(_twin_job, jobs, a.workers, out, meta, a.resume) else 0


if __name__ == "__main__":
    sys.exit(main())
