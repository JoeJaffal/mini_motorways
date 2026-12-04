"""GP representation: primitive sets, scaled terminals, individuals as text, TreePolicy and variation (Phase 2 Task 3).

An individual is a list of three, four or five DEAP PrimitiveTrees (decision P2-5: Remove is dropped from gp-1
and gp-2; gp-3 adds it back as a fourth tree, gp-4 adds a fifth):

    priority  over candidate + global terminals   score of one route candidate (highest is built)
    hold      over global terminals               build while the best priority is at least this
    upgrade   over offer + global terminals       score of one upgrade offer (highest is taken)
    remove    over removal + global terminals     (gp-3) score of one removal candidate (removed above 0)
    place     over placement + global terminals   (gp-4) score of one light or roundabout spot (placed above 0)

A 4-tree text turns on removal and clean routes; a 5-tree text also turns on placing lights and roundabouts
(a place tree that is one constant <= 0 never places, so a 5-tree text with `place: -1.0` plays as its 4-tree
text does).

Terminals are the feature dicts of features.py divided by a fixed power of two (decision P2-7). Dividing by a
power of two is exact in binary floating point, so it never changes an order or an equality: the Phase 1
rules written as trees (HAND_TEXT, SEPARATED_TEXT) play exactly the Phase 1 games. The hand rule's
`best >= 4 - road_stock` becomes `-tiles/64 >= 0.0625 - stock/64`, the same comparison scaled by 1/64.

Everything DEAP must find again in a spawned Windows worker or when unpickling a checkpoint lives at module
level: the creator classes, the primitive sets, the primitives and the ephemeral-constant generator. The text
form of an individual (`individual_text`) is canonical and is the cache key of the evaluation engine.
"""
from __future__ import annotations

import math
import random
import re
from collections.abc import Sequence
from functools import lru_cache

from deap import base, creator, gp

from .features import N_ITEM_TYPES

# --- terminals -----------------------------------------------------------------------------------------------
# The order is the order of the feature dicts minus DROPPED_TERMS (test_gp checks it); it fixes the compiled
# argument order.

# Feature keys that never vary in real games, so a tree that reads them wastes its structure. Measured with
# autopsy.py over the 50 validation games of gp-1's best rule (2026-11-02): pending_refunds was 0 at every one
# of the decisions (no policy removes roads, decision P2-5) and no offer ever had type 5 (the unused item slot).
# features.py still computes them; only the trees leave them out.
# pending_refunds was dropped for gp-2 and is back for gp-3, where removals make it vary (a pending tile waits for
# its committed cars); in a game without removals it is 0, so a gp-1 text that reads it plays exactly as before.
DROPPED_TERMS = frozenset({"type_5"})


def _keep(*names: str) -> tuple[str, ...]:
    return tuple(n for n in names if n not in DROPPED_TERMS)


CANDIDATE_TERMS = _keep(
    "tiles_needed", "bridges_needed", "path_len", "turns", "new_junctions", "shared_cells",
    "is_attach", "is_direct", "is_separated",
    "path_cost_s", "house_served", "shop_demand", "shop_unassigned", "shop_capacity", "shop_overcrowded",
    "shop_rate", "shop_houses", "colour_margin",
    "is_clean", "near_shop_junctions", "ends_near_shop", "shop_doorstep_degree", "shop_heading", "shop_stuck",
)
GLOBAL_TERMS = _keep(
    "road_stock", "bridge_stock", "time", "unserved_houses",
    "pending_refunds", "next_offer_s", "disconnected_components", "unserved_shops", "edge_distance",
    "worst_overcrowded", "worst_margin", "shops", "houses",
    "worst_doorstep_degree", "most_stuck_near_shop", "stuck_cars",
)
OFFER_TERMS = _keep("offer_roads", "amount", *(f"type_{t}" for t in range(N_ITEM_TYPES)), "stock_of_type")

# gp-3: the remove tree scores one removal candidate (features.removal_features); see plans/2026-11-03-gp3-traffic.md
REMOVAL_TERMS = ("rm_degree", "rm_dist", "rm_links_doorstep", "rm_doorstep_degree", "rm_shop_junctions",
                 "rm_shop_heading", "rm_shop_stuck", "rm_shop_unassigned")

# gp-4: the place tree scores one placement candidate (features.placement_features)
PLACEMENT_TERMS = ("pl_is_light", "pl_is_roundabout", "pl_degree", "pl_doorstep", "pl_cars_near",
                   "pl_stopped_near", "pl_max_wait_near", "pl_mean_wait_near", "pl_dist_worst_shop",
                   "pl_worst_colour_stuck", "pl_new_links", "pl_joins_separated", "pl_tiles_lost",
                   "pl_light_stock", "pl_round_stock", "pl_placed")

# gp-7 (plan 2026-11-14 section 3.1): three more priority terms, read only by texts with a `planner:` trailer
# (moves=v7). The v6 term tuples and psets above stay unchanged, so tune_cmaes still imports with DIM 81.
V7_CANDIDATE_TERMS = ("is_evo", "pair_connected", "tiles_saved")
# gp-9 (plan 2026-11-28-gp9-design.md 6.1, 6.2): the driveway-turn priority term (read by v7 texts; 0 for every
# route but a turn route) and two removal terms (stub tiles and the road stock their removal refunds)
V9_CANDIDATE_TERMS = ("driveway_turn",)
REMOVAL_TERMS9 = ("rm_is_stub", "rm_refund")
# gp-9 stage 2: the place tree's motorway branch (motorway.motorway_features; 0 for lights and roundabouts)
MOTORWAY_TERMS = ("pl_is_motorway", "mw_tiles_saved", "mw_bridges_saved", "mw_dist", "mw_stock")

