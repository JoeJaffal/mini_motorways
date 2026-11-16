"""Labels: canonical BC target sets (equivalent strokes on the same line, legal only: ruling R11), burst sets read
from the teacher's intended moves, and censored hazard labels."""
from pathlib import Path

import numpy as np
import pytest

from strokeq.actions import GLOBALS, N_DRAW, OFF_GLOBAL, Action, decode, encode
from strokeq.frames import frames_equal, stack, unstack
from strokeq.gamefile import GameFile, read_game
from strokeq.labels import (HORIZONS, _cells, _direction, _Walker, burst_set, equivalent_set, hazard_labels,
                            hazard_maps, new_links)
from strokeq.mask import legal_mask, reverse_duplicates
from strokeq.tests.test_encode import _building, _frame, _house, _shop

E, W_ = 0, 4  # DIRS indices of east and west
Y = 5
A, B, C = (10, Y), (11, Y), (13, Y)
WAIT_1 = OFF_GLOBAL + GLOBALS.index("WAIT_1")


def _draw(start, d, length):
    return encode(Action("draw", x=start[0], y=start[1], d=d, length=length))


def _row(x0, x1):
    return [(x, Y) for x in range(x0, x1 + 1)]


def _set(a) -> set[int]:
    return {int(v) for v in a}


def test_equivalent_set_reverse_and_overlap():
    a_to_c, b_to_c = _draw(A, E, 3), _draw(B, E, 2)
    c_to_a, c_to_b = _draw(C, W_, 3), _draw(C, W_, 2)

    # A road A-B exists: A->C and B->C add the same links (B-(12,5), (12,5)-C) and build the same tiles. Their
    # reverses are the same strokes drawn backward, which the mask drops (no house end), so the set holds neither.
    linked = _frame(roads=[A, B], links=[(A, B)], inv0=40, inv1=2)
    assert new_links(linked, _row(10, 13)) == new_links(linked, _row(11, 13)) == new_links(linked, _row(10, 13)[::-1])
    assert new_links(linked, _row(10, 13)) == {(B, (12, Y)), ((12, Y), C)}
    mask, dup = legal_mask(linked), reverse_duplicates(linked).ravel()
    assert mask[a_to_c] and mask[b_to_c] and not mask[c_to_a] and dup[c_to_a] and dup[c_to_b]
    assert _set(equivalent_set(linked, a_to_c)) == {a_to_c, b_to_c}
    assert _set(equivalent_set(linked, b_to_c)) == {a_to_c, b_to_c}
    assert _set(equivalent_set(linked, a_to_c, mask=mask)) == {a_to_c, b_to_c}

    # Without the A-B link, A->C also adds A-B, so B->C is not equivalent.
    unlinked = _frame(roads=[A, B], inv0=40, inv1=2)
    assert new_links(unlinked, _row(10, 13)) == {(A, B), (B, (12, Y)), ((12, Y), C)}
    assert _set(equivalent_set(unlinked, a_to_c)) == {a_to_c}

    # A is a house whose driveway (east) is linked to B: the mask keeps both directions of strokes with a house end,
    # and C->A ends in the house through its driveway without turning it, so it is equivalent; C->B is still dropped.
    house = _frame(buildings=[_house(0, 3, A[0], A[1], E)], roads=[B], links=[(A, B)], inv0=40, inv1=2)
    mask = legal_mask(house)
    assert mask[a_to_c] and mask[b_to_c] and mask[c_to_a] and not mask[c_to_b]
    assert _set(equivalent_set(house, a_to_c)) == {a_to_c, b_to_c, c_to_a}


def test_equivalent_set_stroke_into_house_turns_driveway():
    # A house at (14, 5) faces north. X->Y stops next to it; X->house adds no link the may_change rules see, but
    # DrawRoad turns the house's driveway west to the arriving road and links it (TrafficWorld.cs:306-307), so the
    # two strokes are not equivalent.
    x, y, h = (10, Y), (13, Y), (14, Y)
    frame = _frame(buildings=[_house(0, 3, h[0], h[1], 6)], roads=[x], inv0=40, inv1=2)
    x_to_y, x_to_h = _draw(x, E, 3), _draw(x, E, 4)
    assert legal_mask(frame)[x_to_h]
    assert new_links(frame, _row(10, 14)) == new_links(frame, _row(10, 13)) | {(y, h)}
    assert x_to_h not in _set(equivalent_set(frame, x_to_y))


