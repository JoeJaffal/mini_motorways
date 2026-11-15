"""The legality mask over the flat action index (strokeq.actions), computed from a whitelisted Frame.

may_change is an exact, vectorised port of TrafficWorld.DrawMayChange (simulation/Assets/Simulation/
DrawDiagnostics.cs) for every on-axis stroke of 1..MAXLEN cells: the stroke from (x, y) in direction d of length L
is may_change[y, x, d, L-1], the same layout as the draw block of the action index. The C# helpers it uses are
re-derived from the frame's grids:

    InBounds / IsPlayable   the 50x30 grid / the frame's playable bounds (maximum exclusive)
    Blocked / Water         terrain 2 / terrain 1
    Tile / PendingRemoval   infra (Infrastructure: 0 None, 1 Road, 2 Bridge, 3 Roundabout, 4 TrafficLight) / pending
    BuildingAt              the first building, in observation order, whose footprint holds the cell (Buildings.Find)
    AccessBuildingAt        any building with the cell among its access cells (HasAccess)
    NativeJoinAt            a cell that is the driveway end of two or more distinct access cells (NativeDriveways.cs)
    RoundaboutAt            a roundabout centre or one of its N, W, S, E ring cells; CanTraverse excludes centres only
    ValidParcelLink         a link that touches a building cell must leave that cell through its access direction

CanTraverse's motorway-endpoint term and DrawRoad's rail rules are left out: StrokeQ builds no motorways
(decision 3) and the Los Angeles map has no rail lines, so neither exists in its games.

DrawMayChange stops at the first cell that proves a change, so a stroke's answer is an OR of per-step events
along its ray (each event reads only the step's two cells); the mask is a cumulative OR over 32 gathered shifts,
and the stock costs are cumulative sums of per-step costs, with no Python loop over strokes.

DrawMayChange is conservative (true means "may change"). The draw block of legal_mask (draw_mask) adds the DrawRoad
rules a random-stroke probe found missing (no bridge tile without a road cell before it on the stroke), the
water-degree and roundabout-entry rules of Connect, the stock rule, and reverse-duplicate removal.
"""
from __future__ import annotations

import numpy as np

from evolved_rules.state import DIRS
from strokeq.actions import GLOBALS, MAXLEN, N_ACTIONS, N_DRAW, OFF_GLOBAL, OFF_LIGHT, OFF_REMOVE, OFF_ROUND
from strokeq.frames import B_COLS, G_COLS, H, MAX_ENTRANCES, W, Frame

NONE, ROAD, BRIDGE, ROUNDABOUT, LIGHT = range(5)  # TrafficTypes.cs Infrastructure
WATER, BLOCKED = 1, 2  # frame terrain codes
SETTINGS = ("A", "B")  # wait settings; WAIT_30 exists only in B

_G = {name: i for i, name in enumerate(G_COLS)}
_B = {name: i for i, name in enumerate(B_COLS)}
_ACCESS_COLS = [(_B[f"e{i}_x"], _B[f"e{i}_y"], _B[f"e{i}_dir"]) for i in range(MAX_ENTRANCES)]
_POPCOUNT = np.array([bin(i).count("1") for i in range(256)], dtype=np.int8)
_RING = ((0, -1), (-1, 0), (0, 1), (1, 0))  # TrafficWorld.AddRoundabout offsets

