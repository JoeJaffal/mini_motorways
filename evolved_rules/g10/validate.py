"""gp-10 g10: validation of the trigger growth rule on fresh maps, and the pre-registered report.

The rules of the search output (top N by selection fitness, baselines (b) `static` and (c) `time_only`) are played
once, live-equivalently, on validation maps nobody has looked at: seeds 450-499 and 70000-70149 x 4 cities (800
maps; amendment A1 of 2026-12-01). Nothing is re-selected
here. A rule's outcome on a map is the twin that swaps the rule's library entry in at the rule's own fire minute
(the first grid minute >= min_minute whose recorded state satisfies the condition) minus the base game's trips, or 0
when the rule never fires (a fire after the game's last grid snapshot is no fire, as in search.py and live.py).

Labels. A rule is known by its label, never by its value (two labels can hold equal rules: (c) includes minute 0, so
(c) can equal (b), and a baseline can equal a top rule): `top1`, `top2`, ... in the search JSON's order, `static`,
`time_only`. `top1` is the best rule, fixed by the selection maps; the claim is about it alone and is never
re-chosen on validation numbers.

Jobs. One s0twin twin job per distinct (map, fire minute, entry): several rules often fire at the same minute with
the same entry, and one game answers all of them (the game is deterministic), so identical triples are deduplicated.
Different entries at the same (map, minute) would share s0twin's row key, so every job's variant is `edit@<entry>`
(s0twin accepts `edit@<tag>`; table.py reads it as an edit). report() looks each rule's job up with the same
s0twin.row_key and so maps one result to every rule that needs it.

Pre-registered tests (plan "Design decisions"; stats7.paired_t_one_sided, one-sided, alpha 0.05):

- primary: top1 minus C*, i.e. its per-map trips difference (0 where it never fires);
- secondary: top1 minus (b) and top1 minus (c), paired per map, each reported with its SE.

"State triggering helps" needs all three to have a positive mean and p < 0.05. That is an intersection test, so no
multiplicity correction is applied to alpha. A comparison with fewer than 2 maps never passes. The other top rules and
the baselines get the same statistics for the record; they are not part of the claim.

Unreadable results. A job row with `error`, `mismatch`, `prefix_mismatch` or `skipped` is never read as 0: the rule is
scored without that map (its n is smaller) and the row is listed under the rule's `excluded`; a paired comparison
uses the maps readable on both sides and reports its own n. A firing (rule, map) with no row at all means the run is
unfinished or the wrong directory was given, and report() raises. A map whose base game or series row is bad is
dropped for every rule and listed under `maps.excluded`.

Guards. Every pool and series row (error rows included) must have a seed in 450-499 or 70000-70149; seeds of the search (400-437) and
selection (438-449) maps and of the test (9600-9799) maps get their own message. Each pool's meta.json must say
simulator_version 2026-11-21.f35, randomness keyed, snap_minutes == GRID, cap 3600 (as the table pools) and the base
formula's policy hash; report() also requires one cap across all pools.

Fire minutes (pre-registration amendment of 2026-12-01). The report gives top1's fire-minute histogram on the usable
validation maps (`claim.fire_minutes`: grid minute -> maps, "none" for no swap), so a top1 that swaps at one minute on
nearly every map (a time-only switch in effect) is visible next to the verdict.

Run from the repo root (BASE and the donor paths are repo-root-relative), PYTHONHASHSEED=0, on each machine for its
own share of the seeds (evolved_rules/g10/run_valpool.sh runs the first two commands, with its guards and an inert
reproduction check):

    PY -m evolved_rules.ops.s01 play --policy f0=evolved_rules/final/gp8/challengers/cstar.txt \\
        --cities LosAngeles,Tokyo,DarEsSalaam,Beijing --seeds 450-474 --snap-minutes 0,3,5,7,9,11,13,15,17,19,21 \\
        --randomness keyed --cap 3600 --order forward --workers W --out OUT/pool --resume
    PY -m evolved_rules.ops.s0twin series --base OUT/pool --workers W --out OUT/series --resume
    PY -m evolved_rules.g10.validate run --search search.json --pool OUT/pool --series OUT/series --out OUT/twins
                                         [--workers W] [--resume]

and on the laptop, over every machine's directories (the i-th --pool goes with the i-th --series):

    PY -m evolved_rules.g10.validate report --search search.json --pool P1 P2 ... --series S1 S2 ...
                                            --results T1 T2 ... [--out report.json]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Sequence

from evolved_rules.g10.library import BASE, LIBRARY, entry_text
from evolved_rules.g10.table import _bad_reason
from evolved_rules.g10.trigger import GRID, Rule, fire_minute, from_json, to_json
from evolved_rules.ops import s01, s0twin

SIM_VERSION = "2026-11-21.f35"
RANDOMNESS = "keyed"
CAP = 3600.0                            # the cap of the table pools (run_table.sh plays --cap 3600)
# Amendment A1 (2026-12-01, before any R1 table was read): the registered 450-499 plus a second range, 800 maps.
# Correction (2026-12-01 ~19:40, before any validation game): the second range is 70000-70149, not 10000-10149,
# which gp-7's selection races had played (f34). cma-8 drew its training maps from seeds 1-999, so 450-499 lie
# inside C*'s training range and 70000-70149 outside it; the claim uses all 800 maps and each range is also
# reported on its own (`claim.subsets`).
VALIDATION_RANGES = (range(450, 500), range(70000, 70150))
VALIDATION_SEEDS = tuple(s for r in VALIDATION_RANGES for s in r)
VALIDATION_TEXT = " and ".join(f"{r.start}-{r[-1]}" for r in VALIDATION_RANGES)
DEV_SEEDS = range(400, 450)             # search 400-437 and selection 438-449
PLANNED_MAPS = len(VALIDATION_SEEDS) * 4
ALPHA = 0.05
BEST, STATIC, TIME_ONLY = "top1", "static", "time_only"
_FORBIDDEN = ((range(400, 438), "a search seed"), (range(438, 450), "a selection seed"),
              (range(9600, 9800), "a test seed"))


# ---- the validation pool ----------------------------------------------------------------------------------------

def _check_seed(seed, where: str) -> None:
    """ValueError unless seed is a validation seed. Hard-coded: no search output can widen it."""
    if isinstance(seed, bool) or not isinstance(seed, int):
        raise ValueError(f"{where}: seed {seed!r} is not an integer")
    for rng, what in _FORBIDDEN:
        if seed in rng:
            raise ValueError(f"{where}: seed {seed} is {what}; validation maps are seeds {VALIDATION_TEXT} only")
    if seed not in VALIDATION_SEEDS:
        raise ValueError(f"{where}: seed {seed} is outside the validation seeds {VALIDATION_TEXT}")


def _check_meta(pool: Path, meta: dict) -> float:
    """The pool's run conditions (as run_table.sh and live.py check them). Returns the cap."""
    if not meta:
        raise ValueError(f"pool {pool} has no meta.json")
    bad = []
    if meta.get("simulator_version") != SIM_VERSION:
        bad.append(f"simulator_version is {meta.get('simulator_version')!r}, not {SIM_VERSION!r}")
    if meta.get("randomness") != RANDOMNESS:
        bad.append(f"randomness is {meta.get('randomness')!r}, not {RANDOMNESS!r}")
    if tuple(meta.get("snap_minutes") or ()) != GRID:
        bad.append(f"snap_minutes is {meta.get('snap_minutes')!r}, not the grid {list(GRID)}")
    if meta.get("cap") is None:
        bad.append("no cap")
    elif float(meta["cap"]) != CAP:
        bad.append(f"cap is {meta['cap']!r}, not {CAP:g} (the table pools' cap)")
    if bad:
        raise ValueError(f"pool {pool}/meta.json: " + "; ".join(bad))
    return float(meta["cap"])


