"""gp-9 (plan 2026-11-28-gp9-stage1-plan.md): remove head and driveway-turn weight behind the removes/turns flags,
stub removal candidates, driveway turn routes, the parcel race fix and the gp-9 x0."""
from __future__ import annotations

import json
import re
from dataclasses import replace
from pathlib import Path

from evolved_rules import gp, linear
from evolved_rules.engine import canonical_text
from evolved_rules.evolve import text_hash

ROOT = Path(__file__).resolve().parents[1]
GP8 = ROOT / "final" / "gp8"
CSTAR_HASH = "ca8dbf764e44edab"


def _cma8():
    cfg = json.loads((GP8 / "runs" / "cma-8" / "config.json").read_text(encoding="utf-8"))
    fm = json.loads((GP8 / "runs" / "cma-8" / "final_mean.json").read_text(encoding="utf-8"))
    return linear.Space.from_json(cfg["space"]), linear.pad_x(fm["x"])


def _cstar() -> str:
    return canonical_text((GP8 / "challengers" / "cstar.txt").read_text(encoding="utf-8"))


# --- Task 1: layout, flags, text ------------------------------------------------------------------------------

def test_gp8_space_still_decodes_to_cstar():
    space, x = _cma8()
    assert len(x) == linear.DIM
    assert not space.removes and not space.turns
    text = linear.text_from_x(x, space)
    assert text == _cstar()
    assert text_hash(text) == CSTAR_HASH


def test_layout_grows_only_at_the_end():
    names = [n for _, n in linear.LAYOUT]
    tail = (["rm.bias"] + [f"rm.{t}" for t in gp.REMOVAL_TERMS + gp.REMOVAL_TERMS9] + ["priority.driveway_turn"]
            + ["mw.bias"] + [f"mw.{t}" for t in gp.MOTORWAY_TERMS[1:]])
    assert names[-len(tail):] == tail
    assert linear.INDEX["rm.bias"] in linear.UNIT_SCALE


def test_flags_line_omits_turns_when_off():
    assert gp.Flags(0, 1, 1).text() == "flags: clean=0 lights=1 roundabouts=1"
    assert gp.Flags(0, 1, 1, 1).text() == "flags: clean=0 lights=1 roundabouts=1 turns=1"
    assert gp.Flags(0, 1, 1).turns == 0
    on = _cstar().replace("roundabouts=1\n", "roundabouts=1 turns=1\n")
    ind = gp.individual_from_text(on)
    assert ind.flags.turns == 1
    assert gp.individual_text(ind) == on
    assert gp.TreePolicy(on).turns and not gp.TreePolicy(_cstar()).turns


def _space_with(space, **kw):
    return linear.Space(l_text=space.l_text, scales=space.scales, theta=space.theta, lights=space.lights,
                        roundabouts=space.roundabouts, masks=space.masks, slot_trees=space.slot_trees, **kw)


def test_removes_flag_writes_a_remove_sum_that_starts_shut():
    space, x = _cma8()
    x = list(x)
    x[linear.INDEX["rm.bias"]] = -5.0
    text = linear.text_from_x(x, _space_with(space, removes=True))
    remove = next(ln for ln in text.splitlines() if ln.startswith("remove:"))
    assert remove != f"remove: {gp.NEVER_REMOVE}" and "-5.0" in remove and "rm_is_stub" in remove
    p = gp.TreePolicy(text)
    assert p.removes
    f = dict.fromkeys(gp.REMOVE_TERMS, 0.0)
    assert p.remove(f) == -5.0
    assert linear.text_from_x(x, space).count(f"remove: {gp.NEVER_REMOVE}") == 1


def test_turns_flag_adds_the_driveway_turn_term_and_the_flag():
    space, x = _cma8()
    x = list(x)
    x[linear.INDEX["priority.driveway_turn"]] = -5.0
    text = linear.text_from_x(x, _space_with(space, turns=True))
    pri = text.splitlines()[0]
    assert re.search(r"mul\(-?[0-9.]+, driveway_turn\)", pri)
    assert "turns=1" in text
    assert linear.text_from_x(x, space) == _cstar()