# Gather indices of each stroke's k-th step cell (k = L = 1..MAXLEN) in a grid padded by MAXLEN on every side.
_P = MAXLEN
_HP, _WP = H + 2 * _P, W + 2 * _P
_y = np.arange(H)[:, None, None, None]
_x = np.arange(W)[None, :, None, None]
_k = np.arange(1, MAXLEN + 1)[None, None, None, :]
_dx = np.array([d[0] for d in DIRS])[None, None, :, None]
_dy = np.array([d[1] for d in DIRS])[None, None, :, None]
_END_X, _END_Y = _x + _dx * _k, _y + _dy * _k
_END_IN_GRID = (_END_X >= 0) & (_END_X < W) & (_END_Y >= 0) & (_END_Y < H)  # [H, W, 8, MAXLEN]
_END_IDX = (_P + _END_Y) * _WP + (_P + _END_X)  # into one padded grid
_RAY_IDX = np.arange(8)[None, None, :, None] * (_HP * _WP) + _END_IDX  # into 8 padded grids, one per direction
# Reverse duplicates: the stroke whose end comes before its start in (y, x) order is the one dropped.
_BACKWARD = np.array([dy < 0 or (dy == 0 and dx < 0) for dx, dy in DIRS])[None, None, :, None]
# Draw index of each stroke's reverse (0 for strokes that leave the grid; those are never legal).
_REV_D = (np.arange(8)[None, None, :, None] + 4) % 8
_REV_IDX = np.where(_END_IN_GRID, ((_END_Y * W + _END_X) * 8 + _REV_D) * MAXLEN + _k - 1, 0)
del _y, _x, _k, _dx, _dy, _END_X, _END_Y, _REV_D


def _at(g: np.ndarray, ox: int, oy: int, fill) -> np.ndarray:
    """out[y, x] = g[y + oy, x + ox]; fill where that cell is off the grid."""
    out = np.full_like(g, fill)
    if abs(ox) < W and abs(oy) < H:
        out[max(0, -oy):H - max(0, oy), max(0, -ox):W - max(0, ox)] = \
            g[max(0, oy):H - max(0, -oy), max(0, ox):W - max(0, -ox)]
    return out


def _rays(per_dir: np.ndarray, fill) -> np.ndarray:
    """per_dir [8, H, W] (a value per step-arrival cell, per direction) -> [H, W, 8, MAXLEN]: the value at each
    stroke's L-th cell."""
    padded = np.full((8, _HP, _WP), fill, dtype=per_dir.dtype)
    padded[:, _P:_P + H, _P:_P + W] = per_dir
    return np.take(padded.ravel(), _RAY_IDX)


def _at_end(grid: np.ndarray, fill) -> np.ndarray:
    """grid [H, W] -> [H, W, 8, MAXLEN]: the value at each stroke's end cell."""
    padded = np.full((_HP, _WP), fill, dtype=grid.dtype)
    padded[_P:_P + H, _P:_P + W] = grid
    return np.take(padded.ravel(), _END_IDX)