PRIORITY_TERMS = CANDIDATE_TERMS + GLOBAL_TERMS
PRIORITY7_TERMS = PRIORITY_TERMS + V7_CANDIDATE_TERMS + V9_CANDIDATE_TERMS
HOLD_TERMS = GLOBAL_TERMS
UPGRADE_TERMS = OFFER_TERMS + GLOBAL_TERMS
REMOVE_TERMS = REMOVAL_TERMS + REMOVAL_TERMS9 + GLOBAL_TERMS
PLACE_TERMS = PLACEMENT_TERMS + MOTORWAY_TERMS + GLOBAL_TERMS

TILES = PINS = COUNT = 64  # tiles, stock, pins, pin rates and counts
SHORT_S = 1024  # route costs, overcrowding timers, time to the next offer
GAME_S = 4096  # game time (the cap is 3600 s)
FLAG = 1
DEGREE = 8  # links of a cell (0..8)

_ALL_SCALES: dict[str, int] = {
    # candidate
    "tiles_needed": TILES, "bridges_needed": COUNT, "path_len": TILES, "turns": COUNT, "new_junctions": COUNT,
    "shared_cells": TILES, "is_attach": FLAG, "is_direct": FLAG, "is_separated": FLAG,
    "path_cost_s": SHORT_S, "house_served": FLAG, "shop_demand": PINS, "shop_unassigned": PINS,
    "shop_capacity": PINS, "shop_overcrowded": SHORT_S, "shop_rate": PINS, "shop_houses": COUNT,
    "colour_margin": PINS,  # trips per minute, like a pin rate
    "is_clean": FLAG, "near_shop_junctions": COUNT, "ends_near_shop": FLAG, "shop_doorstep_degree": DEGREE,
    "shop_heading": COUNT, "shop_stuck": COUNT,
    # global
    "road_stock": TILES, "bridge_stock": COUNT, "time": GAME_S, "unserved_houses": COUNT,
    "pending_refunds": TILES, "next_offer_s": SHORT_S, "disconnected_components": COUNT,
    "unserved_shops": COUNT, "edge_distance": TILES, "worst_overcrowded": SHORT_S, "worst_margin": PINS,
    "shops": COUNT, "houses": COUNT,
    "worst_doorstep_degree": DEGREE, "most_stuck_near_shop": COUNT, "stuck_cars": COUNT,
    # offer
    "offer_roads": TILES, "amount": COUNT, **{f"type_{t}": FLAG for t in range(N_ITEM_TYPES)},
    "stock_of_type": COUNT,
    # removal (gp-3)
    "rm_degree": DEGREE, "rm_dist": DEGREE, "rm_links_doorstep": FLAG, "rm_doorstep_degree": DEGREE,
    "rm_shop_junctions": COUNT, "rm_shop_heading": COUNT, "rm_shop_stuck": COUNT, "rm_shop_unassigned": PINS,
    # placement (gp-4)
    "pl_is_light": FLAG, "pl_is_roundabout": FLAG, "pl_degree": DEGREE, "pl_doorstep": FLAG,
    "pl_cars_near": COUNT, "pl_stopped_near": COUNT, "pl_max_wait_near": SHORT_S, "pl_mean_wait_near": SHORT_S,
    "pl_dist_worst_shop": TILES, "pl_worst_colour_stuck": COUNT, "pl_new_links": DEGREE,
    "pl_joins_separated": FLAG, "pl_tiles_lost": DEGREE, "pl_light_stock": COUNT, "pl_round_stock": COUNT,
    "pl_placed": COUNT,  # gp-8: this kind's placements so far in the game
    # gp-7 priority terms (moves=v7)
    "is_evo": FLAG, "pair_connected": FLAG, "tiles_saved": TILES,
    # gp-9
    "driveway_turn": FLAG, "rm_is_stub": FLAG, "rm_refund": DEGREE,
    "pl_is_motorway": FLAG, "mw_tiles_saved": TILES, "mw_bridges_saved": COUNT, "mw_dist": TILES, "mw_stock": COUNT,
}
SCALE: dict[str, int] = {k: v for k, v in _ALL_SCALES.items() if k not in DROPPED_TERMS}

# --- functions -----------------------------------------------------------------------------------------------
# Plain floats in, a float out (or inf/nan, never an exception: float * and / overflow to inf).


def add(a, b):
    return a + b


def sub(a, b):
    return a - b


def mul(a, b):
    return a * b


def pdiv(a, b):
    """Protected division: 1.0 when the divisor is 0 (Koza's convention)."""
    return a / b if b != 0 else 1.0


def min_(a, b):
    return a if a <= b else b


def max_(a, b):
    return a if a >= b else b


def neg(a):
    return -a


def if_gt(a, b, c, d):
    """c if a > b else d (nan compares false, so it picks d)."""
    return c if a > b else d


FUNCTIONS = ((add, 2, "add"), (sub, 2, "sub"), (mul, 2, "mul"), (pdiv, 2, "pdiv"), (min_, 2, "min"),
             (max_, 2, "max"), (neg, 1, "neg"), (if_gt, 4, "if_gt"))