def test_equivalent_set_non_draw_and_illegal():
    frame = _frame(roads=[A, B], links=[(A, B)], inv0=40, inv1=2)
    assert _set(equivalent_set(frame, WAIT_1)) == {WAIT_1}
    assert _set(equivalent_set(frame, N_DRAW + B[1] * 50 + B[0])) == {N_DRAW + B[1] * 50 + B[0]}
    with pytest.raises(ValueError, match="not legal"):
        equivalent_set(frame, _draw(A, E, 1))  # the link exists: a no-op stroke


def _game(decisions, intended, bursts, buildings, times, trips, terminated, seconds, failed_shop) -> GameFile:
    """A GameFile with one stored frame per decision (setting B), the given shops in every frame, and per-second
    rows at the decision times plus a final row at the end of the game."""
    n = len(decisions)
    frames = stack([_frame(buildings=buildings) for _ in range(n)])
    ps_time = np.asarray(list(times) + [seconds], dtype=np.float64)
    ps_trips = np.asarray(trips, dtype=np.int64)
    dec = np.zeros((n, 4), dtype=np.int32)
    dec[:, 0], dec[:, 1], dec[:, 2] = np.arange(n), decisions, 1
    s = "B"
    return GameFile(
        meta={"terminated": terminated, "seconds": float(seconds), "failed_shop": failed_shop},
        frame_step=np.arange(n, dtype=np.int32), decisions={s: dec},
        intended={s: np.asarray(intended, dtype=np.int32)},
        perturbed={s: np.asarray(decisions, dtype=np.int32) != np.asarray(intended, dtype=np.int32)},
        burst_id={s: np.asarray(bursts, dtype=np.int32)}, accepted={s: np.ones(n, dtype=bool)},
        per_second={"time": ps_time, "trips": ps_trips}, frames=frames, recording=None)


def test_burst_set():
    draw1, draw2, draw3 = _draw(A, E, 1), _draw(B, E, 1), _draw(C, E, 1)
    sent2 = _draw(C, E, 5)  # decision 1 was perturbed: burst sets follow the teacher's intended move
    shops = [_shop(3, 1, 20, 20, 2, 2, 20, 22, 2)]
    game = _game([draw1, sent2, WAIT_1, draw3], [draw1, draw2, WAIT_1, draw3], [0, 0, -1, 1], shops,
                 times=[1, 2, 3, 4], trips=[0, 0, 0, 0, 0], terminated=False, seconds=5, failed_shop=None)
    assert _set(burst_set(game, "B", 0)) == {draw1, draw2}
    assert _set(burst_set(game, "B", 1)) == {draw2}
    assert _set(burst_set(game, "B", 2)) == {WAIT_1}
    assert _set(burst_set(game, "B", 3)) == {draw3}


def _shop_row(hz, k, shop_id):
    rows = [r for r in range(hz["off"][k], hz["off"][k + 1]) if hz["shop_id"][r] == shop_id]
    assert len(rows) == 1
    return rows[0]


