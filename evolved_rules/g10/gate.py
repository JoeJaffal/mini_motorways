"""gp-10 g10: the R1 gate with a noise reference (pre-registration amendment A2, 2026-12-01).

The plan's gate reads the best time-only cell (an unconditional switch to one library entry at one grid minute) on
the search maps and asks whether its mean exceeds +20 trips. The best of ~88 cell means can pass that bar by noise
alone, so this module also gives the distribution of that maximum under the null "no cell has an effect", by a
by-map sign flip: each map's whole row of cell differences is multiplied by the same random sign (keeping the
correlation between cells), and the best cell mean is recomputed. The same flips give a noise reference for the
hindsight bound (the mean over maps of the best cell or 0).

Decision rule (A2): R4 runs unless the observed best time-only mean is below the null median of the maximum. The
+20 bar and the null's 95th percentile are reported next to it.

Cells follow search.py: a cell after a map's last snapshot is no swap (0); an excluded twin cell is left out of that
cell's mean (as search.py skips it); an absent cell raises.

    PY -m evolved_rules.g10.gate --table merged.json --search 400-437 --select 438-449 [--flips 10000] [--out gate.json]
"""
from __future__ import annotations

import argparse
import json
import sys

import numpy as np

from evolved_rules.g10.search import _NAMES, _cell, _Ctx, parse_range, split
from evolved_rules.g10.table import Table, load
from evolved_rules.g10.trigger import GRID

BAR = 20.0


def time_only_matrix(t: Table, maps: list[str]) -> tuple[list[tuple[int, str]], np.ndarray]:
    """(cells, V): cells = every (grid minute, entry); V[i, j] = map i's trips difference for cell j (0 when the game
    ended before that minute, NaN for an excluded twin cell)."""
    ctx = _Ctx(t, maps)
    cells = [(m, e) for m in GRID for e in _NAMES]
    v = np.zeros((len(maps), len(cells)))
    for i, (key, ended) in enumerate(zip(ctx.maps, ctx.ended)):
        for j, (m, e) in enumerate(cells):
            if m > ended:
                continue
            d = _cell(ctx, key, m, e)
            v[i, j] = np.nan if d is None else d
    return cells, v


def _cell_means(signs: np.ndarray, v: np.ndarray) -> np.ndarray:
    """Cell means of the sign-flipped rows: signs (F x maps), v (maps x cells) -> (F x cells)."""
    ok = ~np.isnan(v)
    n = ok.sum(axis=0)
    return (signs @ np.where(ok, v, 0.0)) / np.maximum(n, 1)


def gate(t: Table, maps: list[str], flips: int = 10000, seed: int = 0) -> dict:
    cells, v = time_only_matrix(t, maps)
    obs = _cell_means(np.ones((1, len(maps))), v)[0]
    j = int(np.argmax(obs))
    rng = np.random.default_rng(seed)
    signs = rng.choice((-1.0, 1.0), size=(flips, len(maps)))
    null_max = _cell_means(signs, v).max(axis=1)
    median, p95 = float(np.median(null_max)), float(np.quantile(null_max, 0.95))
    best = float(obs[j])

    # hindsight: per map the best existing cell over every grid minute and entry, or 0 (never switch)
    allv = np.where(np.isnan(v), -np.inf, v)
    hi = np.maximum(0.0, allv.max(axis=1))
    lo = np.maximum(0.0, np.where(np.isnan(v), -np.inf, -v).max(axis=1))
    hind = float(hi.mean())
    hind_null = np.where(signs > 0, hi, lo).mean(axis=1)

    return {
        "maps": len(maps), "cells": len(cells), "flips": flips, "seed": seed,
        "best_time_only": {"minute": cells[j][0], "entry": cells[j][1], "mean": best},
        "bar": BAR, "passes_bar": best > BAR,
        "null_max": {"median": median, "p95": p95, "p_value": float((null_max >= best).mean())},
        "run_r4": not best < median,
        "hindsight": {"mean": hind, "null_median": float(np.median(hind_null)),
                      "null_p95": float(np.quantile(hind_null, 0.95)),
                      "p_value": float((hind_null >= hind).mean())},
    }


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--table", required=True)
    p.add_argument("--search", required=True, type=parse_range, metavar="LO-HI")
    p.add_argument("--select", required=True, type=parse_range, metavar="LO-HI")
    p.add_argument("--flips", type=int, default=10000)
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--out", default="")
    a = p.parse_args(argv)
    t = load(a.table)
    search_maps, _ = split(t, a.search, a.select)
    g = gate(t, search_maps, a.flips, a.seed)
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            json.dump(g, f, indent=1)
    b, n, h = g["best_time_only"], g["null_max"], g["hindsight"]
    print(f"{g['maps']} search maps, {g['cells']} time-only cells, {g['flips']} sign flips")
    print(f"best time-only cell: {b['entry']} at minute {b['minute']}: {b['mean']:+.1f} "
          f"(bar +{g['bar']:g}: {'pass' if g['passes_bar'] else 'fail'})")
    print(f"null maximum: median {n['median']:+.1f}, 95th percentile {n['p95']:+.1f}, p {n['p_value']:.3f}")
    print(f"hindsight {h['mean']:+.1f}; null median {h['null_median']:+.1f}, 95th {h['null_p95']:+.1f}, "
          f"p {h['p_value']:.3f}")
    print("R4: " + ("RUN" if g["run_r4"] else "SKIP (best cell below the null median)"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