FUNCTION_NAMES = tuple(name for _, _, name in FUNCTIONS)

# --- ephemeral constants -------------------------------------------------------------------------------------

CONST_CHOICES = (-1.0, -0.5, 0.25, 0.5, 1.0, 2.0, 4.0)


def ephemeral_constant() -> float:
    """Half the time one of CONST_CHOICES, else uniform(-1, 1) rounded to 2 decimals (never -0.0).

    Module level so DEAP's ephemeral class pickles by reference (a lambda cannot be pickled on Windows).
    Draws from the global `random` module, which DEAP's operators use and evolve.py seeds.
    """
    if random.random() < 0.5:
        return random.choice(CONST_CHOICES)
    return round(random.uniform(-1.0, 1.0), 2) + 0.0  # + 0.0 turns -0.0 into 0.0: one text per value


# --- primitive sets ------------------------------------------------------------------------------------------

def _make_set(name: str, terms: tuple[str, ...]) -> gp.PrimitiveSet:
    pset = gp.PrimitiveSet(name, len(terms))
    pset.renameArguments(**{f"ARG{i}": t for i, t in enumerate(terms)})
    for fn, arity, fname in FUNCTIONS:
        pset.addPrimitive(fn, arity, name=fname)
    # one ephemeral class per set (DEAP refuses one name with different functions or types across sets)
    pset.addEphemeralConstant(f"const_{name}", ephemeral_constant)
    return pset


PRIORITY_SET = _make_set("priority", PRIORITY_TERMS)
HOLD_SET = _make_set("hold", HOLD_TERMS)
UPGRADE_SET = _make_set("upgrade", UPGRADE_TERMS)
REMOVE_SET = _make_set("remove", REMOVE_TERMS)
PLACE_SET = _make_set("place", PLACE_TERMS)
def gate(a, b):
    """gp-7 slot primitive: 1.0 if a > b else 0.0 (nan compares false)."""
    return 1.0 if a > b else 0.0


V7_FUNCTIONS = FUNCTIONS + ((gate, 2, "gate"),)
# gp-7-lite slot terminals (plan 3.4): the cost slot is evaluated per cell (colour-neutral), the target slot per pair
COST_SLOT_TERMS = ("cars_on", "stopped_on", "near_shop", "worst_overcrowded")
TARGET_SLOT_TERMS = ("pair_connected", "detour_ratio", "shop_overcrowded", "shop_demand", "octile")


def _make_set7(name: str, terms: tuple[str, ...]) -> gp.PrimitiveSet:
    pset = gp.PrimitiveSet(name, len(terms))
    pset.renameArguments(**{f"ARG{i}": t for i, t in enumerate(terms)})
    for fn, arity, fname in V7_FUNCTIONS:
        pset.addPrimitive(fn, arity, name=fname)
    pset.addEphemeralConstant(f"const_{name}", ephemeral_constant)
    return pset


# gp-7: the priority and hold trees of a text with a planner trailer (v6 sets above unchanged), and the slot sets
PRIORITY7_SET = _make_set7("priority7", PRIORITY7_TERMS)
HOLD7_SET = _make_set7("hold7", HOLD_TERMS)
COST_SLOT_SET = _make_set7("cost_slot", COST_SLOT_TERMS)
TARGET_SLOT_SET = _make_set7("target_slot", TARGET_SLOT_TERMS)
TREE_NAMES = ("priority", "hold", "upgrade")  # a gp-1 / gp-2 individual
PSETS = (PRIORITY_SET, HOLD_SET, UPGRADE_SET)
TREE_TERMS = (PRIORITY_TERMS, HOLD_TERMS, UPGRADE_TERMS)
# gp-3 individuals have a fourth tree, remove; gp-4 individuals a fifth, place. Every function below takes 3, 4 or
# 5 trees; tree i is always ALL_TREE_NAMES[i] over ALL_PSETS[i].
ALL_TREE_NAMES = TREE_NAMES + ("remove", "place")
ALL_PSETS = PSETS + (REMOVE_SET, PLACE_SET)
ALL_TREE_TERMS = TREE_TERMS + (REMOVE_TERMS, PLACE_TERMS)
TREE_COUNTS = (3, 4, 5)

MAX_DEPTH = 6  # static limit per tree (P2-9)
INIT_MIN_DEPTH, INIT_MAX_DEPTH = 2, 4  # ramped half-and-half for random individuals (P2-9)
MUT_MIN_DEPTH, MUT_MAX_DEPTH = 0, 2  # subtrees grown by uniform mutation

# --- creator classes (module top level: workers and checkpoints must find them) ------------------------------

if not hasattr(creator, "RulesFitness"):
    # (mean trips, mean seconds), both maximised, compared lexicographically (P2-4)
    creator.create("RulesFitness", base.Fitness, weights=(1.0, 1.0))
if not hasattr(creator, "RulesIndividual"):
    creator.create("RulesIndividual", list, fitness=creator.RulesFitness)

# --- the Phase 1 rules as trees ------------------------------------------------------------------------------
# hand:      priority = -tiles_needed,                     hold = 4 - road_stock, upgrade = offer_roads
# separated: priority = -tiles_needed + 1000 is_separated, the rest as hand
# Every term is scaled by 1/64 (the divisor of tiles_needed, road_stock and offer_roads): 4/64 = 0.0625 and
# 1000/64 = 15.625 are exact, is_separated is a flag (divisor 1).

