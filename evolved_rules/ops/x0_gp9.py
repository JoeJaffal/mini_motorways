"""gp-9 start point: C* (cma-8's final mean) in the gp-9 layout, plus the remove head and the driveway-turn weight.

  PY -m evolved_rules.ops.x0_gp9 --out X0.json [--off | --shut] [--rm-bias B] [--rm-stub S] [--turn-x T]

C* is cma-8's in-bounds mean after generation 99 (final/gp8/runs/cma-8/final_mean.json, in gp-8's layout, which
config.json records). Every gp-8 coordinate keeps its value and scale (linear.pad_x / Space.from_json). The new ones
(design 2026-11-28 sections 6.1, 6.2; scales are engineering choices, plan Task 5):
  remove  rm.bias (scale 1) + the 8 gp-3 removal terms + rm_is_stub, rm_refund (scale 1 each; the tree already
          divides each input by gp.SCALE)
  turn    priority.driveway_turn (scale 4: x in [-5, 5] is a weight in [-20, 20], the size of the priority sums)
--off:  removes and turns off; must decode to cstar.txt exactly (gate G1).
--shut: removes and turns on, rm.bias -5, remove terms 0, turn x -5 (gate G2's point).
default: the launch point: removes and turns on, rm.bias B, rm_is_stub S, other remove terms 0, turn x T
         (calibrated on smoke seeds, plan Task 6).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from evolved_rules import gp, linear
from evolved_rules.engine import canonical_text
from evolved_rules.evolve import text_hash

GP8 = Path(__file__).resolve().parents[1] / "final" / "gp8"
CSTAR_HASH = "ca8dbf764e44edab"
TURN_SCALE = 4.0


def build(off: bool = False, shut: bool = False, rm_bias: float = -4.0, rm_stub: float = 0.0,
          turn_x: float = -1.0) -> tuple[list[float], linear.Space]:
    cfg = json.loads((GP8 / "runs" / "cma-8" / "config.json").read_text(encoding="utf-8"))
    fm = json.loads((GP8 / "runs" / "cma-8" / "final_mean.json").read_text(encoding="utf-8"))
    base = linear.Space.from_json(cfg["space"])
    x = linear.pad_x(fm["x"])
    scales = list(base.scales)
    scales[linear.INDEX["priority.driveway_turn"]] = TURN_SCALE
    if not off:
        if shut:
            rm_bias, rm_stub, turn_x = -5.0, 0.0, -5.0
        x[linear.INDEX["rm.bias"]] = rm_bias
        x[linear.INDEX["rm.rm_is_stub"]] = rm_stub
        x[linear.INDEX["priority.driveway_turn"]] = turn_x
    space = linear.Space(l_text=base.l_text, scales=tuple(scales), theta=base.theta, lights=base.lights,
                         roundabouts=base.roundabouts, masks=base.masks, slot_trees=base.slot_trees,
                         removes=not off, turns=not off)
    if any(abs(v) > linear.BOUND for v in x):
        raise ValueError("x0 outside the bounds")
    return x, space


def build_stage2(mean_path, mw_bias: float = -4.0, config_path=None) -> tuple[list[float], linear.Space]:
    """gp-9 stage 2 (cma-9b): a stage-1 mean (final_mean.json `x`; its space from config_path's "space", else from
    the mean file's own "space") in the stage-2 layout, with the motorway branch on: mw.bias at mw_bias (scale 1),
    the motorway terms 0 (scale 1). With motorways off it decodes to the stage-1 mean's text exactly (gate G1)."""
    mean = json.loads(Path(mean_path).read_text(encoding="utf-8"))
    sp = json.loads(Path(config_path).read_text(encoding="utf-8"))["space"] if config_path else mean["space"]
    base = linear.Space.from_json(sp)
    x = linear.pad_x(mean["x"])
    x[linear.INDEX["mw.bias"]] = mw_bias
    space = linear.Space(l_text=base.l_text, scales=base.scales, theta=base.theta, lights=base.lights,
                         roundabouts=base.roundabouts, masks=base.masks, slot_trees=base.slot_trees,
                         removes=base.removes, turns=base.turns, motorways=True)
    if any(abs(v) > linear.BOUND for v in x):
        raise ValueError("x0 outside the bounds")
    return x, space


def cstar_text() -> str:
    return canonical_text((GP8 / "challengers" / "cstar.txt").read_text(encoding="utf-8"))


def main(argv=None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--out", required=True)
    g = p.add_mutually_exclusive_group()
    g.add_argument("--off", action="store_true")
    g.add_argument("--shut", action="store_true")
    p.add_argument("--rm-bias", type=float, default=-4.0)
    p.add_argument("--rm-stub", type=float, default=0.0)
    p.add_argument("--turn-x", type=float, default=-1.0)
    p.add_argument("--from-mean", help="gp-9 stage 2: a cma-9a final_mean.json (with --config: its config.json)")
    p.add_argument("--config")
    p.add_argument("--mw-bias", type=float, default=-4.0)
    a = p.parse_args(argv)
    if a.from_mean:
        x, space = build_stage2(a.from_mean, a.mw_bias, a.config)
        text = linear.text_from_x(x, space)
        doc = {"x": x, "space": space.to_json(), "scale_norm": 1.0,
               "note": {"from_mean": a.from_mean, "mw_bias": a.mw_bias}}
        Path(a.out).write_text(json.dumps(doc, indent=1), encoding="utf-8")
        Path(a.out).with_suffix(".txt").write_text(text + "\n", encoding="utf-8")
        print(f"{a.out}: dim {len(x)}, text hash {text_hash(text)}")
        return 0
    x, space = build(a.off, a.shut, a.rm_bias, a.rm_stub, a.turn_x)
    text = linear.text_from_x(x, space)
    off_x, off_space = build(off=True)
    if linear.text_from_x(off_x, off_space) != cstar_text():  # gate G1: the gp-8 part decodes to C* exactly
        print("flags-off text differs from cstar.txt", file=sys.stderr)
        return 1
    doc = {"x": x, "space": space.to_json(), "scale_norm": 1.0,
           "note": {"off": a.off, "shut": a.shut, "rm_bias": a.rm_bias, "rm_stub": a.rm_stub, "turn_x": a.turn_x,
                    "from": "final/gp8/runs/cma-8/final_mean.json (C*)"}}
    Path(a.out).write_text(json.dumps(doc, indent=1), encoding="utf-8")
    Path(a.out).with_suffix(".txt").write_text(text + "\n", encoding="utf-8")
    print(f"{a.out}: dim {len(x)}, text hash {text_hash(text)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