@dataclass
class _Map:
    key: str
    policy: str
    city: str
    seed: int
    trips: int                  # the base game's final trips
    ended: int                  # the last grid minute with a snapshot
    snaps: frozenset            # the grid minutes with a snapshot
    states: dict                # series state, keyed by str(minute)


@dataclass
class _Val:
    maps: dict                  # key -> _Map, the usable maps, sorted by (city, seed)
    excluded: list              # maps dropped for a bad base game or series row
    cap: float


def _map_key(city: str, seed: int) -> str:
    return f"{city}|{seed}"


def _load_one(pool: Path, series: Path) -> _Val:
    pool, series = Path(pool), Path(series)
    meta = s01.load_meta(pool)
    cap = _check_meta(pool, meta)
    games = s01.load_games(pool)
    for g in games.values():
        _check_seed(g.get("seed"), f"pool {pool}")
    rows = [r for r in s0twin.load_rows(series).values() if r.get("variant") == "series"]
    for r in rows:
        _check_seed(r.get("seed"), f"series {series}")

    base_hash = hashlib.sha256(BASE.read_text(encoding="utf-8").encode()).hexdigest()[:16]
    policies = meta.get("policies") or {}
    base: dict[str, dict] = {}
    for g in games.values():
        key = _map_key(g["city"], g["seed"])
        if key in base:
            raise ValueError(f"two base games for map {key} in {pool} (one pool must hold one policy)")
        if policies.get(g["policy"]) != base_hash:
            raise ValueError(f"pool {pool} did not play {BASE} (policy {g['policy']!r} has hash "
                             f"{policies.get(g['policy'])!r}, the base formula's is {base_hash!r})")
        base[key] = g
    by_key: dict[str, dict] = {}
    for r in rows:
        key = _map_key(r["city"], r["seed"])
        if key not in base:
            raise ValueError(f"series row for map {key}, which is not in the pool {pool}")
        if r["policy"] != base[key]["policy"]:
            raise ValueError(f"series row for map {key} is of policy {r['policy']!r}, the pool's is "
                             f"{base[key]['policy']!r}")
        by_key[key] = r

    maps: dict[str, _Map] = {}
    excluded: list[dict] = []
    for key, g in sorted(base.items(), key=lambda kv: (kv[1]["city"], kv[1]["seed"])):
        reason = _bad_reason(g)
        if reason:
            excluded.append({"map": key, "kind": "base", "reason": reason})
            continue
        s = by_key.get(key)
        reason = "missing" if s is None else _bad_reason(s)
        if reason:
            excluded.append({"map": key, "kind": "series", "reason": reason})
            continue
        reached = [m for m in GRID if str(m) in g["snaps"]]
        if not reached:
            raise ValueError(f"base game {key} has no snapshot on the grid {GRID}")
        maps[key] = _Map(key, g["policy"], g["city"], g["seed"], int(g["trips"]), max(reached),
                         frozenset(reached), s["state"])
    return _Val(maps, excluded, cap)


