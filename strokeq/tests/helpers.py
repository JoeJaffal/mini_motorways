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


class Deviator:
    """A scripted rollout student (Plan 2 Task 6 fixtures) that follows the labeller's primitive label most of the
    time and deviates on a fixed schedule, so a short rollout holds every kind of DAgger decision: on a wait label it
    usually waits (WAIT_1, every 5th act WAIT_10), and every 4th act sends a legal command instead (a censored wait
    label); on a command label it usually sends the label, every 9th act another legal draw (a perturbed decision)."""
    setting = "B"

    def __init__(self, seed: int = 0):
        import numpy as np

        from strokeq.actions import GLOBALS, N_DRAW, OFF_GLOBAL
        self._np = np
        self.rng = np.random.default_rng(seed)
        self.n_draw = N_DRAW
        self.wait_1 = OFF_GLOBAL + GLOBALS.index("WAIT_1")
        self.wait_10 = OFF_GLOBAL + GLOBALS.index("WAIT_10")
        self.n = 0
        self.label = -1

    def observe_label(self, label: int) -> None:
        self.label = int(label)

    def _legal_draw(self, mask, avoid: int = -1) -> int | None:
        draws = self._np.flatnonzero(mask[:self.n_draw])
        draws = draws[draws != avoid]
        return int(self.rng.choice(draws)) if len(draws) else None

    def act(self, obs, mask) -> int:
        self.n += 1
        lab = self.label
        if lab == self.wait_1:
            if self.n % 4 == 0 and (d := self._legal_draw(mask)) is not None:
                return d
            w = self.wait_10 if self.n % 5 == 0 else self.wait_1
            if mask[w]:
                return w
        elif lab >= 0 and mask[lab]:
            if self.n % 9 == 0 and lab < self.n_draw and (d := self._legal_draw(mask, lab)) is not None:
                return d
            return lab
        return int(self._np.flatnonzero(mask)[0])


def write_dagger_file(host, seed: int, path, *, cap_s: float = 60.0, kind: str = "dagger", student=None):
    """Roll out one SMOKE game with the Deviator (or student) and the markov labeller (kind dagger) or no labeller
    (kind online), write it with gamefile.write_dagger_game and return (path, DaggerGame)."""
    from evolved_rules.evaluate import make_policy
    from strokeq import gamefile
    from strokeq.rollout import rollout_game

    policy = "tree:" + str(WORKTREE / "evolved_rules" / "seeds" / "gp7" / "cma1_3tree.txt")
    student = student if student is not None else Deviator(seed)
    if kind == "dagger":
        _, _, dg = rollout_game(host, seed, student, "markov", policy=make_policy(policy), cap_s=cap_s)
        meta = {"seed": seed, "kind": "dagger", "round": 0, "model": "stub:Deviator", "model_sha256": "0" * 64,
                "labeller": "markov", "beta": 0.0}
    else:
        _, _, dg = rollout_game(host, seed, student, None, cap_s=cap_s)
        meta = {"seed": seed, "kind": kind, "round": 0, "model": "stub:Explorer", "model_sha256": "0" * 64,
                "labeller": "none", "beta": 0.0, "exploration": {"eps": 0.1, "topk": 5, "temp": 1.0}}
    gamefile.write_dagger_game(path, dg, meta)
    return path, dg
