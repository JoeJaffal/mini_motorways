"""Wait interrupts and wait chunking.

A WAIT_k decision runs up to k primitive 20-tick steps and stops early when a visible event happens. Which events
count depends on the wait setting:

    B (default)  a new building id appears; an offer is pending; a shop's overcrowded_for crosses 10, 20 or 30
                 upward; the road stock rises
    A            an offer is pending

chunk_waits turns a run of primitive waits (as a recorded game has them) into the WAIT_k decisions an agent in the
same setting would have taken, so recorded games and StrokeEnv consume the same steps.
"""
from __future__ import annotations

from evolved_rules.state import CityState

WAIT_MENU = {"B": (30, 10, 3, 1), "A": (10, 3, 1)}  # wait lengths in steps, largest first
CROWD_THRESHOLDS = (10.0, 20.0, 30.0)


def _check(setting: str) -> None:
    if setting not in WAIT_MENU:
        raise ValueError(f"wait setting {setting!r} is not one of {tuple(WAIT_MENU)}")


def _road_stock(state: CityState) -> int:
    return state.inventory[0] if state.inventory else 0


def interrupted(prev: CityState, cur: CityState, setting: str) -> bool:
    """True when the step from prev to cur ends a wait in this setting."""
    _check(setting)
    if cur.offers:
        return True
    if setting == "A":
        return False
    before = {b.id: b for b in prev.buildings}
    if any(b.id not in before for b in cur.buildings):
        return True
    for s in cur.shops():
        p, c = before[s.id].overcrowded_for, s.overcrowded_for
        if any(p < t <= c for t in CROWD_THRESHOLDS):
            return True
    return _road_stock(cur) > _road_stock(prev)


def chunk_waits(run_len: int, interrupt_after: list[bool], setting: str) -> list[tuple[str, int]]:
    """The (WAIT label, steps consumed) decisions covering a run of run_len primitive waits.

    interrupt_after[j] says whether interrupted fires after the run's (j + 1)-th step. Each decision takes the
    largest k in the setting's menu with k <= the steps left, then advances until it has taken k steps or an
    interrupt fires after its last step.
    """
    _check(setting)
    if len(interrupt_after) != run_len:
        raise ValueError(f"interrupt_after has {len(interrupt_after)} flags for a run of {run_len} steps")
    out = []
    pos = 0
    while pos < run_len:
        k = next(m for m in WAIT_MENU[setting] if m <= run_len - pos)
        j = 0
        while j < k:
            j += 1
            if interrupt_after[pos + j - 1]:
                break
        out.append((f"WAIT_{k}", j))
        pos += j
    return out
