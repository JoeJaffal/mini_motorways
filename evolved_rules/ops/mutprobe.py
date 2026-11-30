"""Mutation probe: does a candidate edit change the game on a map, and at which second does it first diverge?

Replays a recorded C* game from a snapshot (refeed, as s0twin does) and plays it on with C* unchanged. At every
decision it also asks each candidate mutant what IT would have done with exactly the same inputs:
  - upgrade offers: the offer with the highest score is taken (agent.decide: highest score, then lower index);
  - route passes: the highest-priority candidate (first strict maximum among finite scores) is built when its
    priority clears the hold value (agent._build_routes_v7: break if not isfinite(hold) or best < hold).
A mutant "diverges" at the first decision where its choice differs: a different offer, a different build/no-build,
or a different route (routes with identical feature dicts count as the same route). After that the twin game
would differ from the recorded one; before it, the twin IS the recorded game.

usage:
  python -m evolved_rules.ops.mutprobe probe --base POOL --policy f0=FILE --minute 5 --mutants DIR --workers N
                                             --out DIR [--seeds 1-12] [--cities ...] [--resume]
  DIR holds one donor file per mutant ("<tree>: <expr>", the s0twin --edit-from format).
Output rows (games.jsonl): city, seed, minute, end_s, diverged {mutant: {t, kind}}, never [mutants].
"""
from __future__ import annotations

import argparse
import hashlib
import math
import os
import sys
import time
from pathlib import Path

from evolved_rules.ops import s01, s0twin

TREES = ("priority", "hold", "upgrade")


def first_max(scores: list[float]) -> int | None:
    """Index of the first strict maximum among finite scores (agent: `p > best[0]`), or None."""
    best_i, best_p = None, None
    for i, p in enumerate(scores):
        if not math.isfinite(p):
            continue
        if best_p is None or p > best_p:
            best_i, best_p = i, p
    return best_i


def offer_choice(scores: list[float]) -> int:
    """agent.decide: max over (score or -inf if not finite, -index); offers arrive in index order."""
    key = [((s if math.isfinite(s) else -math.inf), -i) for i, s in enumerate(scores)]
    return max(range(len(scores)), key=lambda i: key[i])


def pass_decision(scores: list[float], hold: float) -> tuple[bool, int | None]:
    """(build?, chosen index) for one route pass."""
    b = first_max(scores)
    if b is None or not math.isfinite(hold) or scores[b] < hold:
        return False, b
    return True, b


def _sig(f: dict) -> int:
    return hash(tuple(sorted(f.items())))


class ProbeProxy:
    """Wraps C*'s TreePolicy (returns its values, so the game is the recorded one) and shadows the mutants."""

    def __init__(self, inner, mutants: dict[str, tuple[str, object]]):
        self._inner = inner
        self._live = dict(mutants)          # name -> (tree, TreePolicy)
        self.diverged: dict[str, dict] = {}
        self._fs: list[dict] = []
        self._ps: list[float] = []
        self._offers: list[dict] = []
        self._oscores: list[float] = []
        self._time = 0.0

    def __getattr__(self, name):
        return getattr(self._inner, name)

    def tick(self, session) -> None:
        self._close_offers()
        self._fs, self._ps = [], []
        self._time = float(session.state.time)

    def _mark(self, name: str, kind: str) -> None:
        self.diverged[name] = {"t": self._time, "kind": kind}
        del self._live[name]

    def _close_offers(self) -> None:
        if not self._offers:
            return
        mine = offer_choice(self._oscores)
        for name, (tree, pol) in list(self._live.items()):
            if tree == "upgrade" and offer_choice([float(pol.upgrade(f)) for f in self._offers]) != mine:
                self._mark(name, "upgrade")
        self._offers, self._oscores = [], []

    def upgrade(self, f):
        s = self._inner.upgrade(f)
        self._offers.append(f)
        self._oscores.append(float(s))
        return s

    def priority(self, f):
        self._close_offers()
        p = self._inner.priority(f)
        self._fs.append(f)
        self._ps.append(float(p))
        return p

    def hold(self, g):
        self._close_offers()
        h = self._inner.hold(g)
        build, b = pass_decision(self._ps, float(h))
        for name, (tree, pol) in list(self._live.items()):
            if tree == "priority":
                bm_build, bm = pass_decision([float(pol.priority(f)) for f in self._fs], float(h))
            elif tree == "hold":
                bm_build, bm = pass_decision(self._ps, float(pol.hold(g)))
            else:
                continue
            if bm_build != build:
                self._mark(name, f"{tree}:build" if bm_build else f"{tree}:hold")
            elif build and bm != b and _sig(self._fs[bm]) != _sig(self._fs[b]):
                self._mark(name, f"{tree}:route")
        self._fs, self._ps = [], []
        return h

    @property
    def done(self) -> bool:
        return not self._live