def _fire(m: _Map, rule: Rule) -> int | None:
    """The minute the rule swaps at on the map, or None (never fires, or fires after the game's last snapshot).
    ValueError when the minute is within the game but the pool has no snapshot for it."""
    minute = fire_minute(rule, m.states)
    if minute is None or minute > m.ended:
        return None
    if minute not in m.snaps:
        raise ValueError(f"map {m.key}: the rule fires at minute {minute} but the pool has no snapshot there "
                         f"(snapshots at {sorted(m.snaps)})")
    return minute


def _variant(entry: str) -> str:
    return f"edit@{entry}"


def jobs_for(rules: Sequence[Rule], pool: Path, series: Path, out: Path) -> list[dict]:
    """The s0twin twin jobs (the job-dict format of `s0twin twin`) of the rules on one machine's validation pool: one
    per distinct (map, fire minute, entry) where a rule fires, ordered by (city, seed) and then by the first rule that
    needs them. ValueError if any pool or series seed is not a validation seed, if the pool's meta.json is wrong, or if
    a needed snapshot minute is missing."""
    val = _load_one(pool, series)
    base_text = BASE.read_text(encoding="utf-8")
    entries = {e.name: e for e in LIBRARY}
    edits: dict[str, str] = {}
    jobs: dict[str, dict] = {}
    for m in val.maps.values():
        for rule in rules:
            minute = _fire(m, rule)
            if minute is None:
                continue
            if rule.entry not in edits:
                edits[rule.entry] = entry_text(base_text, entries[rule.entry])
            job = {"policy": m.policy, "text": base_text, "edit_text": edits[rule.entry], "city": m.city,
                   "seed": m.seed, "cap": val.cap, "minute": minute, "variant": _variant(rule.entry),
                   "base": str(pool), "out": str(out), "write_steps": False, "fine_step": 0.0}
            jobs.setdefault(s0twin.row_key(job), job)
    return list(jobs.values())