def test_hazard_censoring():
    assert HORIZONS == (60, 120, 300)
    shops = [_shop(3, 1, 20, 20, 2, 2, 20, 22, 2), _shop(5, 2, 30, 10, 2, 1, 30, 11, 2)]
    times = [1100, 1200, 1400, 1450]
    trips = [100, 110, 150, 160, 170]  # per row; the last row is the end of the game
    game = _game([WAIT_1] * 4, [WAIT_1] * 4, [-1] * 4, shops, times, trips, terminated=True, seconds=1500,
                 failed_shop=5)
    hz = hazard_labels(game, "B")
    h120 = HORIZONS.index(120)
    k1400, k1200 = times.index(1400), times.index(1200)
    r5, r3 = _shop_row(hz, k1400, 5), _shop_row(hz, k1400, 3)
    assert hz["overflow"][r5, h120] == 1 and hz["censor"][r5, h120] == 1
    assert hz["censor"][r3, h120] == 0
    r3 = _shop_row(hz, k1200, 3)
    assert hz["overflow"][r3, h120] == 0 and hz["censor"][r3, h120] == 1
    # Shop 5 at 1200 s fails 300 s later: not within 120 s, within 300 s; observed at every horizon.
    r5 = _shop_row(hz, k1200, 5)
    assert hz["overflow"][r5].tolist() == [0, 0, 1] and hz["censor"][r5].tolist() == [1, 1, 1]
    assert hz["footprint"][r5].tolist() == [30, 10, 2, 1]
    assert hz["gameover"].tolist() == [0, 1, 1, 1] and hz["gameover_mask"].tolist() == [1, 1, 1, 1]
    # Trips in the next 60 s: rows at or before t + 60; the game's end bounds a terminated game.
    assert hz["trips60"].tolist() == [0, 0, 10, 10] and hz["trips60_mask"].tolist() == [1, 1, 1, 1]

    target, weight = hazard_maps(hz, k1400)
    assert target.shape == weight.shape == (3, 30, 50)
    assert target[h120, 10, 30:32].tolist() == [1, 1] and weight[h120, 10, 30:32].tolist() == [0.5, 0.5]
    assert weight[h120, 20:22, 20:22].sum() == 0  # shop 3 is censored at 120 s
    assert weight[HORIZONS.index(300), 20:22, 20:22].sum() == 0
    assert weight[HORIZONS.index(60), 20:22, 20:22].sum() == pytest.approx(1.0)

    # A truncated game: every shop is censored where t + h passes the end, and so are game-over and trips.
    game = _game([WAIT_1] * 4, [WAIT_1] * 4, [-1] * 4, shops, times, trips, terminated=False, seconds=1500,
                 failed_shop=None)
    hz = hazard_labels(game, "B")
    r3, r5 = _shop_row(hz, k1400, 3), _shop_row(hz, k1400, 5)
    assert hz["censor"][r3].tolist() == hz["censor"][r5].tolist() == [1, 0, 0]
    assert hz["overflow"].sum() == 0
    assert hz["gameover"].sum() == 0
    assert hz["gameover_mask"].tolist() == [1, 1, 0, 0] and hz["trips60_mask"].tolist() == [1, 1, 1, 0]


# --- crossing diagonals follow Connect (ruling R35) ----------------------------------------------------------------

DATA = Path(__file__).resolve().parent / "data"
SQ = ((10, 10), (11, 11), (10, 11), (11, 10))  # a, c (the new diagonal) and crossA = (a.x, c.y), crossB = (c.x, a.y)


def _square(crossed=True, water=(), roundabout_at=None, buildings=()):
    """Road tiles on the 2x2 square SQ, the other diagonal crossA-crossB linked when crossed, water terrain at the
    given cells, and a roundabout whose ring holds roundabout_at (centre one row further out)."""
    a, c, xa, xb = SQ
    rounds = []
    if roundabout_at is not None:
        x, y = roundabout_at
        rounds = [(x, y - 1 if y == 10 else y + 1, 0)]
    f = _frame(buildings=buildings, roads=list(SQ), links=[(xa, xb)] if crossed else [], roundabouts=rounds,
               inv0=40, inv1=2)
    for x, y in water:
        f.terrain[y, x] = 1
    return f


def _crosses(frame) -> bool:
    a, c = SQ[0], SQ[1]
    return _Walker(frame)._crosses(a, c, _direction(a, c))


def test_crosses_land_crossing_is_allowed():
    # Connect builds a corner junction: the new diagonal gets its link, also through the walk.
    f = _square()
    assert not _crosses(f)
    assert new_links(f, SQ[:2]) == {SQ[:2]}
    assert not _crosses(_square(water=SQ[2:]))  # water only at crossA/crossB: Connect reads water at from/to only
    assert not _crosses(_square(crossed=False))  # no other diagonal: nothing to cross


