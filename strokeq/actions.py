"""The flat action index: 388,506 actions, and conversion to and from GameSession requests.

Layout (every later StrokeQ stage depends on it; change it only with a STROKEQ_VERSION bump):

    [0, N_DRAW)                draw: ((y*W + x)*8 + d)*MAXLEN + (L-1), from cell (x, y) in direction d
                               (evolved_rules.state.DIRS) for L = 1..MAXLEN cells; the end cell is
                               (x + DIRS[d][0]*L, y + DIRS[d][1]*L)
    [OFF_LIGHT, +W*H)          build TrafficLight at y*W + x
    [OFF_ROUND, +W*H)          build Roundabout at y*W + x
    [OFF_REMOVE, +W*H)         build Remove at y*W + x
    [OFF_GLOBAL, +len(GLOBALS)) GLOBALS: upgrade choice 0/1, then waits of 1, 3, 10 and 30 steps

Each index decodes to one canonical Action (fields a kind does not use are 0), and encode refuses anything else,
so actions and indices are in one-to-one correspondence. Indices may name strokes that leave the grid; the
legality mask removes those. There is no motorway kind (decision 3); one would be added behind a flag.
"""
from __future__ import annotations

import operator
from dataclasses import dataclass, fields

from evolved_rules.state import DIRS

W, H = 50, 30
MAXLEN = 32
N_DRAW = W * H * 8 * MAXLEN
OFF_LIGHT = N_DRAW
OFF_ROUND = OFF_LIGHT + W * H
OFF_REMOVE = OFF_ROUND + W * H
OFF_GLOBAL = OFF_REMOVE + W * H
GLOBALS = ("UPGRADE_0", "UPGRADE_1", "WAIT_1", "WAIT_3", "WAIT_10", "WAIT_30")
N_ACTIONS = OFF_GLOBAL + len(GLOBALS)
WAIT_STEPS = {"WAIT_1": 1, "WAIT_3": 3, "WAIT_10": 10, "WAIT_30": 30}

# Point kinds: action kind, index offset, GameSession build tool.
_POINTS = (("light", OFF_LIGHT, "TrafficLight"), ("round", OFF_ROUND, "Roundabout"), ("remove", OFF_REMOVE, "Remove"))
_POINT_OFFSET = {kind: off for kind, off, _ in _POINTS}
_POINT_TOOL = {kind: tool for kind, _, tool in _POINTS}
_TOOL_KIND = {tool: kind for kind, _, tool in _POINTS}


@dataclass(frozen=True)
class Action:
    """One decoded action. kind is draw, light, round, remove, upgrade or wait; unused fields stay 0.

    draw uses x, y, d, length; light/round/remove use x, y; upgrade uses choice; wait uses wait_k (steps).
    Integer fields are stored as plain ints (numpy/torch integers are converted, so requests stay JSON-serialisable);
    a non-integer such as 3.0 raises TypeError.
    """
    kind: str
    x: int = 0
    y: int = 0
    d: int = 0
    length: int = 0
    choice: int = 0
    wait_k: int = 0

    def __post_init__(self):
        for f in fields(self)[1:]:
            object.__setattr__(self, f.name, operator.index(getattr(self, f.name)))

    def end_cell(self) -> tuple[int, int]:
        """The last cell of a draw stroke."""
        dx, dy = DIRS[self.d]
        return self.x + dx * self.length, self.y + dy * self.length


def decode(i: int) -> Action:
    """The canonical Action of flat index i (any integer type, e.g. a numpy or torch argmax; TypeError otherwise)."""
    i = operator.index(i)
    if not 0 <= i < N_ACTIONS:
        raise ValueError(f"action index {i} outside [0, {N_ACTIONS})")
    if i < N_DRAW:
        rest, l1 = divmod(i, MAXLEN)
        cell, d = divmod(rest, 8)
        y, x = divmod(cell, W)
        return Action("draw", x=x, y=y, d=d, length=l1 + 1)
    if i < OFF_GLOBAL:
        k, cell = divmod(i - OFF_LIGHT, W * H)
        y, x = divmod(cell, W)
        return Action(_POINTS[k][0], x=x, y=y)
    name = GLOBALS[i - OFF_GLOBAL]
    if name.startswith("UPGRADE_"):
        return Action("upgrade", choice=int(name.removeprefix("UPGRADE_")))
    return Action("wait", wait_k=WAIT_STEPS[name])


