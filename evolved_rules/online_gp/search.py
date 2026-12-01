"""Search one-switch rules on paired training outcomes and freeze selection."""
import argparse
import json
import random
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np
from deap import gp
from evolved_rules.ops import s01
from .library import ENTRIES
from .table import file_digest, live_receipt, load, map_ids, outcome
from .trigger import Always, And, FEATURES, GRID, Leaf, Or, Rule, fire_minute, size, to_json


def split(t, search_seeds, select_seeds):
    search, select = set(search_seeds), set(select_seeds)
    if search & select or not search <= set(range(400, 438)) or not select <= set(range(438, 450)):
        raise ValueError("invalid or overlapping pilot splits")
    groups = [], []
    for k in t.maps:
        seed = int(k.rsplit("|", 1)[1])
        if seed not in search | select:
            raise ValueError(f"out-of-split map {k}")
        groups[seed in select].append(k)
    if not all(groups):
        raise ValueError("empty split")
    return groups


def fitness(rule, t, maps):
    minutes = [fire_minute(rule, t.states[k]) for k in maps]
    return (sum(outcome(t, k, m, rule.entry) for k, m in zip(maps, minutes)) / len(maps),
            sum(m is not None for m in minutes) / len(maps))


class Landscape:
    """Index each rule's first matching minute into a map x minute x entry array."""
    def __init__(self, t, maps, grid=GRID, entries=ENTRIES):
        self.grid = grid
        self.names = list(entries)
        self.rows = np.arange(len(maps))
        self.valid = np.array([[str(m) in t.states[k] for m in self.grid] for k in maps])
        self.values = {f: np.array([[t.states[k][str(m)][f] if str(m) in t.states[k] else np.nan
                                     for m in self.grid] for k in maps]) for f in FEATURES}
        self.cells = np.array([[[outcome(t, k, m, e) for e in self.names]
                                for m in (*self.grid, None)] for k in maps])

    def leaves(self, quantiles):
        fractions = np.arange(1, quantiles + 1) / (quantiles + 1)
        return [Leaf(f, op, float(q)) for f, values in self.values.items()
                for q in np.unique(np.quantile(values[self.valid], fractions)) for op in ("<", ">")]

    def mask(self, cond):
        if isinstance(cond, Leaf):
            v = self.values[cond.feature]
            return v < cond.threshold if cond.op == "<" else v > cond.threshold
        if isinstance(cond, Always):
            return self.valid
        a, b = self.mask(cond.a), self.mask(cond.b)
        return a & b if isinstance(cond, And) else a | b

    def scores(self, mask, start):
        remaining = mask[:, start:]
        fires = remaining.any(axis=1)
        first = np.where(fires, start + remaining.argmax(axis=1), len(self.grid))
        return self.cells[self.rows, first].mean(axis=0), float(fires.mean())


def baselines(t, maps):
    land = Landscape(t, maps)
    means = land.cells.mean(axis=0)[:-1]
    minute, entry = np.unravel_index(means.argmax(), means.shape)
    static = int(means[0].argmax())
    return dict(cstar=0, static=(land.names[static], float(means[0, static])),
                time_only=(GRID[minute], land.names[entry], float(means[minute, entry])),
                hindsight=float(land.cells.max(axis=(1, 2)).mean()))


def rank(row):
    return row[1], -size(row[0].cond)


def exhaustive(t, maps, quantiles=9):
    land = Landscape(t, maps)
    results = []
    for leaf in land.leaves(quantiles):
        mask = land.mask(leaf)
        for start, m in enumerate(GRID):
            means, rate = land.scores(mask, start)
            if rate >= .10:
                results.extend((Rule(leaf, m, e), float(mean), rate)
                               for e, mean in zip(land.names, means))
    return sorted(results, key=rank, reverse=True)


@dataclass
class Genome:
    tree: gp.PrimitiveTree
    start: int
    entry: int


