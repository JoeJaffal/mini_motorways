"""gp-10 g10: rule search and baselines on the outcome table.

A rule's outcome on a map is a table lookup (trigger.fire_minute on the recorded states, then table.outcome). Fitness is
the mean outcome over the maps, with 0 on the maps where the rule never fires (or fires after the game's last
snapshot, which live play reads the same way: no swap). The fire rate is the share of maps where the rule swaps.

Conventions fixed here:

- Excluded cells. A twin row that errored or did not reproduce is not in `Table.diff` but is listed in
  `Table.excluded`. A rule that needs such a cell (it fires at that minute on that map with that entry) is scored on the
  maps where every cell it needs exists: that map is skipped (left out of the mean and out of the fire-rate
  denominator), and the number of skipped maps is returned (`Score.skipped`) and written by the CLI for every rule. It is
  never counted as 0. A needed cell that is absent and not listed as excluded is a hole in the table (a twin set that was
  never run), and that raises KeyError.
- The fire-rate floor. Rules that fire on fewer than 10% of the (scored) maps are dropped from `exhaustive`'s list and
  get fitness -inf in `gp_search`; the searches never prefer them (Review Focus 4).
- Ties. Rules of equal mean are ordered by fewer condition nodes, then by the order in which they were generated
  (`exhaustive`: feature in FEATURES order, op '>' then '<', threshold ascending, min_minute in GRID order, entry in
  LIBRARY order; `gp_search`: first evaluated first), so every list is deterministic.
- Selection. The CLI takes the first `--candidates` rules of each search that behave differently on the search maps
  (same entry and same fire minutes on every search map counts as one), re-scores the union on the selection maps and
  writes the top rules by selection mean (the floor is not re-applied there; the selection fire rate is reported).
- Time-only copies (pre-registration amendment of 2026-12-01). A rule whose search-map behaviour equals that of an
  unconditional switch Rule(Always(), m, e) at some grid minute m (the same swap minute on every search map) is not a
  state trigger: baseline (c) already covers it. `time` is a feature (60 m at grid minute m), so Leaf("time", ...)
  rules, and any condition that is constant at its fire minute, are such copies. The CLI skips them while it takes the
  candidates (so they do not use up `--candidates`) and reports how many distinct behaviours it skipped. Rules may
  still combine `time` with state features.

    python -m evolved_rules.g10.search --table FILE --search 400-437 --select 438-449 --top 5 --out FILE
        [--candidates 50] [--gp-pop 200] [--gp-gens 40] [--seed 0]
"""
from __future__ import annotations

import argparse
import copy
import json
import operator
import random
import sys
from collections import Counter
from pathlib import Path
from typing import NamedTuple

import numpy as np
from deap import base, gp, tools
from deap.algorithms import varAnd

from evolved_rules.g10 import table as tbl
from evolved_rules.g10.library import LIBRARY
from evolved_rules.g10.table import Table, outcome
from evolved_rules.g10.trigger import (
    FEATURES, GRID, Always, And, Cond, Leaf, Or, Rule, fire_minute, holds, to_json,
)
from evolved_rules.g10.trigger import size as cond_size

MIN_FIRE_PERCENT = 10        # a rule must swap on at least this share of the scored maps
MAX_DEPTH = 3                # gp_search: tree height (a lone leaf is 0, And(leaf, leaf) is 1)
_NAMES: tuple[str, ...] = tuple(e.name for e in LIBRARY)
_OPS: tuple[str, ...] = (">", "<")


class Score(NamedTuple):
    mean: float      # mean diff over the scored maps (0 on a map where the rule does not swap)
    rate: float      # swaps / scored maps
    scored: int      # maps the rule was scored on
    skipped: int     # maps left out because a needed cell was an excluded twin row
    fired: int       # maps where the rule swaps


# ---- maps -------------------------------------------------------------------------------------------------------

def _seed_of(key: str) -> int:
    try:
        return int(key.rsplit("|", 1)[1])
    except (IndexError, ValueError):
        raise ValueError(f"map key {key!r} does not end in a '|<seed>' field") from None