HAND_TEXT = "priority: neg(tiles_needed)\nhold: sub(0.0625, road_stock)\nupgrade: offer_roads"
SEPARATED_TEXT = ("priority: add(neg(tiles_needed), mul(15.625, is_separated))\n"
                  "hold: sub(0.0625, road_stock)\nupgrade: offer_roads")
# clean (rules.CleanHand): + 2000 is_clean (2000/64 = 31.25); as a 3-tree text it plays CleanHand only when the
# policy is given clean routes (a 4-tree text always is)
CLEAN_TEXT = ("priority: add(add(neg(tiles_needed), mul(15.625, is_separated)), mul(31.25, is_clean))\n"
              "hold: sub(0.0625, road_stock)\nupgrade: offer_roads")
NEVER_REMOVE = "-1.0"
NEVER_PLACE = "-1.0"


def with_remove(text: str, remove: str = NEVER_REMOVE) -> str:
    """A 3-tree text as a 4-tree (gp-3) text with the given remove tree (default: never remove); a 4-tree text
    is returned in canonical form, unchanged otherwise."""
    lines = [ln for ln in text.strip().splitlines() if ln.strip()]
    if len(lines) == len(TREE_NAMES):
        lines.append(f"remove: {remove}")
    return individual_text(individual_from_text("\n".join(lines)))


def with_place(text: str, place: str = NEVER_PLACE) -> str:
    """A 3- or 4-tree text as a 5-tree (gp-4) text with the given place tree (default: never place). A 3-tree
    text first goes through with_remove (it gets a never-removing remove tree); a 5-tree text is returned in
    canonical form, unchanged otherwise."""
    lines = [ln for ln in text.strip().splitlines() if ln.strip()]
    if len(lines) == len(TREE_NAMES):
        lines = [ln for ln in with_remove(text).splitlines() if ln.strip()]
    if len(lines) == len(TREE_NAMES) + 1:
        lines.append(f"place: {place}")
    return individual_text(individual_from_text("\n".join(lines)))


# --- text <-> individual -------------------------------------------------------------------------------------

_TOKEN = re.compile(r"[(),]|[^\s(),]+")
_PUNCT = ("(", ")", ",")


def _skeleton(expr: str) -> list[str]:
    """The punctuation of an expression with every name and number written 'x' (whitespace dropped).

    DEAP's from_string splits on parentheses and commas and then ignores them, so '(road_stock' or
    'neg road_stock' would parse; comparing skeletons with str(tree) rejects any text not in DEAP's form.
    """
    return [t if t in _PUNCT else "x" for t in _TOKEN.findall(expr)]


def _pset(index: int, v7: bool = False) -> gp.PrimitiveSet:
    """The primitive set of tree `index`; with v7 (a text with a planner trailer) the priority and hold trees use
    PRIORITY7_SET and HOLD7_SET (the same terminals plus gp-7's terms and the gate primitive)."""
    if v7 and index == 0:
        return PRIORITY7_SET
    if v7 and index == 1:
        return HOLD7_SET
    return ALL_PSETS[index]


def _check_tokens(expr: str, index: int, v7: bool = False, pset=None, name=None) -> None:
    """Every token is a function or terminal of this tree's set, or a finite number float() accepts.

    Run before from_string, which eval()s every unknown token: '1/0' or '10**400' would otherwise raise
    ZeroDivisionError or OverflowError, and '0x10' would be read as 16.
    """
    pset = pset or _pset(index, v7)
    eph = pset.mapping[f"const_{pset.name}"]
    for tok in _TOKEN.findall(expr):
        if tok in _PUNCT or (tok in pset.mapping and pset.mapping[tok] is not eph):
            continue
        try:
            v = float(tok)
        except ValueError:
            raise ValueError(f"bad {name or ALL_TREE_NAMES[index]} tree {expr!r}: {tok!r} is not a name of this "
                             "tree or a number") from None
        if not math.isfinite(v):
            raise ValueError(f"bad {name or ALL_TREE_NAMES[index]} tree {expr!r}: {tok!r} is not a finite number")


def _zero_dropped(expr: str) -> str:
    """A dropped input (DROPPED_TERMS) written in a tree becomes the constant 0.0, the value it always has.

    So texts from before the drop (gp-1, whose best rule reads pending_refunds) still load and play exactly as
    they did; their canonical text then shows 0.0 in that place.
    """
    return re.sub(r"[^\s(),]+", lambda m: "0.0" if m.group(0) in DROPPED_TERMS else m.group(0), expr)


