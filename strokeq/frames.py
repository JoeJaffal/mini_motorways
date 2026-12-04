"""Whitelisted raw frames: everything later StrokeQ stages may see of one host observation, as numpy arrays.

pack_frame reads the observation only through the key paths in WHITELIST (a dotted path per nested key; list
elements share their list's path). The plan's banned keys (scheduledSpawns, randomDraws, randomAlgorithm, building
upgradeAt / plannedDemandMultiplier / originalDemandInterval / feasibleDemandInterval, vehicle route / returnRoute /
next / obstacle / progress / parkingSlot, reply usefulConnectedHouses / usefulConnectivity) are never read.

The frame holds what a port of the C# DrawMayChange / ValidParcelLink needs (ruling R3): the terrain grid
(0 land, 1 water, 2 blocked), infrastructure, link bits, pending removals, building kinds and colours, every
building's footprint with its access cells and access directions, roundabout centres (the ring is always the
centre's N, W, S, E neighbours: TrafficWorld.AddRoundabout), signal cells, the playable bounds, the inventory and
the pending offers.

Two columns need the observations before this one, which the caller feeds every primitive step: each shop's 60-s
mean demand (ShopDemandAverager) and the trips completed in the last 60 s (TripWindow).
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, fields

import numpy as np

H, W = 30, 50
MAX_ENTRANCES = 4  # shared lots have 2 (SharedCarparks.cs), other shops and houses 1
MAX_OFFERS = 2  # MaterialInventory: at most two choices a week
DEMAND_WINDOW_S = 60.0
TRIPS_WINDOW_S = 60.0

# TripStage (simulation/Assets/Simulation/TrafficTypes.cs); the host sends the name, the frame its index.
STAGES = ("Home", "Outbound", "EnteringParking", "Parking", "LeavingParking", "Returning", "AligningHome")

B_COLS = (("id", "color", "is_house", "x", "y", "w", "h", "driveway_dir")
          + tuple(f"e{i}_{c}" for i in range(MAX_ENTRANCES) for c in ("x", "y", "dir"))
          + ("demand", "reserved", "capacity", "overcrowded_for", "upgraded", "parking_used", "parking_total",
             "demand_avg60"))
V_COLS = ("color", "stage", "home_id", "shop_id", "x", "y", "speed", "waiting")
G_COLS = (("time", "day", "week", "trips", "trips_60s") + tuple(f"inv{i}" for i in range(6))
          + tuple(f"offer{i}_{c}" for i in range(MAX_OFFERS) for c in ("type", "amount", "roads"))
          + ("n_offers", "x_min", "y_min", "x_max", "y_max"))
NB_COLS, NV_COLS, NG = len(B_COLS), len(V_COLS), len(G_COLS)

# Frame grid name -> observation key.
GRID_KEYS = {"terrain": "terrain", "infra": "infrastructure", "conn": "connections", "pending": "pendingRemovals",
             "kinds": "buildingKinds", "bcolors": "buildingColors"}
BOUNDS_KEYS = ("playableXMin", "playableYMin", "playableXMax", "playableYMax")

WHITELIST = frozenset(
    ("time", "day", "week", "tripsCompleted", "inventory",
     "upgradeChoices", "upgradeChoices.type", "upgradeChoices.amount", "upgradeChoices.roads")
    + BOUNDS_KEYS + tuple(GRID_KEYS.values())
    + ("buildings",) + tuple("buildings." + k for k in (
        "id", "color", "isHouse", "width", "height", "drivewayDirection", "cell", "cell.x", "cell.y",
        "entrance", "entrance.x", "entrance.y", "entrances", "entrances.x", "entrances.y", "entranceDirections",
        "demand", "reserved", "demandCapacity", "overcrowdedFor", "upgraded", "parking"))
    + ("vehicles",) + tuple("vehicles." + k for k in (
        "color", "stage", "homeId", "shopId", "x", "y", "speed", "waiting"))
    + ("signals", "signals.cell", "signals.cell.x", "signals.cell.y",
       "roundabouts", "roundabouts.center", "roundabouts.center.x", "roundabouts.center.y",
       "roundabouts.pendingRemoval"))


# eq=False: the numpy fields make a generated __eq__ unusable; compare with frames_equal.
@dataclass(frozen=True, eq=False)
class Frame:
    terrain: np.ndarray  # [30, 50] int16; the grids are row-major, [y, x]
    infra: np.ndarray
    conn: np.ndarray
    pending: np.ndarray
    kinds: np.ndarray
    bcolors: np.ndarray
    buildings: np.ndarray  # [nb, NB_COLS] float32, observation order, columns B_COLS
    vehicles: np.ndarray  # [nv, NV_COLS] float32, observation order, columns V_COLS
    signals: np.ndarray  # [ns, 2] int16: x, y
    roundabouts: np.ndarray  # [nr, 3] int16: centre x, centre y, pending removal
    glob: np.ndarray  # [NG] float32, columns G_COLS


GRIDS = tuple(GRID_KEYS)
TABLES = ("buildings", "vehicles", "signals", "roundabouts")


def frames_equal(a: Frame, b: Frame) -> bool:
    """True when every field has the same shape, dtype and values."""
    return all(getattr(a, f.name).dtype == getattr(b, f.name).dtype
               and np.array_equal(getattr(a, f.name), getattr(b, f.name)) for f in fields(Frame))


def _grid(obs: dict, key: str) -> np.ndarray:
    flat = obs[key]
    if len(flat) != H * W:
        raise ValueError(f"{key}: expected {H * W} cells, got {len(flat)}")
    return np.asarray(flat, dtype=np.int16).reshape(H, W)


def _accesses(b: dict) -> list[tuple[int, int, int]]:
    """(x, y, direction) of each access cell, as TrafficWorld.Accesses / AccessDirection define them: a house's own
    cell with its driveway direction; a shop's entrances with their directions (its entrance and driveway
    direction when the list is empty)."""
    if b["isHouse"]:
        return [(b["cell"]["x"], b["cell"]["y"], b["drivewayDirection"])]
    entrances = b["entrances"]
    if not entrances:
        return [(b["entrance"]["x"], b["entrance"]["y"], b["drivewayDirection"])]
    return [(e["x"], e["y"], d) for e, d in zip(entrances, b["entranceDirections"], strict=True)]


def _building_row(b: dict, demand_avg: dict[int, float]) -> list[float]:
    access = _accesses(b)
    if len(access) > MAX_ENTRANCES:
        raise ValueError(f"building {b['id']}: {len(access)} entrances, the frame holds {MAX_ENTRANCES}")
    slots = [v for a in access for v in a] + [-1] * (3 * (MAX_ENTRANCES - len(access)))
    parking = b["parking"]
    is_house = bool(b["isHouse"])
    # A shop's 60-s mean; a shop the averager has not seen yet averages its current demand. Houses have none.
    avg = 0.0 if is_house else demand_avg.get(b["id"], float(b["demand"]))
    return ([b["id"], b["color"], is_house, b["cell"]["x"], b["cell"]["y"], b["width"], b["height"],
             b["drivewayDirection"]] + slots
            + [b["demand"], b["reserved"], b["demandCapacity"], b["overcrowdedFor"], bool(b["upgraded"]),
               sum(1 for p in parking if p != -1), len(parking), avg])


def _vehicle_row(v: dict) -> list[float]:
    return [v["color"], STAGES.index(v["stage"]), v["homeId"], v["shopId"], v["x"], v["y"], v["speed"],
            v["waiting"]]


def _table(rows: list[list], ncols: int, dtype) -> np.ndarray:
    return np.asarray(rows, dtype=dtype).reshape(len(rows), ncols)


def pack_frame(obs: dict, demand_avg: dict[int, float], trips_60s: int) -> Frame:
    """The whitelisted frame of one raw host observation. demand_avg maps shop id -> 60-s mean demand
    (ShopDemandAverager.averages() after observing this observation); trips_60s is TripWindow.count() after
    observing it."""
    offers = obs["upgradeChoices"]
    if len(offers) > MAX_OFFERS:
        raise ValueError(f"{len(offers)} offers, the frame holds {MAX_OFFERS}")
    offer_cols = [v for o in offers for v in (o["type"], o["amount"], o["roads"])]
    offer_cols += [-1, 0, 0] * (MAX_OFFERS - len(offers))
    inventory = obs["inventory"]
    if len(inventory) != 6:
        raise ValueError(f"inventory: expected 6 items, got {len(inventory)}")
    glob = ([obs["time"], obs["day"], obs["week"], obs["tripsCompleted"], trips_60s] + list(inventory) + offer_cols
            + [len(offers)] + [obs[k] for k in BOUNDS_KEYS])
    return Frame(
        **{name: _grid(obs, key) for name, key in GRID_KEYS.items()},
        buildings=_table([_building_row(b, demand_avg) for b in obs["buildings"]], NB_COLS, np.float32),
        vehicles=_table([_vehicle_row(v) for v in obs["vehicles"]], NV_COLS, np.float32),
        signals=_table([[s["cell"]["x"], s["cell"]["y"]] for s in obs["signals"]], 2, np.int16),
        roundabouts=_table([[r["center"]["x"], r["center"]["y"], bool(r["pendingRemoval"])]
                            for r in obs["roundabouts"]], 3, np.int16),
        glob=np.asarray(glob, dtype=np.float32),
    )


class ShopDemandAverager:
    """The 60-game-second moving mean of each shop's `demand`, fed every primitive step's observation.

    Demand is taken as constant between observations (each observed value holds until the next one). The mean
    at the latest time T is the time mean of that signal over [T - 60, T], clipped at the shop's first
    observation; with a single observation it is that value. An observation earlier than the last one starts
    a new game and clears the history.
    """

    def __init__(self) -> None:
        self._t: float | None = None
        self._hist: dict[int, deque[tuple[float, float]]] = {}

    def observe(self, obs: dict) -> None:
        t = float(obs["time"])
        if self._t is not None and t < self._t:
            self._hist.clear()
        self._t = t
        shops = {b["id"]: float(b["demand"]) for b in obs["buildings"] if not b["isHouse"]}
        self._hist = {i: self._hist.get(i, deque()) for i in shops}
        start = t - DEMAND_WINDOW_S
        for i, demand in shops.items():
            hist = self._hist[i]
            hist.append((t, demand))
            # Keep one sample at or before the window start: its value holds into the window.
            while len(hist) > 1 and hist[1][0] <= start:
                hist.popleft()

    def averages(self) -> dict[int, float]:
        if self._t is None:
            return {}
        end = self._t
        out = {}
        for i, hist in self._hist.items():
            start = max(end - DEMAND_WINDOW_S, hist[0][0])
            if end <= start:
                out[i] = hist[-1][1]
                continue
            total = 0.0
            for (t0, v), (t1, _) in zip(hist, list(hist)[1:] + [(end, 0.0)]):
                total += v * max(0.0, t1 - max(t0, start))
            out[i] = total / (end - start)
        return out


class TripWindow:
    """Trips completed in the last 60 game-seconds, fed every primitive step's observation.

    The count at the latest observation (time T) is its tripsCompleted minus that of the latest observation at or
    before T - 60, or of the game's first observation when there is none. An observation earlier than the last one
    starts a new game and clears the history.
    """

    def __init__(self) -> None:
        self._hist: deque[tuple[float, int]] = deque()

    def observe(self, obs: dict) -> None:
        t, trips = float(obs["time"]), int(obs["tripsCompleted"])
        if self._hist and t < self._hist[-1][0]:
            self._hist.clear()
        self._hist.append((t, trips))
        # Keep the latest observation at or before the window start as the base.
        while len(self._hist) > 1 and self._hist[1][0] <= t - TRIPS_WINDOW_S:
            self._hist.popleft()

    def count(self) -> int:
        if not self._hist:
            raise RuntimeError("TripWindow: no observation yet")
        return self._hist[-1][1] - self._hist[0][1]


def stack(frames: list[Frame]) -> dict[str, np.ndarray]:
    """Frames -> arrays for one npz: grids and glob stacked on a new first axis; each ragged table concatenated,
    with `<table>_off` [n + 1] int64 row offsets (frame i's rows are off[i]:off[i + 1])."""
    d = {name: np.stack([getattr(f, name) for f in frames]) for name in GRIDS + ("glob",)}
    for name in TABLES:
        parts = [getattr(f, name) for f in frames]
        d[name] = np.concatenate(parts)
        d[name + "_off"] = np.concatenate([[0], np.cumsum([len(p) for p in parts])]).astype(np.int64)
    return d


def unstack(d: dict[str, np.ndarray], i: int) -> Frame:
    """Frame i of a stack() dict (copies, so the frame does not pin the whole arrays)."""
    tables = {name: d[name][d[name + "_off"][i]:d[name + "_off"][i + 1]].copy() for name in TABLES}
    return Frame(**{name: d[name][i].copy() for name in GRIDS + ("glob",)}, **tables)
