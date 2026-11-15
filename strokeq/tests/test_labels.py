"""Labels: canonical BC target sets (equivalent strokes on the same line, legal only: ruling R11), burst sets read
from the teacher's intended moves, and censored hazard labels."""
import numpy as np
import pytest

from strokeq.actions import GLOBALS, N_DRAW, OFF_GLOBAL, Action, encode
from strokeq.frames import stack
from strokeq.gamefile import GameFile
from strokeq.labels import (HORIZONS, burst_set, equivalent_set, hazard_labels, hazard_maps, new_links)
from strokeq.mask import legal_mask, reverse_duplicates
from strokeq.tests.test_encode import _frame, _house, _shop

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