def _parse_tree(expr: str, index: int, v7: bool = False, pset=None, name=None) -> gp.PrimitiveTree:
    """One tree from its expression; constants become this set's ephemerals (so mutEphemeral can tune them).

    The ephemeral node is built without calling its generator, so parsing never draws from `random`.
    ValueError for an unknown name, a non-numeric or non-finite constant, a wrong arity, an incomplete
    expression, extra nodes after a complete one, or parentheses and commas out of place.
    """
    pset = pset or _pset(index, v7)
    name = name or ALL_TREE_NAMES[index]
    expr = _zero_dropped(expr)
    _check_tokens(expr, index, v7, pset, name)
    try:
        tree = gp.PrimitiveTree.from_string(expr, pset)
    except (TypeError, SyntaxError, IndexError, ValueError, ArithmeticError) as e:
        raise ValueError(f"bad {name} tree {expr!r}: {e}") from None
    eph = pset.mapping[f"const_{pset.name}"]
    for i, node in enumerate(tree):
        if isinstance(node, gp.Primitive) or (isinstance(node.value, str) and pset.mapping.get(node.value) is node):
            continue  # a function or a terminal of this set (renamed arguments keep name ARGi; value is the name)
        const = object.__new__(eph)
        const.value = float(node.value) + 0.0  # + 0.0 turns -0.0 into 0.0: one text per value
        tree[i] = const
    # from_string accepts a prefix of a valid expression, or one followed by more nodes, silently: in prefix
    # order the open argument slots (`need`) must stay positive until the last node closes the last one
    need = 1
    for node in tree:
        if need == 0:
            raise ValueError(f"bad {name} tree {expr!r}: extra nodes after a complete expression")
        need += node.arity - 1
    if need != 0:
        raise ValueError(f"bad {name} tree {expr!r}: incomplete expression (missing arguments)")
    if _skeleton(expr) != _skeleton(str(tree)):
        raise ValueError(f"bad {name} tree {expr!r}: parentheses or commas out of place (expected {tree})")
    return tree


# --- gp-7 trailers (plan 2026-11-14 section 3.1, "Text format") ------------------------------------------------
# Two optional lines after the trees, in this order:
#   flags: clean=0 lights=0|1 roundabouts=0
#   planner: cost=<10 floats>; target=<7 floats>; theta=<float>
# A text without trailers canonicalises byte-identically to before gp-7. The planner line turns on moves=v7 (the
# evolvable planner, agent._build_routes) and the v7 priority terms; its floats are written with repr.

FLAG_NAMES = ("clean", "lights", "roundabouts", "turns", "motorways")  # gp-9: turns, motorways (written when 1)
COST_FIELDS = ("w_paid", "w_reuse", "w_step", "w_jn", "w_jl", "w_ns", "w_for", "w_car", "w_stop", "w_qstop")
TARGET_FIELDS = ("b_t", "w_con", "w_det", "w_dem", "w_over", "w_ttmpl", "n_t")
MAX_TARGET_PAIRS = 6  # M_eff = clip(floor(n_t), 0, MAX_TARGET_PAIRS)


class Flags(tuple):
    """(clean, lights, roundabouts), each 0 or 1: what the policy may do, in place of the tree-count defaults."""

    def __new__(cls, clean: int = 0, lights: int = 0, roundabouts: int = 0, turns: int = 0, motorways: int = 0):
        vals = (clean, lights, roundabouts, turns, motorways)
        if any(v not in (0, 1) or isinstance(v, bool) for v in vals):
            raise ValueError(f"flags are 0 or 1, got {vals}")
        return super().__new__(cls, vals)

    def __getnewargs__(self):  # pickle / deepcopy rebuild through __new__(cls, *args)
        return tuple(self)

    clean = property(lambda self: self[0])
    lights = property(lambda self: self[1])
    roundabouts = property(lambda self: self[2])
    turns = property(lambda self: self[3])  # gp-9: driveway turn routes
    motorways = property(lambda self: self[4])  # gp-9 stage 2: the place tree's motorway branch

    def text(self) -> str:
        # gp-9: turns and motorways are written only when 1, so every older text keeps its exact flags line (and hash)
        parts = [f"{n}={v}" for n, v in zip(FLAG_NAMES[:3], self)]
        parts += [f"{n}=1" for n, v in zip(FLAG_NAMES[3:], tuple(self)[3:]) if v]
        return "flags: " + " ".join(parts)


class Planner(tuple):
    """The evolvable planner's weights: (cost tuple, target tuple, theta). See candidates.EvoCost and
    candidates.target_pairs for their meaning."""

    def __new__(cls, cost, target, theta, cslot=None, tslot=None):
        cost = tuple(_finite(v, "cost") for v in cost)
        target = tuple(_finite(v, "target") for v in target)
        if len(cost) != len(COST_FIELDS) or len(target) != len(TARGET_FIELDS):
            raise ValueError(f"planner needs {len(COST_FIELDS)} cost and {len(TARGET_FIELDS)} target weights, "
                             f"got {len(cost)} and {len(target)}")
        # gp-7-lite (gp7-v2): optional cost-slot (per cell) and target-slot (per pair) trees, canonical text
        cslot = None if cslot is None else str(_parse_tree(cslot, 0, pset=COST_SLOT_SET, name="cost slot"))
        tslot = None if tslot is None else str(_parse_tree(tslot, 0, pset=TARGET_SLOT_SET, name="target slot"))
        return super().__new__(cls, (cost, target, _finite(theta, "theta"), cslot, tslot))

    cslot = property(lambda self: self[3])
    tslot = property(lambda self: self[4])

    def __getnewargs__(self):
        return tuple(self)

    cost = property(lambda self: self[0])
    target = property(lambda self: self[1])
    theta = property(lambda self: self[2])

    def c(self, name: str) -> float:
        return self[0][COST_FIELDS.index(name)]

    def t(self, name: str) -> float:
        return self[1][TARGET_FIELDS.index(name)]

    @property
    def m_eff(self) -> int:
        """Target-head pairs per pass: clip(floor(n_t), 0, MAX_TARGET_PAIRS)."""
        return int(min(MAX_TARGET_PAIRS, max(0, math.floor(self.t("n_t")))))

    def text(self) -> str:
        fmt = lambda vs: ",".join(repr(v) for v in vs)
        out = f"planner: cost={fmt(self.cost)}; target={fmt(self.target)}; theta={self.theta!r}"
        if self.cslot is not None:
            out += f"; cslot={self.cslot}"
        if self.tslot is not None:
            out += f"; tslot={self.tslot}"
        return out