def test_space_json_round_trips_the_new_flags():
    space, _ = _cma8()
    s2 = _space_with(space, removes=True, turns=True)
    back = linear.Space.from_json(s2.to_json())
    assert back.removes and back.turns and back == s2


# --- Task 2: stub removal candidates --------------------------------------------------------------------------

from evolved_rules.candidates import keeps_connections, removal_candidates  # noqa: E402
from evolved_rules.features import GameMemory, removal_features  # noqa: E402
from evolved_rules.state import parse_observation  # noqa: E402
from evolved_rules.tests.helpers import house, make_obs  # noqa: E402
from evolved_rules.tests.test_features import _links, _merge, _row, _shop  # noqa: E402

E = 0
# gp-3's fixture (test_gp3.ROADS): red house 1 drives east along row 11 to shop 5's doorstep (29, 11), plus a loop
# and the near-shop stub (29, 12). gp-9 adds a 3-tile spur (24, 12)-(24, 14) off the row, far from the shop, and a
# blue house 2 (no blue shop) whose driveway tile (11, 20) is a dead end linked to the house.
ROADS9 = _merge(_links(*_row(19, 30, 11)), _links((28, 11), (28, 10), (29, 10), (29, 11)),
                _links((29, 12), (29, 11)), _links((24, 11), (24, 12), (24, 13), (24, 14)),
                _links((10, 20), (11, 20)))


def _state9():
    return parse_observation(make_obs(buildings=[_shop(5, 0, 30, 10), house(1, 0, 19, 11, E), house(2, 1, 10, 20, E)],
                                      roads=ROADS9))


def test_dead_end_stub_is_a_candidate_with_its_refund():
    s = _state9()
    by_cell = {rc.cell: rc for rc in removal_candidates(s, stubs=True)}
    rc = by_cell[(24, 14)]
    assert rc.stub and rc.refund == 1
    assert (24, 13) not in by_cell  # not a dead end
    f = removal_features(s, rc, GameMemory())
    assert f["rm_is_stub"] == 1.0 and f["rm_refund"] == 1.0
    assert by_cell[(29, 12)].stub  # gp-3's near-shop stub is a dead end too


def test_a_tile_linked_to_a_house_is_never_a_stub():
    s = _state9()
    assert (11, 20) not in {rc.cell for rc in removal_candidates(s, stubs=True)}


def test_stubs_off_keeps_gp3_candidates_exactly():
    s = _state9()
    old = removal_candidates(s)
    assert [rc.cell for rc in old] == [(29, 10), (29, 12)]
    assert old == removal_candidates(s, stubs=False)
    assert not any(rc.stub for rc in old)


def test_stub_removal_never_disconnects():
    s = _state9()
    for rc in removal_candidates(s, stubs=True):
        assert keeps_connections(s, rc.cell)


def test_only_remove_trees_reading_stub_terms_get_stubs():
    space, x = _cma8()
    x = list(x)
    x[linear.INDEX["rm.bias"]] = -5.0
    assert gp.TreePolicy(linear.text_from_x(x, _space_with(space, removes=True))).stub_removal
    gp3 = gp.with_remove(gp.HAND_TEXT, "sub(rm_degree, 0.25)")
    assert gp.TreePolicy(gp3).removes and not gp.TreePolicy(gp3).stub_removal


# --- Task 3: driveway turn routes -----------------------------------------------------------------------------

from evolved_rules.candidates import route_candidates  # noqa: E402
from evolved_rules.planner7 import v7_features  # noqa: E402

W_ = 4  # west (DIRS order E, SE, S, SW, W, NW, N, NE)
# Red house 1 at (19, 11) faces west onto a dead road (18, 11)-(16, 11). Red shop 5 at (30, 10), doorstep (29, 11),
# with a road (22, 11)-(29, 11) that leads to it. The house's own east side (20, 11) is free.
TURN_ROADS = _merge(_links((19, 11), (18, 11), (17, 11), (16, 11)), _links(*_row(22, 30, 11)))


