"""Serializable one-switch rules evaluated on recorded grid observations."""
from __future__ import annotations

import math
from dataclasses import dataclass

from .library import ENTRIES

GRID = (0, 3, 5, 7, 9, 11, 13, 15, 17, 19, 21)
FEATURES = tuple("""bridge_stock disconnected_components edge_distance houses most_stuck_near_shop
next_offer_s pending_refunds road_stock shops stuck_cars time unserved_houses unserved_shops
worst_doorstep_degree worst_margin worst_overcrowded""".split())


@dataclass(frozen=True)
class Leaf:
    feature: str
    op: str
    threshold: float

    def __post_init__(self):
        if self.feature not in FEATURES or self.op not in ("<", ">") or not math.isfinite(self.threshold):
            raise ValueError(f"invalid condition {self}")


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

    def __post_init__(self):
        if self.min_minute not in GRID or self.entry not in ENTRIES:
            raise ValueError(f"invalid rule {self}")


def holds(cond, state):
    if isinstance(cond, Leaf):
        value = state[cond.feature]
        return value < cond.threshold if cond.op == "<" else value > cond.threshold
    if isinstance(cond, And):
        return holds(cond.a, state) and holds(cond.b, state)
    if isinstance(cond, Or):
        return holds(cond.a, state) or holds(cond.b, state)
    if isinstance(cond, Always):
        return True
    raise TypeError(cond)


def fire_minute(rule, states):
    return next((m for m in GRID if m >= rule.min_minute and str(m) in states
                 and holds(rule.cond, states[str(m)])), None)


def size(cond):
    return 1 + size(cond.a) + size(cond.b) if isinstance(cond, (And, Or)) else 1


def _encode(cond):
    if isinstance(cond, (And, Or)):
        return [type(cond).__name__, _encode(cond.a), _encode(cond.b)]
    if isinstance(cond, Leaf):
        return ["Leaf", cond.feature, cond.op, cond.threshold]
    if isinstance(cond, Always):
        return ["Always"]
    raise TypeError(cond)


def _decode(node):
    kind, *args = node
    if kind in ("And", "Or"):
        return {"And": And, "Or": Or}[kind](*map(_decode, args))
    return {"Leaf": Leaf, "Always": Always}[kind](*args)


def to_json(rule):
    return dict(cond=_encode(rule.cond), min_minute=rule.min_minute, entry=rule.entry)


def from_json(data):
    return Rule(_decode(data["cond"]), data["min_minute"], data["entry"])