@pytest.mark.parametrize("end", [0, 1])
def test_crosses_water_end_refused(end):
    f = _square(water=[SQ[end]])
    assert _crosses(f)
    assert new_links(f, SQ[:2]) == frozenset()


@pytest.mark.parametrize("corner", range(4))
def test_crosses_roundabout_corner_refused(corner):
    f = _square(roundabout_at=SQ[corner])
    assert _crosses(f)
    assert not _crosses(_square(crossed=False, roundabout_at=SQ[corner]))


@pytest.mark.parametrize("pair", [(0, 1), (2, 3)])
def test_crosses_shared_lot_transit_refused(pair):
    # A synthetic shared lot (two entrances) whose entrances are the two ends of one diagonal. Real shared lots put
    # their entrances 3 cells apart (SharedCarparks.cs LotCell along 0 and 3), so this clause never fires in games.
    (x0, y0), (x1, y1) = SQ[pair[0]], SQ[pair[1]]
    lot = _building(id=0, color=0, is_house=0, x=20, y=20, w=3, h=4, driveway_dir=6,
                    e0_x=x0, e0_y=y0, e0_dir=6, e1_x=x1, e1_y=y1, e1_dir=2)
    assert _crosses(_square(buildings=[lot]))
    one = _shop(0, 0, 20, 20, 2, 2, x0, y0, 6)  # a shop with one entrance is no shared lot
    assert not _crosses(_square(buildings=[one, _house(1, 0, x1, y1, 6)]))


def _fixture():
    z = np.load(DATA / "r21_pairs.npz")
    frames = {k[2:]: z[k] for k in z.files if k.startswith("f_")}
    return z["decisions"], z["pairs"], frames


def test_r21_k338_equivalent_set_shrinks():
    """Seed 50899 decision k=338 (setting B), the R21 failure: the teacher's draw 156128 ((9,12)->(10,11)) and the
    longer draws on its line that reach road cell (11,10) differ, because those also cross the existing diagonal
    (10,10)-(11,11) on land, which the host links and pays for. Only 143456 (judged equal by the host) stays."""
    dec, _, frames = _fixture()
    n = [tuple(d) for d in dec.tolist()].index((50899, 338))
    frame = unstack(frames, n)
    stored = Path("output/strokeq/games/w1-clean/50899.npz")
    if stored.exists():  # the fixture frame is the stored frame (the game files live only in output/)
        g = read_game(stored)
        assert frames_equal(frame, g.frame(g.decisions["B"][338, 0])) and int(g.intended["B"][338]) == 156128
    eq = _set(equivalent_set(frame, 156128, legal_mask(frame, "B")))
    assert eq == {156128, 143456}
    assert not eq & {156129, 156130, 118370, 130913}


def test_walker_agrees_with_host_on_r21_pairs():
    """Every pair the R21 run judged (213, output/strokeq/r21/pairs.jsonl, copied into data/r21_pairs.npz by
    data/make_r21_pairs.py): the walker's effect of j equals its effect of i exactly when the host's network after
    j equalled the network after i."""
    dec, pairs, frames = _fixture()
    assert len(pairs) == 213 and (pairs[:, 3] == 0).sum() == 4  # the four mismatches of 50899 k=338 are in
    walkers = {}
    wrong = []
    for n, i, j, equal in pairs.tolist():
        w = walkers.get(n) or walkers.setdefault(n, _Walker(unstack(frames, n)))
        ai, aj = decode(i), decode(j)
        same = w.effect(_cells(ai.x, ai.y, ai.d, ai.length)) == w.effect(_cells(aj.x, aj.y, aj.d, aj.length))
        if same != bool(equal):
            wrong.append((tuple(dec[n]), i, j, equal))
    assert not wrong


# --- Connect's water rule and DrawRoad's bridge gate after a stroke's first change (R35 review) ----------------------