def _turn_state(terrain=None, extra=()):
    return parse_observation(make_obs(buildings=[_shop(5, 0, 30, 10), house(1, 0, 19, 11, W_), *extra],
                                      roads=TURN_ROADS, terrain=terrain))


def _house(s, hid=1):
    return next(b for b in s.buildings if b.id == hid)


def test_turn_route_leaves_by_a_new_side():
    s = _turn_state()
    h = _house(s)
    assert h.outside[0] == (18, 11)
    shop5 = next(b for b in s.buildings if b.id == 5)
    turn = [c for c in route_candidates(s, h, (shop5,), turns=True) if c.kind == "turn"]
    assert len(turn) == 1
    c = turn[0]
    assert c.path[0] == (19, 11) and c.path[1] != (18, 11) and c.driveway_turn == 1
    assert c.strokes[0].x == 19 and c.strokes[0].y == 11  # the first draw starts on the house: the host turns it
    assert 5 in c.shop_ids
    assert v7_features(c)["driveway_turn"] == 1.0
    assert all(v7_features(o)["driveway_turn"] == 0.0 for o in route_candidates(s, h, (shop5,)))


def test_turn_never_points_onto_water():
    around = [(18 + dx, 11 + dy) for dx in (0, 1, 2) for dy in (-1, 0, 1) if (dx, dy) not in ((1, 0), (0, 0))]
    water = {c: 1 for c in around}
    s = _turn_state(terrain=water)
    shop5 = next(b for b in s.buildings if b.id == 5)
    assert not [c for c in route_candidates(s, _house(s), (shop5,), turns=True) if c.kind == "turn"]


def test_turn_never_points_onto_a_building():
    # the free east side (20, 11) holds a blue house; the other sides are water
    around = [(18 + dx, 11 + dy) for dx in (0, 1, 2) for dy in (-1, 0, 1) if (dx, dy) not in ((1, 0), (0, 0), (2, 0))]
    s = _turn_state(terrain={c: 1 for c in around}, extra=(house(2, 1, 20, 11, 0),))
    shop5 = next(b for b in s.buildings if b.id == 5)
    assert not [c for c in route_candidates(s, _house(s), (shop5,), turns=True) if c.kind == "turn"]


def test_turns_off_is_unchanged():
    s = _turn_state()
    shop5 = next(b for b in s.buildings if b.id == 5)
    assert route_candidates(s, _house(s), (shop5,)) == route_candidates(s, _house(s), (shop5,), turns=False)


def test_an_unlinked_house_gets_no_turn_route():
    s = parse_observation(make_obs(buildings=[_shop(5, 0, 30, 10), house(1, 0, 19, 11, W_)],
                                   roads=_links(*_row(22, 30, 11))))
    shop5 = next(b for b in s.buildings if b.id == 5)
    assert not [c for c in route_candidates(s, _house(s), (shop5,), turns=True) if c.kind == "turn"]


# --- Task 4: parcel race ---------------------------------------------------------------------------------------

from evolved_rules.candidates import split_strokes, RouteCandidate  # noqa: E402
from evolved_rules.executor import execute_route  # noqa: E402

RACE_PATH = tuple((x, 11) for x in range(19, 25)) + ((24, 12), (24, 13), (24, 14))


class _RaceSession:
    """Accepts every command; after the first one a house has spawned on (24, 13), the second stroke's path."""

    def __init__(self):
        b = [_shop(5, 0, 30, 10), house(1, 0, 19, 11, E)]
        self.state = parse_observation(make_obs(buildings=b))
        self.after = parse_observation(make_obs(buildings=b + [house(3, 2, 24, 13, E)],
                                                roads=_links(*RACE_PATH[:6])))
        self.done, self.sent = False, []

    def command(self, request):
        self.sent.append(request)
        self.state = self.after
        return True, self.state


def test_a_route_stops_when_a_building_spawned_on_its_next_stroke():
    strokes = split_strokes(RACE_PATH)
    assert len(strokes) == 2
    cand = RouteCandidate(kind="attach", house_id=1, shop_ids=(5,), path=RACE_PATH, tiles_needed=8,
                          bridges_needed=0, turns=1, new_junctions=0, shared_cells=0, strokes=strokes)
    sess = _RaceSession()
    assert execute_route(sess, cand) is False
    assert len(sess.sent) == 1


