"""gp-10 g10: the library of alternative trees for the trigger growth rule."""
import pytest


def test_library_has_eight_distinct_entries():
    from evolved_rules.g10.library import LIBRARY
    assert len(LIBRARY) == 8
    assert len({e.name for e in LIBRARY}) == 8
    assert {e.tree for e in LIBRARY} == {"priority", "upgrade", "hold"}


def test_every_entry_parses_on_cstar_and_changes_its_tree():
    from evolved_rules.g10.library import LIBRARY, BASE, entry_text
    from evolved_rules.gp import TreePolicy
    base = BASE.read_text(encoding="utf-8")
    for e in LIBRARY:
        t = entry_text(base, e)
        TreePolicy(t)                      # same flags/planner, parses
        assert t != base
        changed = [a for a, b in zip(base.splitlines(), t.splitlines()) if a != b]
        assert len(changed) == 1 and changed[0].startswith(e.tree + ":")


def test_fire_minute_is_first_grid_minute_at_or_after_min_minute():
    from evolved_rules.g10.trigger import Rule, Leaf, fire_minute
    states = {str(m): {"worst_margin": 5.0 - m * 0.3} for m in range(0, 25)}
    r = Rule(Leaf("worst_margin", "<", 2.0), min_minute=5, entry="prio_gp3")
    assert fire_minute(r, states) == 11          # 5 - 11*0.3 = 1.7 < 2; minute 9 gives 2.3


def test_fire_minute_none_when_game_ends_before_condition():
    from evolved_rules.g10.trigger import Rule, Leaf, fire_minute
    states = {str(m): {"worst_margin": 5.0} for m in range(0, 14)}
    assert fire_minute(Rule(Leaf("worst_margin", "<", 2.0), 0, "prio_gp3"), states) is None


def test_always_at_min_minute_zero_is_static_swap():
    from evolved_rules.g10.trigger import Rule, Always, fire_minute
    assert fire_minute(Rule(Always(), 0, "upg_gp3"), {"0": {}, "3": {}}) == 0


def test_rule_json_round_trip_and_size():
    from evolved_rules.g10.trigger import Rule, And, Leaf, Or, to_json, from_json, size
    r = Rule(And(Leaf("stuck_cars", ">", 3.0), Or(Leaf("road_stock", "<", 5.0), Leaf("time", ">", 600.0))), 3, "hold_gp3")
    assert from_json(to_json(r)) == r and size(r.cond) == 5


def test_bad_feature_op_or_entry_raises_value_error():
    import pytest
    from evolved_rules.g10.trigger import Rule, Leaf, Always
    with pytest.raises(ValueError):
        Leaf("worst_marign", "<", 1.0)           # misspelt feature
    with pytest.raises(ValueError):
        Leaf("time", "=", 1.0)                   # op must be > or <
    with pytest.raises(ValueError):
        Rule(Always(), 0, "prio_gp33")           # misspelt library entry


def test_holds_raises_key_error_on_missing_feature_even_if_other_side_is_false():
    import pytest
    from evolved_rules.g10.trigger import And, Or, Leaf, holds
    state = {"time": 0.0}
    with pytest.raises(KeyError):
        holds(Leaf("stuck_cars", ">", 1.0), state)
    # the other side is already decided (False for And, True for Or); the missing feature still raises
    with pytest.raises(KeyError):
        holds(And(Leaf("time", ">", 1.0), Leaf("stuck_cars", ">", 1.0)), state)
    with pytest.raises(KeyError):
        holds(Or(Leaf("time", "<", 1.0), Leaf("stuck_cars", ">", 1.0)), state)


def test_json_round_trip_covers_always_and_float_thresholds():
    import json
    from evolved_rules.g10.trigger import Rule, Always, Leaf, Or, to_json, from_json
    assert from_json(to_json(Rule(Always(), 0, "upg_gp3"))) == Rule(Always(), 0, "upg_gp3")
    r = Rule(Or(Always(), Leaf("time", ">", 3)), 5, "hold_gp3")      # int threshold in
    back = from_json(json.loads(json.dumps(to_json(r))))              # through real JSON text
    assert back == r and isinstance(back.cond.b.threshold, float)


# ---- Task 3: the outcome table, built from s01 play / s0twin series / s0twin twin output files ----------------