def _water_row(water, roads=(), links=(), buildings=()):
    """A land map with road tiles, links and buildings, and water terrain at the given cells (no tile unless given
    in roads)."""
    f = _frame(buildings=buildings, roads=roads, links=links, inv0=40, inv1=2)
    for x, y in water:
        f.terrain[y, x] = 1
    return f


def _effect(frame, start, d, length):
    return _Walker(frame).effect(_cells(start[0], start[1], d, length))


def test_water_crossing_land_to_land_builds_every_tile_and_link():
    # land -> water -> water -> land: each link from a water tile starts from a road the stroke itself just built.
    f = _water_row(water=[(11, Y), (12, Y)], roads=[(10, Y), (13, Y)])
    links, tiles, _ = _effect(f, (10, Y), E, 3)
    assert tiles == {(11, Y), (12, Y)}
    assert links == {((10, Y), (11, Y)), ((11, Y), (12, Y)), ((12, Y), (13, Y))}
    assert _effect(f, (13, Y), W_, 3)[:2] == (links, tiles)


def test_link_out_of_an_empty_water_tile_is_refused():
    # A house at (10, 5) faces west and is linked to road (9, 5). A stroke from (9, 5) east builds the bridge tile
    # (11, 5) (the gate reads the land link (10, 5) -> (11, 5)), but that link fails ValidParcelLink, so (11, 5) has
    # no road and Connect refuses (11, 5) -> (12, 5) (WaterLinkViolation). Drawn the other way, (12, 5) -> (11, 5) is
    # a link from land onto the new tile and forms.
    hx = 10
    f = _water_row(water=[(11, Y)], roads=[(9, Y), (12, Y)], links=[((9, Y), (hx, Y))],
                   buildings=[_house(0, 3, hx, Y, W_)])
    east = _effect(f, (9, Y), E, 3)
    assert east == (frozenset(), frozenset({(11, Y)}), frozenset())
    west = _effect(f, (12, Y), W_, 1)
    assert west == (frozenset({((11, Y), (12, Y))}), frozenset({(11, Y)}), frozenset())
    assert _effect(f, (12, Y), W_, 2) == west  # into the house: (11, 5) -> (10, 5) fails ValidParcelLink, no turn
    i = _draw((12, Y), W_, 1)
    eq = _set(equivalent_set(f, i))
    assert _draw((12, Y), W_, 2) in eq and _draw((9, Y), E, 3) not in eq


def test_bridge_gate_refuses_a_tile_after_a_full_water_tile():
    # Water road (11, 5) already holds two roads (north and south): Connect refuses (10, 5) -> (11, 5), and the gate
    # builds no tile at (12, 5) after it, so the stroke from (10, 5) to (13, 5) changes nothing.
    full = (11, Y)
    f = _water_row(water=[full, (12, Y)], roads=[(10, Y), full, (11, Y - 1), (11, Y + 1), (13, Y)],
                   links=[((11, Y - 1), full), (full, (11, Y + 1))])
    assert _effect(f, (10, Y), E, 3) == (frozenset(), frozenset(), frozenset())
    # With one road on (11, 5) the stroke links into it, which gives it a second road, and the gate then refuses the
    # tile at (12, 5): (11, 5) -> (12, 5) would give (11, 5) a third.
    g = _water_row(water=[full, (12, Y)], roads=[(10, Y), full, (11, Y - 1), (13, Y)], links=[((11, Y - 1), full)])
    assert _effect(g, (10, Y), E, 3) == (frozenset({((10, Y), full)}), frozenset(), frozenset())


def _review_fixture():
    z = np.load(DATA / "r35_review_50112_k27.npz")
    return int(z["i"]), z["host"], unstack({k[2:]: z[k] for k in z.files if k.startswith("f_")}, 0)


