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
