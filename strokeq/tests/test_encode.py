"""Encoder: plane and global names match the tensors, the flood-fill plane follows existing links only, colours map
to relative slots, encode reads a Frame only, and one frame encodes in at most 2 ms (median)."""
import inspect
import re
import statistics
import time

import numpy as np

import strokeq.encode as encode_module
from evolved_rules.state import DIRS
from strokeq.encode import CHANNELS, GLOBALS_IN, color_slots, encode, trips_last_60s
from strokeq.env import PREV0, PrevAction
from strokeq.frames import B_COLS, G_COLS, H, NV_COLS, W, Frame, STAGES
from strokeq.tests.test_frames import BANNED

C = {name: i for i, name in enumerate(CHANNELS)}
GI = {name: i for i, name in enumerate(GLOBALS_IN)}
RED, BLUE = 3, 1


def _building(**cols) -> list[float]:
    """A buildings row by column name; entrance slots default to -1 (unused), everything else to 0."""
    row = {c: (-1.0 if c.startswith("e") and c[1].isdigit() else 0.0) for c in B_COLS}
    row.update({k: float(v) for k, v in cols.items()})
    return [row[c] for c in B_COLS]


def _house(i, color, x, y, d):
    return _building(id=i, color=color, is_house=1, x=x, y=y, w=1, h=1, driveway_dir=d, e0_x=x, e0_y=y, e0_dir=d,
                     capacity=6)


def _shop(i, color, x, y, w, h, ex, ey, ed, **cols):
    return _building(id=i, color=color, is_house=0, x=x, y=y, w=w, h=h, driveway_dir=ed, e0_x=ex, e0_y=ey, e0_dir=ed,
                     **cols)


def _vehicle(color, stage, x, y, speed, waiting):
    row = dict(color=color, stage=STAGES.index(stage), home_id=0, shop_id=-1, x=x, y=y, speed=speed, waiting=waiting)
    return [float(row[c]) for c in ("color", "stage", "home_id", "shop_id", "x", "y", "speed", "waiting")]


def _frame(buildings=(), roads=(), links=(), vehicles=(), signals=(), roundabouts=(), bounds=(0, 0, W, H),
           **glob) -> Frame:
    """A land map with the given buildings (kinds/colour grids painted from their footprints), road tiles, links
    ((x, y) -> neighbour (x, y), both bits set), vehicles, signals, roundabouts and glob columns by name."""
    z = np.zeros((H, W), dtype=np.int16)
    infra, conn, kinds, bcolors = z.copy(), z.copy(), z.copy(), np.full((H, W), -1, dtype=np.int16)
    b = np.asarray(buildings, dtype=np.float32).reshape(len(buildings), len(B_COLS))
    col = {c: i for i, c in enumerate(B_COLS)}
    for row in b:
        x, y, w, h = (int(row[col[k]]) for k in ("x", "y", "w", "h"))
        kinds[y:y + h, x:x + w] = 1 if row[col["is_house"]] else 2
        bcolors[y:y + h, x:x + w] = row[col["color"]]
    for x, y in roads:
        infra[y, x] = 1
    for (x0, y0), (x1, y1) in links:
        d = DIRS.index((x1 - x0, y1 - y0))
        conn[y0, x0] |= 1 << d
        conn[y1, x1] |= 1 << ((d + 4) % 8)
    g = dict.fromkeys(G_COLS, 0.0)
    g.update({"offer0_type": -1, "offer1_type": -1, "time": 300, "day": 15, "week": 2})
    g.update(dict(zip(("x_min", "y_min", "x_max", "y_max"), bounds)))
    g.update(glob)
    return Frame(terrain=z.copy(), infra=infra, conn=conn, pending=z.copy(), kinds=kinds, bcolors=bcolors,
                 buildings=b, vehicles=np.asarray(vehicles, dtype=np.float32).reshape(len(vehicles), NV_COLS),
                 signals=np.asarray(signals, dtype=np.int16).reshape(len(signals), 2),
                 roundabouts=np.asarray(roundabouts, dtype=np.int16).reshape(len(roundabouts), 3),
                 glob=np.asarray([g[c] for c in G_COLS], dtype=np.float32))