def test_r35_review_50112_k27_equivalent_set_shrinks():
    """Seed 50112 decision k=27 (setting B), the R35 review's host-confirmed case: the teacher's draw 223616
    ((23,17) -> (22,17), land onto new water) builds the bridge tile and the link. The long eastward strokes from
    (13..20, 17) also build the tile (22,17), but their link out of house (21,17) fails, so (22,17) has no road and
    the host refuses (22,17) -> (23,17). The host judged all 8 of them different and 223617 equal."""
    i, host, frame = _review_fixture()
    stored = Path("output/strokeq/games/w1-clean/50112.npz")
    if stored.exists():  # the fixture frame is the stored frame (the game files live only in output/)
        g = read_game(stored)
        assert frames_equal(frame, g.frame(g.decisions["B"][27, 0])) and int(g.intended["B"][27]) == i
    eq = _set(equivalent_set(frame, i, legal_mask(frame, "B")))
    assert eq == {i} | {j for j, equal in host.tolist() if equal} == {223616, 223617}
    w, a = _Walker(frame), decode(i)
    ei = w.effect(_cells(a.x, a.y, a.d, a.length))
    for j, equal in host.tolist():
        b = decode(j)
        assert (w.effect(_cells(b.x, b.y, b.d, b.length)) == ei) == bool(equal), j


# --- native joins recomputed after a stroke's driveway turns (R37) ------------------------------------------------

S_, N_ = 2, 6  # DIRS indices of south and north


def test_walker_traversability_splits_into_base_and_native_join():
    # The walker's CanTraverse is mask._Map's, split so that a turn can move a native-join count: the base term (no
    # NativeJoinAt) OR a count of 2+ on an unblocked non-centre cell, on synthetic frames and on the stored frame.
    frames = [_join_frame(), _loss_frame(), _review_fixture()[2], _r37_fixture()[2]]
    for f in frames:
        w = _Walker(f)
        join = np.zeros_like(w.m.can_traverse)
        for (x, y), n in w.join_ends.items():
            if 0 <= x < 50 and 0 <= y < 30:
                join[y, x] = n >= 2
        assert np.array_equal(w.trav_base | (w.join_ok & join), w.m.can_traverse)
        assert all(w.can_traverse((x, y), {}) == w.m.can_traverse[y, x] for y in range(30) for x in range(50))


def _join_frame():
    """House H (10, 5) faces north; house G (11, 4) faces south, so its driveway ends at (11, 5). Turning H east makes
    (11, 5) the driveway end of both: a native join."""
    return _frame(buildings=[_house(0, 3, 10, Y, N_), _house(1, 3, 11, Y - 1, S_)], inv0=40, inv1=2)


def _loss_frame():
    """Road (10, 5); house B (11, 5) faces east and house G (12, 4) faces south, so (12, 5) is a native join with no
    tile. A stroke into B from the west turns B toward it, and (12, 5) stops being a join."""
    return _frame(buildings=[_house(0, 3, 11, Y, E), _house(1, 3, 12, Y - 1, S_)], roads=[(10, Y)], inv0=40, inv1=2)


def test_turn_moves_native_join_count():
    w = _Walker(_join_frame())
    assert (10, Y) in w.join_house and (11, Y - 1) in w.join_house
    assert w.join_ends[(11, Y)] == 1 and not w.can_traverse((11, Y), {})
    assert w.can_traverse((11, Y), {(10, Y - 1): -1, (11, Y): 1})
    v = _Walker(_loss_frame())
    assert v.join_ends[(12, Y)] == 2 and v.can_traverse((12, Y), {})
    assert not v.can_traverse((12, Y), {(12, Y): -1, (10, Y): 1})


def test_start_turn_makes_a_native_join_that_needs_no_tile():
    # H -> (12, 5): SetHouseDriveway turns H east first, so (11, 5) is a native join that the host traverses (and
    # AttachNativeDrivewaysAt links) without a tile. (12, 5) -> H reaches (11, 5) before the turn and builds a tile.
    f = _join_frame()
    fwd = _effect(f, (10, Y), E, 2)
    rev = _effect(f, (12, Y), W_, 2)
    assert fwd == (frozenset({((10, Y), (11, Y)), ((11, Y), (12, Y))}), frozenset({(12, Y)}), frozenset({((10, Y), E)}))
    assert rev == (fwd[0], frozenset({(11, Y), (12, Y)}), fwd[2])
    i, j = _draw((10, Y), E, 2), _draw((12, Y), W_, 2)
    mask = legal_mask(f)
    assert mask[i] and mask[j]
    assert j not in _set(equivalent_set(f, i, mask)) and i not in _set(equivalent_set(f, j, mask))