# --- Task 5: x0 and game records -------------------------------------------------------------------------------

from evolved_rules.ops import x0_gp9  # noqa: E402


def test_x0_off_is_cstar_and_shut_starts_shut():
    x, space = x0_gp9.build(off=True)
    assert text_hash(linear.text_from_x(x, space)) == CSTAR_HASH
    x, space = x0_gp9.build(shut=True)
    text = linear.text_from_x(x, space)
    assert "turns=1" in text and "rm_is_stub" in text
    p = gp.TreePolicy(text)
    assert p.turns and p.removes and p.stub_removal
    assert p.remove({k: 1.0 for k in gp.REMOVE_TERMS}) == -5.0  # remove terms 0: never above 0
    assert all(abs(v) <= linear.BOUND for v in x)


def test_x0_launch_point_opens_the_heads_a_little():
    x, space = x0_gp9.build(rm_bias=-4.0, rm_stub=2.0, turn_x=-1.0)
    assert x[linear.INDEX["rm.bias"]] == -4.0 and x[linear.INDEX["rm.rm_is_stub"]] == 2.0
    w = linear.weights(x, space)
    assert w["priority.driveway_turn"] == -4.0  # x -1 at scale 4


def test_game_result_has_the_gp9_counts():
    from evolved_rules.agent import GameResult
    fields = set(GameResult.__dataclass_fields__)
    assert {"driveway_turns", "removals_stub", "removals_junction", "motorway_offers_taken",
            "motorway_stock_end", "bridges_built"} <= fields


# --- review fixes ---------------------------------------------------------------------------------------------

def test_shut_priority_equals_cstar_bitwise():
    import random
    cstar = gp.TreePolicy(_cstar())
    x, space = x0_gp9.build(shut=True)
    shut = gp.TreePolicy(linear.text_from_x(x, space))
    rng = random.Random(9)
    for _ in range(20000):
        f = {t: rng.uniform(-2, 2) * gp.SCALE[t] for t in gp.PRIORITY7_TERMS}
        f["driveway_turn"] = 0.0
        assert shut.priority(f) == cstar.priority(f)


def test_turn_routes_only_for_unconnected_houses():
    # house 1 faces west onto (18, 11), which is now linked on to the shop's road: it is served, so no turn route
    s = parse_observation(make_obs(buildings=[_shop(5, 0, 30, 10), house(1, 0, 19, 11, W_)],
                                   roads=_merge(_links((19, 11), (18, 11), (18, 12), (19, 12), (20, 12), (21, 11)),
                                                _links(*_row(21, 30, 11)))))
    h = _house(s)
    assert s.house_connected(h)
    shop5 = next(b for b in s.buildings if b.id == 5)
    assert not [c for c in route_candidates(s, h, (shop5,), turns=True) if c.kind == "turn"]


def test_the_race_check_ignores_buildings_that_were_there_when_the_route_started():
    # the M1's host test (test_session gapped stroke): a stroke across an existing building is still sent
    from evolved_rules.tests.test_gp3 import _Session
    s = parse_observation(make_obs(buildings=[_shop(5, 0, 30, 10), house(1, 0, 19, 11, E), house(3, 2, 22, 11, E)]))
    path = tuple((x, 11) for x in range(19, 26))
    cand = RouteCandidate(kind="direct", house_id=1, shop_ids=(5,), path=path, tiles_needed=6, bridges_needed=0,
                          turns=0, new_junctions=0, shared_cells=0, strokes=split_strokes(path))
    sess = _Session(s)
    execute_route(sess, cand)
    assert len(sess.sent) == 1
# --- Task 7 (stage 2): motorways in the state and in every connectivity check -------------------------------------

from evolved_rules.candidates import _astar, _served_colours  # noqa: E402

MW_A, MW_B = (11, 20), (22, 11)
# Red house 1 at (10, 20) links east to A = (11, 20), a motorway end on clear land (infra 0). The motorway runs to
# B = (22, 11), the west end of a road (22, 11)-(29, 11) that reaches red shop 5's doorstep (29, 11).
MW_ROADS = _merge(_links((10, 20), MW_A), _links(*_row(22, 30, 11)))