def split(t: Table, search_seeds: range, select_seeds: range) -> tuple[list[str], list[str]]:
    """The table's maps with a seed in search_seeds and in select_seeds, each in table order. ValueError if the two
    ranges share a seed, or if any map of the table has a seed in neither (a validation map in the table would leak)."""
    shared = set(search_seeds) & set(select_seeds)
    if shared:
        raise ValueError(f"search and selection seeds overlap ({len(shared)} in common, e.g. {min(shared)})")
    search, select, stray = [], [], []
    for key in t.maps:
        s = _seed_of(key)
        (search if s in search_seeds else select if s in select_seeds else stray).append(key)
    if stray:
        raise ValueError(f"{len(stray)} table maps have a seed in neither range (e.g. {stray[0]})")
    return search, select


def parse_range(text: str) -> range:
    """'400-437' -> range(400, 438) (both ends inclusive); '450' -> range(450, 451)."""
    lo, dash, hi = text.partition("-")
    try:
        a = int(lo)
        b = int(hi) if dash else a
    except ValueError:
        raise ValueError(f"seed range {text!r} is not 'LO-HI' or 'N'") from None
    if b < a:
        raise ValueError(f"seed range {text!r} is empty")
    return range(a, b + 1)


# ---- scoring ----------------------------------------------------------------------------------------------------

class _Ctx:
    """A table and the maps a rule is scored on, with the excluded twin cells indexed."""

    def __init__(self, t: Table, maps: list[str]) -> None:
        if not maps:
            raise ValueError("no maps to score on")
        missing = [k for k in maps if k not in t.states]
        if missing:
            raise ValueError(f"map {missing[0]} is not in the table ({len(missing)} missing)")
        self.t, self.maps = t, list(maps)
        self.states = [t.states[k] for k in self.maps]
        self.ended = [t.ended[k] for k in self.maps]
        self.excluded = {(x["map"], x["minute"], x["entry"]) for x in t.excluded if x.get("kind") == "twin"}


def _swap(minute: int | None, ended: int) -> int | None:
    """The minute a rule really swaps at: a fire after the game's last snapshot is no fire."""
    return None if minute is None or minute > ended else minute


def _fires(ctx: _Ctx, rule: Rule) -> tuple[int | None, ...]:
    return tuple(_swap(fire_minute(rule, s), e) for s, e in zip(ctx.states, ctx.ended))


def _cell(ctx: _Ctx, key: str, minute: int, entry: str) -> int | None:
    """The table outcome, or None for an excluded twin cell (the documented skip). A cell that is simply absent is a
    hole in the table and raises."""
    try:
        return outcome(ctx.t, key, minute, entry)
    except KeyError:
        if (key, minute, entry) in ctx.excluded:
            return None
        raise KeyError(f"the table has no cell {(key, minute, entry)} and lists no excluded twin row for it "
                       f"(a twin set that was never run?)") from None


def _score_fires(ctx: _Ctx, fires: tuple[int | None, ...], entry: str) -> Score:
    total = fired = skipped = 0
    for key, minute in zip(ctx.maps, fires):
        if minute is None:
            continue                                         # no swap: diff 0, the map counts as scored
        d = _cell(ctx, key, minute, entry)
        if d is None:
            skipped += 1
            continue
        total += d
        fired += 1
    scored = len(ctx.maps) - skipped
    return Score(total / scored if scored else 0.0, fired / scored if scored else 0.0, scored, skipped, fired)


def _score(ctx: _Ctx, rule: Rule) -> Score:
    return _score_fires(ctx, _fires(ctx, rule), rule.entry)


def _passes(s: Score) -> bool:
    return s.scored > 0 and s.fired * 100 >= MIN_FIRE_PERCENT * s.scored      # integers: no 0.1 rounding at the edge


def score(rule: Rule, t: Table, maps: list[str]) -> Score:
    """mean, fire rate, and the scored / skipped / fired map counts of the rule on the maps."""
    return _score(_Ctx(t, maps), rule)


def fitness(rule: Rule, t: Table, maps: list[str]) -> tuple[float, float]:
    """(mean diff, fire rate) of the rule on the maps (see the module docstring for excluded cells)."""
    s = score(rule, t, maps)
    return s.mean, s.rate