def test_entry_turn_ends_a_native_join_which_then_gets_a_tile():
    # (9, 5) -> B: B turns west toward (10, 5), so (12, 5) is no longer a native join; going on to (12, 5) builds a
    # road tile there (no link: B's driveway now points west). The walker on the frame's static CanTraverse saw
    # (12, 5) as traversable and called the two strokes equivalent.
    f = _loss_frame()
    short, long_ = _effect(f, (9, Y), E, 2), _effect(f, (9, Y), E, 3)
    assert short == (frozenset({((9, Y), (10, Y)), ((10, Y), (11, Y))}), frozenset({(9, Y)}), frozenset({((11, Y), W_)}))
    assert long_ == (short[0], frozenset({(9, Y), (12, Y)}), short[2])
    i, j = _draw((9, Y), E, 2), _draw((9, Y), E, 3)
    mask = legal_mask(f)
    assert mask[i] and mask[j] and j not in _set(equivalent_set(f, i, mask))


def _r37_fixture():
    z = np.load(DATA / "r37_native_join_50710_k340.npz")
    return int(z["i"]), z["host"], unstack({k[2:]: z[k] for k in z.files if k.startswith("f_")}, 0)


def test_r37_50710_k340_equivalent_set_matches_host():
    """Seed 50710 decision k=340 (setting B), found by the R21 re-run on sq1-v4 and host-confirmed (R37): the
    teacher's draw 87393 ((41,6) -> (39,8)) turns house 73's driveway south-west first, which makes (40,7) the
    driveway end of houses 73 and 74, a native join the host traverses without a tile. Its reverse 112609 reaches
    (40,7) before the turn and builds a road tile there; the host judged it different."""
    i, host, frame = _r37_fixture()
    stored = Path("output/strokeq/games/w1-clean/50710.npz")
    if stored.exists():  # the fixture frame is the stored frame (the game files live only in output/)
        g = read_game(stored)
        assert frames_equal(frame, g.frame(g.decisions["B"][340, 0])) and int(g.intended["B"][340]) == i
    eq = _set(equivalent_set(frame, i, legal_mask(frame, "B")))
    assert eq == {i} | {j for j, equal in host.tolist() if equal} == {87393}
    w, a = _Walker(frame), decode(i)
    ei = w.effect(_cells(a.x, a.y, a.d, a.length))
    assert ei == (frozenset({((40, 7), (41, 6)), ((39, 8), (40, 7))}), frozenset({(39, 8)}), frozenset({((41, 6), 3)}))
    for j, equal in host.tolist():
        b = decode(j)
        assert (w.effect(_cells(b.x, b.y, b.d, b.length)) == ei) == bool(equal), j


def test_r37_50710_entry_turn_loss_matches_host():
    """The loss geometry on the same stored frame, host-checked (R37): house (37,6) faces east toward (38,6), a
    tileless native join. Strokes eastward into (37,6) turn it west; those that go on to (38,6) build a road tile
    there, so the host judged them different, while strokes that stop at (37,6) (or start in it) stay equal. The
    walker on the frame's static CanTraverse called all of them equal."""
    _, _, frame = _r37_fixture()
    loss = np.load(DATA / "r37_native_join_50710_k340.npz")["loss"]
    mask = legal_mask(frame, "B")
    for i in sorted({int(i) for i in loss[:, 0]}):
        eq = _set(equivalent_set(frame, i, mask))
        for j, equal in ((int(j), bool(e)) for a, j, e in loss.tolist() if a == i):
            assert (j in eq) == equal, (i, j)