def _mw_state(motorways=((MW_A, MW_B),), extra_roads=None):
    roads = _merge(MW_ROADS, extra_roads) if extra_roads else MW_ROADS
    return parse_observation(make_obs(buildings=[_shop(5, 0, 30, 10), house(1, 0, 10, 20, E)], roads=roads,
                                      infra={MW_A: 0}, motorways=motorways))


def test_a_motorway_connects_its_two_ends():
    s = _mw_state()
    assert s.motorways and s.motorway_ends() == {MW_A, MW_B}
    assert s.house_connected(_house(s)) and MW_B in s.component((10, 20))
    assert not _mw_state(motorways=()).house_connected(_house(_mw_state(motorways=())))


def test_keeps_connections_sees_the_motorway():
    s = _mw_state()
    # (25, 11) is on the house's only way (through the motorway) to the shop
    assert not keeps_connections(s, (25, 11))


def test_routes_never_step_onto_a_motorway_end():
    # a second red house at (20, 14) with no road: its route may not use B or A as a cell
    s = parse_observation(make_obs(buildings=[_shop(5, 0, 30, 10), house(1, 0, 10, 20, E), house(2, 0, 20, 14, E)],
                                   roads=MW_ROADS, infra={MW_A: 0}, motorways=((MW_A, MW_B),)))
    h2 = _house(s, 2)
    shop5 = next(b for b in s.buildings if b.id == 5)
    for c in route_candidates(s, h2, (shop5,)):
        assert MW_A not in c.path and MW_B not in c.path


def test_a_motorway_end_is_never_a_removal_candidate():
    # B is a dead-end road tile; without the motorway it would be a stub
    s = _mw_state()
    assert MW_B not in {rc.cell for rc in removal_candidates(s, stubs=True)}


def test_an_unrelated_stub_stays_removable_next_to_a_motorway():
    s = _mw_state(extra_roads=_links((26, 11), (26, 12), (26, 13)))
    assert (26, 13) in {rc.cell for rc in removal_candidates(s, stubs=True)}


# --- Task 8 (stage 2): motorway candidate, head, flag, command ---------------------------------------------------

from evolved_rules.motorway import motorway_candidates, motorway_features, motorway_requests  # noqa: E402
from evolved_rules.session import _replayable  # noqa: E402


def _mw_target_state(stock=1):
    # red house 1 at (10, 20) facing east, no road; red shop 5 at (30, 10) with a road (22, 11)-(29, 11)
    return parse_observation(make_obs(buildings=[_shop(5, 0, 30, 10), house(1, 0, 10, 20, E)],
                                      roads=_links(*_row(22, 30, 11)), inventory=(25, 1, stock, 0, 0, 0)))


def test_a_motorway_candidate_joins_an_unserved_house_to_its_shop_network():
    s = _mw_target_state()
    (mc,) = motorway_candidates(s)
    assert (mc.house_id, mc.a, mc.b, mc.draw) == (1, (11, 20), (22, 11), True)
    assert mc.dist == 11 and mc.tiles_saved > 0
    f = motorway_features(s, mc)
    assert f["pl_is_motorway"] == 1.0 and f["mw_stock"] == 1.0
    assert motorway_requests(s, mc) == [
        {"command": "draw", "x": 10, "y": 20, "toX": 11, "toY": 20},
        {"command": "motorway", "x": 11, "y": 20, "toX": 22, "toY": 11}]
    assert all(_replayable(r) for r in motorway_requests(s, mc))


def test_no_motorway_candidates_without_stock():
    assert motorway_candidates(_mw_target_state(stock=0)) == []


def test_flags_write_motorways_only_when_on():
    assert gp.Flags(0, 1, 1, 0, 1).text() == "flags: clean=0 lights=1 roundabouts=1 motorways=1"
    assert gp.Flags(0, 1, 1, 1, 1).text() == "flags: clean=0 lights=1 roundabouts=1 turns=1 motorways=1"
    t = _cstar().replace("roundabouts=1\n", "roundabouts=1 motorways=1\n")
    assert gp.individual_text(gp.individual_from_text(t)) == t