_FEATS = ("bridge_stock", "disconnected_components", "edge_distance", "houses", "most_stuck_near_shop",
          "next_offer_s", "pending_refunds", "road_stock", "shops", "stuck_cars", "time", "unserved_houses",
          "unserved_shops", "worst_doorstep_degree", "worst_margin", "worst_overcrowded")


def _games(d, rows):
    import json
    d.mkdir(parents=True, exist_ok=True)
    (d / "games.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")


def _base_row(seed, trips, last, city="Tokyo", **extra):
    """An s01 play row; snaps hold the grid minutes the game reached (0 .. last)."""
    snaps = {str(m): {"step": m * 60, "time": m * 60.0} for m in (0, 3, 5, 7, 9, 11, 13, 15, 17, 19, 21) if m <= last}
    row = {"policy": "cstar", "city": city, "seed": seed, "commands": 0, "rejected": 0, "terminated": True,
           "trips": trips, "snaps": snaps, "steps": 100}
    return {**row, **extra}


def _series_row(seed, last, city="Tokyo", margin=1.5, **extra):
    state = {str(m): {**{k: float(m) for k in _FEATS}, "worst_margin": margin} for m in range(0, last + 1)}
    row = {"policy": "cstar", "city": city, "seed": seed, "minute": None, "variant": "series", "series": {},
           "state": state, "spawns": {}, "final_trips": 0, "mismatch": None}
    return {**row, **extra}


def _twin_row(seed, minute, trips, city="Tokyo", variant="edit", **extra):
    row = {"policy": "cstar", "city": city, "seed": seed, "minute": minute, "variant": variant, "trips": trips,
           "commands": 0, "rejected": 0}
    return {**row, **extra}


def _tiny(tmp_path, twin_rows, base_rows=None, series_rows=None):
    """Pool of maps 400 (900 trips, game ends at minute 9) and 401 (950 trips, minute 9)."""
    pool, series, twins = tmp_path / "pool", tmp_path / "series", tmp_path / "twins"
    _games(pool, base_rows if base_rows is not None else [_base_row(400, 900, 9), _base_row(401, 950, 9)])
    _games(series, series_rows if series_rows is not None else [_series_row(400, 9), _series_row(401, 9)])
    _games(twins, twin_rows)
    return pool, series, twins


def test_build_reads_diffs_and_states(tmp_path):
    from evolved_rules.g10.table import build
    pool, series, twins = _tiny(tmp_path, [_twin_row(400, 0, 910), _twin_row(400, 3, 870),
                                           _twin_row(401, 0, 960), _twin_row(401, 3, 940)])
    t = build("v", pool, series, {"prio_gp3": twins})
    assert t.maps == ["v|Tokyo|400", "v|Tokyo|401"]
    assert t.base == {"v|Tokyo|400": 900, "v|Tokyo|401": 950}
    assert t.diff[("v|Tokyo|400", 3, "prio_gp3")] == 870 - 900
    assert t.diff[("v|Tokyo|401", 0, "prio_gp3")] == 960 - 950
    assert len(t.diff) == 4 and t.excluded == []
    assert t.states["v|Tokyo|400"]["3"]["worst_margin"] == 1.5
    assert t.ended == {"v|Tokyo|400": 9, "v|Tokyo|401": 9}


def test_minute_after_game_end_is_no_fire(tmp_path):
    from evolved_rules.g10.table import build, outcome
    pool, series, twins = _tiny(tmp_path, [_twin_row(400, 0, 910), _twin_row(400, 3, 870)])
    t = build("v", pool, series, {"prio_gp3": twins})
    assert outcome(t, "v|Tokyo|400", 11, "prio_gp3") == 0          # game snapshots end at minute 9
    assert outcome(t, "v|Tokyo|400", 21, "prio_gp3") == 0
    assert outcome(t, "v|Tokyo|400", None, "prio_gp3") == 0        # the rule never fired
    assert outcome(t, "v|Tokyo|400", 3, "prio_gp3") == -30


def test_ended_is_the_largest_grid_minute_in_the_base_snaps(tmp_path):
    from evolved_rules.g10.table import build
    base = _base_row(400, 900, 13)
    base["snaps"]["12"] = {"step": 720, "time": 720.0}              # a non-grid snapshot must not count
    base["snaps"]["14"] = {"step": 840, "time": 840.0}
    pool, series, twins = _tiny(tmp_path, [_twin_row(400, 0, 910)], [base], [_series_row(400, 14)])
    assert build("v", pool, series, {"prio_gp3": twins}).ended == {"v|Tokyo|400": 13}