# ---- statistics -------------------------------------------------------------------------------------------------

def _finite(x: float) -> float | None:
    return float(x) if math.isfinite(x) else None


def _test(d: Sequence[float]) -> dict:
    """One-sided paired t of the differences d (H1: mean > 0): n, mean, se, t, p. With fewer than 2 differences there
    is no se and no p (None). A zero-variance d gives p 0 (positive mean) or 1; its t is infinite, so None."""
    n = len(d)
    if n < 2:
        return {"n": n, "mean": (sum(d) / n if n else None), "se": None, "t": None, "p": None}
    from evolved_rules import stats7
    r = stats7.paired_t_one_sided([float(x) for x in d])
    return {"n": n, "mean": r["mean"], "se": r["se"], "t": _finite(r["t"]), "p": r["p"]}


def _passes(t: dict, alpha: float) -> bool:
    return t["n"] >= 2 and t["p"] is not None and t["mean"] > 0 and t["p"] < alpha


# ---- the report -------------------------------------------------------------------------------------------------

def _as_list(x) -> list[Path]:
    return [Path(p) for p in x] if isinstance(x, (list, tuple)) else [Path(x)]


def report(results_dir, pool, series, rules: Mapping[str, Rule], alpha: float = ALPHA,
           planned_maps: int = PLANNED_MAPS, allow_unfinished: bool = False) -> dict:
    """The pre-registered validation numbers (see the module docstring).

    results_dir: the `validate run` output dir(s); pool and series: the i-th series dir belongs to the i-th pool, one
    pair per machine (a Path each for one machine). rules: label -> Rule, with `top1`, `static` and `time_only` among
    the labels (extra labels `top2`... are reported for the record). The brief's report(results_dir, pool) cannot tell
    a map where a rule never fires from a map nobody played, so the series states and the rules are inputs too.

    Returns {"alpha", "maps": {usable, planned, excluded}, "rules": {label: {rule, entry, n, fired, fire_rate, mean,
    se, t, p, vs_static, vs_time_only, excluded}}, "claim": {...}} where mean/se/p are the rule minus C* and
    vs_static / vs_time_only the per-map paired differences, each {n, mean, se, t, p}. claim.fire_minutes is top1's
    swap-minute histogram over the usable maps ({"<minute>": maps, ..., "none": maps}, zero counts left out)."""
    missing_labels = [x for x in (BEST, STATIC, TIME_ONLY) if x not in rules]
    if missing_labels:
        raise ValueError(f"rules must include the labels {BEST!r}, {STATIC!r} and {TIME_ONLY!r}; "
                         f"missing {missing_labels}")
    pools, serieses = _as_list(pool), _as_list(series)
    if len(pools) != len(serieses):
        raise ValueError(f"{len(pools)} pools but {len(serieses)} series dirs (one series dir per pool)")
    maps: dict[str, _Map] = {}
    excluded_maps: list[dict] = []
    caps: dict[float, Path] = {}
    for p, s in zip(pools, serieses):
        val = _load_one(p, s)
        caps.setdefault(val.cap, p)
        if len(caps) > 1:
            raise ValueError("pools have different caps: " + ", ".join(f"{c:g} ({q})" for c, q in caps.items()))
        dup = [k for k in val.maps if k in maps]
        if dup:
            raise ValueError(f"map {dup[0]} is in two pools ({len(dup)} maps in common)")
        maps.update(val.maps)
        excluded_maps += val.excluded
    maps = dict(sorted(maps.items(), key=lambda kv: (kv[1].city, kv[1].seed)))

    rows: dict[str, dict] = {}
    for d in _as_list(results_dir):
        for k, r in s0twin.load_rows(d).items():
            if k in rows:
                raise ValueError(f"job {k} has a row in two results dirs")
            rows[k] = r

    # Amendment A3 (cutoff): with allow_unfinished, a map where any rule's twin has no row yet is dropped for EVERY
    # rule (so all comparisons stay paired on the same maps) and listed under maps.unfinished. Which maps are done
    # by the cutoff depends on the fixed job order, not on outcomes.
    unfinished_maps: list[str] = []
    if allow_unfinished:
        for m in list(maps.values()):
            for rule in rules.values():
                minute = _fire(m, rule)
                if minute is None:
                    continue
                key = s0twin.row_key({"policy": m.policy, "city": m.city, "seed": m.seed, "minute": minute,
                                      "variant": _variant(rule.entry)})
                if key not in rows:
                    unfinished_maps.append(m.key)
                    del maps[m.key]
                    break

    diffs: dict[str, dict[str, int]] = {}       # label -> map key -> trips difference, readable maps only
    fired: dict[str, int] = {}
    hist: Counter = Counter()                   # top1's swap minute on every usable map (None: no swap)
    bad: dict[str, list[dict]] = {}
    unfinished: dict[str, None] = {}
    for label, rule in rules.items():
        diffs[label], fired[label], bad[label] = {}, 0, []
        for m in maps.values():
            minute = _fire(m, rule)
            if label == BEST:
                hist[minute] += 1
            if minute is None:
                diffs[label][m.key] = 0         # never fires: the same game as C*'s
                continue
            key = s0twin.row_key({"policy": m.policy, "city": m.city, "seed": m.seed, "minute": minute,
                                  "variant": _variant(rule.entry)})
            r = rows.get(key)
            if r is None:
                unfinished[key] = None
                continue
            reason = _bad_reason(r) or ("no_trips" if r.get("trips") is None else None)
            if reason:
                bad[label].append({"map": m.key, "minute": minute, "entry": rule.entry, "reason": reason,
                                   "detail": r.get(reason)})
                continue
            diffs[label][m.key] = int(r["trips"]) - m.trips
            fired[label] += 1
    if unfinished:
        raise ValueError(f"{len(unfinished)} twin jobs have no result row (an unfinished run, or the wrong results "
                         f"dir?), e.g. {next(iter(unfinished))}")

    def paired(a: str, b: str) -> dict:
        return _test([diffs[a][k] - diffs[b][k] for k in diffs[a] if k in diffs[b]])

    out_rules = {}
    for label, rule in rules.items():
        n = len(diffs[label])
        out_rules[label] = {
            "rule": to_json(rule), "entry": rule.entry, "n": n, "fired": fired[label],
            "fire_rate": fired[label] / n if n else None,
            **{k: v for k, v in _test(list(diffs[label].values())).items() if k != "n"},
            "vs_static": paired(label, STATIC), "vs_time_only": paired(label, TIME_ONLY), "excluded": bad[label],
        }
    best = out_rules[BEST]
    primary = {"n": best["n"], "mean": best["mean"], "se": best["se"], "t": best["t"], "p": best["p"]}
    steps = {"primary": primary, "secondary_static": best["vs_static"], "secondary_time_only": best["vs_time_only"]}
    claim = {"best": BEST, "alpha": alpha, **{k: {**v, "pass": _passes(v, alpha)} for k, v in steps.items()}}
    claim["state_triggering_helps"] = all(claim[k]["pass"] for k in steps)
    claim["fire_minutes"] = {**{str(m): hist[m] for m in GRID if hist[m]}, **({"none": hist[None]} if hist[None] else {})}
    claim["complete"] = (not excluded_maps and not any(bad.values()) and len(maps) == planned_maps)
    # Amendment A1: the three claim comparisons on each validation range alone (reported, not part of the claim).
    subsets = {}
    for rng in VALIDATION_RANGES:
        keys = {m.key for m in maps.values() if m.seed in rng}
        sub = {lab: {k: v for k, v in diffs[lab].items() if k in keys} for lab in (BEST, STATIC, TIME_ONLY)}
        subsets[f"{rng.start}-{rng[-1]}"] = {
            "primary": _test(list(sub[BEST].values())),
            "secondary_static": _test([sub[BEST][k] - sub[STATIC][k] for k in sub[BEST] if k in sub[STATIC]]),
            "secondary_time_only": _test([sub[BEST][k] - sub[TIME_ONLY][k] for k in sub[BEST]
                                          if k in sub[TIME_ONLY]])}
    claim["subsets"] = subsets
    return {"alpha": alpha,
            "maps": {"usable": len(maps), "planned": planned_maps, "excluded": excluded_maps,
                     "unfinished": unfinished_maps},
            "rules": out_rules, "claim": claim}


