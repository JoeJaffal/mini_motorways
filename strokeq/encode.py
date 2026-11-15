"""The encoder: a whitelisted Frame plus the previous-action context -> (planes [C, 30, 50] float16, globals [G]
float32), the network's input (research report section 3.1).

Planes, in CHANNELS order (grids are row-major [y, x]; every plane but `playable` is zero outside the playable
bounds, which the report bars as input):

    terrain_*          one-hot of the frame terrain code (land, water, blocked)
    playable           the playable bounds (maximum exclusive)
    infra_*            one-hot of the infrastructure tile (none, road, bridge, roundabout, light)
    link_0..7          the 8 link bits (direction d = evolved_rules.state.DIRS[d])
    pending            pending removal
    kind_house/shop    building kind
    color_0..7         relative colour slot of a building cell (color_slots)
    driveway_0..7      a house cell's driveway direction
    entrance_0..7      a shop entrance cell's entrance direction
    shop_*             painted on each shop footprint: demand/20, capacity, demand/capacity, overcrowded_for/50,
                       parking used/total, 60-s mean demand/20 (a zero capacity or parking total gives 0)
    veh_*              per cell over vehicles on the road (stages other than Home and Parking), at cell
                       (floor x, floor y): count, mean speed, max waiting, count with speed < 0.02 (the simulator's
                       waiting threshold, TrafficControl.cs)
    light, roundabout  signal cells; roundabout centre and ring cells
    prev_end           the end cell of the last draw (PrevAction.end_cell)
    tool_*             the last tool as constant planes, one-hot over draw, point, upgrade, wait ("none" = zeros)
    in_burst           the last decision was a command (constant plane)
    flood_0..7         per colour slot: road tiles linked, over existing link bits only, to an entrance of a
                       same-colour shop; all zeros when flood=False

Globals, in GLOBALS_IN order: time/3600, day/7, week, the demand ramp max(1, 1 + 0.013 (day - 35)), the 6
inventory counts, per offer slot a one-hot of its type (6 material types) and its amount (zeros for an empty slot),
n_offers, trips/1000, trips in the last 60 s/50, number of shops, worst margin (50 - max shop overcrowded_for)/50
(1 with no shops) and the number of shops with overcrowded_for > 20 s.

Trips in the last 60 s is not in a single Frame; the caller passes it (trips_last_60s computes it from per-step
time and trip counts, the game files' ps_time / ps_trips).
"""
from __future__ import annotations

import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

from evolved_rules.state import DIRS
from strokeq.env import PrevAction
from strokeq.frames import B_COLS, G_COLS, H, MAX_ENTRANCES, MAX_OFFERS, STAGES, V_COLS, W, Frame

N_COLORS = 8
N_OFFER_TYPES = 6  # MaterialInventory: offer types 0..5, one per inventory item
TOOLS = ("draw", "point", "upgrade", "wait")
STOPPED_SPEED = 0.02
DEMAND_RAMP_DAY, DEMAND_RAMP_RATE = 35, 0.013
OVERCROWDED_LIMIT_S, OVERCROWDED_WARN_S = 50.0, 20.0
TRIPS_WINDOW_S = 60.0

_TERRAIN = ("land", "water", "blocked")
_INFRA = ("none", "road", "bridge", "roundabout", "light")
_SHOP = ("demand", "capacity", "load", "overcrowded", "parking", "demand_avg60")
_VEH = ("density", "mean_speed", "max_wait", "stopped")

CHANNELS: tuple[str, ...] = (
    tuple(f"terrain_{t}" for t in _TERRAIN) + ("playable",) + tuple(f"infra_{t}" for t in _INFRA)
    + tuple(f"link_{d}" for d in range(8)) + ("pending", "kind_house", "kind_shop")
    + tuple(f"color_{k}" for k in range(N_COLORS)) + tuple(f"driveway_{d}" for d in range(8))
    + tuple(f"entrance_{d}" for d in range(8)) + tuple(f"shop_{s}" for s in _SHOP)
    + tuple(f"veh_{v}" for v in _VEH) + ("light", "roundabout", "prev_end") + tuple(f"tool_{t}" for t in TOOLS)
    + ("in_burst",) + tuple(f"flood_{k}" for k in range(N_COLORS)))

GLOBALS_IN: tuple[str, ...] = (
    ("time", "day", "week", "ramp") + tuple(f"inv{i}" for i in range(6))
    + tuple(n for o in range(MAX_OFFERS)
            for n in tuple(f"offer{o}_type{k}" for k in range(N_OFFER_TYPES)) + (f"offer{o}_amount",))
    + ("n_offers", "trips", "trips_60s", "n_shops", "worst_margin", "shops_over_20s"))