def test_error_and_mismatch_rows_are_excluded_and_reported(tmp_path):
    import pytest
    from evolved_rules.g10.table import build, outcome
    rows = [_twin_row(400, 0, 910), _twin_row(400, 3, 870), _twin_row(401, 0, 960, error="boom"),
            {**_twin_row(401, 3, 0), "trips": None, "prefix_mismatch": {"step": 7}}]
    pool, series, twins = _tiny(tmp_path, rows)
    t = build("v", pool, series, {"prio_gp3": twins})
    assert ("v|Tokyo|401", 3, "prio_gp3") not in t.diff and len(t.excluded) == 2
    assert ("v|Tokyo|401", 0, "prio_gp3") not in t.diff
    assert {x["reason"] for x in t.excluded} == {"error", "prefix_mismatch"}
    assert all(x["map"] == "v|Tokyo|401" and x["entry"] == "prio_gp3" for x in t.excluded)
    assert "v|Tokyo|401" in t.maps and ("v|Tokyo|400", 3, "prio_gp3") in t.diff
    with pytest.raises(KeyError):
        outcome(t, "v|Tokyo|401", 3, "prio_gp3")                    # should exist, was excluded
    assert outcome(t, "v|Tokyo|401", 11, "prio_gp3") == 0           # past the game's end: no cell expected


def test_bad_base_or_series_row_drops_the_map_and_is_reported(tmp_path):
    from evolved_rules.g10.table import build
    base = [_base_row(400, 900, 9), {"policy": "cstar", "city": "Tokyo", "seed": 401, "error": "RuntimeError: x"},
            _base_row(402, 800, 9)]
    series = [_series_row(400, 9), _series_row(402, 9, mismatch={"step": 3})]
    pool, series_dir, twins = _tiny(tmp_path, [_twin_row(400, 0, 910), _twin_row(402, 0, 810)], base, series)
    t = build("v", pool, series_dir, {"prio_gp3": twins})
    assert t.maps == ["v|Tokyo|400"] and list(t.states) == ["v|Tokyo|400"]
    assert [(x["map"], x["reason"]) for x in sorted(t.excluded, key=lambda x: x["map"])] == [
        ("v|Tokyo|401", "error"), ("v|Tokyo|402", "mismatch")]
    assert set(t.diff) == {("v|Tokyo|400", 0, "prio_gp3")}          # the dropped map's twin is not kept


def test_save_load_round_trip(tmp_path):
    from evolved_rules.g10.table import build, save, load
    rows = [_twin_row(400, 0, 910), _twin_row(400, 3, 870), _twin_row(401, 0, 960, error="boom")]
    pool, series, twins = _tiny(tmp_path, rows)
    t = build("v", pool, series, {"prio_gp3": twins})
    save(t, tmp_path / "t.json")
    assert load(tmp_path / "t.json") == t
    assert load(tmp_path / "t.json").diff[("v|Tokyo|400", 3, "prio_gp3")] == -30      # tuple keys come back as tuples


def test_twin_rows_that_do_not_belong_are_rejected_loudly(tmp_path):
    import pytest
    from evolved_rules.g10.table import build
    for bad, why in ((_twin_row(400, 4, 910), "minute 4 is not on the grid"),
                     (_twin_row(400, 25, 910), "minute 25 is not on the grid"),
                     (_twin_row(499, 0, 910), "map 499 is not in the pool"),
                     (_twin_row(400, 0, 910, policy="other"), "twin of another policy"),
                     (_twin_row(400, 11, 910), "minute 11 is after the base game's last snapshot")):
        pool, series, twins = _tiny(tmp_path, [_twin_row(400, 0, 910), bad])
        with pytest.raises(ValueError):
            build("v", pool, series, {"prio_gp3": twins})
    pool, series, twins = _tiny(tmp_path, [_twin_row(400, 0, 910)])
    with pytest.raises(ValueError):
        build("v", pool, series, {"prio_gp33": twins})              # misspelt library entry
    with pytest.raises(ValueError):
        build("a|b", pool, series, {"prio_gp3": twins})             # the tag is a map-key field


