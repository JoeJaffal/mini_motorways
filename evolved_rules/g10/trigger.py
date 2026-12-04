"""gp-10 g10: rules, conditions and fire minutes of the trigger growth rule.

A rule says: from min_minute on, at the first grid minute whose logged game state satisfies cond, swap the library
entry named by `entry` into the running formula. This module is pure data and logic (no game state); it reads the
per-minute states that s0twin.minute_record logs, keyed by str(minute).
"""
from __future__ import annotations

from dataclasses import dataclass

GRID: tuple[int, ...] = (0, 3, 5, 7, 9, 11, 13, 15, 17, 19, 21)

# the 16 keys features.global_features returns (so s0twin.minute_record logs them), sorted
FEATURES: tuple[str, ...] = (
    "bridge_stock", "disconnected_components", "edge_distance", "houses", "most_stuck_near_shop", "next_offer_s",
    "pending_refunds", "road_stock", "shops", "stuck_cars", "time", "unserved_houses", "unserved_shops",
    "worst_doorstep_degree", "worst_margin", "worst_overcrowded",
)

_OPS = (">", "<")


@dataclass(frozen=True)
class Leaf:
    feature: str
    op: str
    threshold: float

    def __post_init__(self) -> None:
        if self.feature not in FEATURES:
            raise ValueError(f"unknown feature {self.feature!r}")
        if self.op not in _OPS:
            raise ValueError(f"unknown op {self.op!r}, expected one of {_OPS}")


@dataclass(frozen=True)
class And:
    a: Cond
    b: Cond


@dataclass(frozen=True)
class Or:
    a: Cond
    b: Cond


@dataclass(frozen=True)
class Always:
    pass


Cond = Leaf | And | Or | Always


@dataclass(frozen=True)
class Rule:
    cond: Cond
    min_minute: int
    entry: str

    def __post_init__(self) -> None:
        from evolved_rules.g10.library import LIBRARY  # imported here: library pulls in the game stack
        if self.entry not in {e.name for e in LIBRARY}:
            raise ValueError(f"unknown library entry {self.entry!r}")


def holds(cond: Cond, state: dict[str, float]) -> bool:
    """Whether cond holds on one minute's state. A feature missing from the state raises KeyError, on either side of
    an And/Or (no short-circuit), so a state without a feature the rule reads never passes silently."""
    if isinstance(cond, Always):
        return True
    if isinstance(cond, Leaf):
        v = state[cond.feature]
        return v > cond.threshold if cond.op == ">" else v < cond.threshold
    a, b = holds(cond.a, state), holds(cond.b, state)
    return (a and b) if isinstance(cond, And) else (a or b)


def fire_minute(rule: Rule, states: dict[str, dict[str, float]]) -> int | None:
    """The first grid minute m >= min_minute whose states[str(m)] exists and satisfies cond; None if there is none."""
    for m in GRID:
        if m >= rule.min_minute and str(m) in states and holds(rule.cond, states[str(m)]):
            return m
    return None


def size(cond: Cond) -> int:
    """Number of nodes in the condition tree."""
    if isinstance(cond, (And, Or)):
        return 1 + size(cond.a) + size(cond.b)
    return 1


def _cond_json(cond: Cond) -> dict:
    if isinstance(cond, Always):
        return {"kind": "always"}
    if isinstance(cond, Leaf):
        return {"kind": "leaf", "feature": cond.feature, "op": cond.op, "threshold": float(cond.threshold)}
    return {"kind": "and" if isinstance(cond, And) else "or", "a": _cond_json(cond.a), "b": _cond_json(cond.b)}


def _cond_from_json(d: dict) -> Cond:
    kind = d["kind"]
    if kind == "always":
        return Always()
    if kind == "leaf":
        return Leaf(d["feature"], d["op"], float(d["threshold"]))
    if kind in ("and", "or"):
        return (And if kind == "and" else Or)(_cond_from_json(d["a"]), _cond_from_json(d["b"]))
    raise ValueError(f"unknown condition kind {kind!r}")


def to_json(rule: Rule) -> dict:
    return {"cond": _cond_json(rule.cond), "min_minute": rule.min_minute, "entry": rule.entry}


def from_json(d: dict) -> Rule:
    return Rule(_cond_from_json(d["cond"]), int(d["min_minute"]), d["entry"])