class _Map:
    """The C# helper predicates of one frame, as [H, W] grids."""

    def __init__(self, frame: Frame):
        g = frame.glob
        self.infra = frame.infra
        self.conn = frame.conn.astype(np.int32)
        self.pending = frame.pending != 0
        self.water = frame.terrain == WATER
        self.blocked = frame.terrain == BLOCKED
        x0, y0, x1, y1 = (int(g[_G[k]]) for k in ("x_min", "y_min", "x_max", "y_max"))
        self.playable = np.zeros((H, W), dtype=bool)
        self.playable[max(0, y0):max(0, y1), max(0, x0):max(0, x1)] = True

        b = frame.buildings
        owner = np.full((H, W), -1, dtype=np.int32)  # BuildingAt: the first building whose footprint holds the cell
        for i in range(len(b) - 1, -1, -1):
            x, y, w, h = (int(b[i, _B[k]]) for k in ("x", "y", "w", "h"))
            owner[max(0, y):max(0, y + h), max(0, x):max(0, x + w)] = i
        self.in_building = owner >= 0
        self.house = self.in_building & (b[owner, _B["is_house"]] != 0 if len(b) else False)
        # A house's driveway direction (AccessDirection of its only access, its own cell).
        self.driveway = np.where(self.house, b[owner, _B["driveway_dir"]] if len(b) else -1, -1).astype(np.int32)
        self.access = np.zeros((H, W), dtype=bool)  # AccessBuildingAt(c) != null
        self.access_dir = np.full((H, W), -1, dtype=np.int32)  # of BuildingAt(c), when c is one of its accesses
        join_ends = np.zeros((H, W), dtype=np.int32)
        seen = set()
        for i, row in enumerate(b):
            for cx, cy, cd in _ACCESS_COLS:
                if row[cx] < 0:
                    break  # unused slots are -1
                x, y, d = int(row[cx]), int(row[cy]), int(row[cd])
                self.access[y, x] = True
                if owner[y, x] == i:
                    self.access_dir[y, x] = d
                if (x, y) not in seen:  # NativeJoinAt counts each access cell once (the first building's)
                    seen.add((x, y))
                    ex, ey = x + DIRS[d][0], y + DIRS[d][1]
                    if 0 <= ex < W and 0 <= ey < H:
                        join_ends[ey, ex] += 1
        native_join = join_ends >= 2

        self.round_centre = np.zeros((H, W), dtype=bool)
        self.round_any = np.zeros((H, W), dtype=bool)  # RoundaboutAt(c) != null
        self.ring_id = np.full((H, W), -1, dtype=np.int32)  # ring cells: their roundabout; offset from its centre
        self.ring_ox = np.zeros((H, W), dtype=np.int32)
        self.ring_oy = np.zeros((H, W), dtype=np.int32)
        for r, (cx, cy, _) in enumerate(frame.roundabouts.astype(int)):
            self.round_centre[cy, cx] = self.round_any[cy, cx] = True
            for ox, oy in _RING:
                if 0 <= cx + ox < W and 0 <= cy + oy < H:
                    self.round_any[cy + oy, cx + ox] = True
                    self.ring_id[cy + oy, cx + ox], self.ring_ox[cy + oy, cx + ox] = r, ox
                    self.ring_oy[cy + oy, cx + ox] = oy
        self.degree = _POPCOUNT[self.conn & 255]

        tile = self.infra != NONE
        self.can_traverse = (~self.blocked & (self.access | native_join | (tile & ~self.pending))
                             & ~self.round_centre)
        # DrawMayChange's "a new tile would be built here" (water included: that is a bridge tile).
        self.buildable = (self.playable & ~self.blocked & ~self.in_building & ~self.pending & ~self.round_any
                          & ~tile)


def _bit(conn: np.ndarray, d: int) -> np.ndarray:
    """Whether each cell has the link bit of direction d."""
    return (conn >> d) & 1 != 0


