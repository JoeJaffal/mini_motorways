"""Whitelisted frames: banned observation keys never reach a frame, ragged tables round-trip, 60-s shop demand mean,
60-s trip count."""
import copy

import numpy as np
import pytest

from evolved_rules.session import GameSession
from strokeq.frames import (B_COLS, G_COLS, NB_COLS, NG, NV_COLS, V_COLS, WHITELIST, Frame, ShopDemandAverager,
                            TripWindow, frames_equal, pack_frame, stack, unstack)

# The observation whitelist of the plan's Global Constraints: these keys never reach a frame.
BANNED_TOP = ("scheduledSpawns", "randomDraws", "randomAlgorithm", "usefulConnectedHouses", "usefulConnectivity")
BANNED_BUILDING = ("upgradeAt", "plannedDemandMultiplier", "originalDemandInterval", "feasibleDemandInterval")
BANNED_VEHICLE = ("route", "returnRoute", "next", "obstacle", "progress", "parkingSlot")
BANNED = set(BANNED_TOP) | set(BANNED_BUILDING) | set(BANNED_VEHICLE)


def _cell(x, y):
    return {"x": x, "y": y}


def _house(i, color, x, y):
    return {"id": i, "color": color, "width": 1, "height": 1, "demand": 0, "reserved": 0, "drivewayDirection": 2,
            "layout": 0, "demandCapacity": 6, "cell": _cell(x, y), "entrance": _cell(x, y), "isHouse": True,
            "feasibilityVerified": False, "upgraded": False, "sharedLot": False, "isStation": False, "carparkId": -1,
            "destinationSlot": 0, "entrances": [], "platform": [], "entranceDirections": [], "upgradeAt": None,
            "plannedDemandMultiplier": 1, "overcrowdedFor": 0, "originalDemandInterval": 0,
            "feasibleDemandInterval": 0, "parking": []}


def _shop(i, color, x, y, demand, entrances=None, dirs=None, parking=(-1, -1, -1)):
    entrances = entrances or [_cell(x, y + 2)]
    dirs = dirs or [4]
    return {"id": i, "color": color, "width": 2, "height": 3, "demand": demand, "reserved": min(demand, 6),
            "drivewayDirection": dirs[0], "layout": 0, "demandCapacity": 6, "cell": _cell(x, y),
            "entrance": entrances[0], "isHouse": False, "feasibilityVerified": True, "upgraded": False,
            "sharedLot": len(entrances) > 1, "isStation": False, "carparkId": i, "destinationSlot": 0,
            "entrances": entrances, "platform": [], "entranceDirections": dirs, "upgradeAt": 650.5,
            "plannedDemandMultiplier": 1, "overcrowdedFor": 3.5, "originalDemandInterval": 5.9,
            "feasibleDemandInterval": 30.3, "parking": list(parking)}


def _vehicle(i, home, shop, stage):
    return {"id": i, "homeId": home, "shopId": shop, "color": 0, "parkingSlot": -1, "stage": stage,
            "at": _cell(20, 16), "next": _cell(19, 16), "x": 20.5, "y": 16.25, "headingX": -1.0, "headingY": 0.0,
            "speed": 0.5, "acceleration": 0.2, "waiting": 1.5, "progress": 0.2, "obstacle": "Queue ahead",
            "route": [_cell(21, 15), _cell(20, 16)], "returnRoute": [_cell(20, 16), _cell(21, 15)]}