def _hindsight(t: Table, maps: list[str]) -> float:
    if not maps:
        raise ValueError("no maps to score on")
    best = {k: 0 for k in maps}                              # 'never switch' is always available
    for (key, minute, _), d in t.diff.items():
        if key in best and minute <= t.ended[key] and d > best[key]:
            best[key] = d
    return sum(best.values()) / len(best)


def baselines(t: Table, maps: list[str]) -> dict:
    """The comparison rows, all chosen on `maps` (ties go to the first in LIBRARY / GRID order):
    static: (entry, mean) of the best entry swapped in at minute 0;
    time_only: (minute, entry, mean) of the best unconditional switch at one grid minute;
    hindsight: the mean over the maps of the best existing cell, or 0 if none beats never switching (an optimistic
    bound, not a rule; excluded cells cannot be counted in it)."""
    ctx = _Ctx(t, maps)
    fires0 = _fires(ctx, Rule(Always(), 0, _NAMES[0]))
    static = (None, float("-inf"))
    for e in _NAMES:
        m = _score_fires(ctx, fires0, e).mean
        if m > static[1]:
            static = (e, m)
    time_only = (None, None, float("-inf"))
    for minute in GRID:
        fires = _fires(ctx, Rule(Always(), minute, _NAMES[0]))
        for e in _NAMES:
            m = _score_fires(ctx, fires, e).mean
            if m > time_only[2]:
                time_only = (minute, e, m)
    return {"static": static, "time_only": time_only, "hindsight": _hindsight(t, maps)}


# ---- exhaustive search ------------------------------------------------------------------------------------------

def _thresholds(t: Table, maps: list[str], quantiles: int) -> dict[str, list[float]]:
    """Per feature, the `quantiles` evenly spaced quantiles (9: deciles 10%..90%) of the feature over the maps' recorded
    states at grid minutes, equal values deduplicated, ascending."""
    if quantiles < 1:
        raise ValueError("quantiles must be at least 1")
    qs = [i / (quantiles + 1) for i in range(1, quantiles + 1)]
    out: dict[str, list[float]] = {}
    for f in FEATURES:
        vals = [t.states[k][str(m)][f] for k in maps for m in GRID if str(m) in t.states[k]]
        if not vals:
            raise ValueError("the maps have no recorded state at any grid minute")
        out[f] = sorted({float(x) for x in np.quantile(vals, qs)})
    return out


def _rank(items: list[tuple[Rule, Score]]) -> list[tuple[Rule, Score]]:
    return sorted(items, key=lambda rs: (-rs[1].mean, cond_size(rs[0].cond)))    # stable: generation order after that


def exhaustive(t: Table, maps: list[str], quantiles: int = 9) -> list[tuple[Rule, float, float]]:
    """Every single-Leaf rule (feature x op x threshold x min_minute in GRID x entry) that passes the fire-rate floor,
    as (rule, mean diff, fire rate), best first. Thresholds: see `_thresholds`."""
    ctx = _Ctx(t, maps)
    found: list[tuple[Rule, Score]] = []
    memo: dict[tuple, dict[str, Score]] = {}
    for feature, thresholds in _thresholds(t, maps, quantiles).items():
        for op in _OPS:
            for thr in thresholds:
                leaf = Leaf(feature, op, thr)
                # the grid minutes at which the leaf holds, per map: fire_minute is the first of them >= min_minute
                holding = [[m for m in GRID if str(m) in s and holds(leaf, s[str(m)])] for s in ctx.states]
                for min_minute in GRID:
                    fires = tuple(_swap(next((m for m in h if m >= min_minute), None), e)
                                  for h, e in zip(holding, ctx.ended))
                    if fires not in memo:
                        memo[fires] = {e: _score_fires(ctx, fires, e) for e in _NAMES}
                    for entry in _NAMES:
                        s = memo[fires][entry]
                        if _passes(s):
                            found.append((Rule(leaf, min_minute, entry), s))
    return [(r, s.mean, s.rate) for r, s in _rank(found)]