def _strokes(m: _Map, strict: bool) -> np.ndarray:
    """DrawMayChange of every stroke; with strict, also DrawRoad's water and roundabout rules (see draw_mask)."""
    ct, conn = m.can_traverse, m.conn
    new_tile = ~ct & m.buildable  # a step onto this cell builds a tile (water: a bridge tile)
    # A stroke's first cell has no previous cell, and DrawRoad builds no bridge without one.
    first = new_tile & ~m.water if strict else new_tile
    events = np.empty((8, H, W), dtype=bool)  # per direction: the event of the step that arrives at the cell
    house_true = np.empty((8, H, W), dtype=bool)
    house_false = np.empty((8, H, W), dtype=bool)
    out_clear = m.playable & ~m.blocked & ~m.water & ~m.in_building & ~m.pending & ~m.round_centre
    for d, (dx, dy) in enumerate(DIRS):
        back = (d + 4) % 8
        # Step a -> c with a = c - DIRS[d]: c traversable, a traversable (it is `previous`), no link yet, valid
        # parcel link, and for a diagonal no link across the other diagonal of the 2x2 square.
        link = ct & _at(ct, -dx, -dy, False) & ~_bit(_at(conn, -dx, -dy, 0), d)
        link &= ~_at(m.in_building, -dx, -dy, False) | (_at(m.access_dir, -dx, -dy, -1) == d)
        link &= ~m.in_building | (m.access_dir == back)
        if d % 2:
            link &= ~_bit(_at(conn, -dx, 0, 0), DIRS.index((dx, -dy)))
        step = new_tile
        if strict:
            # The first change of a stroke happens on an untouched map, so its rules read only the step's cells.
            # WaterLinkViolation: a water road tile holds at most two links, and no link starts from a water tile
            # without one (erased-but-used links are not visible and are not counted).
            water_a, degree_a = _at(m.water, -dx, -dy, False), _at(m.degree, -dx, -dy, 0)
            water_ok = ~(water_a & (degree_a != 1)) & ~(m.water & (m.degree > 1))
            # A bridge tile needs a previous cell that is a road (the stroke's earlier cells built nothing).
            step = new_tile & (~m.water | (_at(ct, -dx, -dy, False) & water_ok))
            # RoundaboutAllowsConnection both ways: a link from a ring cell to a cell outside its ring points away
            # from the centre (or along the ring).
            id_a = _at(m.ring_id, -dx, -dy, -1)
            out_a = _at(m.ring_ox, -dx, -dy, 0) * dx + _at(m.ring_oy, -dx, -dy, 0) * dy >= 0
            out_c = m.ring_ox * -dx + m.ring_oy * -dy >= 0
            same_ring = m.ring_id == id_a
            link &= water_ok & ((id_a < 0) | same_ring | out_a) & ((m.ring_id < 0) | same_ring | out_c)
        events[d] = step | link
        # House start: the driveway branch, decided by the cell outside the house in direction d.
        clear = _at(out_clear, dx, dy, False)
        a, b = _bit(conn, d), _bit(_at(conn, dx, dy, 0), back)
        hit = np.where(_at(ct, dx, dy, False), ~a | ~b, a | b)
        house_true[d] = m.house & clear & ((m.driveway != d) | hit)
        house_false[d] = m.house & ~clear
    along = np.logical_or.accumulate(_rays(events, False), axis=-1) | first[:, :, None, None]
    house_true = house_true.transpose(1, 2, 0)[:, :, :, None]
    house_false = house_false.transpose(1, 2, 0)[:, :, :, None]
    return _END_IN_GRID & (house_true | (~house_false & along))


def may_change(frame: Frame) -> np.ndarray:
    """[H, W, 8, MAXLEN] bool: TrafficWorld.DrawMayChange(from=(x, y), to=end) of every on-axis stroke."""
    return _strokes(_Map(frame), strict=False)