def test_motorways_flag_adds_a_shut_place_branch():
    space, x = _cma8()
    x = list(x)
    x[linear.INDEX["mw.bias"]] = -5.0
    text = linear.text_from_x(x, _space_with(space, motorways=True))
    assert next(ln for ln in text.splitlines() if ln.startswith("place:")).startswith(
        "place: if_gt(pl_is_motorway, 0.5,")
    p = gp.TreePolicy(text)
    assert p.places_motorways and not gp.TreePolicy(_cstar()).places_motorways
    f = dict.fromkeys(gp.PLACE_TERMS, 1.0)
    assert p.place({**f, "pl_is_motorway": 1.0}) == -5.0 + 0.0
    assert linear.text_from_x(x, space) == _cstar()


def test_motorway_offer_std_opens_only_type_2():
    from evolved_rules import evolve7
    a = evolve7.cma_opts({"popsize": 24, "seed": 1, "tool_offer_std": True})
    b = evolve7.cma_opts({"popsize": 24, "seed": 1, "tool_offer_std": True, "motorway_offer_std": True})
    diff = [linear.LAYOUT[i][1] for i, (u, v) in enumerate(zip(a["CMA_stds"], b["CMA_stds"])) if u != v]
    assert diff == ["upgrade.type_2"]


def test_x0_from_a_mean_adds_a_shut_motorway_head():
    x, space = x0_gp9.build(shut=True)
    import tempfile, os
    d = tempfile.mkdtemp()
    p = os.path.join(d, "final_mean.json")
    with open(p, "w", encoding="utf-8") as fh:
        json.dump({"x": x[:linear.INDEX["mw.bias"]], "space": space.to_json()}, fh)
    x2, s2 = x0_gp9.build_stage2(p, mw_bias=-5.0)
    assert s2.motorways and s2.removes and s2.turns
    t_off = linear.text_from_x(x2, _space_with(s2, removes=True, turns=True))
    assert t_off == linear.text_from_x(x, space)  # motorways off: the stage-1 mean's text exactly
    assert x2[linear.INDEX["mw.bias"]] == -5.0


def test_the_agent_sends_the_draw_then_the_motorway():
    from evolved_rules import agent
    from evolved_rules.tests.test_gp3 import _Session
    x, space = x0_gp9.build(shut=True)
    x = list(x)
    x[linear.INDEX["mw.bias"]] = 5.0  # forced on
    p = gp.TreePolicy(linear.text_from_x(x, _space_with(space, removes=True, turns=True, motorways=True)))
    sess = _LinkingSession(link=True)
    assert agent._place_one(sess, p, sess.memory, True)
    assert [r["command"] for r in sess.sent] == ["draw", "motorway"]
    assert sess.memory.motorways_sent == 1


# --- stage 2 review fixes ------------------------------------------------------------------------------------------

from evolved_rules.placement import placement_candidates  # noqa: E402
from evolved_rules.features import _network_key  # noqa: E402
from evolved_rules.state import DIRS  # noqa: E402


def _sign_dir(a, b):
    return DIRS.index(((b[0] > a[0]) - (b[0] < a[0]), (b[1] > a[1]) - (b[1] < a[1])))


def test_no_light_or_roundabout_on_a_motorway_end():
    # B = (25, 11) is a 4-link junction on the shop road and a motorway end
    s = parse_observation(make_obs(
        buildings=[_shop(5, 0, 30, 10), house(1, 0, 10, 20, E)],
        roads=_merge(MW_ROADS, _links((25, 10), (25, 11), (25, 12))), infra={MW_A: 0},
        motorways=(((11, 20), (25, 11)),), inventory=(25, 1, 0, 2, 2, 0)))
    for pc in placement_candidates(s, True, True):
        assert (25, 11) not in pc.footprint and MW_A not in pc.footprint