# ---- genetic programming ----------------------------------------------------------------------------------------

class _Fit(base.Fitness):
    weights = (1.0, -1.0)            # (mean diff, tree size): the mean first, then the smaller tree


class _Ind(gp.PrimitiveTree):
    """A condition tree plus the two extra genes of a rule."""

    def __init__(self, content=()) -> None:
        super().__init__(content)
        self.fitness = _Fit()
        self.entry = _NAMES[0]
        self.min_minute = GRID[0]


def _primitive_set(thresholds: dict[str, list[float]]) -> tuple[gp.PrimitiveSet, dict[str, Leaf]]:
    pset = gp.PrimitiveSet("cond", 0)
    pset.addPrimitive(And, 2, name="and")
    pset.addPrimitive(Or, 2, name="or")
    leaves: dict[str, Leaf] = {}
    for feature, thrs in thresholds.items():
        for op in _OPS:
            for thr in thrs:
                name = f"{feature}{op}{thr!r}"
                leaves[name] = Leaf(feature, op, thr)
                pset.addTerminal(name, name=name)            # a symbolic terminal: its value is the name
    return pset, leaves


def _cond_of(tree: gp.PrimitiveTree, leaves: dict[str, Leaf]) -> Cond:
    def build(i: int) -> tuple[Cond, int]:
        node = tree[i]
        if node.arity == 0:
            return leaves[node.value], i + 1
        a, j = build(i + 1)
        b, k = build(j)
        return (And if node.name == "and" else Or)(a, b), k
    return build(0)[0]


def _generate(pset, min_: int, max_: int, type_=None, full: bool = False):
    # DEAP's genGrow stops a branch with probability terminalRatio, which here is ~0.99 (hundreds of leaf terminals
    # against two operators) and would make almost every tree a lone leaf, so the stop probability is set directly
    def condition(height, depth):
        return depth == height or (not full and depth >= min_ and random.random() < 0.4)
    return gp.generate(pset, min_, max_, condition, type_)


def _half_and_half(pset, min_: int, max_: int, type_=None):
    return _generate(pset, min_, max_, type_, full=random.random() < 0.5)


def gp_search(t: Table, maps: list[str], pop: int = 200, gens: int = 40, seed: int = 0,
              quantiles: int = 9) -> list[tuple[Rule, float, float]]:
    """DEAP GP over conditions (And / Or / Leaf, height <= MAX_DEPTH) with the library entry and min_minute as extra
    genes. Leaves are the same (feature, op, quantile threshold) set `exhaustive` uses. Fitness is the mean diff, -inf
    below the fire-rate floor, with the smaller tree preferred on equal means. Returns every distinct rule evaluated
    that passes the floor, as (rule, mean diff, fire rate), best first. Reproducible from `seed`; the caller's `random`
    state is restored on return."""
    if pop < 2 or gens < 0:
        raise ValueError("gp_search needs pop >= 2 and gens >= 0")
    ctx = _Ctx(t, maps)
    pset, leaves = _primitive_set(_thresholds(t, maps, quantiles))
    cache: dict[Rule, Score] = {}

    def evaluate(ind: _Ind) -> tuple[float, float]:
        rule = Rule(_cond_of(ind, leaves), ind.min_minute, ind.entry)
        if rule not in cache:
            cache[rule] = _score(ctx, rule)
        s = cache[rule]
        return (s.mean if _passes(s) else float("-inf")), float(cond_size(rule.cond))

    def new_individual() -> _Ind:
        ind = _Ind(_half_and_half(pset, 1, 2))
        ind.entry, ind.min_minute = random.choice(_NAMES), random.choice(GRID)
        return ind

    def mate(a: _Ind, b: _Ind):
        gp.cxOnePoint(a, b)
        if random.random() < 0.5:
            a.entry, b.entry = b.entry, a.entry
        if random.random() < 0.5:
            a.min_minute, b.min_minute = b.min_minute, a.min_minute
        return a, b

    def mutate(ind: _Ind):
        r = random.random()
        if r < 0.35:
            gp.mutUniform(ind, lambda pset, type_: _generate(pset, 0, 2, type_), pset)
        elif r < 0.65:
            gp.mutNodeReplacement(ind, pset)
        elif r < 0.85:
            ind.entry = random.choice(_NAMES)
        else:
            ind.min_minute = random.choice(GRID)
        return ind,

    limit = gp.staticLimit(operator.attrgetter("height"), MAX_DEPTH)
    toolbox = base.Toolbox()
    toolbox.register("clone", copy.deepcopy)
    toolbox.register("mate", limit(mate))
    toolbox.register("mutate", limit(mutate))
    toolbox.register("select", tools.selTournament, tournsize=3)
    elite_n = min(2, pop)

    state = random.getstate()
    random.seed(seed)
    try:
        population = [new_individual() for _ in range(pop)]
        for ind in population:
            ind.fitness.values = evaluate(ind)
        for _ in range(gens):
            elite = [toolbox.clone(i) for i in tools.selBest(population, elite_n)]
            offspring = varAnd(toolbox.select(population, pop - elite_n), toolbox, 0.7, 0.3)
            for ind in offspring:
                if not ind.fitness.valid:
                    ind.fitness.values = evaluate(ind)
            population = elite + offspring
    finally:
        random.setstate(state)
    return [(r, s.mean, s.rate) for r, s in _rank([(r, s) for r, s in cache.items() if _passes(s)])]


