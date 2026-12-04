"""gp-9 stage 2 (plan 2026-11-28-gp9-stage2-plan.md, Task 8): motorway candidates and their features.

One candidate shape: for an unserved house, end A on the house's side (its driveway cell when linked, else the first
side SetHouseDriveway accepts) and end B on a plain road cell of a same-colour shop's network, the nearest one to A
at least 2 tiles away. Executed as `draw house -> A` (skipped when already linked to A) then `motorway A -> B`: the
draw links house and A first, so the ramp the host then picks for A avoids that link. Only while motorway stock > 0.
"""
from __future__ import annotations

from dataclasses import dataclass

from .candidates import _building, _is_ring, _linked, _water, route_candidates, unserved_targets
from .state import DIRS, Cell, CityState, _in_grid

MOTORWAY_TARGETS = 3  # unserved targets (in unserved_targets order) that get a motorway candidate per check
NO_ROUTE_TILES = 64  # mw_tiles_saved when the house has no road route at all (gp.TILES)


@dataclass(frozen=True)
class MotorwayCandidate:
    house_id: int
    a: Cell  # the end on the house's side
    b: Cell  # the end on the shop's network
    draw: bool  # the house still needs its draw onto A
    tiles_saved: int  # road stock of the house's cheapest road route (NO_ROUTE_TILES without one)
    bridges_saved: int  # bridges of that route
    dist: int  # Chebyshev distance A-B


def _end_ok(state: CityState, c: Cell) -> bool:
    """CreateMotorway's end rules: in the city, not water, blocked, a building, a roundabout cell, a light, pending
    or another motorway's end; clear land or plain road."""
    if not _in_grid(c) or not state.playable(c):
        return False
    x, y = c
    return (int(state.terrain[y, x]) == 0 and int(state.kinds[y, x]) == 0 and int(state.pending[y, x]) == 0
            and int(state.infra[y, x]) in (0, 1) and not _is_ring(state, c)
            and c not in state.motorway_ends(retired=True))


def _free_side(state: CityState, c: Cell) -> bool:
    """The end tile keeps a free direction for its ramp (ChooseRampDirections): fewer than 8 links."""
    return bin(int(state.conn[c[1], c[0]])).count("1") < 8


def _side(state: CityState, house) -> tuple[Cell, bool] | None:
    """End A for `house` and whether a draw house -> A is still needed.

    A linked house uses its driveway cell. An unlinked one tries its native driveway side first (review I4: no
    needless turn), then the other orthogonal sides in DIRS order, never a diagonal (review I1: a diagonal draw can
    be accepted without linking, across an existing opposite diagonal)."""
    if int(state.conn[house.cell[1], house.cell[0]]) != 0:
        a = house.outside[0]
        return (a, not _linked(state, house.cell, a)) if _end_ok(state, a) and _free_side(state, a) else None
    sides = [house.outside[0]] + [(house.cell[0] + dx, house.cell[1] + dy) for dx, dy in DIRS if dx == 0 or dy == 0]
    for a in sides:  # SetHouseDriveway's rules are a subset of _end_ok's
        if (abs(a[0] - house.cell[0]) + abs(a[1] - house.cell[1]) == 1 and _end_ok(state, a)
                and int(state.infra[a[1], a[0]]) == 0 and not _water(state, a)):
            return a, True
    return None


def _sign_dir(a: Cell, b: Cell) -> int:
    """TrafficWorld.Direction: the DIRS index of (sign dx, sign dy)."""
    return DIRS.index(((b[0] > a[0]) - (b[0] < a[0]), (b[1] > a[1]) - (b[1] < a[1])))


def _no_u_turn(state: CityState, house_cell: Cell, a: Cell, b: Cell) -> bool:
    """Review I2: FindRoute drops a reversal at a cell with RoadDegree > 1, and the motorway counts. The motorway
    step A -> B heads _sign_dir(A, B): it must not reverse the house -> A heading, and B needs a live link that does
    not reverse it either (the return trip mirrors both checks)."""
    d = _sign_dir(a, b)
    if d == (_sign_dir(house_cell, a) + 4) % 8:
        return False
    back = (d + 4) % 8
    return any(_linked(state, b, (b[0] + dx, b[1] + dy)) and i != back for i, (dx, dy) in enumerate(DIRS))


def _far_end(state: CityState, house_cell: Cell, a: Cell, shops) -> Cell | None:
    """The plain road cell nearest to A (Chebyshev, then (y, x)) on a target shop's network, >= 2 tiles from A, not a
    doorstep and with a free side for its ramp (fewer than 8 links)."""
    steps = {o for s in state.shops() for o in s.outside}
    best = None
    for s in shops:
        for acc in s.access:
            for c in state.component(acc):
                x, y = c
                if int(state.infra[y, x]) != 1 or c in steps or _building(state, c) or not _end_ok(state, c):
                    continue
                if not _free_side(state, c):
                    continue
                d = max(abs(c[0] - a[0]), abs(c[1] - a[1]))
                if d < 2 or not _no_u_turn(state, house_cell, a, c):
                    continue
                key = (d, y, x)
                if best is None or key < best[0]:
                    best = (key, c)
    return best[1] if best else None


def motorway_candidates(state: CityState) -> list[MotorwayCandidate]:
    if len(state.inventory) <= 2 or state.inventory[2] <= 0:
        return []
    out = []
    for house, shops in unserved_targets(state)[:MOTORWAY_TARGETS]:
        side = _side(state, house)
        if side is None:
            continue
        a, draw = side
        b = _far_end(state, house.cell, a, [s for s in shops if s.color == house.color])
        if b is None:
            continue
        routes = route_candidates(state, house, shops)
        best = min(routes, key=lambda r: (r.tiles_needed, r.bridges_needed), default=None)
        out.append(MotorwayCandidate(house_id=house.id, a=a, b=b, draw=draw,
                                     tiles_saved=best.tiles_needed if best else NO_ROUTE_TILES,
                                     bridges_saved=best.bridges_needed if best else 0,
                                     dist=max(abs(a[0] - b[0]), abs(a[1] - b[1]))))
    return out


def motorway_features(state: CityState, mc: MotorwayCandidate) -> dict[str, float]:
    """The place tree's motorway inputs (gp.MOTORWAY_TERMS); every placement term is 0 for a motorway."""
    return {"pl_is_motorway": 1.0, "mw_tiles_saved": float(mc.tiles_saved), "mw_bridges_saved": float(mc.bridges_saved),
            "mw_dist": float(mc.dist), "mw_stock": float(state.inventory[2])}


def motorway_requests(state: CityState, mc: MotorwayCandidate) -> list[dict]:
    """The commands of a motorway candidate, in order."""
    house = next(b for b in state.buildings if b.id == mc.house_id)
    out = []
    if mc.draw:
        out.append({"command": "draw", "x": house.cell[0], "y": house.cell[1], "toX": mc.a[0], "toY": mc.a[1]})
    out.append({"command": "motorway", "x": mc.a[0], "y": mc.a[1], "toX": mc.b[0], "toY": mc.b[1]})
    return out