def _draw_cost(m: _Map, kinds: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    building = kinds != 0
    rcell = m.infra == ROUNDABOUT
    paid = np.empty((8, H, W), dtype=np.int16)
    new_crossing = np.empty((8, H, W), dtype=np.int16)
    for d, (dx, dy) in enumerate(DIRS):
        # candidates.paid_link(a, c): no live link (the bit, neither end pending), no building end, not ring-to-ring.
        linked = _bit(_at(m.conn, -dx, -dy, 0), d) & ~_at(m.pending, -dx, -dy, True) & ~m.pending
        paid[d] = (~linked & ~_at(building, -dx, -dy, False) & ~building
                   & ~(_at(rcell, -dx, -dy, False) & rcell))
        # candidates._new_crossing(a, c): onto unbuilt water from land.
        new_crossing[d] = m.water & ~_at(m.water, -dx, -dy, False) & (m.infra == NONE)
    return (np.cumsum(_rays(paid, 0), axis=-1, dtype=np.int16),
            np.cumsum(_rays(new_crossing, 0), axis=-1, dtype=np.int16))


def draw_cost(frame: Frame) -> tuple[np.ndarray, np.ndarray]:
    """(roads, bridges), each [H, W, 8, MAXLEN] int16: candidates.road_cost and candidates.crossings of each
    stroke's cells (cumulative along its ray). Values for strokes that leave the grid are meaningless."""
    return _draw_cost(_Map(frame), frame.kinds)


def _unreduced(m: _Map, frame: Frame) -> tuple[np.ndarray, np.ndarray]:
    """(legal, dropped): draw_mask before reverse-duplicate removal, and the strokes that removal drops."""
    roads, bridges = _draw_cost(m, frame.kinds)
    inv = frame.glob[_G["inv0"]:_G["inv0"] + 2]
    legal = _strokes(m, strict=True) & (roads <= inv[0]) & (bridges <= inv[1])
    dropped = (legal & _BACKWARD & ~m.house[:, :, None, None] & ~_at_end(m.house, False)
               & np.take(legal.ravel(), _REV_IDX))
    return legal, dropped


def _draw_mask(m: _Map, frame: Frame) -> np.ndarray:
    legal, dropped = _unreduced(m, frame)
    return legal & ~dropped


def draw_mask(frame: Frame) -> np.ndarray:
    """[H, W, 8, MAXLEN] bool: the draw block of the mask, ignoring offers.

    A stroke is legal when may_change holds under DrawRoad's stricter rules for its first change (a bridge tile
    needs a road cell before it on the stroke, so none on the first cell; WaterLinkViolation; RoundaboutAllows-
    Connection), its candidates.road_cost and crossings fit the road and bridge stock (inventory[0], [1]), and
    it is not a reverse duplicate: of a stroke and its reverse (the same cells), both legal, the one starting at
    the smaller (y, x) is kept, and both are kept when either end is a house cell (a stroke out of a house turns
    its driveway)."""
    return _draw_mask(_Map(frame), frame)


def reverse_duplicates(frame: Frame) -> np.ndarray:
    """[H, W, 8, MAXLEN] bool: the strokes draw_mask drops by reverse-duplicate removal alone. Each passes every
    other rule of draw_mask (the strict rules in its own direction and the stock), is drawn backward, has no
    house end, and its reverse is in draw_mask. A stroke the strict rules reject in its own direction is never
    one of them, even when its reverse is legal."""
    return _unreduced(_Map(frame), frame)[1]


def legal_mask(frame: Frame, setting: str = "B") -> np.ndarray:
    """[N_ACTIONS] bool. With an offer pending only UPGRADE_i of the existing offers. Otherwise draw_mask; a light
    on an ordinary road tile with 3+ links; a roundabout whose centre and ring pass TrafficWorld.Build and
    AddRoundabout; remove on a road or bridge tile; WAIT_1/3/10 always, WAIT_30 in setting B only.
    Point tools also need their stock (lights inventory[3], roundabouts inventory[4]) and, as Build requires, a
    playable, unblocked, non-building cell that is not pending removal."""
    if setting not in SETTINGS:
        raise ValueError(f"wait setting {setting!r} is not one of {SETTINGS}")
    g = frame.glob
    mask = np.zeros(N_ACTIONS, dtype=bool)
    offers = int(g[_G["n_offers"]])
    if offers:
        mask[[OFF_GLOBAL + GLOBALS.index(f"UPGRADE_{i}") for i in range(offers)]] = True
        return mask
    m = _Map(frame)
    inv = g[_G["inv0"]:_G["inv0"] + 6]
    mask[:N_DRAW] = _draw_mask(m, frame).ravel()

    point = m.playable & ~m.blocked & ~m.in_building & ~m.pending
    if inv[3] > 0:
        mask[OFF_LIGHT:OFF_ROUND] = (point & (m.infra == ROAD) & (m.degree >= 3)).ravel()
    if inv[4] > 0:
        clear = ~m.water & ~m.blocked & ~m.in_building & ~m.round_any & ~m.pending & (m.infra != LIGHT)
        ring = point & clear
        for ox, oy in _RING:
            ring &= _at(clear, ox, oy, False)
        mask[OFF_ROUND:OFF_REMOVE] = ring.ravel()
    mask[OFF_REMOVE:OFF_GLOBAL] = (point & ((m.infra == ROAD) | (m.infra == BRIDGE))).ravel()

    for name in ("WAIT_1", "WAIT_3", "WAIT_10") + (("WAIT_30",) if setting == "B" else ()):
        mask[OFF_GLOBAL + GLOBALS.index(name)] = True
    return mask