def test_two_twin_rows_for_one_cell_are_rejected_and_other_variants_are_ignored(tmp_path):
    import pytest
    from evolved_rules.g10.table import build
    pool, series, twins = _tiny(tmp_path, [_twin_row(400, 0, 910), _twin_row(400, 3, 870, variant="inert"),
                                           _twin_row(400, 3, 871, variant="edit@m2")])
    t = build("v", pool, series, {"prio_gp3": twins})               # inert is not an outcome; edit@m2 is an edit
    assert set(t.diff) == {("v|Tokyo|400", 0, "prio_gp3"), ("v|Tokyo|400", 3, "prio_gp3")}
    assert t.diff[("v|Tokyo|400", 3, "prio_gp3")] == 871 - 900
    pool, series, twins = _tiny(tmp_path, [_twin_row(400, 3, 870), _twin_row(400, 3, 871, variant="edit@m2")])
    with pytest.raises(ValueError):
        build("v", pool, series, {"prio_gp3": twins})


def test_two_entries_and_merge(tmp_path):
    import pytest
    from evolved_rules.g10.table import build, merge, outcome
    pool, series, twins = _tiny(tmp_path, [_twin_row(400, 0, 910), _twin_row(401, 0, 960)])
    other = tmp_path / "twins2"
    _games(other, [_twin_row(400, 0, 890), _twin_row(401, 0, 970)])
    a = build("v", pool, series, {"prio_gp3": twins, "hold_gp3": other})
    assert outcome(a, "v|Tokyo|400", 0, "hold_gp3") == -10 and outcome(a, "v|Tokyo|400", 0, "prio_gp3") == 10
    pool_b, series_b, twins_b = _tiny(tmp_path / "b", [_twin_row(402, 0, 705)],
                                      [_base_row(402, 700, 5)], [_series_row(402, 5)])
    b = build("w", pool_b, series_b, {"prio_gp3": twins_b})
    m = merge([a, b])
    assert m.maps == a.maps + b.maps and m.ended["w|Tokyo|402"] == 5
    assert outcome(m, "w|Tokyo|402", 0, "prio_gp3") == 5 and outcome(m, "v|Tokyo|401", 0, "prio_gp3") == 10
    assert m.states["w|Tokyo|402"] == b.states["w|Tokyo|402"] and len(m.diff) == len(a.diff) + len(b.diff)
    with pytest.raises(ValueError):
        merge([a, a])                                               # the same map twice is a mistake


def test_cli_build_then_merge(tmp_path, capsys):
    from evolved_rules.g10.table import main, load
    pool, series, twins = _tiny(tmp_path, [_twin_row(400, 0, 910), _twin_row(401, 0, 960, error="boom")])
    out1, out2, out3 = tmp_path / "a.json", tmp_path / "b.json", tmp_path / "m.json"
    assert main(["build", "--tag", "v", "--pool", str(pool), "--series", str(series),
                 "--twins", f"prio_gp3={twins}", "--out", str(out1)]) == 0
    assert "1 excluded" in capsys.readouterr().out
    pool_b, series_b, twins_b = _tiny(tmp_path / "b", [_twin_row(402, 0, 705)], [_base_row(402, 700, 5)],
                                      [_series_row(402, 5)])
    assert main(["build", "--tag", "w", "--pool", str(pool_b), "--series", str(series_b),
                 "--twins", f"prio_gp3={twins_b}", "--out", str(out2)]) == 0
    assert main(["merge", str(out1), str(out2), "--out", str(out3)]) == 0
    m = load(out3)
    assert m.maps == ["v|Tokyo|400", "v|Tokyo|401", "w|Tokyo|402"] and len(m.excluded) == 1


# ---- Task 5: live trigger policy, equal to the table lookup ----------------------------------------------------

def _wm_table(ended=21, diff=None):
    """One map whose worst_margin falls by 0.3 a minute from 5.0 (so '< 2.0' first holds at minute 11)."""
    from evolved_rules.g10.table import Table
    key = "t|Tokyo|400"
    states = {str(m): {**{k: 0.0 for k in _FEATS}, "worst_margin": round(5.0 - 0.3 * m, 4)} for m in range(0, 22)}
    return key, Table([key], {key: 900}, {key: states}, diff or {}, {key: ended}, [])