# ---- search output ----------------------------------------------------------------------------------------------

def load_rules(search_json: Path) -> dict[str, Rule]:
    """label -> Rule from the search CLI's output: top1..topN in its order (best by selection fitness first), static
    and time_only. ValueError if the search or selection seeds it names are not all in 400-449 (the search must not
    have seen a validation map), or if the file is not search output."""
    try:
        res = json.loads(Path(search_json).read_text(encoding="utf-8"))
        for name in ("search", "select"):
            lo, hi = res["seeds"][name]
            if lo not in DEV_SEEDS or hi not in DEV_SEEDS or hi < lo:
                raise ValueError(f"{search_json}: the {name} seeds {lo}-{hi} are not within {DEV_SEEDS.start}-"
                                 f"{DEV_SEEDS[-1]}: validation maps must stay unseen by the search")
        if not res["top"]:
            raise ValueError(f"{search_json}: no top rules")
        rules = {f"top{i}": from_json(t["rule"]) for i, t in enumerate(res["top"], 1)}
        rules[STATIC] = from_json(res["baselines"]["static"]["rule"])
        rules[TIME_ONLY] = from_json(res["baselines"]["time_only"]["rule"])
    except (KeyError, TypeError, IndexError) as e:
        raise ValueError(f"{search_json} is not a g10.search output ({type(e).__name__}: {e})") from None
    return rules


