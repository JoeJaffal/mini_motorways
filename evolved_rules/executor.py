"""Execute a route candidate on a GameSession, one draw stroke at a time."""
from __future__ import annotations

from .candidates import RouteCandidate, Stroke, _building, crossings, road_cost
from .placement import PlacementCandidate
from .session import GameSession
from .state import DIRS, Cell, CityState, _in_grid


def stroke_cells(s: Stroke) -> list[Cell]:
    """The cells a draw covers, endpoints included: the host's TrafficWorld.RasterLine (an exact
    8-direction run for the straight strokes the candidates produce)."""
    n = max(abs(s.to_x - s.x), abs(s.to_y - s.y))
    if n == 0:
        return [(s.x, s.y)]
    return [(round(s.x + (s.to_x - s.x) * i / n), round(s.y + (s.to_y - s.y) * i / n)) for i in range(n + 1)]


def _linked(state: CityState, a: Cell, b: Cell) -> bool:
    """True if the road graph has the link a -> b: conn[a] has the bit of the direction a -> b."""
    if not (_in_grid(a) and _in_grid(b)):
        return False
    delta = (b[0] - a[0], b[1] - a[1])
    return delta in DIRS and bool(int(state.conn[a[1], a[0]]) & (1 << DIRS.index(delta)))


def _new_tiles(state: CityState, cells: list[Cell]) -> int:
    """Road stock the stroke spends (gp-6, simulator f34: one road per new paid link, candidates.road_cost; the
    name is kept from the per-tile model of the older simulators)."""
    return road_cost(state, cells)


def _new_spans(state: CityState, cells: list[Cell]) -> int:
    """Bridges the stroke needs (gp-6, f34: each step from land onto unbuilt water, candidates.crossings)."""
    return crossings(state, cells)


def execute_route(session: GameSession, cand: RouteCandidate) -> bool:
    """Send cand.strokes in order; True if the candidate's house ends up connected to a same-colour shop.

    Stops early (never retries; the next decision re-plans) when the game is over, when the road or bridge
    stock cannot pay for the next stroke, when a stroke leaves any of its steps unlinked, or (gp-9) when a
    building has spawned on the next stroke's cells since the route started (the host would reject the draw:
    "Building parcel; use its driveway"). Buildings already there at the start are not checked (planner paths never
    cross one; a stroke's first cell may be the route's own house).
    """
    start = session.state
    for stroke in cand.strokes:
        if session.done:
            break
        cells = stroke_cells(stroke)
        state = session.state
        bridge_stock = state.inventory[1] if len(state.inventory) > 1 else 0
        if _new_tiles(state, cells) > state.inventory[0] or _new_spans(state, cells) > bridge_stock:
            break
        if any(_building(state, c) and not _building(start, c) for c in cells[1:]):
            if getattr(session, "memory", None) is not None:
                session.memory.race_stops += 1  # gp-9 game record
            break  # gp-9: the parcel race
        _, state = session.command(stroke.request())
        if not all(_linked(state, a, b) for a, b in zip(cells, cells[1:])):
            break
    house = next(b for b in session.state.buildings if b.id == cand.house_id)
    return session.state.house_connected(house)


def remove_tile(session: GameSession, cell: Cell) -> bool:
    """Remove one road tile (build with tool "Remove", one command + 20 ticks). Returns whether it was accepted.

    The tile is released and refunded at once if no car is committed to it; otherwise it is closed to new
    routes and released when those cars are home (PLAN.md section 3.4).
    """
    accepted, _ = session.command({"command": "build", "tool": "Remove", "x": cell[0], "y": cell[1]})
    return accepted


def place_item(session: GameSession, pc: PlacementCandidate) -> bool:
    """Build a traffic light or a roundabout (build with tool pc.tool at pc.cell; one command + 20 ticks).
    Returns whether it was accepted. A light is placed on its own road tile, a roundabout on its centre."""
    accepted, _ = session.command({"command": "build", "tool": pc.tool, "x": pc.cell[0], "y": pc.cell[1]})
    return accepted


def take_offer(session: GameSession, choice: int) -> bool:
    """Choose upgrade offer `choice` (one command + 20 ticks). Returns whether the host accepted it."""
    accepted, _ = session.command({"command": "upgrade", "choice": choice})
    return accepted