def test_motorway_end_a_is_the_native_side_first_and_never_diagonal():
    N = 6
    s = parse_observation(make_obs(buildings=[_shop(5, 0, 30, 10), house(1, 0, 10, 20, N)],
                                   roads=_links(*_row(22, 30, 11)), inventory=(25, 1, 1, 0, 0, 0)))
    (mc,) = motorway_candidates(s)
    assert mc.a == (10, 19)  # the house's own driveway side
    water = {(10, 19): 1, (11, 20): 1}  # native side and east are water: next orthogonal side, never a diagonal
    s = parse_observation(make_obs(buildings=[_shop(5, 0, 30, 10), house(1, 0, 10, 20, N)],
                                   roads=_links(*_row(22, 30, 11)), terrain=water, inventory=(25, 1, 1, 0, 0, 0)))
    for mc in motorway_candidates(s):
        assert abs(mc.a[0] - 10) + abs(mc.a[1] - 20) == 1


def test_far_end_never_needs_a_u_turn_at_a():
    # house (10, 20) drives east onto A = (11, 20); the shop network lies west along row 20 and up column 1:
    # every B straight west of A would need a reversal at A (FindRoute drops it), so B is up the column
    s = parse_observation(make_obs(buildings=[_shop(5, 0, 2, 10), house(1, 0, 10, 20, E)],
                                   roads=_merge(_links((2, 11), *[(1, y) for y in range(11, 21)]), _links(*_row(1, 9, 20))),
                                   inventory=(25, 1, 1, 0, 0, 0)))
    (mc,) = motorway_candidates(s)
    assert mc.a == (11, 20)
    assert _sign_dir(mc.a, mc.b) != (_sign_dir((10, 20), mc.a) + 4) % 8 and mc.b[0] == 1


def test_a_pending_motorway_connects_nothing():
    s = parse_observation(make_obs(buildings=[_shop(5, 0, 30, 10), house(1, 0, 10, 20, E)], roads=MW_ROADS,
                                   infra={MW_A: 0}, motorways=((MW_A, MW_B),), pending_motorways=(0,)))
    assert s.motorways[0].pending and not s.house_connected(_house(s))
    assert MW_A in s.motorway_ends(retired=True) and MW_A not in s.motorway_ends()


def test_the_network_cache_key_sees_motorways():
    assert _network_key(_mw_state()) != _network_key(_mw_state(motorways=()))


def test_the_shut_motorway_head_sends_nothing():
    from evolved_rules import agent
    from evolved_rules.tests.test_gp3 import _Session
    x, space = x0_gp9.build(shut=True)
    x = list(x)
    x[linear.INDEX["mw.bias"]] = -5.0
    p = gp.TreePolicy(linear.text_from_x(x, _space_with(space, removes=True, turns=True, motorways=True)))
    sess = _Session(_mw_target_state(stock=1))
    assert not agent._place_one(sess, p, sess.memory, True) and sess.sent == []


class _LinkingSession:
    """Accepts every command; a draw links the house to A (like the host), a motorway adds itself."""

    def __init__(self, link: bool):
        self.state, self.link, self.done, self.sent = _mw_target_state(stock=1), link, False, []
        from evolved_rules.features import GameMemory
        self.memory = GameMemory()

    def command(self, request):
        self.sent.append(request)
        if request["command"] == "draw" and self.link:
            self.state = parse_observation(make_obs(
                buildings=[_shop(5, 0, 30, 10), house(1, 0, 10, 20, E)],
                roads=_merge(_links((10, 20), (11, 20)), _links(*_row(22, 30, 11))),
                inventory=(25, 1, 1, 0, 0, 0)))
        return True, self.state


def _forced_motorway_policy():
    x, space = x0_gp9.build(shut=True)
    x = list(x)
    x[linear.INDEX["mw.bias"]] = 5.0
    return gp.TreePolicy(linear.text_from_x(x, _space_with(space, removes=True, turns=True, motorways=True)))


def test_no_motorway_when_the_draw_left_the_house_unlinked():
    from evolved_rules import agent
    sess = _LinkingSession(link=False)
    agent._place_one(sess, _forced_motorway_policy(), sess.memory, True)
    assert [r["command"] for r in sess.sent] == ["draw"] and sess.memory.motorways_sent == 0