# ---- CLI ---------------------------------------------------------------------------------------------------------

def describe(rule: Rule) -> str:
    def cond(c: Cond) -> str:
        if isinstance(c, Always):
            return "always"
        if isinstance(c, Leaf):
            return f"{c.feature} {c.op} {c.threshold:g}"
        return f"({cond(c.a)} {'and' if isinstance(c, And) else 'or'} {cond(c.b)})"
    return f"{rule.entry} from minute {rule.min_minute} if {cond(rule.cond)}"


def time_only_fires(ctx: _Ctx) -> set[tuple[int | None, ...]]:
    """The swap minutes on the ctx maps of every unconditional switch Rule(Always(), m, e), m in GRID (they do not
    depend on e)."""
    return {_fires(ctx, Rule(Always(), m, _NAMES[0])) for m in GRID}


def _unique_top(ctx: _Ctx, ranked: list[tuple[Rule, float, float]], n: int,
                drop: set | frozenset = frozenset()) -> tuple[list[tuple[tuple, Rule]], set]:
    """The first n rules of a ranked list that behave differently on the ctx maps, skipping every rule whose swap
    minutes are in `drop`: ([(signature, rule)], the set of skipped signatures), where the signature is the entry and
    the swap minute on every map."""
    seen: set = set()
    dropped: set = set()
    out = []
    for rule, _, _ in ranked:
        sig = (rule.entry, _fires(ctx, rule))
        if sig[1] in drop:
            dropped.add(sig)
            continue
        if sig not in seen:
            seen.add(sig)
            out.append((sig, rule))
            if len(out) == n:
                break
    return out, dropped


def _score_json(s: Score) -> dict:
    return {"mean": s.mean, "fire_rate": s.rate, "maps": s.scored, "skipped": s.skipped}