def test_predict_reads_fire_minute_and_diff_and_treats_fire_after_game_end_as_no_fire():
    from evolved_rules.g10.live import predict
    from evolved_rules.g10.trigger import Leaf, Rule
    key, t = _wm_table(diff={("t|Tokyo|400", 11, "prio_gp3"): 37})
    assert predict(t, key, Rule(Leaf("worst_margin", "<", 2.0), 3, "prio_gp3")) == (11, 37)
    assert predict(t, key, Rule(Leaf("worst_margin", "<", -9.0), 0, "prio_gp3")) == (None, 0)   # never holds
    key, t = _wm_table(ended=9)                 # the game was over before minute 11: no loop iteration to swap at
    assert predict(t, key, Rule(Leaf("worst_margin", "<", 2.0), 3, "prio_gp3")) == (None, 0)


def test_pick_maps_spreads_over_the_table_and_takes_all_when_n_is_large():
    from evolved_rules.g10.live import pick_maps
    maps = [f"t|C|{s}" for s in range(10)]
    assert pick_maps(maps, 1) == ["t|C|0"]
    assert pick_maps(maps, 5) == ["t|C|0", "t|C|2", "t|C|4", "t|C|6", "t|C|8"]
    assert pick_maps(maps, 10) == maps and pick_maps(maps, 50) == maps


@pytest.mark.host
def test_live_rule_matches_table_prediction(tmp_path, monkeypatch):
    """Pool + series + one prio_gp3 twin set at minute 7 on Tokyo 400 (built here), then the live rule that fires
    at minute 7 must play the twin's game: same fire minute, same trips, same steps and same observation chain."""
    import sys
    from evolved_rules.g10.library import BASE, LIBRARY
    from evolved_rules.g10.live import play_live
    from evolved_rules.g10.table import build, outcome
    from evolved_rules.g10.trigger import GRID, Leaf, Rule, fire_minute
    from evolved_rules.host import RANDOMNESS_ENV, ROOT
    from evolved_rules.ops import s01, s0twin
    from evolved_rules.tests.conftest import skip_without_host_dll
    skip_without_host_dll()
    if sys.flags.hash_randomization:
        pytest.fail("run pytest with PYTHONHASHSEED=0: the live game is played in this process")
    monkeypatch.chdir(ROOT)                       # BASE and the donor paths are repo-root-relative
    monkeypatch.setenv("PYTHONHASHSEED", "0")
    monkeypatch.setenv(RANDOMNESS_ENV, "keyed")
    pool, series, twins = tmp_path / "pool", tmp_path / "series", tmp_path / "twin-prio_gp3"
    assert s01.main(["play", "--policy", f"f0={BASE}", "--cities", "Tokyo", "--seeds", "400", "--snap-minutes",
                     ",".join(map(str, GRID)), "--randomness", "keyed", "--cap", "3600", "--workers", "1",
                     "--out", str(pool)]) == 0
    assert s0twin.main(["series", "--base", str(pool), "--workers", "1", "--out", str(series)]) == 0

    # the threshold that makes '< threshold' first hold at minute 7 (min_minute 3) on the recorded states
    st = next(iter(s0twin.load_rows(series).values()))["state"]
    earlier = min(st[str(m)]["worst_margin"] for m in GRID if 3 <= m < 7)
    assert st["7"]["worst_margin"] < earlier, "Tokyo 400's worst_margin does not drop at minute 7 any more"
    rule = Rule(Leaf("worst_margin", "<", (st["7"]["worst_margin"] + earlier) / 2), 3, "prio_gp3")

    entry = next(e for e in LIBRARY if e.name == "prio_gp3")
    assert s0twin.main(["twin", "--base", str(pool), "--policy", f"f0={BASE}", "--minutes", "7", "--variants",
                        "edit", "--edit-tree", entry.tree, "--edit-from", entry.donor, "--workers", "1",
                        "--out", str(twins)]) == 0
    table = build("t", pool, series, {"prio_gp3": twins})
    m = fire_minute(rule, table.states["t|Tokyo|400"])
    assert m == 7
    cap = float(s01.load_meta(pool)["cap"])
    try:
        live = play_live(rule, BASE.read_text(encoding="utf-8"), "Tokyo", 400, cap)
    finally:
        s01._close()
    assert live["fired_at"] == m
    assert live["trips"] - table.base["t|Tokyo|400"] == outcome(table, "t|Tokyo|400", m, "prio_gp3")
    twin = next(iter(s0twin.load_rows(twins).values()))
    base_game = next(iter(s01.load_games(pool).values()))
    assert (live["steps"], live["chain"]) == (twin["steps"], twin["chain"])
    assert live["simulator_version"] == base_game["simulator_version"]