def _chain(cells):
    return list(zip(cells, cells[1:]))


def _busy_frame() -> Frame:
    """A late-game-sized map: 80 houses, 20 shops in 8 colours, 6 linked road rows with linked spurs, 400 vehicles,
    signals and a roundabout."""
    rng = np.random.default_rng(7)
    shops = [_shop(i, i % 8, 2 + 6 * (i % 8), 1 + 7 * (i // 8), 2, 2, 2 + 6 * (i % 8), 2 + 7 * (i // 8), 2,
                   demand=i % 9, capacity=6, overcrowded_for=i, parking_used=1, parking_total=3, demand_avg60=3)
             for i in range(20)]
    houses = [_house(20 + i, i % 8, 1 + (i % 40), 5 + 7 * (i // 40), 2) for i in range(80)]
    roads, links = [], []
    for y in range(4, 30, 5):
        row = [(x, y) for x in range(W)]
        roads += row
        links += _chain(row)
        for x in range(0, W, 3):  # spurs down from every third road cell
            spur = [(x, y)] + [(x, y + k) for k in (1, 2) if y + k < H]
            roads += spur[1:]
            links += _chain(spur)
    vehicles = [_vehicle(int(rng.integers(8)), STAGES[int(rng.integers(len(STAGES)))], rng.uniform(0, W),
                         rng.uniform(0, H), rng.uniform(0, 1.5), rng.uniform(0, 30)) for _ in range(400)]
    return _frame(shops + houses, roads=sorted(set(roads)), links=links, vehicles=vehicles,
                  signals=[(10, 4), (20, 9)], roundabouts=[(30, 14, 0)], trips=900, day=60, time=4000,
                  inv0=40, inv1=2, offer0_type=3, offer0_amount=1, offer1_type=0, offer1_amount=15, n_offers=2)


def test_shapes_and_names():
    planes, glob = encode(_busy_frame(), PrevAction((5, 4), "draw", True), trips_60s=12)
    assert planes.dtype == np.float16 and planes.shape == (len(CHANNELS), H, W)
    assert glob.dtype == np.float32 and glob.shape == (len(GLOBALS_IN),)
    assert len(set(CHANNELS)) == len(CHANNELS) and len(set(GLOBALS_IN)) == len(GLOBALS_IN)
    assert np.isfinite(planes).all() and np.isfinite(glob).all()


def test_flood_plane():
    """A red house linked by road to a red shop's entrance; a red road segment that touches the house but is not
    linked to it; an unlinked blue shop. Only the linked road cells are on the red flood plane."""
    linked = [(6, 10), (7, 10), (8, 10), (9, 10), (9, 11)]
    segment = [(5, 9), (5, 8), (6, 8), (7, 8)]  # (5, 9) is next to the house, with no link to it
    frame = _frame([_shop(0, BLUE, 30, 20, 2, 2, 30, 21, 2),
                    _house(1, RED, 5, 10, 0),
                    _shop(2, RED, 9, 12, 2, 2, 9, 12, 6)],
                   roads=linked + segment,
                   links=_chain([(5, 10)] + linked + [(9, 12)]) + _chain(segment))
    slots = color_slots(frame)
    red, blue = f"flood_{slots[RED]}", f"flood_{slots[BLUE]}"
    planes, _ = encode(frame, PREV0, trips_60s=0)
    flood = planes[C[red]]
    assert all(flood[y, x] == 1 for x, y in linked)
    assert all(flood[y, x] == 0 for x, y in segment)
    assert flood.sum() == len(linked)  # not the house cell or the shop entrance either: road cells only
    assert not planes[C[blue]].any()
    assert {n for n in CHANNELS if n.startswith("flood_") and planes[C[n]].any()} == {red}
    off, _ = encode(frame, PREV0, flood=False, trips_60s=0)
    flood_idx = [C[n] for n in CHANNELS if n.startswith("flood_")]
    assert len(flood_idx) == 8 and not off[flood_idx].any()
    others = [i for i in range(len(CHANNELS)) if i not in flood_idx]
    assert np.array_equal(off[others], planes[others])


def test_color_slots():
    """Colours are ranked by their lowest shop id; colours without a shop come after, by their lowest house id."""
    frame = _frame([_house(0, 5, 1, 1, 0), _shop(1, 6, 10, 10, 2, 2, 10, 10, 6), _house(2, 2, 3, 1, 0),
                    _shop(3, 0, 20, 10, 2, 2, 20, 10, 6), _shop(4, 6, 30, 10, 2, 2, 30, 10, 6)])
    assert color_slots(frame).tolist() == [1, -1, 3, -1, -1, 2, 0, -1]
    planes, _ = encode(frame, PREV0, trips_60s=0)
    assert planes[C["color_2"], 1, 1] == 1 and planes[C["color_3"], 1, 3] == 1  # houses of colours 5 and 2
    assert planes[C["color_0"], 11, 11] == 1 and planes[C["color_1"], 10, 20] == 1  # shops of colours 6 and 0
    color_idx = [C[f"color_{k}"] for k in range(8)]
    assert planes[color_idx].sum() == 2 + 3 * 4  # one slot per building cell, nothing elsewhere


def test_plane_and_global_values():
    shop = _shop(0, RED, 10, 10, 2, 3, 11, 12, 2, demand=10, capacity=8, overcrowded_for=25, parking_used=2,
                 parking_total=4, demand_avg60=5)
    frame = _frame([shop, _house(1, RED, 3, 3, 4), _shop(2, BLUE, 40, 2, 2, 2, 40, 3, 4, overcrowded_for=10)],
                   roads=[(4, 3)], links=[((3, 3), (4, 3))],
                   vehicles=[_vehicle(RED, "Outbound", 4.5, 3.5, 1.0, 0.0),
                             _vehicle(RED, "Outbound", 4.2, 3.9, 0.0, 6.0),
                             _vehicle(RED, "Home", 3.5, 3.5, 0.0, 9.0)],  # at home: not traffic
                   signals=[(4, 3)], roundabouts=[(20, 20, 0)], bounds=(2, 1, 45, 28),
                   time=1800, day=42, week=6, trips=500, inv0=30, inv5=1,
                   offer0_type=2, offer0_amount=1, offer0_roads=10, n_offers=1)
    planes, glob = encode(frame, PrevAction((4, 3), "point", True), trips_60s=25)
    p = {name: planes[i].astype(np.float32) for name, i in C.items()}
    assert p["playable"].sum() == 43 * 27 and p["playable"][1, 2] == 1 and p["playable"][0, 2] == 0
    assert p["terrain_land"][0, 0] == 0 and p["terrain_land"][1, 2] == 1  # nothing outside the playable bounds
    assert p["kind_house"][3, 3] == 1 and p["kind_shop"][12, 11] == 1 and p["infra_road"][3, 4] == 1
    assert p["link_0"][3, 3] == 1 and p["link_4"][3, 4] == 1 and p["link_0"].sum() == 1
    assert p["driveway_4"][3, 3] == 1 and p["driveway_4"].sum() == 1
    assert p["entrance_2"][12, 11] == 1 and p["entrance_2"].sum() == 1 and p["entrance_4"][3, 40] == 1
    footprint = (slice(10, 13), slice(10, 12))
    assert (p["shop_demand"][footprint] == 0.5).all() and p["shop_demand"].sum() == 3
    assert (p["shop_capacity"][footprint] == 8).all() and (p["shop_load"][footprint] == 1.25).all()
    assert (p["shop_overcrowded"][footprint] == 0.5).all() and (p["shop_parking"][footprint] == 0.5).all()
    assert (p["shop_demand_avg60"][footprint] == 0.25).all() and p["shop_capacity"][3, 3] == 0
    assert p["veh_density"][3, 4] == 2 and p["veh_density"].sum() == 2
    assert p["veh_mean_speed"][3, 4] == 0.5 and p["veh_max_wait"][3, 4] == 6 and p["veh_stopped"][3, 4] == 1
    assert p["light"][3, 4] == 1 and p["light"].sum() == 1
    assert p["roundabout"].sum() == 5 and p["roundabout"][20, 20] == 1 and p["roundabout"][19, 20] == 1
    assert p["prev_end"][3, 4] == 1 and p["prev_end"].sum() == 1
    playable = p["playable"] == 1
    assert (p["tool_point"][playable] == 1).all() and not p["tool_draw"].any() and (p["in_burst"][playable] == 1).all()
    g = dict(zip(GLOBALS_IN, glob.tolist()))
    assert g["time"] == 0.5 and g["day"] == 6 and g["week"] == 6
    assert np.isclose(g["ramp"], 1 + 0.013 * 7) and g["inv0"] == 30 and g["inv5"] == 1
    assert g["offer0_type2"] == 1 and sum(g[f"offer0_type{k}"] for k in range(6)) == 1 and g["offer0_amount"] == 1
    assert sum(g[f"offer1_type{k}"] for k in range(6)) == 0 and g["offer1_amount"] == 0 and g["n_offers"] == 1
    assert g["trips"] == 0.5 and g["trips_60s"] == 0.5 and g["n_shops"] == 2
    assert np.isclose(g["worst_margin"], 0.5) and g["shops_over_20s"] == 1

    # Before any action: no end cell, no tool, not in a burst. Early game: the ramp is 1.
    planes, glob = encode(_frame(day=3), PREV0, trips_60s=0)
    tail = [C[n] for n in ("prev_end", "tool_draw", "tool_point", "tool_upgrade", "tool_wait", "in_burst")]
    assert not planes[tail].any()
    g = dict(zip(GLOBALS_IN, glob.tolist()))
    assert g["ramp"] == 1 and g["worst_margin"] == 1 and g["n_shops"] == 0
    planes, _ = encode(_frame(), PrevAction((7, 7), "wait", False), trips_60s=0)
    assert planes[C["tool_wait"]].all() and not planes[C["in_burst"]].any() and planes[C["prev_end"], 7, 7] == 1


def test_trips_last_60s():
    times = np.arange(0, 200, dtype=np.float64)
    trips = (np.arange(200) // 2).astype(np.int32)  # one trip every 2 s
    assert trips_last_60s(times, trips, 0) == 0
    assert trips_last_60s(times, trips, 30) == 15  # clipped at the game start
    assert trips_last_60s(times, trips, 150) == trips[150] - trips[90] == 30


def test_no_banned_input():
    params = inspect.signature(encode).parameters
    assert list(params) == ["frame", "prev", "flood", "trips_60s"]
    assert params["frame"].annotation in (Frame, "Frame")
    source = inspect.getsource(encode_module)
    found = sorted(k for k in BANNED if re.search(rf"\b{k}\b", source))
    assert not found, f"banned observation key names in encode.py: {found}"


def test_encode_speed():
    frame, prev = _busy_frame(), PrevAction((5, 4), "draw", True)
    encode(frame, prev, trips_60s=12)  # warm-up
    times = []
    for _ in range(300):
        t0 = time.perf_counter()
        encode(frame, prev, trips_60s=12)
        times.append(time.perf_counter() - t0)
    median_ms = statistics.median(times) * 1e3
    assert median_ms <= 2.0, f"encode median {median_ms:.2f} ms per frame"