def gp_search(t, maps, pop=200, gens=40, seed=0, *, grid=GRID, entries=ENTRIES):
    land = Landscape(t, maps, grid, entries)
    pset = gp.PrimitiveSet("condition", 0)
    for op in (And, Or):
        pset.addPrimitive(op, 2)
    for i, leaf in enumerate(land.leaves(9)):
        pset.addTerminal(leaf, name=f"L{i}")
    archive = {}

    @lru_cache(maxsize=4096)
    def evaluate(expr, start):
        cond = gp.compile(expr, pset)
        means, rate = land.scores(land.mask(cond), start)
        return cond, means, rate

    def score(g):
        cond, means, rate = evaluate(str(g.tree), g.start)
        if rate < .10:
            return -float("inf"), -size(cond)
        rule = Rule(cond, grid[g.start], land.names[g.entry])
        mean = float(means[g.entry])
        archive[rule] = (rule, mean, rate)
        return mean, -size(cond)

    # DEAP's operators use the module-level RNG. Restore the caller's state.
    state = random.getstate()
    random.seed(seed)
    try:
        def tree(depth):
            return gp.PrimitiveTree(gp.genGrow(pset, 0, depth))

        population = [Genome(tree(3), random.randrange(len(grid)), random.randrange(len(land.names)))
                      for _ in range(pop)]
        for generation in range(gens + 1):
            for individual in population:
                score(individual)
            if generation == gens:
                break

            def parent():
                return max(random.choices(population, k=3), key=score)

            children = []
            for _ in population:
                p, q = parent(), parent()
                child = gp.PrimitiveTree(p.tree)
                if random.random() < .65:
                    gp.cxOnePoint(child, gp.PrimitiveTree(q.tree))
                if random.random() < .3:
                    index = random.randrange(len(child))
                    child[child.searchSubtree(index)] = tree(2)
                if child.height > 3:
                    child = gp.PrimitiveTree(p.tree)
                start = random.choice((p.start, q.start))
                entry = random.choice((p.entry, q.entry))
                if random.random() < .15:
                    start = random.randrange(len(grid))
                if random.random() < .15:
                    entry = random.randrange(len(land.names))
                children.append(Genome(child, start, entry))
            population = children
    finally:
        random.setstate(state)
    return sorted(archive.values(), key=rank, reverse=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--table", required=True, type=Path)
    p.add_argument("--search", default="400-437")
    p.add_argument("--select", default="438-449")
    p.add_argument("--top", type=int, default=5)
    p.add_argument("--out", required=True, type=Path)
    a = p.parse_args()
    t = load(a.table)
    search, select = split(t, s01._seeds(a.search), s01._seeds(a.select))
    receipt_path = live_receipt(a.table)
    if not receipt_path.exists():
        p.error("run live check on eight maps of the merged table first")
    receipt = json.loads(receipt_path.read_text())
    if (receipt["table_sha256"] != file_digest(a.table)
            or len(set(receipt["maps"]) & set(t.maps)) < 8):
        p.error("live check is stale or covers fewer than eight maps")
    bases = baselines(t, search)
    candidates = {rule: (mean, rate) for rule, mean, rate in exhaustive(t, search) + gp_search(t, search)}
    land = Landscape(t, select)
    scores = []
    for cond in sorted({r.cond for r in candidates}, key=repr):
        mask = land.mask(cond)
        for start, m in enumerate(GRID):
            means, rate = land.scores(mask, start)
            for e, mean in zip(land.names, means):
                rule = Rule(cond, m, e)
                if rule in candidates:
                    scores.append((rule, float(mean), rate))
    winners = sorted(scores, key=rank, reverse=True)[:a.top]
    if a.top < 1 or not winners:
        p.error("no eligible winners")
    ids = set()
    for key in t.maps:
        _, city, seed = key.split("|")
        ids.add((city, int(seed)))
    complete = ids == map_ids(range(400, 450)) and len(t.maps) == len(ids)
    result = dict(cap=t.cap, rules=[to_json(r) for r, _, _ in winners],
                  search=[dict(mean=candidates[r][0], fire_rate=candidates[r][1]) for r, _, _ in winners],
                  selection=[dict(mean=mean, fire_rate=rate) for _, mean, rate in winners],
                  search_maps=search, selection_maps=select, baselines=bases,
                  full_search_selection=complete, validation_gate_passed=complete and bases["time_only"][2] > 20)
    s01._write_atomic(a.out, (json.dumps(result, indent=2) + "\n").encode())


if __name__ == "__main__":
    main()