def _line(label: str, rule: Rule, search: Score, select: Score) -> str:
    return (f"{label}: {describe(rule)}   search {search.mean:+.1f} (fires {search.rate:.0%}, skipped {search.skipped})"
            f"   select {select.mean:+.1f} (fires {select.rate:.0%}, skipped {select.skipped})")


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else list(argv)
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--table", required=True, help="table.json (table build / merge output)")
    p.add_argument("--search", required=True, type=parse_range, metavar="LO-HI", help="search seeds, inclusive")
    p.add_argument("--select", required=True, type=parse_range, metavar="LO-HI", help="selection seeds, inclusive")
    p.add_argument("--top", type=int, default=5, help="rules to write (default 5)")
    p.add_argument("--candidates", type=int, default=50,
                   help="distinct-behaviour rules taken from each search to re-score on the selection maps")
    p.add_argument("--gp-pop", type=int, default=200)
    p.add_argument("--gp-gens", type=int, default=40)
    p.add_argument("--seed", type=int, default=0, help="gp_search seed")
    p.add_argument("--out", required=True)
    a = p.parse_args(argv)
    if a.top < 1 or a.candidates < 1:
        p.error("--top and --candidates must be at least 1")
    try:
        t = tbl.load(Path(a.table))
        search_maps, select_maps = split(t, a.search, a.select)
    except ValueError as e:
        p.error(str(e))
    if not search_maps or not select_maps:
        p.error(f"the table has {len(search_maps)} search maps and {len(select_maps)} selection maps; need both")
    sctx, tctx = _Ctx(t, search_maps), _Ctx(t, select_maps)

    ranked = {"exhaustive": exhaustive(t, search_maps),
              "gp": gp_search(t, search_maps, pop=a.gp_pop, gens=a.gp_gens, seed=a.seed)}
    timeonly = time_only_fires(sctx)
    cands: dict[tuple, dict] = {}
    dropped: set = set()
    for source, lst in ranked.items():
        kept, skipped = _unique_top(sctx, lst, a.candidates, timeonly)
        dropped |= skipped
        for sig, rule in kept:
            if sig in cands:
                cands[sig]["sources"].append(source)
            else:
                cands[sig] = {"rule": rule, "sources": [source], "search": _score(sctx, rule),
                              "select": _score(tctx, rule)}
    order = sorted(cands.values(), key=lambda c: (-c["select"].mean, cond_size(c["rule"].cond), -c["search"].mean))
    top = order[:a.top]

    chosen = baselines(t, search_maps)                       # (b) and (c), chosen on the search maps only
    base_rules = {"static": Rule(Always(), 0, chosen["static"][0]),
                  "time_only": Rule(Always(), chosen["time_only"][0], chosen["time_only"][1])}
    res = {
        "table": {"maps": len(t.maps), "cells": len(t.diff),
                  "excluded": dict(Counter(f"{x['kind']} {x['reason']}" for x in t.excluded))},
        "seeds": {"search": [a.search.start, a.search[-1]], "select": [a.select.start, a.select[-1]]},
        "maps": {"search": len(search_maps), "select": len(select_maps)},
        "candidates": {"per_search": a.candidates, "unique": len(cands), "dropped_time_only": len(dropped),
                       "rule": "first --candidates rules of each search with distinct behaviour on the search maps, "
                               "skipping rules that behave as an unconditional switch at one grid minute on the "
                               "search maps (covered by baseline time_only), re-scored on the selection maps, ranked "
                               "by selection mean"},
        "gp": {"pop": a.gp_pop, "gens": a.gp_gens, "seed": a.seed},
        "top": [{"rule": to_json(c["rule"]), "description": describe(c["rule"]), "source": "+".join(c["sources"]),
                 "search": _score_json(c["search"]), "select": _score_json(c["select"])} for c in top],
        "baselines": {**{name: {"rule": to_json(r), "description": describe(r),
                                "search": _score_json(_score(sctx, r)), "select": _score_json(_score(tctx, r))}
                         for name, r in base_rules.items()},
                      "hindsight": {"search": chosen["hindsight"], "select": _hindsight(t, select_maps)}},
    }
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(res, indent=2) + "\n", encoding="utf-8")

    print(f"{len(search_maps)} search maps, {len(select_maps)} selection maps, {len(t.excluded)} excluded table rows")
    print(f"{len(cands)} candidate behaviours re-scored on the selection maps; {len(dropped)} time-only behaviours "
          f"dropped (they act as an unconditional switch at one grid minute on the search maps)")
    if not top:
        print("no candidate is left: every rule found behaves as a time-only switch (no top rules written)")
    for i, c in enumerate(top, 1):
        print(_line(f"{i}", c["rule"], c["search"], c["select"]) + f"   [{'+'.join(c['sources'])}]")
    for name, r in base_rules.items():
        print(_line(name, r, _score(sctx, r), _score(tctx, r)))
    print(f"hindsight: search {res['baselines']['hindsight']['search']:+.1f}, "
          f"select {res['baselines']['hindsight']['select']:+.1f}")
    return 0 if top else 1


if __name__ == "__main__":
    sys.exit(main())
