"""Training labels: canonical BC target sets, burst sets and censored hazard labels.

equivalent_set (rulings R2, R11) widens the teacher's draw to every legal draw on the same line, both directions,
lengths 1..MAXLEN, that has the same physical effect: the same new links, the same new tiles and the same house
driveway turns. The effect comes from a walk over the stroke's cells that follows TrafficWorld.DrawRoad with the
predicates of strokeq.mask (the may_change rules), except for crossing diagonals and for the water rule after a
stroke's first change, which follow Connect and DrawRoad (ruling R35 and its review):

    a stroke from a house sets its driveway toward the second cell (SetHouseDriveway; nothing when the cell outside
    is not clear, which the mask rules out for legal strokes);
    a step into a house cell through a side other than its driveway turns the driveway back toward the arriving
    cell when that cell is clear (TrafficWorld.cs:306-307);
    CanTraverse reads NativeJoinAt (NativeDriveways.cs:8-23: a cell that is the driveway end of two or more access
    cells), which the host recomputes after every Changed(), so after a driveway turn earlier in the stroke: a turn
    moves the house's driveway end, and a tileless cell can become traversable (a stroke out of a house that turns
    it toward a cell another driveway already ends at: no tile there, AttachNativeDrivewaysAt links it) or stop
    being traversable (a stroke into a house that turns it away from such a cell: the cell after the house then
    gets a tile). The walk keeps NativeJoinAt as counts and moves one per turn (ruling R37, seed 50710 k=340);
    a cell that cannot be traversed gets a new tile when DrawMayChange's "new tile" test holds, except a bridge
    that DrawRoad's gate refuses (TrafficWorld.cs:309-311): on the stroke's first cell or after a broken step (no
    previous cell), or when the link from the previous cell would break the water rule below; any untraversable
    cell that gets no tile breaks the stroke;
    consecutive traversable cells gain a link when they have none, the link is a valid parcel link under the
    driveways so far, Connect's water rule allows it (WaterLinkViolation, MaterialInventory.cs:89-96: no water end
    with two roads already, no link starting from a water tile without a road; roads count the stroke's own earlier
    links, and the rule reads the drawing direction), and a diagonal is not refused by Connect's crossing rule
    (_Walker._crosses): a diagonal across
    an existing diagonal of the same 2x2 square is refused only when an end of the new link is water, a corner of the
    square is a roundabout cell, or either diagonal is a transit between two entrances of one shared lot. A land
    crossing is a corner junction and gets its link (TrafficWorld.cs:250-257, OriginalReference; OriginalMovement.cs
    SplitsCorner).

The crossing rule is where the walk and may_change part: DrawMayChange (DrawDiagnostics.cs:40-42, ported as is in
mask.py) refuses every crossing, so a stroke whose only change is a land crossing is masked, while the walk counts the
link Connect builds and pays for. R21 found the old walk (which refused every crossing, as may_change does) dropping
such links (ruling R35).
The water rule is where they part too: the mask (strict may_change) applies it to a stroke's first change only, so
legal strokes reach it on later steps, where it depends on the stroke so far and on its direction. A rule that
refuses a link for one stroke and not for another on the same line changes which strokes have equal effects, so
leaving it out of the walk can make a set too wide, not only too narrow (the R35 review, seed 50112 k=27: a bridge
tile whose land link fails, then a refused link out of that empty water tile, which the old walk counted). The water
rule's exemption for erased-but-used links (retiredConnectionConcrete) is not in the frame and is left out.
RoundaboutAllowsConnection is left out (C# reading only; no w1 frame holds a roundabout): it is checked both ways
and reads nothing a stroke changes, so every stroke over a given pair of cells gets the same verdict. Its one reach
into the stroke's state is a link it refuses that has a water end: the walk would count that road toward the water
rule.
Native joins are where they part as well (ruling R37): may_change reads NativeJoinAt on the pre-stroke map, as
DrawMayChange does. NativeJoinAt moves only with a driveway turn, and a stroke that turns a driveway always changes the
network in DrawRoad (the turn's AttachNativeDrivewaysAt or the Build of the outside cell links the house, and Connect
then accepts), so a stale join never makes a no-op stroke legal; it only changes which strokes have equal effects.
The links AttachNativeDrivewaysAt and Build make for access cells off the stroke (another house's driveway into a
new join or tile) are not counted, as before R37: they follow from the stroke's tiles and turns.
Legal strokes fit the road and bridge stock (draw_mask), so the stock never cuts a link.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

import numpy as np

from evolved_rules.state import DIRS
from strokeq.actions import MAXLEN, N_DRAW, decode
from strokeq.frames import B_COLS, H, W, Frame
from strokeq.mask import _ACCESS_COLS, NONE, _Map, legal_mask

if TYPE_CHECKING:  # type hints only: gamefile imports strokeq.teacher, which play processes must not load
    from strokeq.gamefile import GameFile

HORIZONS = (60, 120, 300)  # hazard horizons, game-seconds
GAMEOVER_HORIZON = 300
TRIPS_HORIZON = 60

Cell = tuple[int, int]
Link = tuple[Cell, Cell]  # the two cells in sorted (x, y) order

_B = {name: i for i, name in enumerate(B_COLS)}


def _direction(a: Cell, b: Cell) -> int:
    return DIRS.index(((b[0] > a[0]) - (b[0] < a[0]), (b[1] > a[1]) - (b[1] < a[1])))


class _Walker:
    """The effect of strokes on one frame: (new links, new tiles, driveway turns), each a frozenset."""

    def __init__(self, frame: Frame):
        m = self.m = _Map(frame)
        # SetHouseDriveway's test of the cell outside the house.
        self.clear = m.playable & ~m.blocked & ~m.water & ~m.in_building & ~m.pending & ~m.round_centre
        # SharedTransitBetween(p, q) (SharedCarparkTransit.cs:8-12) reads AccessBuildingAt(p), the first building in
        # observation order with p among its access cells, and holds when that building is a shared lot with q among
        # its access cells too. A shared lot is a shop with two or more entrances (SharedCarparks.cs:43-51; other
        # shops and houses have one). Per access cell: the access cells of its first building when that is a shared
        # lot, else an empty set.
        self.lot_access: dict[Cell, frozenset[Cell]] = {}
        for row in frame.buildings:
            acc = [(int(row[cx]), int(row[cy])) for cx, cy, _ in _ACCESS_COLS if row[cx] >= 0]
            shared = frozenset(acc) if not row[_B["is_house"]] and len(acc) >= 2 else frozenset()
            for c in acc:
                self.lot_access.setdefault(c, shared)
        # NativeJoinAt (NativeDriveways.cs:8-23), kept as counts so that a driveway turn can move one: join_ends[c] is
        # the number of distinct access cells whose driveway ends at c (each access cell counted once, with the
        # direction of the first building that lists it, as _Map counts them); a cell with 2 or more is a native join.
        # join_house holds the house cells whose own driveway is the one counted for that cell, so that
        # SetHouseDriveway moves its count from the old end to the new one. The host recomputes NativeJoinAt after
        # every Changed(), so a turn early in a stroke changes which later cells CanTraverse admits.
        self.join_ends: dict[Cell, int] = {}
        self.join_house: set[Cell] = set()
        seen: set[Cell] = set()
        for row in frame.buildings:
            for cx, cy, cd in _ACCESS_COLS:
                if row[cx] < 0:
                    break  # unused slots are -1
                c = (int(row[cx]), int(row[cy]))
                if c in seen:
                    continue
                seen.add(c)
                d = int(row[cd])
                e = (c[0] + DIRS[d][0], c[1] + DIRS[d][1])
                self.join_ends[e] = self.join_ends.get(e, 0) + 1
                if row[_B["is_house"]] and c == (int(row[_B["x"]]), int(row[_B["y"]])):
                    self.join_house.add(c)
        # CanTraverse without its NativeJoinAt term, and the cells where that term can make a difference.
        self.trav_base = ~m.blocked & ~m.round_centre & (m.access | ((m.infra != NONE) & ~m.pending))
        self.join_ok = ~m.blocked & ~m.round_centre

    def can_traverse(self, c: Cell, moved: dict[Cell, int]) -> bool:
        """CanTraverse(c) after the driveway turns of a stroke so far; moved holds their changes to join_ends."""
        x, y = c
        if not moved:
            return bool(self.m.can_traverse[y, x])
        if self.trav_base[y, x]:
            return True
        return bool(self.join_ok[y, x]) and self.join_ends.get(c, 0) + moved.get(c, 0) >= 2

    def effect(self, cells: list[Cell]) -> tuple[frozenset[Link], frozenset[Cell], frozenset[tuple[Cell, int]]]:
        m = self.m
        drive: dict[Cell, int] = {}  # house cell -> driveway direction after turns so far
        links, tiles = set(), set()

        def access_dir(p: Cell) -> int:
            return drive.get(p, int(m.access_dir[p[1], p[0]]))

        def parcel_ok(a: Cell, b: Cell) -> bool:  # ValidParcelLink
            for p, q in ((a, b), (b, a)):
                if m.in_building[p[1], p[0]]:
                    d = access_dir(p)
                    if d < 0 or (p[0] + DIRS[d][0], p[1] + DIRS[d][1]) != q:
                        return False
            return True

        moved: dict[Cell, int] = {}  # changes to join_ends made by this stroke's driveway turns

        def turn(house: Cell, d: int) -> bool:  # SetHouseDriveway
            ox, oy = house[0] + DIRS[d][0], house[1] + DIRS[d][1]
            if not (0 <= ox < W and 0 <= oy < H and self.clear[oy, ox]):
                return False
            old = access_dir(house)
            if d != old:
                drive[house] = d
                if old >= 0 and house in self.join_house:  # NativeJoinAt follows the new driveway end
                    a, b = (house[0] + DIRS[old][0], house[1] + DIRS[old][1]), (ox, oy)
                    moved[a], moved[b] = moved.get(a, 0) - 1, moved.get(b, 0) + 1
            return True

        # Degree(c) after the links this stroke has added so far (the stroke's own links count for the water rule).
        deg: dict[Cell, int] = {}

        def degree(p: Cell) -> int:
            return deg.get(p, int(m.degree[p[1], p[0]]))

        def water_refuses(a: Cell, b: Cell) -> bool:
            """WaterLinkViolation(a, b) != null (MaterialInventory.cs:89-96), in drawing order a -> b: a water end
            would get a third road, or the link starts from a water tile with no road. The exemption and the extra
            count for erased-but-used links (retiredConnectionConcrete) are not in the frame, so they are left out."""
            wa, wb = m.water[a[1], a[0]], m.water[b[1], b[0]]
            return bool((wa and degree(a) != 1) or (wb and degree(b) > 1))

        x0, y0 = cells[0]
        if m.house[y0, x0] and len(cells) > 1 and not turn(cells[0], _direction(cells[0], cells[1])):
            return frozenset(), frozenset(), frozenset()
        prev: Cell | None = None
        for c in cells:
            x, y = c
            if prev is not None and m.house[y, x] and not parcel_ok(prev, c):
                turn(c, _direction(c, prev))
            if not self.can_traverse(c, moved):
                # DrawRoad's bridge gate (TrafficWorld.cs:309-311): no bridge tile without a previous cell, or when
                # the link from it would break the water rule; the stroke goes on from the next cell.
                if (m.water[y, x] and (prev is None or water_refuses(prev, c))) or not m.buildable[y, x]:
                    prev = None
                    continue
                tiles.add(c)
            if prev is not None and parcel_ok(prev, c):
                d = _direction(prev, c)
                if (not (m.conn[prev[1], prev[0]] >> d) & 1 and not water_refuses(prev, c)
                        and not self._crosses(prev, c, d)):
                    links.add((prev, c) if prev < c else (c, prev))
                    deg[prev], deg[c] = degree(prev) + 1, degree(c) + 1
            prev = c
        turns = frozenset((h, d) for h, d in drive.items() if d != int(m.driveway[h[1], h[0]]))
        return frozenset(links), frozenset(tiles), turns

    def _shared_transit(self, p: Cell, q: Cell) -> bool:
        """SharedTransitBetween(p, q) != null."""
        return p != q and q in self.lot_access.get(p, ())

    def _crosses(self, a: Cell, c: Cell, d: int) -> bool:
        """Whether Connect refuses the diagonal a -> c for crossing the other diagonal of its 2x2 square
        (TrafficWorld.cs:250-257 under OriginalReference): only when that diagonal crossA = (a.x, c.y) -> crossB =
        (c.x, a.y) is linked and NOT (no water at a or c AND SplitsCorner(a, c) AND SplitsCorner(crossA, crossB)).
        SplitsCorner (OriginalMovement.cs:175-176) of a diagonal pair: no roundabout cell (RoundaboutAt: centre or
        ring) at either end, no motorway between them, no shared-lot transit between them. The motorway term is left
        out: StrokeQ builds no motorways (decision 3), so none exists in its games. A crossing on land with none of
        these is a corner junction: the host builds and pays for the link."""
        if d % 2 == 0:
            return False
        m = self.m
        xa, ya, xb, yb = a[0], c[1], c[0], a[1]  # crossA, crossB
        if not (m.conn[ya, xa] >> _direction((xa, ya), (xb, yb))) & 1:
            return False
        if m.water[a[1], a[0]] or m.water[c[1], c[0]]:
            return True
        if m.round_any[a[1], a[0]] or m.round_any[c[1], c[0]] or m.round_any[ya, xa] or m.round_any[yb, xb]:
            return True
        return self._shared_transit(a, c) or self._shared_transit((xa, ya), (xb, yb))


def _cells(x: int, y: int, d: int, length: int) -> list[Cell]:
    dx, dy = DIRS[d]
    return [(x + dx * k, y + dy * k) for k in range(length + 1)]


def new_links(frame: Frame, cells) -> frozenset[Link]:
    """The links the stroke over cells (consecutive (x, y) cells, in drawing order) would add, each as its two
    cells in sorted order."""
    return _Walker(frame).effect([tuple(map(int, c)) for c in cells])[0]


def equivalent_set(frame: Frame, i: int, mask: np.ndarray | None = None) -> np.ndarray:
    """The BC target set of action i in frame: for a draw, every draw on the same line (both directions, lengths
    1..MAXLEN) that is legal under legal_mask(frame) and has the same effect (new links, new tiles, driveway
    turns) as i; i itself included. Any other action gives [i]. mask is legal_mask(frame) when the caller already
    has it. ValueError for a draw that is not legal."""
    i = int(i)
    if not 0 <= i < N_DRAW:
        return np.asarray([i], dtype=np.int64)
    legal = legal_mask(frame) if mask is None else mask
    if not legal[i]:
        raise ValueError(f"action {i} ({decode(i)!r}) is not legal in this frame")
    a = decode(i)
    walker = _Walker(frame)
    target = walker.effect(_cells(a.x, a.y, a.d, a.length))

    dx, dy = DIRS[a.d]
    # The line's cells as positions t along direction a.d from the stroke's start; t ranges over the grid.
    ts = [t for t in range(-max(W, H), max(W, H) + 1) if 0 <= a.x + dx * t < W and 0 <= a.y + dy * t < H]
    lo, hi = ts[0], ts[-1]
    # An equivalent stroke covers every cell of the effect (a stroke with no effect leaves no constraint).
    touched = _effect_cells(target)
    span = [t for t in range(0, a.length + 1) if (a.x + dx * t, a.y + dy * t) in touched]
    need = (min(span), max(span)) if span else None
    out = []
    for t0 in ts:
        sx, sy = a.x + dx * t0, a.y + dy * t0
        for d, sign in ((a.d, 1), ((a.d + 4) % 8, -1)):
            for length in range(1, MAXLEN + 1):
                t1 = t0 + sign * length
                if not lo <= t1 <= hi:
                    break
                if need and (min(t0, t1) > need[0] or max(t0, t1) < need[1]):
                    continue
                j = ((sy * W + sx) * 8 + d) * MAXLEN + length - 1  # actions.encode's draw index
                if legal[j] and (j == i or walker.effect(_cells(sx, sy, d, length)) == target):
                    out.append(j)
    return np.unique(np.asarray(out, dtype=np.int64))


def _effect_cells(effect) -> set[Cell]:
    links, tiles, turns = effect
    return {c for link in links for c in link} | set(tiles) | {h for h, _ in turns}


def burst_set(game: GameFile, setting: str, k: int) -> np.ndarray:
    """Decision k's intended action plus the intended draws of every later decision in the same teacher burst
    (burst_id); just the intended action when it is a wait. Reads the teacher's intended moves, never the moves
    sent (later decisions of a burst may be perturbed)."""
    intended, bursts = game.intended[setting], game.burst_id[setting]
    b = int(bursts[k])
    if b < 0:
        return np.asarray([int(intended[k])], dtype=np.int64)
    later = np.flatnonzero((bursts == b) & (np.arange(len(bursts)) > k) & (intended < N_DRAW))
    return np.unique(np.concatenate([[int(intended[k])], intended[later]]).astype(np.int64))


def hazard_labels(game: GameFile, setting: str) -> dict[str, np.ndarray]:
    """Hazard labels of every decision of game under setting.

    Per decision k at time t (the time of its stored frame), per shop in that frame (rows off[k]:off[k + 1]):
    overflow[r, h] = 1 when the game terminates within HORIZONS[h] s with that shop as failed_shop
    (seconds - t <= h); censor[r, h] = 0 where the label is unknown: for every shop but the failing one once
    seconds - t < h on a terminated game, and for every shop when t + h is past the end of a truncated game.
    footprint[r] is the shop's (x, y, w, h). Per decision: gameover (terminates within 300 s) with gameover_mask
    (0 when t + 300 is past the end of a truncated game), and trips60 (trips completed by the last observation at
    or before t + 60, minus those at t) with trips60_mask (0 when t + 60 is past the end of a truncated game)."""
    meta = game.meta
    terminated, end, failed = bool(meta["terminated"]), float(meta["seconds"]), meta["failed_shop"]
    ps_time, ps_trips = game.per_second["time"], game.per_second["trips"]
    frame_idx = game.decisions[setting][:, 0]
    ps_row = game.frame_step[frame_idx]  # the observation each decision's frame was packed from
    t = ps_time[ps_row].astype(np.float64)
    left = end - t  # game-seconds from the decision to the end of the game

    b, b_off = game.frames["buildings"], game.frames["buildings_off"]
    shop_id, footprint, dec_of_row, off = [], [], [], [0]
    for k, f in enumerate(frame_idx):
        part = b[b_off[f]:b_off[f + 1]]
        shops = part[part[:, _B["is_house"]] == 0]
        shop_id.extend(shops[:, _B["id"]].astype(np.int32))
        footprint.extend(shops[:, [_B["x"], _B["y"], _B["w"], _B["h"]]].astype(np.int16))
        dec_of_row.extend([k] * len(shops))
        off.append(off[-1] + len(shops))
    shop_id = np.asarray(shop_id, dtype=np.int32)
    dec_of_row = np.asarray(dec_of_row, dtype=np.int64)
    horizons = np.asarray(HORIZONS, dtype=np.float64)[None, :]
    row_left = left[dec_of_row][:, None]

    if terminated and failed is not None:
        is_failed = (shop_id == int(failed))[:, None]
    else:
        is_failed = np.zeros((len(shop_id), 1), dtype=bool)
    overflow = is_failed & (row_left <= horizons)
    censor = is_failed | (row_left >= horizons)  # a truncated game has no failing shop

    later = np.searchsorted(ps_time, t + TRIPS_HORIZON, side="right") - 1
    return {
        "time": t.astype(np.float32),
        "off": np.asarray(off, dtype=np.int64),
        "shop_id": shop_id,
        "footprint": np.asarray(footprint, dtype=np.int16).reshape(-1, 4),
        "overflow": overflow.astype(np.float32),
        "censor": censor.astype(np.float32),
        "gameover": (terminated & (left <= GAMEOVER_HORIZON)).astype(np.float32),
        "gameover_mask": (terminated | (left >= GAMEOVER_HORIZON)).astype(np.float32),
        "trips60": (ps_trips[later] - ps_trips[ps_row]).astype(np.float32),
        "trips60_mask": (terminated | (left >= TRIPS_HORIZON)).astype(np.float32),
    }


def hazard_maps(hz: dict[str, np.ndarray], k: int) -> tuple[np.ndarray, np.ndarray]:
    """Decision k's hazard labels in footprint-cell form: (target, weight), each [len(HORIZONS), H, W] float32.
    target holds each shop's overflow label on its footprint cells; weight holds its censor value divided by its
    footprint area, so the weighted sum of a per-cell loss is the footprint mean per observed (shop, horizon)."""
    target = np.zeros((len(HORIZONS), H, W), dtype=np.float32)
    weight = np.zeros((len(HORIZONS), H, W), dtype=np.float32)
    for r in range(hz["off"][k], hz["off"][k + 1]):
        x, y, w, h = (int(v) for v in hz["footprint"][r])
        y0, y1, x0, x1 = max(0, y), min(H, y + h), max(0, x), min(W, x + w)
        if y1 <= y0 or x1 <= x0:
            continue
        target[:, y0:y1, x0:x1] = hz["overflow"][r][:, None, None]
        weight[:, y0:y1, x0:x1] = hz["censor"][r][:, None, None] / ((y1 - y0) * (x1 - x0))
    return target, weight