def _finite(v, what: str) -> float:
    x = float(v)
    if not math.isfinite(x):
        raise ValueError(f"planner {what} weights must be finite, got {v!r}")
    return x + 0.0  # never -0.0: one text per value


_FLAGS_RE = re.compile(r"^flags:\s*clean=(\S+)\s+lights=(\S+)\s+roundabouts=(\S+)(?:\s+turns=(\S+))?"
                        r"(?:\s+motorways=(\S+))?$")
_PLANNER_RE = re.compile(r"^planner:\s*cost=([^;]*);\s*target=([^;]*);\s*theta=([^;\s]+)"
                         r"(?:;\s*cslot=([^;]+?))?(?:;\s*tslot=([^;]+?))?\s*$")


def _parse_flags(line: str) -> Flags:
    m = _FLAGS_RE.match(line)
    if not m or any(g not in ("0", "1") for g in m.groups() if g is not None) or "0" in (m.group(4), m.group(5)):
        raise ValueError(f"bad flags line {line!r} (expected 'flags: clean=0|1 lights=0|1 roundabouts=0|1"
                         f"[ turns=1][ motorways=1]')")
    g = m.groups()
    return Flags(int(g[0]), int(g[1]), int(g[2]), int(g[3] or 0), int(g[4] or 0))


def _floats(s: str, what: str) -> tuple[float, ...]:
    toks = [t.strip() for t in s.split(",")]
    try:
        return tuple(float(t) for t in toks)
    except ValueError:
        raise ValueError(f"bad planner {what} weights {s!r}") from None


def _parse_planner(line: str) -> Planner:
    m = _PLANNER_RE.match(line)
    if not m:
        raise ValueError(f"bad planner line {line!r} (expected 'planner: cost=...; target=...; theta=...')")
    try:
        theta = float(m.group(3))
    except ValueError:
        raise ValueError(f"bad planner theta {m.group(3)!r}") from None
    return Planner(_floats(m.group(1), "cost"), _floats(m.group(2), "target"), theta, m.group(4), m.group(5))


def _split_trailers(lines: list[str]) -> tuple[list[str], Flags | None, Planner | None]:
    """Tree lines, then the optional flags and planner trailers (in that order; anything else is a tree line)."""
    flags = planner = None
    if lines and lines[-1].startswith("planner:"):
        planner = _parse_planner(lines.pop())
    if lines and lines[-1].startswith("flags:"):
        flags = _parse_flags(lines.pop())
    for ln in lines:
        if ln.startswith(("flags:", "planner:")):
            raise ValueError(f"trailer out of order or repeated: {ln!r} (flags, then planner, after the trees)")
    return lines, flags, planner


def individual_text(ind: Sequence[gp.PrimitiveTree]) -> str:
    """Canonical text, one line per tree: 'priority: ...\\nhold: ...\\nupgrade: ...[\\nremove: ...[\\nplace: ...]]'
    (the cache key). 3 trees (gp-1, gp-2), 4 (gp-3) or 5 (gp-4); then gp-7's optional flags and planner lines."""
    if len(ind) not in TREE_COUNTS:
        raise ValueError(f"an individual has 3, 4 or 5 trees, got {len(ind)}")
    lines = [f"{name}: {tree}" for name, tree in zip(ALL_TREE_NAMES, ind)]
    flags, planner = getattr(ind, "flags", None), getattr(ind, "planner", None)
    if flags is not None:
        lines.append(flags.text())
    if planner is not None:
        lines.append(planner.text())
    return "\n".join(lines)


def individual_from_text(text: str) -> creator.RulesIndividual:
    """Inverse of individual_text (fitness invalid). Blank lines and surrounding whitespace are ignored.

    gp-7: optional `flags:` and `planner:` trailers (in that order) become the individual's `flags` and `planner`
    attributes (None when absent). A planner trailer makes the priority tree read the v7 terms (PRIORITY7_SET).
    Flags lights=1 or roundabouts=1 need a place tree (5 trees). Unknown, repeated or out-of-order trailers raise.
    """
    lines = [ln.strip() for ln in text.strip().splitlines() if ln.strip()]
    lines, flags, planner = _split_trailers(lines)
    if len(lines) not in TREE_COUNTS:
        raise ValueError(f"expected 3, 4 or 5 lines ({', '.join(ALL_TREE_NAMES)}), got {len(lines)}")
    if flags is not None and (flags.lights or flags.roundabouts) and len(lines) < 5:
        raise ValueError("flags lights=1 or roundabouts=1 need a place tree (a 5-tree text)")
    v7 = planner is not None
    trees = []
    for i, (line, name) in enumerate(zip(lines, ALL_TREE_NAMES)):
        label, sep, expr = line.partition(":")
        if not sep or label.strip() != name:
            raise ValueError(f"line {i + 1} must start with '{name}:', got {line!r}")
        trees.append(_parse_tree(expr.strip(), i, v7))
    ind = creator.RulesIndividual(trees)
    ind.flags, ind.planner = flags, planner
    return ind