def encode(a: Action) -> int:
    """The flat index of a canonical Action; ValueError for out-of-range fields, unused fields set, or unknown kinds."""
    if a.kind == "draw":
        i = ((a.y * W + a.x) * 8 + a.d) * MAXLEN + (a.length - 1)
    elif a.kind in _POINT_OFFSET:
        i = _POINT_OFFSET[a.kind] + a.y * W + a.x
    elif a.kind == "upgrade":
        i = OFF_GLOBAL + GLOBALS.index("UPGRADE_0") + a.choice
    elif a.kind == "wait":
        name = f"WAIT_{a.wait_k}"
        if name not in WAIT_STEPS:
            raise ValueError(f"wait of {a.wait_k} steps is not one of {sorted(WAIT_STEPS.values())}")
        i = OFF_GLOBAL + GLOBALS.index(name)
    else:
        raise ValueError(f"unknown action kind {a.kind!r}")
    # An out-of-range field lands on another action's index (or off the table): decode tells them apart.
    if not 0 <= i < N_ACTIONS or decode(i) != a:
        raise ValueError(f"not a canonical in-range action: {a!r}")
    return i


def _stroke(req: dict) -> tuple[int, int, int, int]:
    """(x, y, d, length) of a straight draw request; ValueError if it is zero-length or off the 8 axes."""
    x, y = int(req["x"]), int(req["y"])
    dx, dy = int(req["toX"]) - x, int(req["toY"]) - y
    length = max(abs(dx), abs(dy))
    if length == 0:
        raise ValueError(f"zero-length draw: {req!r}")
    if dx and dy and abs(dx) != abs(dy):
        raise ValueError(f"draw is not along one of the 8 directions: {req!r}")
    step = ((dx > 0) - (dx < 0), (dy > 0) - (dy < 0))
    return x, y, DIRS.index(step), length


def _draw_request(x: int, y: int, to_x: int, to_y: int) -> dict:
    return {"command": "draw", "x": x, "y": y, "toX": to_x, "toY": to_y}


def from_request(req: dict) -> Action:
    """The Action of a draw, build Remove/TrafficLight/Roundabout or upgrade request.

    ValueError for any other request, for zero-length or off-axis draws, for draws longer than MAXLEN (split them
    first with split_long), and for anything outside the index (start cell off the grid, upgrade choice not 0/1).
    """
    command = req.get("command")
    if command == "draw":
        x, y, d, length = _stroke(req)
        if length > MAXLEN:
            raise ValueError(f"draw of {length} cells is longer than MAXLEN={MAXLEN}; split_long it: {req!r}")
        a = Action("draw", x=x, y=y, d=d, length=length)
    elif command == "build" and req.get("tool") in _TOOL_KIND:
        a = Action(_TOOL_KIND[req["tool"]], x=int(req["x"]), y=int(req["y"]))
    elif command == "upgrade":
        a = Action("upgrade", choice=int(req["choice"]))
    else:
        raise ValueError(f"not a draw, build Remove/TrafficLight/Roundabout or upgrade request: {req!r}")
    encode(a)  # raises for actions outside the index
    return a


def split_long(req: dict) -> list[dict]:
    """A straight draw request as collinear draw requests of at most MAXLEN cells each, in stroke order."""
    x, y, d, length = _stroke(req)
    dx, dy = DIRS[d]
    pieces = []
    for start in range(0, length, MAXLEN):
        n = min(MAXLEN, length - start)
        sx, sy = x + dx * start, y + dy * start
        pieces.append(_draw_request(sx, sy, sx + dx * n, sy + dy * n))
    return pieces


def to_request(a: Action) -> dict | None:
    """The GameSession.command request for a; None for waits (GameSession.wait)."""
    encode(a)  # refuses non-canonical actions
    if a.kind == "draw":
        return _draw_request(a.x, a.y, *a.end_cell())
    if a.kind in _POINT_TOOL:
        return {"command": "build", "tool": _POINT_TOOL[a.kind], "x": a.x, "y": a.y}
    if a.kind == "upgrade":
        return {"command": "upgrade", "choice": a.choice}
    return None