def _probe(job: dict) -> dict:
    from evolved_rules.gp import TreePolicy
    head = {k: job[k] for k in ("policy", "city", "seed", "minute", "variant")}
    t0 = time.perf_counter()
    host = s01._host()
    session, tracker, snap, mismatch = s0twin._restored(job, host)
    if mismatch is not None:
        return {**head, "prefix_mismatch": mismatch, **s01._worker_info()}
    muts = {n: (tree, TreePolicy(text)) for n, (tree, text) in job["mutants"].items()}
    proxy = ProbeProxy(TreePolicy(job["text"]), muts)

    def hook(sess, trk):
        proxy.tick(sess)
        return s01.STOP if proxy.done else None

    s01._loop(session, tracker, proxy, hook)
    proxy._close_offers()
    return {**head, "branch_s": snap["time"], "end_s": float(session.state.time), "stopped_early": proxy.done,
            "diverged": proxy.diverged, "never": sorted(proxy._live), "wall": time.perf_counter() - t0,
            **s01._worker_info()}


def _probe_job(job: dict) -> dict:
    return s0twin._guard(_probe)(job)


def _mtwin_job(job: dict) -> dict:
    """An s0twin edit (or editnull1 replicate) twin of one screened (mutant, map) pair, stamped with the mutant and
    its screened divergence second."""
    row = s0twin._twin_job(job)
    row.update(mutant=job["mutant"], t_div=job["t_div"], div_kind=job["div_kind"])
    return row


def load_screens(dirs: list[Path]) -> dict[tuple[str, int], dict]:
    """(city, seed) -> {mutant: {t, kind}} from one or more probe output directories (errors refused)."""
    out = {}
    for d in dirs:
        for r in s0twin.load_rows(d).values():
            if r.get("error") or r.get("prefix_mismatch"):
                raise SystemExit(f"{d}: probe row {r.get('city')} {r.get('seed')} has an error; rerun it first")
            out[(r["city"], r["seed"])] = r["diverged"]
    return out


def replicate_pick(mutant: str, city: str, seed: int, frac: float, salt: str = "judge-redo") -> bool:
    """Seeded, machine-independent choice of the pairs that also get an editnull1 replicate."""
    h = int(hashlib.sha256(f"{salt}|{mutant}|{city}|{seed}".encode()).hexdigest()[:8], 16)
    return h < frac * 0x100000000