def _tree_exprs(texts: str | Sequence[str]) -> tuple[str, ...]:
    """An individual text, or three, four or five bare tree expressions -> canonical expressions."""
    if isinstance(texts, str):
        ind = individual_from_text(texts)
    else:
        texts = list(texts)
        if len(texts) not in TREE_COUNTS:
            raise ValueError(f"expected 3, 4 or 5 tree expressions, got {len(texts)}")
        ind = [_parse_tree(t, i) for i, t in enumerate(texts)]
    return tuple(str(t) for t in ind)


def size(ind: Sequence[gp.PrimitiveTree]) -> int:
    """Total nodes over the trees (parsimony; len(ind) is the number of trees, 3, 4 or 5)."""
    return sum(len(t) for t in ind)


def random_individual(min_depth: int = INIT_MIN_DEPTH, max_depth: int = INIT_MAX_DEPTH,
                      trees: int = 3) -> creator.RulesIndividual:
    """`trees` (3; 4 for gp-3; 5 for gp-4) ramped half-and-half trees (P2-9), drawn from the global `random` module."""
    if trees not in TREE_COUNTS:
        raise ValueError(f"an individual has 3, 4 or 5 trees, got {trees}")
    return creator.RulesIndividual(
        gp.PrimitiveTree(gp.genHalfAndHalf(pset, min_depth, max_depth)) for pset in ALL_PSETS[:trees])


# --- the policy ----------------------------------------------------------------------------------------------

@lru_cache(maxsize=8192)
def _compile(index: int, expr: str, v7: bool = False):
    """The tree's lambda, taking the tree's terminals positionally (cached per process)."""
    return gp.compile(expr, _pset(index, v7))


def _scaled_reader(terms: tuple[str, ...]):
    pairs = tuple((t, float(SCALE[t])) for t in terms)
    return lambda f: [f[t] / d for t, d in pairs]


_READERS = tuple(_scaled_reader(terms) for terms in ALL_TREE_TERMS)
_PRIORITY7_READER = _scaled_reader(PRIORITY7_TERMS)


def _call(fn, args) -> float:
    try:
        return float(fn(*args))
    except (OverflowError, ZeroDivisionError, ValueError):
        return math.nan


def _never_positive(expr: str) -> bool:
    """True if a tree expression is a single constant <= 0 (its score can never be above 0)."""
    try:
        return float(expr) <= 0
    except ValueError:
        return False


class TreePolicy:
    """A Policy evaluating an individual's trees on scaled terminals.

    wants_globals tells agent.decide to merge the global features into every candidate and offer dict (the
    priority and upgrade trees read global terminals). coverage (default True) turns on the coverage targets
    of decision P2-6; coverage=False keeps the Phase 1 targets (HAND_TEXT then plays exactly HandRule).
    Non-finite priority and upgrade scores become -inf; a non-finite hold is returned as is (decide() never
    builds on it).

    A 3-tree text (gp-1, gp-2) has no remove tree: remove is always -1 and `removes` is False, and clean routes
    are off unless clean_routes=True, so it plays exactly as it did. A 4-tree text (gp-3) removes when its remove
    tree scores a removal candidate above 0 (a non-finite score never removes), and clean routes default to on.
    A 5-tree text (gp-4) does the same and also places a traffic light or a roundabout where its place tree
    scores a placement candidate above 0: places_lights and places_roundabouts are both True unless the place
    tree is one constant <= 0, and `place` is -1 for fewer than 5 trees (the agent never calls it then).
    """

    wants_globals = True

    def __init__(self, texts: str | Sequence[str], coverage: bool = True, name: str = "tree",
                 clean_routes: bool | None = None) -> None:
        flags = planner = None
        if isinstance(texts, str):
            ind = individual_from_text(texts)
            exprs = tuple(str(t) for t in ind)
            flags, planner = ind.flags, ind.planner
            self.text = individual_text(ind)
        else:
            exprs = _tree_exprs(texts)
            self.text = "\n".join(f"{n}: {e}" for n, e in zip(ALL_TREE_NAMES, exprs))
        self.trees = len(exprs)
        self.coverage = bool(coverage)
        self.flags, self.planner = flags, planner
        # gp-7: a planner trailer turns on the evolvable planner (agent._build_routes) and the v7 priority terms
        self.v7 = planner is not None
        self.moves = "v7" if self.v7 else "v6"
        # gp-9: driveway turn routes (agent._build_routes_v7 passes it to route_candidates)
        self.turns = bool(flags is not None and flags.turns)
        # a remove tree that is one constant <= 0 can never remove: skip the removal step (and its cost) then
        self.removes = self.trees >= 4 and not _never_positive(exprs[3])
        # gp-9: a remove tree that reads a stub term also gets the stub candidates (older remove trees never do, so
        # their games are unchanged)
        self.stub_removal = self.removes and any(t in exprs[3].replace("(", " ").replace(")", " ").replace(",", " ").split()
                                                 for t in REMOVAL_TERMS9)
        # gp-3: also offer clean routes; default on for a 4- or 5-tree text, off (plays exactly as before) for 3 trees.
        # gp-7: a flags trailer says it instead (clean=0|1).
        default_clean = bool(flags.clean) if flags is not None else self.trees >= 4
        self.clean_routes = default_clean if clean_routes is None else bool(clean_routes)
        # gp-4: a place tree that is one constant <= 0 can never place: skip the placement step then.
        # gp-7: with a flags trailer, lights and roundabouts are placed only if their flag is 1.
        can_place = self.trees == 5 and not _never_positive(exprs[4])
        if flags is not None:
            self.places_lights = can_place and bool(flags.lights)
            self.places_roundabouts = can_place and bool(flags.roundabouts)
        else:
            self.places_lights = self.places_roundabouts = can_place
        self.places_motorways = can_place and flags is not None and bool(flags.motorways)  # gp-9 stage 2
        self.name = name
        self._fns = tuple(_compile(i, e, self.v7) for i, e in enumerate(exprs))
        self._priority_reader = _PRIORITY7_READER if self.v7 else _READERS[0]

    def priority(self, f: dict[str, float]) -> float:
        x = _call(self._fns[0], self._priority_reader(f))
        return x if math.isfinite(x) else -math.inf

    def hold(self, g: dict[str, float]) -> float:
        return _call(self._fns[1], _READERS[1](g))

    def upgrade(self, f: dict[str, float]) -> float:
        x = _call(self._fns[2], _READERS[2](f))
        return x if math.isfinite(x) else -math.inf

    def remove(self, f: dict[str, float]) -> float:
        if self.trees < 4:
            return -1.0
        x = _call(self._fns[3], _READERS[3](f))
        return x if math.isfinite(x) else -math.inf

    def place(self, f: dict[str, float]) -> float:
        if self.trees < 5:
            return -1.0
        x = _call(self._fns[4], _READERS[4](f))
        return x if math.isfinite(x) else -math.inf