_C = {name: i for i, name in enumerate(CHANNELS)}
_B = {name: i for i, name in enumerate(B_COLS)}
_G = {name: i for i, name in enumerate(G_COLS)}
_V = {name: i for i, name in enumerate(V_COLS)}
_ACCESS_COLS = [(_B[f"e{i}_x"], _B[f"e{i}_y"], _B[f"e{i}_dir"]) for i in range(MAX_ENTRANCES)]
_OFF_ROAD_STAGES = [STAGES.index("Home"), STAGES.index("Parking")]
_RING = ((0, 0), (0, -1), (-1, 0), (0, 1), (1, 0))  # centre and TrafficWorld.AddRoundabout ring offsets
_FLOOD = _C["flood_0"]
# Undirected link graph edges: the four forward directions of DIRS (E, SE, S, SW) and their flat-index offsets.
_FWD = [(d, DIRS[d][0], DIRS[d][1], DIRS[d][1] * W + DIRS[d][0]) for d in range(4)]
_XS, _YS = np.meshgrid(np.arange(W), np.arange(H))


def color_slots(frame: Frame) -> np.ndarray:
    """[N_COLORS] int: the relative slot of each colour (-1 when no building has it). Colours with a shop come
    first, ranked by their lowest shop id; colours with only houses follow, ranked by their lowest house id."""
    b = frame.buildings
    key = {}
    for color, is_house, bid in zip(b[:, _B["color"]].astype(int), b[:, _B["is_house"]] != 0, b[:, _B["id"]]):
        k = (bool(is_house), float(bid))
        key[color] = min(key.get(color, k), k)
    slots = np.full(N_COLORS, -1, dtype=np.int64)
    for slot, color in enumerate(sorted(key, key=key.__getitem__)):
        slots[color] = slot
    return slots


def trips_last_60s(times: np.ndarray, trips: np.ndarray, j: int) -> int:
    """Trips completed in the 60 game-seconds before observation j: trips[j] minus the trips at the latest
    observation at or before times[j] - 60 (observation 0, the game start, when there is none)."""
    k = max(0, int(np.searchsorted(times, times[j] - TRIPS_WINDOW_S, side="right")) - 1)
    return int(trips[j] - trips[k])


def _flood(frame: Frame, slots: np.ndarray, shops: np.ndarray, out: np.ndarray) -> None:
    """Fill out[k] (k = colour slot) with the road tiles in the link-graph components of colour k's shop
    entrances."""
    conn = frame.conn.astype(np.int64).ravel()
    src, dst = [], []
    for d, dx, dy, off in _FWD:
        s = np.flatnonzero((conn >> d) & 1)
        x, y = s % W + dx, s // W + dy
        s = s[(x >= 0) & (x < W) & (y >= 0) & (y < H)]
        src.append(s)
        dst.append(s + off)
    src, dst = np.concatenate(src), np.concatenate(dst)
    graph = coo_matrix((np.ones(len(src), dtype=np.int8), (src, dst)), shape=(H * W, H * W))
    _, labels = connected_components(graph, directed=False)
    labels = labels.reshape(H, W)
    road = frame.infra != 0
    for k in range(N_COLORS):
        mine = shops[slots[shops[:, _B["color"]].astype(int)] == k]
        cells = [(int(r[cy]), int(r[cx])) for r in mine for cx, cy, _ in _ACCESS_COLS if r[cx] >= 0]
        if cells:
            ys, xs = zip(*cells)
            out[k] = road & np.isin(labels, labels[list(ys), list(xs)])


