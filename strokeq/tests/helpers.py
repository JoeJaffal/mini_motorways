"""Shared test helpers that are not fixtures."""
from __future__ import annotations

from pathlib import Path

WORKTREE = Path(__file__).resolve().parents[2]
RUNS = Path("output") / "evolved_rules" / "runs"
PROBE_RUN = "c6-cma1-3tree"


def eval_runs_dir() -> Path | None:
    """The evolved_rules eval runs folder, for read-only geometry checks; None if there is none.

    Uses this worktree's output/evolved_rules/runs when it holds c6-cma1-3tree, else the sibling main checkout's
    (..\\mini_motorways\\output\\evolved_rules\\runs), where the existing eval replays live.
    """
    for runs in (WORKTREE / RUNS, WORKTREE.parent / "mini_motorways" / RUNS):
        if (runs / PROBE_RUN).is_dir():
            return runs
    return None