# --- variation -----------------------------------------------------------------------------------------------

def _invalidate(ind) -> None:
    if hasattr(ind, "fitness"):
        del ind.fitness.values


def limit_depth(child, parent) -> None:
    """Static depth limit per tree: a tree taller than MAX_DEPTH is replaced by a copy of the parent's."""
    for i, tree in enumerate(child):
        if tree.height > MAX_DEPTH:
            child[i] = gp.PrimitiveTree(parent[i])


def mate(a, b):
    """One-point crossover on one tree index, in place; fitnesses invalidated.

    The index is drawn uniformly among those where both trees have at least 2 nodes: DEAP's cxOnePoint does
    nothing when either tree is a single node (HAND_TEXT's upgrade tree is), and drawing such an index would
    only make a clone. When no index qualifies the individuals are left as they are.
    """
    eligible = [i for i in range(min(len(a), len(b))) if len(a[i]) > 1 and len(b[i]) > 1]
    if eligible:
        i = random.choice(eligible)
        old_a, old_b = gp.PrimitiveTree(a[i]), gp.PrimitiveTree(b[i])
        gp.cxOnePoint(a[i], b[i])
        for child, old in ((a, old_a), (b, old_b)):
            if child[i].height > MAX_DEPTH:
                child[i] = old
    _invalidate(a)
    _invalidate(b)
    return a, b


MUTATIONS = ("uniform", "node", "ephemeral")


def _subtree(pset, type_):
    """The subtree grown by uniform mutation (full method, depth MUT_MIN_DEPTH..MUT_MAX_DEPTH)."""
    return gp.genFull(pset, MUT_MIN_DEPTH, MUT_MAX_DEPTH, type_)


def mutate(ind):
    """One tree (drawn uniformly): uniform subtree, node replacement or ephemeral mutation (drawn uniformly).

    An ephemeral mutation on a tree without constants falls back to node replacement, and node replacement
    on a one-node tree falls back to uniform (DEAP's mutNodeReplacement never touches the root, so it does
    nothing there), so the draw is not wasted. In place; a tree over MAX_DEPTH reverts; the fitness is
    invalidated. Returns (ind,) like DEAP.
    """
    i = random.randrange(len(ind))
    pset = ALL_PSETS[i]
    old = gp.PrimitiveTree(ind[i])
    kind = random.choice(MUTATIONS)
    tree = ind[i]
    if kind == "ephemeral" and not any(isinstance(type(n), gp.MetaEphemeral) for n in tree):
        kind = "node"
    if kind == "node" and len(tree) < 2:
        kind = "uniform"
    if kind == "uniform":
        gp.mutUniform(tree, expr=_subtree, pset=pset)
    elif kind == "node":
        gp.mutNodeReplacement(tree, pset=pset)
    else:
        gp.mutEphemeral(tree, "one")
    if tree.height > MAX_DEPTH:
        ind[i] = old
    _invalidate(ind)
    return (ind,)


__all__ = [
    "DROPPED_TERMS", "CANDIDATE_TERMS", "GLOBAL_TERMS", "OFFER_TERMS", "PRIORITY_TERMS", "HOLD_TERMS",
    "UPGRADE_TERMS", "SCALE",
    "FUNCTION_NAMES", "CONST_CHOICES", "ephemeral_constant", "PRIORITY_SET", "HOLD_SET", "UPGRADE_SET",
    "PSETS", "TREE_NAMES", "ALL_PSETS", "ALL_TREE_NAMES", "ALL_TREE_TERMS", "REMOVAL_TERMS", "REMOVE_TERMS",
    "REMOVE_SET", "PLACEMENT_TERMS", "PLACE_TERMS", "PLACE_SET", "TREE_COUNTS", "CLEAN_TEXT", "NEVER_REMOVE",
    "NEVER_PLACE", "with_remove", "with_place",
    "MAX_DEPTH", "HAND_TEXT", "SEPARATED_TEXT", "individual_text",
    "individual_from_text", "random_individual", "size", "TreePolicy", "mate", "mutate", "limit_depth",
]
