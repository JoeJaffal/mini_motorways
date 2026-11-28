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
    tail = ["rm.bias"] + [f"rm.{t}" for t in gp.REMOVAL_TERMS + gp.REMOVAL_TERMS9] + ["priority.driveway_turn"]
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