# ---- CLI --------------------------------------------------------------------------------------------------------

def _describe(rule: Rule) -> str:
    try:
        from evolved_rules.g10.search import describe      # imports deap: not needed (or present) for `run`
        return describe(rule)
    except ImportError:
        return json.dumps(to_json(rule), separators=(",", ":"))


def _fmt(t: dict) -> str:
    if t["mean"] is None:
        return "n=0"
    se = "n/a" if t["se"] is None else f"{t['se']:.1f}"
    p = "n/a" if t["p"] is None else ("<0.0001" if t["p"] < 1e-4 else f"{t['p']:.4f}")
    return f"{t['mean']:+.1f} (SE {se}, p {p}, n={t['n']})"


def format_report(rep: dict, rules: Mapping[str, Rule]) -> str:
    m = rep["maps"]
    lines = [f"validation maps: {m['usable']} usable of {m['planned']} planned, {len(m['excluded'])} excluded"
             + (f", {len(m['unfinished'])} unfinished at the cutoff (dropped for every rule)"
                if m.get("unfinished") else "")]
    lines += [f"  excluded map {x['map']}: {x['kind']} {x['reason']}" for x in m["excluded"]]
    first: dict[Rule, str] = {}
    for label, r in rep["rules"].items():
        rate = "n/a" if r["fire_rate"] is None else f"{r['fire_rate']:.0%}"
        twin = first.setdefault(rules[label], label)
        lines.append(f"{label}: {_describe(rules[label])}" + ("" if twin == label else f"   (the same rule as {twin})"))
        lines.append(f"    vs C*       {_fmt(r)}   fires {rate} ({r['fired']}/{r['n']})")
        lines.append(f"    vs static   {_fmt(r['vs_static'])}")
        lines.append(f"    vs timeonly {_fmt(r['vs_time_only'])}")
        lines += [f"    excluded: map {x['map']} minute {x['minute']} {x['entry']}: {x['reason']}"
                  for x in r["excluded"]]
    c = rep["claim"]
    lines.append(f"claim (one-sided paired t, alpha {c['alpha']}, rule {c['best']}):")
    for k, name in (("primary", "minus C*"), ("secondary_static", "minus static (b)"),
                    ("secondary_time_only", "minus time-only (c)")):
        lines.append(f"    {name:22s} {_fmt(c[k])}  {'PASS' if c[k]['pass'] else 'fail'}")
    hist = ", ".join(f"{m}: {n}" for m, n in c["fire_minutes"].items()) or "no maps"
    lines.append(f"    {c['best']} fire minutes on the validation maps (minute: maps)  {hist}")
    for name, sub in c.get("subsets", {}).items():
        lines.append(f"    seeds {name}: vs C* {_fmt(sub['primary'])}; vs static {_fmt(sub['secondary_static'])}; "
                     f"vs time-only {_fmt(sub['secondary_time_only'])}")
    lines.append(f"state triggering helps: {'YES' if c['state_triggering_helps'] else 'NO'}"
                 + ("" if c["complete"] else "   (INCOMPLETE: excluded rows or maps, or fewer maps than planned)"))
    return "\n".join(lines)


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else list(argv)
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    rp, qp = sub.add_parser("run"), sub.add_parser("report")
    for q in (rp, qp):
        q.add_argument("--search", required=True, help="the g10.search output JSON")
    rp.add_argument("--pool", required=True, help="this machine's s01 play output dir (validation seeds)")
    rp.add_argument("--series", required=True, help="this machine's s0twin series output dir")
    rp.add_argument("--out", required=True, help="the twin output dir")
    rp.add_argument("--workers", type=int, default=3)
    rp.add_argument("--resume", action="store_true")
    qp.add_argument("--pool", nargs="+", required=True, help="one pool dir per machine")
    qp.add_argument("--series", nargs="+", required=True, help="the series dir of each pool, in the same order")
    qp.add_argument("--results", nargs="+", required=True, help="the `run` output dirs")
    qp.add_argument("--out", default="", help="write the report as JSON")
    qp.add_argument("--allow-unfinished", action="store_true",
                    help="amendment A3 cutoff: drop (for every rule) the maps whose twins are not all done")
    a = p.parse_args(argv)

    try:
        rules = load_rules(Path(a.search))
        if a.cmd == "report":
            rep = report([Path(d) for d in a.results], [Path(d) for d in a.pool], [Path(d) for d in a.series], rules,
                         allow_unfinished=a.allow_unfinished)
            if a.out:
                Path(a.out).write_text(json.dumps(rep, indent=1, allow_nan=False) + "\n", encoding="utf-8")
            print(format_report(rep, rules))
            return 0
        pool, series, out = Path(a.pool), Path(a.series), Path(a.out)
        jobs = jobs_for(list(rules.values()), pool, series, out)
    except ValueError as e:
        p.error(str(e))
    if not jobs:
        print("no rule fires on any validation map of this pool: nothing to play")
        return 0
    os.environ.setdefault("PYTHONHASHSEED", s01.HASH_SEED)
    pmeta = s01.load_meta(pool)
    os.environ[s01.RANDOMNESS_ENV] = s01.check_randomness(pmeta["randomness"])
    common = {"base": str(pool), "cap": float(pmeta["cap"]), "policies": pmeta.get("policies"), "tool": "g10.validate",
              "search": str(a.search), "rules": {k: to_json(r) for k, r in rules.items()}}
    meta = s01._meta(a, argv, common)
    print(f"{len(jobs)} twin jobs for {len(rules)} rules")
    return 1 if s0twin._run(s0twin._twin_job, jobs, a.workers, out, meta, a.resume) else 0


if __name__ == "__main__":
    sys.exit(main())
