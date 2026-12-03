"""gp8.2: objective82 scoring and gitsync bookkeeping (no host DLL needed)."""
import json
import subprocess

import pytest

from evolved_rules import evolve7
from evolved_rules.gitsync import Git, assign, load_config, text_hash
from evolved_rules.objective82 import Objective


def game(trips=1000, connected=70, road=200, bridge=10, roads=250, **kw):
    return {"trips": trips, "houses_connected_end": connected, "road_tiles_end": road, "bridge_tiles_end": bridge,
            "roads_drawn": roads, **kw}


OBJ = Objective(baseline="evolved_rules/final/gp8/challengers/cstar.txt")


def test_baseline_scores_one():
    g = game()
    assert OBJ.score(g, g) == pytest.approx(1.0)
    c = OBJ.candidate([g, game(trips=500)], [g, game(trips=500)])
    assert c["objective"] == pytest.approx(1.0) and c["feasible"]


def test_directions():
    base = game()
    assert OBJ.score(game(connected=80), base) > 1  # more houses per tile
    assert OBJ.score(game(road=180, connected=70), base) > 1  # fewer tiles: higher ad and lower cost
    assert OBJ.score(game(roads=200), base) > 1  # fewer roads drawn
    assert OBJ.score(game(trips=1100), base) > 1
    assert OBJ.score(game(bridge=20), base) < 1  # bridges cost 3 and add tiles


def test_raw_values():
    r = OBJ.raw(game(connected=77, road=237, bridge=7, roads=249, trips=1221))
    assert r["ad"] == pytest.approx(77 / 244) and r["cost"] == 237 + 3 * 7 and r["roads"] == 249


def test_floor_and_penalty():
    base = game()
    cheap = game(trips=800, road=50, bridge=0, roads=60, connected=30)  # builds little, dies early
    c = OBJ.candidate([cheap], [base])
    assert c["r_trips"] == pytest.approx(0.8) and not c["feasible"]
    v_cheap = evolve7._obj_value(OBJ, [cheap], [base])
    v_base = evolve7._obj_value(OBJ, [base], [base])
    assert v_cheap[0] < v_base[0]  # infeasible ranks below the baseline despite its cost/roads ratios


def test_ratio_edges():
    assert OBJ.ratios(game(road=0, bridge=0, connected=0), game(road=0, bridge=0, connected=0))["ad"] == 1.0
    assert OBJ.ratios(game(roads=10), game(roads=0))["roads"] == 3.0


def test_bad_weights():
    with pytest.raises(ValueError):
        Objective(baseline="x", w_ad=0.5)
    with pytest.raises(ValueError):
        OBJ.raw({"trips": 1})


def test_assign_proportional_and_complete():
    plan = assign(100, {"m4": 0.25, "rig": 0.6, "lab": 0.15})
    assert sorted(i for v in plan.values() for i in v) == list(range(100))
    assert [len(plan[m]) for m in ("lab", "m4", "rig")] == [15, 25, 60]
    assert assign(3, {"a": 1, "b": 0}) == {"a": [0, 1, 2], "b": []}


def test_config_checks(tmp_path):
    p = tmp_path / "c.json"
    p.write_text(json.dumps({"url": "x", "master": "m4", "shares": {"rig": 1}}))
    with pytest.raises(ValueError):
        load_config(p)
    p.write_text(json.dumps({"url": "x", "master": "m4", "shares": {"m4": 1, "rig": 2}}))
    assert load_config(p)["prefix"] == "gp82"


def _repo(path):
    subprocess.run(["git", "init", "-q", str(path)], check=True)
    subprocess.run(["git", "-C", str(path), "config", "user.email", "t@t"], check=True)
    subprocess.run(["git", "-C", str(path), "config", "user.name", "t"], check=True)
    return path


def test_git_commit_push_fetch_roundtrip(tmp_path):
    bare = tmp_path / "hub.git"
    subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True)
    a, b = Git(_repo(tmp_path / "a"), str(bare)), Git(_repo(tmp_path / "b"), str(bare))
    own = "refs/gp82/own/x-jobs"
    a.adopt(own, "x-jobs")
    a.commit(own, {"rounds/r1.json": b"{}"}, "r1")
    a.commit(own, {"rounds/r1.done": b"done\n"}, "done")
    a.push(own, "x-jobs")
    assert b.fetch("x-jobs")
    assert b.ls("refs/gp82/remote/x-jobs", "rounds") == ["r1.done", "r1.json"]
    assert b.show("refs/gp82/remote/x-jobs", "rounds/r1.json") == b"{}"
    assert b.fetch("missing-branch") == ""
    # a restarted writer (fresh clone) continues the published branch
    c = Git(_repo(tmp_path / "c"), str(bare))
    c.adopt(own, "x-jobs")
    c.commit(own, {"rounds/r2.json": b"[]"}, "r2")
    c.push(own, "x-jobs")
    assert b.fetch("x-jobs") and "r2.json" in b.ls("refs/gp82/remote/x-jobs", "rounds")


def test_text_hash_stable():
    assert text_hash("abc") == text_hash("abc") and len(text_hash("abc")) == 16