def twin_jobs(text: str, name: str, games: list[dict], screens: dict, mutants: dict[str, tuple[str, str]],
              selected: list[str], base: Path, out: Path, cap: float, minute: int, fine_step: float,
              rep_frac: float) -> list[dict]:
    """Ordered by mutant (selection order), then map: whole mutants finish first, so remaining mutants can be
    handed to another machine. Only pairs the probe says act; a map without a screen row is refused."""
    jobs = []
    for m in selected:
        tree, edit = mutants[m]
        for g in games:
            key = (g["city"], g["seed"])
            if key not in screens:
                raise SystemExit(f"map {key} has no screening row")
            d = screens[key].get(m)
            if d is None:
                continue
            common = {"policy": name, "text": text, "edit_text": edit, "city": g["city"], "seed": g["seed"],
                      "cap": cap, "minute": minute, "base": str(base), "out": str(out), "write_steps": False,
                      "fine_step": fine_step, "mutant": m, "t_div": d["t"], "div_kind": d["kind"]}
            jobs.append({**common, "variant": f"edit@{m}"})
            if replicate_pick(m, g["city"], g["seed"], rep_frac):
                jobs.append({**common, "variant": f"editnull1@{m}"})
    return jobs


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="mutprobe")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("probe")
    for a, kw in (("--base", {"required": True}), ("--policy", {"required": True}), ("--minute", {"type": int, "default": 5}),
                  ("--mutants", {"required": True}), ("--workers", {"type": int, "default": 3}), ("--out", {"required": True}),
                  ("--seeds", {"default": ""}), ("--cities", {"default": ""}), ("--resume", {"action": "store_true"})):
        p.add_argument(a, **kw)
    argv = sys.argv[1:] if argv is None else argv
    t = sub.add_parser("twins")
    for x, kw in (("--base", {"required": True}), ("--policy", {"required": True}), ("--minute", {"type": int, "default": 5}),
                  ("--mutants", {"required": True}), ("--screen", {"required": True, "action": "append"}),
                  ("--selection", {"required": True}), ("--fine-step", {"type": float, "default": 15.0}),
                  ("--replicates", {"type": float, "default": 0.25}), ("--workers", {"type": int, "default": 3}),
                  ("--out", {"required": True}), ("--seeds", {"default": ""}), ("--cities", {"default": ""}),
                  ("--only-mutants", {"default": ""}), ("--resume", {"action": "store_true"})):
        t.add_argument(x, **kw)
    a = ap.parse_args(argv)
    os.environ.setdefault("PYTHONHASHSEED", s01.HASH_SEED)
    base, out = Path(a.base), Path(a.out)
    bmeta, games = s01.load_meta(base), s01.load_games(base)
    os.environ[s01.RANDOMNESS_ENV] = s01.check_randomness(bmeta["randomness"])
    name, _, f = a.policy.partition("=")
    text = Path(f).read_text(encoding="utf-8")
    if bmeta.get("policies", {}).get(name) != hashlib.sha256(text.encode()).hexdigest()[:16]:
        raise SystemExit(f"policy {name} is not the base run's policy text")
    if a.minute not in bmeta.get("snap_minutes", []):
        raise SystemExit(f"minute {a.minute} is not among the base run's snap minutes")
    mutants = {}
    for mf in sorted(Path(a.mutants).glob("*.txt")):
        donor = mf.read_text(encoding="utf-8")
        tree = donor.split(":", 1)[0].strip()
        if tree not in TREES:
            raise SystemExit(f"{mf}: tree {tree!r} not in {TREES}")
        mutants[mf.stem] = (tree, s0twin.edited_text(text, tree, donor))
    seeds = set(s01._seeds(a.seeds)) if a.seeds else None
    cities = set(a.cities.split(",")) if a.cities else None
    ok = [g for g in games.values() if not g.get("error") and g["policy"] == name
          and (seeds is None or g["seed"] in seeds) and (cities is None or g["city"] in cities)
          and str(a.minute) in (g.get("snaps") or {})]
    cap = float(bmeta["cap"])
    if a.cmd == "twins":
        import json as _json
        sel = _json.loads(Path(a.selection).read_text(encoding="utf-8"))
        selected = [m["mutant"] for m in sel["mutants"]]
        if a.only_mutants:
            keep = set(a.only_mutants.split(","))
            selected = [m for m in selected if m in keep]
        missing = [m for m in selected if m not in mutants]
        if missing:
            raise SystemExit(f"selected mutants not in --mutants: {missing}")
        jobs = twin_jobs(text, name, sorted(ok, key=lambda g: (g["city"], g["seed"])), load_screens([Path(d) for d in a.screen]),
                         mutants, selected, base, out, cap, a.minute, a.fine_step, a.replicates)
        meta = s01._meta(a, argv, {"base": str(base), "cap": cap, "policies": bmeta.get("policies"), "tool": "mutprobe twins",
                                   "minute": a.minute, "selection_sha": hashlib.sha256(Path(a.selection).read_bytes()).hexdigest()[:16],
                                   "fine_step": a.fine_step, "replicates": a.replicates, "selected": selected})
        return 1 if s0twin._run(_mtwin_job, jobs, a.workers, out, meta, a.resume) else 0
    jobs = [{"policy": name, "text": text, "mutants": mutants, "city": g["city"], "seed": g["seed"], "cap": cap,
             "minute": a.minute, "variant": "probe", "base": str(base)} for g in ok]
    meta = s01._meta(a, argv, {"base": str(base), "cap": cap, "policies": bmeta.get("policies"), "tool": "mutprobe",
                               "minute": a.minute, "mutants": {k: hashlib.sha256(v[1].encode()).hexdigest()[:16]
                                                               for k, v in mutants.items()}})
    return 1 if s0twin._run(_probe_job, jobs, a.workers, out, meta, a.resume) else 0


if __name__ == "__main__":
    sys.exit(main())