def encode(frame: Frame, prev: PrevAction, flood: bool = True, *, trips_60s: float) -> tuple[np.ndarray, np.ndarray]:
    """(planes [len(CHANNELS), 30, 50] float16, globals [len(GLOBALS_IN)] float32) of one frame. trips_60s is the
    number of trips completed in the last 60 game-seconds (trips_last_60s)."""
    p = np.zeros((len(CHANNELS), H, W), dtype=np.float32)
    g = frame.glob
    x0, y0, x1, y1 = (int(g[_G[k]]) for k in ("x_min", "y_min", "x_max", "y_max"))
    playable = (_XS >= x0) & (_XS < x1) & (_YS >= y0) & (_YS < y1)

    for i in range(len(_TERRAIN)):
        p[_C["terrain_land"] + i] = frame.terrain == i
    p[_C["playable"]] = playable
    for i in range(len(_INFRA)):
        p[_C["infra_none"] + i] = frame.infra == i
    conn = frame.conn.astype(np.int32)
    for d in range(8):
        p[_C["link_0"] + d] = (conn >> d) & 1
    p[_C["pending"]] = frame.pending != 0
    p[_C["kind_house"]] = frame.kinds == 1
    p[_C["kind_shop"]] = frame.kinds == 2

    slots = color_slots(frame)
    building = frame.bcolors >= 0
    cell_slot = slots[np.where(building, frame.bcolors, 0)]
    ys, xs = np.nonzero(building & (cell_slot >= 0))
    p[_C["color_0"] + cell_slot[ys, xs], ys, xs] = 1

    b = frame.buildings
    is_house = b[:, _B["is_house"]] != 0
    houses, shops = b[is_house], b[~is_house]
    hx, hy = houses[:, _B["x"]].astype(int), houses[:, _B["y"]].astype(int)
    p[_C["driveway_0"] + houses[:, _B["driveway_dir"]].astype(int), hy, hx] = 1
    for cx, cy, cd in _ACCESS_COLS:
        used = shops[shops[:, cx] >= 0]
        p[_C["entrance_0"] + used[:, cd].astype(int), used[:, cy].astype(int), used[:, cx].astype(int)] = 1

    demand, capacity = shops[:, _B["demand"]], shops[:, _B["capacity"]]
    used, total = shops[:, _B["parking_used"]], shops[:, _B["parking_total"]]
    overcrowded = shops[:, _B["overcrowded_for"]]
    scalars = np.stack([demand / 20, capacity, np.divide(demand, capacity, out=np.zeros_like(demand),
                                                         where=capacity > 0),
                        overcrowded / OVERCROWDED_LIMIT_S, np.divide(used, total, out=np.zeros_like(used),
                                                                     where=total > 0),
                        shops[:, _B["demand_avg60"]] / 20], axis=1)
    s0 = _C["shop_demand"]
    for row, vals in zip(shops[::-1], scalars[::-1]):  # reversed: the first shop holding a cell wins
        x, y, w, h = (int(row[_B[k]]) for k in ("x", "y", "w", "h"))
        p[s0:s0 + len(_SHOP), max(0, y):max(0, y + h), max(0, x):max(0, x + w)] = vals[:, None, None]

    v = frame.vehicles
    v = v[~np.isin(v[:, _V["stage"]].astype(int), _OFF_ROAD_STAGES)]
    vx = np.clip(np.floor(v[:, _V["x"]]).astype(int), 0, W - 1)
    vy = np.clip(np.floor(v[:, _V["y"]]).astype(int), 0, H - 1)
    idx, speed = vy * W + vx, v[:, _V["speed"]]
    count = np.bincount(idx, minlength=H * W)
    p[_C["veh_density"]] = count.reshape(H, W)
    p[_C["veh_mean_speed"]] = np.divide(np.bincount(idx, speed, H * W), count, out=np.zeros(H * W),
                                        where=count > 0).reshape(H, W)
    max_wait = np.zeros(H * W, dtype=np.float32)
    np.maximum.at(max_wait, idx, v[:, _V["waiting"]])
    p[_C["veh_max_wait"]] = max_wait.reshape(H, W)
    p[_C["veh_stopped"]] = np.bincount(idx, speed < STOPPED_SPEED, H * W).reshape(H, W)

    s = frame.signals.astype(int)
    p[_C["light"], s[:, 1], s[:, 0]] = 1
    for cx, cy, _ in frame.roundabouts.astype(int):
        for ox, oy in _RING:
            if 0 <= cx + ox < W and 0 <= cy + oy < H:
                p[_C["roundabout"], cy + oy, cx + ox] = 1

    if prev.end_cell is not None:
        ex, ey = prev.end_cell
        p[_C["prev_end"], ey, ex] = 1
    if prev.tool in TOOLS:
        p[_C["tool_draw"] + TOOLS.index(prev.tool)] = 1
    elif prev.tool != "none":
        raise ValueError(f"unknown last tool {prev.tool!r}")
    p[_C["in_burst"]] = prev.in_burst

    if flood:
        _flood(frame, slots, shops, p[_FLOOD:_FLOOD + N_COLORS])

    p *= playable  # leaves the playable plane itself unchanged

    day = float(g[_G["day"]])
    offers = []
    for o in range(MAX_OFFERS):
        onehot = np.zeros(N_OFFER_TYPES, dtype=np.float32)
        t = int(g[_G[f"offer{o}_type"]])
        if t >= 0:
            onehot[t] = 1
        offers += list(onehot) + [g[_G[f"offer{o}_amount"]]]
    worst = float(overcrowded.max()) if len(shops) else 0.0
    glob = ([g[_G["time"]] / 3600, day / 7, g[_G["week"]], max(1.0, 1 + DEMAND_RAMP_RATE * (day - DEMAND_RAMP_DAY))]
            + [g[_G[f"inv{i}"]] for i in range(6)] + offers
            + [g[_G["n_offers"]], g[_G["trips"]] / 1000, trips_60s / 50, len(shops),
               (OVERCROWDED_LIMIT_S - worst) / OVERCROWDED_LIMIT_S, int((overcrowded > OVERCROWDED_WARN_S).sum())])
    return p.astype(np.float16), np.asarray(glob, dtype=np.float32)