def synthetic_obs(nb: int, nv: int, t: float = 300.0, offers: int = 2, extras: bool = True) -> dict:
    """A full observation in the host's shape, banned keys included. nb >= 2 buildings (one 2-entrance shop with
    a shared 9-slot lot, then houses), nv vehicles; with extras, a signal, a roundabout and `offers` offers."""
    rng = np.random.default_rng(nb * 100 + nv)
    buildings = [_shop(0, 1, 13, 15, 7, [_cell(15, 8), _cell(18, 8)], [4, 0], (3, -1, -1, -1, -1, 91, -1, -1, -1))]
    buildings += [_house(i, i % 3, 5 + i % 30, 5 + i // 30) for i in range(1, nb)]
    stages = ("Home", "Outbound", "EnteringParking", "Parking", "LeavingParking", "Returning", "AligningHome")
    return {
        "width": 50, "height": 30, "tripsCompleted": 42, "day": 21, "week": 3, "hour": 5, "time": t, "failed": False,
        "inventory": [25, 1, 0, 2, 1, 0],
        "upgradeChoices": [{"type": 3, "amount": 1, "roads": 10}, {"type": 0, "amount": 15, "roads": 0}][:offers],
        "infrastructure": rng.integers(0, 5, 1500).tolist(), "terrain": rng.integers(0, 3, 1500).tolist(),
        "buildingColors": rng.integers(-1, 5, 1500).tolist(), "buildingKinds": rng.integers(0, 3, 1500).tolist(),
        "demand": [0] * 1500, "reservations": [0] * 1500, "connections": rng.integers(0, 256, 1500).tolist(),
        "pendingRemovals": rng.integers(0, 2, 1500).tolist(),
        "vehicles": [_vehicle(i, 1, 0, stages[i % len(stages)]) for i in range(nv)],
        "buildings": buildings,
        "scheduledSpawns": [{"time": 400.0, "color": 2}], "randomAlgorithm": "MSWS reference stream",
        "randomDraws": 22225,
        "signals": [{"cell": _cell(20, 10), "activePair": 0, "amber": False, "elapsed": 1.0, "pairs": [0, 1]}]
        if extras else [],
        "roundabouts": [{"center": _cell(30, 12), "ring": [_cell(30, 11), _cell(29, 12), _cell(30, 13),
                                                            _cell(31, 12)], "pendingRemoval": True,
                         "planned": False}] if extras else [],
        "motorways": [], "trains": [], "railLines": [], "closedRailCrossings": [],
        "playableXMin": 7, "playableYMin": 4, "playableXMax": 44, "playableYMax": 25,
    }


@pytest.fixture(scope="module")
def obs120(host):
    """The raw observation of smoke seed 60500 after 120 waits."""
    session = GameSession(host, 60500, record=False)
    session.reset()
    for _ in range(120):
        session.wait()
    return session.raw


def _garbage(v):
    """A different value of the same JSON type (None, which the host sends for an unset upgradeAt, becomes a float)."""
    if isinstance(v, bool):
        return not v
    if isinstance(v, int):
        return v * 7 + 9001
    if isinstance(v, float) or v is None:
        return (v or 0.0) * 3.0 + 1234.5
    if isinstance(v, str):
        return v + " poisoned"
    if isinstance(v, dict):
        return {k: _garbage(x) for k, x in v.items()} or {"x": 99, "y": 99}
    if isinstance(v, list):
        return [_garbage(x) for x in v] + [{"x": 77, "y": 3}]
    raise TypeError(type(v))


def _poison(obs: dict) -> dict:
    """A deep copy with every banned key overwritten (or added) with garbage, top level, per building, per vehicle."""
    bad = copy.deepcopy(obs)
    for k in BANNED_TOP:
        bad[k] = _garbage(bad.get(k, 5))
    for b in bad["buildings"]:
        for k in BANNED_BUILDING:
            b[k] = _garbage(b.get(k, 5))
    for v in bad["vehicles"]:
        for k in BANNED_VEHICLE:
            v[k] = _garbage(v.get(k, 5))
    return bad


def _averages(obs: dict) -> dict[int, float]:
    averager = ShopDemandAverager()
    averager.observe(obs)
    return averager.averages()


@pytest.mark.parametrize("source", ["host", "synthetic"])
def test_poison_keys_do_not_change_frame(source, request):
    obs = request.getfixturevalue("obs120") if source == "host" else synthetic_obs(5, 9)
    clean, bad = copy.deepcopy(obs), _poison(obs)
    assert bad["buildings"][0]["upgradeAt"] != clean["buildings"][0]["upgradeAt"]
    assert bad["vehicles"][0]["route"] != clean["vehicles"][0]["route"]
    a, b = pack_frame(clean, _averages(clean), 0), pack_frame(bad, _averages(bad), 0)
    assert frames_equal(a, b)
    assert len(a.buildings) == len(obs["buildings"]) and len(a.vehicles) == len(obs["vehicles"])
    if source == "host":
        assert a.glob[0] == 120.0  # the frame is of the observation after 120 one-second waits


class _Recorder(dict):
    """A dict that records every key path read through it ("buildings.cell.x"); bulk reads record every key."""

    def __init__(self, data: dict, seen: set, path: str = ""):
        super().__init__({k: self._wrap(v, seen, path + k) for k, v in data.items()})
        self._seen, self._path = seen, path

    @classmethod
    def _wrap(cls, v, seen, path):
        if isinstance(v, dict):
            return cls(v, seen, path + ".")
        if isinstance(v, list):
            return [cls._wrap(x, seen, path) for x in v]
        return v

    def _see(self, keys):
        self._seen.update(self._path + k for k in keys)

    def __getitem__(self, k):
        self._see([k])
        return super().__getitem__(k)

    def get(self, k, default=None):
        self._see([k])
        return super().get(k, default)

    def __contains__(self, k):
        self._see([k])
        return super().__contains__(k)

    def __iter__(self):
        self._see(super().keys())
        return super().__iter__()

    def keys(self):
        self._see(super().keys())
        return super().keys()

    def values(self):
        self._see(super().keys())
        return super().values()

    def items(self):
        self._see(super().keys())
        return super().items()


@pytest.mark.parametrize("source", ["host", "synthetic"])
def test_pack_reads_only_whitelist(source, request):
    obs = request.getfixturevalue("obs120") if source == "host" else synthetic_obs(6, 7)
    seen: set[str] = set()
    wrapped = _Recorder(obs, seen)
    averager, window = ShopDemandAverager(), TripWindow()
    averager.observe(wrapped)
    window.observe(wrapped)
    frame = pack_frame(wrapped, averager.averages(), window.count())
    assert seen <= WHITELIST, sorted(seen - WHITELIST)
    assert "buildings.parking" in seen and "terrain" in seen  # the recorder does see real reads
    assert not {path.split(".")[-1] for path in WHITELIST} & BANNED
    assert frames_equal(frame, pack_frame(obs, _averages(obs), 0))  # recording changes nothing


def test_frame_columns():
    obs = synthetic_obs(3, 7, offers=1)
    frame = pack_frame(obs, {0: 4.25}, 7)
    assert (NB_COLS, NV_COLS) == (len(B_COLS), len(V_COLS))
    assert frame.buildings.shape == (3, NB_COLS) and frame.vehicles.shape == (7, NV_COLS)
    assert frame.glob.shape == (NG,) and frame.glob.dtype == np.float32
    for name in ("terrain", "infra", "conn", "pending", "kinds", "bcolors"):
        assert getattr(frame, name).shape == (30, 50) and getattr(frame, name).dtype == np.int16
    assert np.array_equal(frame.conn.ravel(), obs["connections"])
    shop = dict(zip(B_COLS, frame.buildings[0]))
    entrances = [shop[f"e{i}_{c}"] for i in (0, 1) for c in ("x", "y", "dir")]
    assert entrances == [15, 8, 4, 18, 8, 0]
    assert (shop["e2_x"], shop["e3_dir"]) == (-1, -1)
    assert (shop["parking_used"], shop["parking_total"], shop["demand_avg60"]) == (2, 9, 4.25)
    house = dict(zip(B_COLS, frame.buildings[1]))
    assert (house["is_house"], house["e0_x"], house["e0_y"], house["e0_dir"], house["e1_x"]) == (1, 6, 5, 2, -1)
    assert (house["parking_total"], house["demand_avg60"]) == (0, 0.0)
    assert [dict(zip(V_COLS, v))["stage"] for v in frame.vehicles] == [0, 1, 2, 3, 4, 5, 6]
    assert frame.signals.tolist() == [[20, 10]] and frame.roundabouts.tolist() == [[30, 12, 1]]
    glob = frame.glob.tolist()
    assert G_COLS[3:5] == ("trips", "trips_60s")
    assert glob[:11] == [300.0, 21, 3, 42, 7, 25, 1, 0, 2, 1, 0]
    assert glob[11:] == [3, 1, 10, -1, 0, 0, 1, 7, 4, 44, 25]  # one offer, the empty slot, n_offers, bounds


def test_stack_roundtrip():
    frames = [pack_frame(obs, _averages(obs), 0) for obs in (
        synthetic_obs(2, 0, extras=False, offers=0), synthetic_obs(9, 3), synthetic_obs(4, 12, offers=1),
        synthetic_obs(30, 1, extras=False), synthetic_obs(3, 5))]
    assert len({(len(f.buildings), len(f.vehicles)) for f in frames}) == 5
    d = stack(frames)
    assert all(isinstance(v, np.ndarray) for v in d.values())
    for i, f in enumerate(frames):
        back = unstack(d, i)
        assert isinstance(back, Frame) and frames_equal(back, f)
        assert all(getattr(back, k).dtype == getattr(f, k).dtype for k in Frame.__dataclass_fields__)
    assert not frames_equal(unstack(d, 1), frames[2])


def _shop_obs(t: float, demand: int) -> dict:
    return {"time": t, "buildings": [_shop(4, 0, 10, 10, demand), _house(5, 0, 3, 3)]}


def test_demand_average():
    # demand is 0 for the 30 s from t = 0, then 6 for the 60 s to t = 90; one observation per 1-s step.
    averager = ShopDemandAverager()
    at = {}
    for t in range(91):
        averager.observe(_shop_obs(float(t), 0 if t < 30 else 6))
        at[t] = averager.averages()
    assert set(at[90]) == {4}  # shops only
    assert at[90][4] == pytest.approx(6.0)
    assert at[60][4] == pytest.approx(3.0)
    assert at[0][4] == 0.0
    # A new game (time goes back) starts a fresh average.
    averager.observe(_shop_obs(0.0, 2))
    assert averager.averages() == {4: 2.0}


def test_trip_window():
    # One observation per 1-s step, one trip every 2 s.
    window = TripWindow()
    at = {}
    for t in range(200):
        window.observe({"time": float(t), "tripsCompleted": t // 2})
        at[t] = window.count()
    assert at[0] == 0
    assert at[30] == 15  # clipped at the game start
    assert at[60] == 30 and at[61] == 30  # trips at t minus trips at the latest observation at or before t - 60
    assert at[150] == 75 - 45 == 30
    # Uneven steps: the latest observation at or before 140 - 60 is the one at 70.
    window = TripWindow()
    for t, trips in ((0, 0), (70, 10), (100, 12), (140, 20)):
        window.observe({"time": float(t), "tripsCompleted": trips})
    assert window.count() == 20 - 10
    # A new game (time goes back) restarts the window.
    window.observe({"time": 0.0, "tripsCompleted": 0})
    assert window.count() == 0
