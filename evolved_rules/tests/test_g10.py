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


def _twin_meta(d, entry, pool, **over):
    """The meta.json fields `s0twin twin --variants edit --edit-tree T --edit-from DONOR --base POOL` writes."""
    import hashlib
    import json
    from evolved_rules.g10.library import BASE, LIBRARY, entry_text
    e = next(x for x in LIBRARY if x.name == entry)
    sha = hashlib.sha256(entry_text(BASE.read_text(encoding="utf-8"), e).encode()).hexdigest()[:16]
    meta = {"base": str(pool), "edit_tree": e.tree, "edit_from": e.donor, "edit_sha": sha, "tool": "s0twin", **over}
    d.mkdir(parents=True, exist_ok=True)
    (d / "meta.json").write_text(json.dumps(meta), encoding="utf-8")


def _tiny(tmp_path, twin_rows, base_rows=None, series_rows=None, entry="prio_gp3"):
    """Pool of maps 400 (900 trips, game ends at minute 9) and 401 (950 trips, minute 9); the twin dir is the
    entry's run on that pool (its meta.json says so)."""
    pool, series, twins = tmp_path / "pool", tmp_path / "series", tmp_path / "twins"
    _games(pool, base_rows if base_rows is not None else [_base_row(400, 900, 9), _base_row(401, 950, 9)])
    _games(series, series_rows if series_rows is not None else [_series_row(400, 9), _series_row(401, 9)])
    _games(twins, twin_rows)
    _twin_meta(twins, entry, pool)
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
    _twin_meta(other, "hold_gp3", pool)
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


def test_merge_refuses_one_physical_map_from_two_tables_under_any_tag(tmp_path):
    import pytest
    from evolved_rules.g10.table import build, merge

    def table(tag, *args):
        pool, series, twins = _tiny(*args)
        return build(tag, pool, series, {"prio_gp3": twins})
    a = table("lap", tmp_path / "a", [_twin_row(400, 0, 910), _twin_row(401, 0, 960)])          # maps 400, 401
    b = table("m4", tmp_path / "b", [_twin_row(401, 0, 955)], [_base_row(401, 950, 9)], [_series_row(401, 9)])
    with pytest.raises(ValueError, match=r"Tokyo\|401"):              # Tokyo 401 from two machines: it would count twice
        merge([a, b])
    # a map one machine dropped (bad base row) and another played is still the same physical map
    c = table("m1", tmp_path / "c", [], [_base_row(400, 900, 9, error="boom")], [])
    assert c.maps == [] and c.excluded[0]["map"] == "m1|Tokyo|400"
    with pytest.raises(ValueError, match=r"Tokyo\|400"):
        merge([a, c])
    d = table("m4", tmp_path / "d", [_twin_row(401, 0, 955, city="Dar")], [_base_row(401, 950, 9, city="Dar")],
              [_series_row(401, 9, city="Dar")])
    assert merge([a, d]).maps == ["lap|Tokyo|400", "lap|Tokyo|401", "m4|Dar|401"]    # same seed, another city: fine


def test_build_checks_each_twin_dirs_meta_against_its_entry_and_pool(tmp_path):
    import pytest
    from evolved_rules.g10.table import build
    pool, series, twins = _tiny(tmp_path, [_twin_row(400, 0, 910)])
    assert len(build("v", pool, series, {"prio_gp3": twins}).diff) == 1
    with pytest.raises(ValueError, match="edit_tree"):                 # a priority twin set filed as hold_gp3
        build("v", pool, series, {"hold_gp3": twins})
    with pytest.raises(ValueError, match="edit_sha"):                  # same tree, another donor
        build("v", pool, series, {"prio_cma7": twins})
    for over, why in (({"edit_sha": "0123456789abcdef"}, "edit_sha"), ({"edit_tree": "upgrade"}, "edit_tree"),
                      ({"base": str(tmp_path / "other-pool")}, "base"), ({"base": None}, "base")):
        _twin_meta(twins, "prio_gp3", pool, **over)
        with pytest.raises(ValueError, match=why):
            build("v", pool, series, {"prio_gp3": twins})
    _twin_meta(twins, "prio_gp3", pool)
    (twins / "meta.json").unlink()
    with pytest.raises(ValueError, match="no meta.json"):
        build("v", pool, series, {"prio_gp3": twins})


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


def test_maps_of_tag_keeps_one_machines_maps(tmp_path):
    from pathlib import Path
    from evolved_rules.g10 import live, table as tbl
    from evolved_rules.g10.live import maps_of_tag, pick_maps
    maps = ["lap|Tokyo|400", "lap|Tokyo|401", "m4|Tokyo|413", "m4|Dar|414", "m1|LA|426"]
    assert maps_of_tag(maps, "m4") == ["m4|Tokyo|413", "m4|Dar|414"] and maps_of_tag(maps, None) == maps
    assert pick_maps(maps_of_tag(maps, "lap"), 8) == ["lap|Tokyo|400", "lap|Tokyo|401"]
    with pytest.raises(ValueError, match="no map of tag 'm'"):        # a tag is matched whole, never as a prefix
        maps_of_tag(maps, "m")
    _, t = _wm_table()                                                 # one map, tag "t"
    tbl.save(t, tmp_path / "t.json")
    with pytest.raises(SystemExit) as e:                               # the CLI refuses before any game is played
        live.main(["check", "--table", str(tmp_path / "t.json"), "--rules",
                   str(Path(live.__file__).parent / "check_rules.json"), "--maps", "8", "--tag", "lap"])
    assert e.value.code == 2


def test_check_rules_file_loads_and_holds_the_r2_probes(tmp_path):
    """evolved_rules/g10/check_rules.json, read with live's --rules loader (no game). The straddle probes
    'time > 60 m + d' from minute m cannot hold at m on the series state (recorded at the minute's first observation,
    time 60 m), so they fire at the next grid minute; a reading at the snapshot iteration (later in minute m) would fire
    at m, and the live check would show it."""
    import json
    from pathlib import Path
    from evolved_rules.g10 import live
    from evolved_rules.g10.library import LIBRARY
    from evolved_rules.g10.trigger import GRID, Always, Leaf, fire_minute, to_json
    path = Path(live.__file__).parent / "check_rules.json"
    rules = live.load_rules(path)
    assert [to_json(r) for r in rules] == json.loads(path.read_text(encoding="utf-8"))
    assert len(rules) == len(set(rules)) == 14
    assert rules[0].cond == Always() and rules[0].min_minute == 0
    probes = [r for r in rules if isinstance(r.cond, Leaf) and r.cond.feature == "time"]
    assert sorted((r.min_minute, r.cond.threshold - 60 * r.min_minute) for r in probes) == [
        (m, d) for m in (5, 11, 15) for d in (5.0, 15.0, 30.0)]
    series = {str(m): {**{k: float(m) for k in _FEATS}, "time": 60.0 * m, "worst_margin": 1.0} for m in range(0, 25)}
    late = {k: {**v, "time": v["time"] + 31.0} for k, v in series.items()}      # read later inside the minute
    for r in probes:
        nxt = GRID[GRID.index(r.min_minute) + 1]
        assert r.cond.op == ">" and fire_minute(r, series) == nxt and fire_minute(r, late) == r.min_minute
    never = [r for r in rules if fire_minute(r, series) is None]
    assert len(never) == 1 and never[0].cond == Leaf("houses", "<", -1.0)      # houses is never negative
    assert any(r.cond == Always() and r.min_minute == 21 for r in rules)       # after the end of a short game
    state = [r for r in rules if r not in probes and r not in never and r.cond != Always()]
    assert len(state) == 2 and {r.entry for r in rules} == {e.name for e in LIBRARY}   # every twin set is used
    for bad in ("[]", "{}"):
        (tmp_path / "r.json").write_text(bad, encoding="utf-8")
        with pytest.raises(ValueError, match="non-empty JSON list"):
            live.load_rules(tmp_path / "r.json")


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


# ---- Task 6: search and baselines on the outcome table ---------------------------------------------------------

_CITIES = ("Tokyo", "Dar", "LA", "Paris")
_GRID = (0, 3, 5, 7, 9, 11, 13, 15, 17, 19, 21)


def _planted_table(search=range(400, 410), select=range(410, 414), planted=True):
    """A synthetic table. stuck_cars is constant over a map's game and cycles 0..9 over the maps, so 'stuck_cars > 3'
    holds on 60% of them; every other feature is the same on every map (the minute). The planted cell is
    (minute 7, prio_gp3): +100 on the maps where stuck_cars > 3 and -100 on the others (firing where the condition is
    false costs, so the time-only switch at minute 7 is worth only +20). Every other cell is zero-mean noise."""
    import random
    from evolved_rules.g10.library import LIBRARY
    from evolved_rules.g10.table import Table
    rng = random.Random(5)
    t = Table([], {}, {}, {}, {}, [])
    i = 0
    for seed in [*search, *select]:
        for city in _CITIES:
            key, sc = f"s|{city}|{seed}", i % 10
            i += 1
            t.maps.append(key)
            t.base[key], t.ended[key] = 900, 21
            t.states[key] = {str(m): {**{k: float(m) for k in _FEATS}, "stuck_cars": float(sc)} for m in range(0, 22)}
            for m in _GRID:
                for e in LIBRARY:
                    noise = rng.randint(-10, 10)
                    plant = planted and m == 7 and e.name == "prio_gp3"
                    t.diff[(key, m, e.name)] = (100 if sc > 3 else -100) if plant else noise
    return t


@pytest.fixture
def synthetic_table():
    from evolved_rules.g10.search import split
    t = _planted_table()
    search_maps, select_maps = split(t, range(400, 410), range(410, 414))
    return t, search_maps, select_maps


def test_exhaustive_finds_the_planted_rule(synthetic_table):
    from evolved_rules.g10.search import exhaustive
    t, search_maps, _ = synthetic_table
    ranked = exhaustive(t, search_maps)
    best, mean, rate = ranked[0]
    assert best.entry == "prio_gp3" and best.cond.feature == "stuck_cars" and best.cond.op == ">"
    assert best.min_minute == 7 and mean == 60.0 and rate == 0.6
    means = [m for _, m, _ in ranked]
    assert means == sorted(means, reverse=True)                      # ranked by mean diff, descending


def test_exhaustive_thresholds_are_deciles_of_the_search_maps_states_without_duplicates(synthetic_table):
    from evolved_rules.g10.search import exhaustive
    t, search_maps, _ = synthetic_table
    ranked = exhaustive(t, search_maps)
    # stuck_cars is 0..9, 44 times each over the 40 maps x 11 grid minutes: the deciles are 0.9, 1.8, ... 8.1
    thr = sorted({r.cond.threshold for r, _, _ in ranked if r.cond.feature == "stuck_cars"})
    assert thr == pytest.approx([0.9, 1.8, 2.7, 3.6, 4.5, 5.4, 6.3, 7.2, 8.1])
    # every single-leaf rule appears once: 2 ops x 11 min_minutes x 8 entries per (feature, threshold)
    keys = [(r.cond.feature, r.cond.op, r.cond.threshold, r.min_minute, r.entry) for r, _, _ in ranked]
    assert len(set(keys)) == len(keys)
    assert {r.min_minute for r, _, _ in ranked} == set(_GRID) and len({r.entry for r, _, _ in ranked}) == 8
    assert {r.cond.op for r, _, _ in ranked} == {">", "<"}
    # equal features (all but stuck_cars are the minute) share their thresholds, which are deduplicated: the minute
    # values 0,3,...,21 (each 40 times) give at most 9 distinct deciles per feature
    for feat in ("time", "houses"):
        assert len({r.cond.threshold for r, _, _ in ranked if r.cond.feature == feat}) <= 9
    # quantiles=1 is the median alone
    med = {r.cond.threshold for r, _, _ in exhaustive(t, search_maps, quantiles=1) if r.cond.feature == "stuck_cars"}
    assert sorted(med) == pytest.approx([4.5])


def test_exhaustive_ties_go_to_generation_order_and_equals_fitness_with_excluded_cells_and_early_ends(synthetic_table):
    from evolved_rules.g10.library import LIBRARY
    from evolved_rules.g10.search import exhaustive, fitness
    from evolved_rules.g10.trigger import FEATURES, GRID
    t, search_maps, _ = synthetic_table
    for k in search_maps[:6]:
        t.ended[k] = 9                                               # these games end after minute 9
    t.excluded.append({"kind": "twin", "map": search_maps[7], "minute": 9, "entry": "upg_gp3", "reason": "error",
                       "detail": "boom"})
    del t.diff[(search_maps[7], 9, "upg_gp3")]
    ranked = exhaustive(t, search_maps)
    names = [e.name for e in LIBRARY]

    def order(r):
        return (FEATURES.index(r.cond.feature), (">", "<").index(r.cond.op), r.cond.threshold,
                GRID.index(r.min_minute), names.index(r.entry))
    ties = [(a, b) for (a, ma, _), (b, mb, _) in zip(ranked, ranked[1:]) if ma == mb]
    assert ties and all(order(a) < order(b) for a, b in ties)       # equal mean (and size 1): generation order
    for r, mean, rate in ranked[::499]:                              # the fast path scores like fitness()
        assert fitness(r, t, search_maps) == (mean, rate)
    assert any(r.entry == "upg_gp3" and r.min_minute <= 9 for r, _, _ in ranked)    # skipped on one map, not dropped


def test_exhaustive_drops_rules_that_fire_on_under_ten_percent_of_the_maps():
    from evolved_rules.g10.search import exhaustive
    t = _planted_table(planted=False)
    search_maps = t.maps[:40]
    for i, k in enumerate(search_maps):                              # stuck_cars: 0 everywhere but 3 maps (7.5%)
        for st in t.states[k].values():
            st["stuck_cars"] = 99.0 if i in (0, 1, 2) else 0.0
        t.diff[(k, 7, "prio_gp3")] = 500 if i in (0, 1, 2) else -500    # a big win, but on too few maps
    ranked = exhaustive(t, search_maps)
    assert ranked and all(rate >= 0.10 for _, _, rate in ranked)
    assert not any(r.cond.feature == "stuck_cars" and r.cond.op == ">" for r, _, _ in ranked)   # fires on 3 of 40
    assert ranked[0][1] < 20                                         # 'stuck_cars > 0 at minute 7' would score 37.5


def test_rules_firing_on_under_ten_percent_are_rejected(synthetic_table):
    from evolved_rules.g10.search import gp_search
    t, search_maps, _ = synthetic_table
    found = gp_search(t, search_maps, pop=50, gens=5)
    assert found and all(rate >= 0.10 for _, _, rate in found)


def test_gp_search_is_reproducible_bounded_in_depth_and_leaves_global_random_state_alone(synthetic_table):
    import random
    from evolved_rules.g10.search import fitness, gp_search
    from evolved_rules.g10.trigger import And, Or, size
    t, search_maps, _ = synthetic_table
    random.seed(1234)
    before = random.getstate()
    a = gp_search(t, search_maps, pop=30, gens=3, seed=7)
    assert random.getstate() == before                               # the caller's random stream is untouched
    assert a == gp_search(t, search_maps, pop=30, gens=3, seed=7)
    assert a != gp_search(t, search_maps, pop=30, gens=3, seed=8)

    def height(c):
        return 1 + max(height(c.a), height(c.b)) if isinstance(c, (And, Or)) else 0
    assert all(height(r.cond) <= 3 and size(r.cond) <= 15 for r, _, _ in a)
    assert len({r for r, _, _ in a}) == len(a)                       # distinct rules
    assert [m for _, m, _ in a] == sorted((m for _, m, _ in a), reverse=True)
    assert all(size(x.cond) <= size(y.cond) for (x, mx, _), (y, my, _) in zip(a, a[1:]) if mx == my)   # smaller first
    for r, mean, rate in a[:5]:
        assert fitness(r, t, search_maps) == (mean, rate)


def test_gp_search_beats_every_baseline_on_the_planted_table(synthetic_table):
    from evolved_rules.g10.search import baselines, gp_search
    t, search_maps, _ = synthetic_table
    best, mean, rate = gp_search(t, search_maps, pop=200, gens=40, seed=0)[0]      # the default size
    b = baselines(t, search_maps)
    assert mean > max(b["static"][1], b["time_only"][2]) + 30
    assert best.entry == "prio_gp3" and best.min_minute == 7


def test_split_rejects_overlap(synthetic_table):
    from evolved_rules.g10.search import split
    t, _, _ = synthetic_table
    with pytest.raises(ValueError):
        split(t, range(400, 440), range(438, 450))
    with pytest.raises(ValueError):
        split(t, range(400, 411), range(410, 414))                   # one shared seed is enough


def test_split_rejects_a_map_outside_both_ranges_and_returns_the_maps_in_table_order(synthetic_table):
    from evolved_rules.g10.search import split
    t, search_maps, select_maps = synthetic_table
    assert len(search_maps) == 40 and len(select_maps) == 16
    assert search_maps + select_maps == t.maps
    assert all(400 <= int(m.rsplit("|", 1)[1]) < 410 for m in search_maps)
    assert all(410 <= int(m.rsplit("|", 1)[1]) < 414 for m in select_maps)
    with pytest.raises(ValueError):
        split(t, range(400, 405), range(410, 414))                   # seeds 405-409 are in neither range
    with pytest.raises(ValueError):
        split(t, range(400, 410), range(410, 413))                   # seed 413 is in neither range


def test_baselines_static_and_time_only(synthetic_table):
    from evolved_rules.g10.library import LIBRARY
    from evolved_rules.g10.search import baselines, fitness
    from evolved_rules.g10.trigger import Always, GRID, Rule
    t, search_maps, _ = synthetic_table
    b = baselines(t, search_maps)
    assert b["static"][0] in [e.name for e in LIBRARY] and b["time_only"][0] in GRID
    # the planted cell is worth +20 as an unconditional switch at minute 7; no other cell gets near that
    assert b["time_only"][:2] == (7, "prio_gp3") and b["time_only"][2] == pytest.approx(20.0, abs=3)
    assert b["static"][1] == max(fitness(Rule(Always(), 0, e.name), t, search_maps)[0] for e in LIBRARY)
    assert b["hindsight"] >= b["time_only"][2] and b["hindsight"] >= b["static"][1]
    # hindsight is the per-map best of 'never switch' (0) and every existing cell
    expected = sum(max(0, *(t.diff[(k, m, e.name)] for m in GRID for e in LIBRARY)) for k in search_maps)
    assert b["hindsight"] == pytest.approx(expected / len(search_maps))


def test_fitness_is_mean_diff_with_no_fire_counting_as_zero_and_reports_the_fire_rate(synthetic_table):
    from evolved_rules.g10.search import fitness
    from evolved_rules.g10.trigger import Always, Leaf, Rule
    t, search_maps, _ = synthetic_table
    rule = Rule(Leaf("stuck_cars", ">", 3.0), 7, "prio_gp3")
    assert fitness(rule, t, search_maps) == (60.0, 0.6)              # +100 on 24 of 40 maps, 0 on the 16 no-fires
    assert fitness(Rule(Leaf("stuck_cars", ">", 99.0), 7, "prio_gp3"), t, search_maps) == (0.0, 0.0)
    assert fitness(Rule(Always(), 7, "prio_gp3"), t, search_maps) == (20.0, 1.0)
    # a fire after the game's last snapshot is no fire (live.predict reads it the same way)
    hit = next(k for k in search_maps if t.states[k]["7"]["stuck_cars"] > 3)
    t.ended[hit] = 5
    assert fitness(rule, t, search_maps) == (100 * 23 / 40, 23 / 40)
    with pytest.raises(ValueError):
        fitness(rule, t, [])                                          # no maps, no mean


def test_fitness_skips_an_excluded_cell_and_reports_it_but_a_hole_in_the_table_raises(synthetic_table):
    from evolved_rules.g10.search import fitness, score
    from evolved_rules.g10.trigger import Leaf, Rule
    t, search_maps, _ = synthetic_table
    rule = Rule(Leaf("stuck_cars", ">", 3.0), 7, "prio_gp3")
    hit = next(k for k in search_maps if t.states[k]["7"]["stuck_cars"] > 3)        # a map where the rule fires
    del t.diff[(hit, 7, "prio_gp3")]
    with pytest.raises(KeyError):
        fitness(rule, t, search_maps)                                 # absent and not listed as excluded: a hole
    t.excluded.append({"kind": "twin", "map": hit, "minute": 7, "entry": "prio_gp3", "reason": "error",
                       "detail": "boom"})
    s = score(rule, t, search_maps)
    assert (s.scored, s.skipped, s.fired) == (39, 1, 23)              # scored on the maps where the cell exists
    assert s.mean == 100 * 23 / 39 and s.rate == 23 / 39
    assert fitness(rule, t, search_maps) == (s.mean, s.rate)
    other = Rule(Leaf("stuck_cars", ">", 3.0), 5, "prio_gp3")        # another cell of the same map: not affected
    assert score(other, t, search_maps).skipped == 0
    # an excluded cell the rule never needs (the rule does not fire there) skips nothing
    assert score(Rule(Leaf("stuck_cars", "<", 3.0), 7, "prio_gp3"), t, search_maps).skipped == 0


def test_parse_range_is_inclusive():
    from evolved_rules.g10.search import parse_range
    assert parse_range("400-437") == range(400, 438) and parse_range("450") == range(450, 451)
    for bad in ("437-400", "a-b", "", "1-2-3", "-5"):
        with pytest.raises(ValueError):
            parse_range(bad)


def test_cli_writes_the_top_rules_by_selection_fitness_with_baselines(tmp_path, capsys):
    import json
    from evolved_rules.g10 import table as tbl
    from evolved_rules.g10.search import fitness, main
    from evolved_rules.g10.trigger import from_json
    t = _planted_table()
    tbl.save(t, tmp_path / "t.json")
    out = tmp_path / "out.json"
    assert main(["--table", str(tmp_path / "t.json"), "--search", "400-409", "--select", "410-413", "--top", "5",
                 "--out", str(out), "--candidates", "20", "--gp-pop", "20", "--gp-gens", "2"]) == 0
    assert "stuck_cars" in capsys.readouterr().out
    res = json.loads(out.read_text(encoding="utf-8"))
    search_maps, select_maps = t.maps[:40], t.maps[40:]
    assert res["maps"] == {"search": 40, "select": 16}
    assert len(res["top"]) == 5
    sel = [r["select"]["mean"] for r in res["top"]]
    assert sel == sorted(sel, reverse=True)                           # ranked by selection-map fitness
    for r in res["top"]:
        rule = from_json(r["rule"])
        assert (r["search"]["mean"], r["search"]["fire_rate"]) == fitness(rule, t, search_maps)
        assert (r["select"]["mean"], r["select"]["fire_rate"]) == fitness(rule, t, select_maps)
        assert r["search"]["fire_rate"] >= 0.10 and r["source"] in ("exhaustive", "gp", "exhaustive+gp")
        assert r["search"]["skipped"] == 0 and r["select"]["skipped"] == 0
    assert len({json.dumps(r["rule"], sort_keys=True) for r in res["top"]}) == 5
    top = from_json(res["top"][0]["rule"])
    assert top.entry == "prio_gp3" and top.min_minute == 7           # the planted rule holds up on the selection maps
    for name in ("static", "time_only"):                              # chosen on the search maps, scored on both
        b = res["baselines"][name]
        rule = from_json(b["rule"])
        assert (b["search"]["mean"], b["select"]["mean"]) == (fitness(rule, t, search_maps)[0],
                                                              fitness(rule, t, select_maps)[0])
    assert res["baselines"]["time_only"]["rule"]["min_minute"] == 7
    assert res["baselines"]["hindsight"]["search"] > 0 and res["baselines"]["hindsight"]["select"] > 0
    assert res["table"]["excluded"] == {}


def test_cli_drops_candidates_that_behave_as_a_time_only_switch(tmp_path, capsys):
    """No state signal, one uniform gain: +50 for upg_gp3 at minute 9 on every map. Every feature but stuck_cars is the
    minute, so rules on them (time > 8.5, houses > 8.5, ...) fire at one grid minute on every map, exactly as
    Rule(Always(), 9, upg_gp3) does, and would top both searches. They must be dropped and counted."""
    import json
    from evolved_rules.g10 import table as tbl
    from evolved_rules.g10.search import _Ctx, _fires, main, time_only_fires
    from evolved_rules.g10.trigger import Always, Leaf, Rule, from_json
    t = _planted_table(planted=False)
    for key in t.maps:
        t.diff[(key, 9, "upg_gp3")] = 50
    tbl.save(t, tmp_path / "t.json")
    out = tmp_path / "out.json"
    args = ["--table", str(tmp_path / "t.json"), "--search", "400-409", "--select", "410-413", "--top", "5",
            "--out", str(out), "--candidates", "20", "--gp-pop", "20", "--gp-gens", "2"]
    assert main(args) == 0
    text = capsys.readouterr().out
    res = json.loads(out.read_text(encoding="utf-8"))
    assert res["baselines"]["time_only"]["rule"]["min_minute"] == 9 and res["baselines"]["time_only"]["search"]["mean"] == 50
    assert res["candidates"]["dropped_time_only"] > 0 and f"{res['candidates']['dropped_time_only']} time-only" in text
    sctx = _Ctx(t, t.maps[:40])
    timeonly = time_only_fires(sctx)
    assert timeonly == {_fires(sctx, Rule(Always(), m, "prio_gp3")) for m in _GRID} and len(timeonly) == len(_GRID)
    assert _fires(sctx, Rule(Leaf("time", ">", 8.5), 0, "upg_gp3")) in timeonly    # fixture time = minute: fires at 9
    assert res["top"] and all(_fires(sctx, from_json(r["rule"])) not in timeonly for r in res["top"])
    assert all(from_json(r["rule"]).cond.feature == "stuck_cars" for r in res["top"]
               if isinstance(from_json(r["rule"]).cond, Leaf))
    # with no feature that differs between maps, every rule is a time-only copy: nothing left, exit 1, said so
    for key in t.maps:
        for m, st in t.states[key].items():
            st["stuck_cars"] = float(m)
    tbl.save(t, tmp_path / "t.json")
    assert main(args) == 1
    assert "no candidate is left" in capsys.readouterr().out
    res = json.loads(out.read_text(encoding="utf-8"))
    assert res["top"] == [] and res["candidates"]["unique"] == 0 and res["candidates"]["dropped_time_only"] > 0


def test_cli_refuses_overlapping_or_stray_ranges(tmp_path):
    from evolved_rules.g10 import table as tbl
    from evolved_rules.g10.search import main
    tbl.save(_planted_table(), tmp_path / "t.json")
    for search, select in (("400-411", "410-413"), ("400-405", "410-413"), ("409-400", "410-413")):
        with pytest.raises(SystemExit) as e:
            main(["--table", str(tmp_path / "t.json"), "--search", search, "--select", select,
                  "--out", str(tmp_path / "o.json")])
        assert e.value.code == 2
    assert not (tmp_path / "o.json").exists()


# ---- Task 7: validation on fresh maps and the report -----------------------------------------------------------
#
# Fake pool / series / twin-result rows in the real formats; no game is played. The pool's policy is "f0" (as
# run_table.sh names it). The rules read worst_margin: the series fixture gives every feature the value of the
# minute except worst_margin, which is constant per map (1.5 fires 'worst_margin < 2', 5.0 never does).

def _vmeta(**over):
    import hashlib
    from evolved_rules.g10.library import BASE
    h = hashlib.sha256(BASE.read_text(encoding="utf-8").encode()).hexdigest()[:16]
    return {"simulator_version": "2026-11-21.f35", "randomness": "keyed", "cap": 3600.0, "policies": {"f0": h},
            "snap_minutes": list(_GRID), **over}


def _vm(seed, trips=900, margin=1.5, last=21, slast=None, city="Tokyo"):
    return {"seed": seed, "trips": trips, "margin": margin, "last": last, "slast": slast or last, "city": city}


def _vpool(tmp_path, maps, name="m", meta=None, edit=None):
    """(pool, series) dirs of one machine; `edit(rows)` may change the base rows before they are written."""
    import json
    pool, series = tmp_path / f"{name}-pool", tmp_path / f"{name}-series"
    base = [_base_row(m["seed"], m["trips"], m["last"], m["city"], policy="f0") for m in maps]
    _games(pool, edit(base) if edit else base)
    (pool / "meta.json").write_text(json.dumps(_vmeta() if meta is None else meta), encoding="utf-8")
    _games(series, [_series_row(m["seed"], m["slast"], m["city"], m["margin"], policy="f0") for m in maps])
    return pool, series


def _vtwin(seed, minute, entry, trips, city="Tokyo", **extra):
    return _twin_row(seed, minute, trips, city, variant=f"edit@{entry}", policy="f0", **extra)


def _vresults(tmp_path, rows, name="twins"):
    _games(tmp_path / name, rows)
    return tmp_path / name


def _outcomes(spec, seeds, base=900, city="Tokyo"):
    """Twin rows from {(entry, minute): [trips difference per seed]}."""
    return [_vtwin(s, minute, entry, base + d, city) for (entry, minute), ds in spec.items() for s, d in zip(seeds, ds)]


def _r(entry="prio_gp3", minute=5, thr=2.0):
    from evolved_rules.g10.trigger import Leaf, Rule
    return Rule(Leaf("worst_margin", "<", thr), minute, entry)


def _labels(rule):
    return {"top1": rule, "static": rule, "time_only": rule}


def test_jobs_only_where_rule_fires_and_no_fire_counts_zero(tmp_path):
    from evolved_rules.g10 import validate as v
    from evolved_rules.g10.library import BASE, LIBRARY, entry_text
    from evolved_rules.stats7 import paired_t_one_sided
    pool, series = _vpool(tmp_path, [_vm(450, 900), _vm(451, 800), _vm(452, 700, margin=5.0)])
    out, rule = tmp_path / "out", _r()
    jobs = v.jobs_for([rule], pool, series, out)
    assert [(j["seed"], j["minute"], j["variant"]) for j in jobs] == [(450, 5, "edit@prio_gp3"), (451, 5, "edit@prio_gp3")]
    # exactly the job dict that `s0twin twin` builds
    base_text = BASE.read_text(encoding="utf-8")
    assert jobs[0] == {
        "policy": "f0", "text": base_text, "edit_text": entry_text(base_text, next(e for e in LIBRARY if e.name == "prio_gp3")),
        "city": "Tokyo", "seed": 450, "cap": 3600.0, "minute": 5, "variant": "edit@prio_gp3", "base": str(pool),
        "out": str(out), "write_steps": False, "fine_step": 0.0}
    results = _vresults(tmp_path, [_vtwin(450, 5, "prio_gp3", 930), _vtwin(451, 5, "prio_gp3", 790)])
    rep = v.report(results, pool, series, _labels(rule))
    top = rep["rules"]["top1"]
    assert (top["n"], top["fired"], top["fire_rate"]) == (3, 2, 2 / 3)      # the third map is in, with diff 0
    exp = paired_t_one_sided([30, -10, 0])
    assert top["mean"] == pytest.approx(exp["mean"]) and top["se"] == pytest.approx(exp["se"])
    assert top["p"] == pytest.approx(exp["p"]) and top["excluded"] == []
    assert rep["maps"] == {"usable": 3, "planned": 800, "excluded": [], "unfinished": []}
    assert top["vs_static"]["mean"] == 0 and top["vs_static"]["n"] == 3      # (b) is the same rule here
    assert rep["claim"]["fire_minutes"] == {"5": 2, "none": 1}               # top1's swap minutes on the maps
    assert "top1 fire minutes on the validation maps (minute: maps)  5: 2, none: 1" in v.format_report(rep, _labels(rule))


def test_fire_minute_histogram_is_top1s_over_every_usable_map(tmp_path):
    import json
    from evolved_rules.g10 import validate as v
    from evolved_rules.g10.trigger import Always, Leaf, Rule
    # 450 ends after minute 9; 'time > 10' first holds at 11 there (no swap: the game is over) and on 451, 452
    pool, series = _vpool(tmp_path, [_vm(450, last=9, slast=13), _vm(451), _vm(452)])
    late, static = Rule(Leaf("time", ">", 10.0), 0, "prio_gp3"), Rule(Always(), 0, "hold_gp3")
    rows = _outcomes({("prio_gp3", 11): [5, 6]}, [451, 452]) + _outcomes({("hold_gp3", 0): [1, 2, 3]}, [450, 451, 452])
    rep = v.report(_vresults(tmp_path, rows), pool, series, {"top1": late, "static": static, "time_only": static})
    assert rep["claim"]["fire_minutes"] == {"11": 2, "none": 1}              # top1's, not the baselines' ({"0": 3})
    json.dumps(rep, allow_nan=False)
    rep = v.report(_vresults(tmp_path, rows), pool, series, {"top1": static, "static": late, "time_only": late})
    assert rep["claim"]["fire_minutes"] == {"0": 3}


def _bad_seed_pools(tmp_path, seed):
    """Three pools holding validation map 450 and a bad seed once: in a pool row, in a pool error row, in a series row."""
    ok = _base_row(450, 900, 21, "Tokyo", policy="f0")
    row_pool, row_series = _vpool(tmp_path, [_vm(450)], name="row")
    _games(row_pool, [ok, _base_row(seed, 900, 21, "Tokyo", policy="f0")])
    err_pool, err_series = _vpool(tmp_path, [_vm(450)], name="err")
    _games(err_pool, [ok, {"policy": "f0", "city": "Tokyo", "seed": seed, "error": "RuntimeError: x"}])
    ser_pool, ser_series = _vpool(tmp_path, [_vm(450)], name="ser")
    _games(ser_series, [_series_row(450, 21, margin=1.5, policy="f0"), _series_row(seed, 21, policy="f0")])
    return [(row_pool, row_series), (err_pool, err_series), (ser_pool, ser_series)]


@pytest.mark.parametrize("seed", [399, 400, 420, 437, 438, 449, 500, 9600, 9650, 9799, 1, 10000, 10149, 69999, 70150])
def test_validation_refuses_search_selection_test_and_other_seeds(tmp_path, seed):
    from evolved_rules.g10 import validate as v
    for pool, series in _bad_seed_pools(tmp_path, seed):
        with pytest.raises(ValueError, match="seed"):
            v.jobs_for([_r()], pool, series, tmp_path / "out")
        with pytest.raises(ValueError, match="seed"):
            v.report(tmp_path / "none", pool, series, _labels(_r()))


def test_seed_messages_name_the_range_they_hit(tmp_path):
    from evolved_rules.g10 import validate as v
    for seed, word in ((420, "search"), (440, "selection"), (9700, "test"), (7, "outside")):
        pool, series = _vpool(tmp_path, [_vm(450), _vm(seed)], name=f"s{seed}")
        with pytest.raises(ValueError, match=word):
            v.jobs_for([_r()], pool, series, tmp_path / "out")


def test_identical_jobs_are_deduplicated_and_different_entries_get_their_own_row_key(tmp_path):
    from evolved_rules.g10 import validate as v
    from evolved_rules.g10.trigger import Always, Rule
    from evolved_rules.ops import s0twin
    pool, series = _vpool(tmp_path, [_vm(450), _vm(451), _vm(452, margin=5.0)])
    same_cell = _r(thr=3.0)                                                  # another rule, same fires: minute 5
    jobs = v.jobs_for([_r(), same_cell, _r("hold_gp3")], pool, series, tmp_path / "out")
    assert [(j["seed"], j["variant"]) for j in jobs] == [
        (450, "edit@prio_gp3"), (450, "edit@hold_gp3"), (451, "edit@prio_gp3"), (451, "edit@hold_gp3")]
    assert len({s0twin.row_key(j) for j in jobs}) == 4                       # s0twin._run would exit on a duplicate
    assert {s0twin.row_key(j) for j in jobs} == {f"f0_Tokyo_{s}_m5_edit@{e}" for s in (450, 451)
                                                 for e in ("prio_gp3", "hold_gp3")}
    static = Rule(Always(), 0, "upg_gp3")                                    # (b) == (c): equal rules, one job a map
    assert len(v.jobs_for([static, static], pool, series, tmp_path / "out")) == 3
    assert v.jobs_for([_r(thr=-9.0)], pool, series, tmp_path / "out") == []   # nothing fires: no jobs

    rows = _outcomes({("prio_gp3", 5): [10, 30], ("hold_gp3", 5): [5, 7]}, [450, 451])
    labels = {"top1": _r(), "top2": same_cell, "top3": _r("hold_gp3"), "static": _r("hold_gp3"), "time_only": _r("hold_gp3")}
    rep = v.report(_vresults(tmp_path, rows), pool, series, labels)
    r = rep["rules"]                                                         # one result answers every rule needing it
    assert r["top1"]["mean"] == r["top2"]["mean"] == pytest.approx(40 / 3) and r["top1"]["fired"] == 2
    assert r["top3"]["mean"] == pytest.approx(4.0) and r["top3"]["n"] == 3
    same = ("n", "fired", "mean", "se", "p")
    assert {k: r["static"][k] for k in same} == {k: r["time_only"][k] for k in same} == {k: r["top3"][k] for k in same}
    assert r["static"]["vs_static"] == r["time_only"]["vs_static"] == r["static"]["vs_time_only"]    # (b) == (c): no error
    text = v.format_report(rep, labels)
    assert "top3: " in text and "(the same rule as top3)" in text and text.count("(the same rule as") == 2


def test_unreadable_rows_are_listed_and_excluded_never_read_as_zero(tmp_path):
    from evolved_rules.g10 import validate as v
    seeds = [450, 451, 452, 453]
    pool, series = _vpool(tmp_path, [_vm(s) for s in seeds])
    rows = [_vtwin(450, 5, "prio_gp3", 910), _vtwin(451, 5, "prio_gp3", 0, error="boom"),
            {**_vtwin(452, 5, "prio_gp3", 0), "trips": None, "prefix_mismatch": {"step": 7}},
            _vtwin(453, 5, "prio_gp3", 930)]
    rows += _outcomes({("hold_gp3", 5): [5, 5, 5, 5]}, seeds)
    rep = v.report(_vresults(tmp_path, rows), pool, series,
                   {"top1": _r(), "static": _r("hold_gp3"), "time_only": _r("hold_gp3")})
    top = rep["rules"]["top1"]
    assert (top["n"], top["fired"], top["mean"]) == (2, 2, 20.0)             # (10 + 30) / 2, not / 4
    assert [(x["map"], x["reason"]) for x in top["excluded"]] == [("Tokyo|451", "error"), ("Tokyo|452", "prefix_mismatch")]
    assert top["excluded"][0]["detail"] == "boom" and top["excluded"][1]["detail"] == {"step": 7}
    vs = top["vs_static"]
    assert (vs["n"], vs["mean"]) == (2, 15.0)                                # maps readable on both sides: 450, 453
    assert rep["rules"]["static"]["n"] == 4 and rep["rules"]["static"]["excluded"] == []
    assert rep["claim"]["complete"] is False and rep["claim"]["primary"]["n"] == 2


def test_a_firing_job_without_any_row_raises(tmp_path):
    from evolved_rules.g10 import validate as v
    pool, series = _vpool(tmp_path, [_vm(450), _vm(451)])
    results = _vresults(tmp_path, [_vtwin(450, 5, "prio_gp3", 910)])         # 451's twin was never run
    with pytest.raises(ValueError, match="no result row"):
        v.report(results, pool, series, _labels(_r()))
    with pytest.raises(ValueError, match="no result row"):
        v.report(tmp_path / "nothing-here", pool, series, _labels(_r()))


def test_a_needed_snapshot_minute_that_is_missing_raises(tmp_path):
    from evolved_rules.g10 import validate as v

    def hole(rows):
        del rows[0]["snaps"]["5"]                    # the game reached minute 21 but has no snapshot at minute 5
        return rows
    pool, series = _vpool(tmp_path, [_vm(450), _vm(451)], edit=hole)
    with pytest.raises(ValueError, match="no snapshot"):
        v.jobs_for([_r()], pool, series, tmp_path / "out")
    with pytest.raises(ValueError, match="no snapshot"):
        v.report(tmp_path / "t", pool, series, _labels(_r()))
    assert len(v.jobs_for([_r(minute=7)], pool, series, tmp_path / "out")) == 2     # a rule that does not need it


def test_a_fire_after_the_games_last_snapshot_is_no_fire(tmp_path):
    from evolved_rules.g10 import validate as v
    from evolved_rules.g10.trigger import Leaf, Rule
    # map 450 is over after minute 9 but its series has states to minute 13; 'time > 10' first holds at minute 11
    pool, series = _vpool(tmp_path, [_vm(450, last=9, slast=13), _vm(451)])
    late = Rule(Leaf("time", ">", 10.0), 0, "prio_gp3")
    jobs = v.jobs_for([late], pool, series, tmp_path / "out")
    assert [(j["seed"], j["minute"]) for j in jobs] == [(451, 11)]
    rep = v.report(_vresults(tmp_path, _outcomes({("prio_gp3", 11): [40]}, [451])), pool, series, _labels(late))
    top = rep["rules"]["top1"]
    assert (top["n"], top["fired"], top["mean"]) == (2, 1, 20.0)


@pytest.mark.parametrize("meta", [
    {"simulator_version": "2026-11-21.f34"}, {"simulator_version": None}, {"randomness": "seeded"},
    {"snap_minutes": [0, 3, 5]}, {"snap_minutes": None}, {"policies": {"f0": "0123456789abcdef"}},
    {"policies": {}}, {"cap": None}, {"cap": 1800.0}, {"cap": 3601}])
def test_pool_meta_must_match_the_run_conditions(tmp_path, meta):
    from evolved_rules.g10 import validate as v
    pool, series = _vpool(tmp_path, [_vm(450)], meta=_vmeta(**meta))
    with pytest.raises(ValueError, match="meta|did not play"):
        v.jobs_for([_r()], pool, series, tmp_path / "out")
    with pytest.raises(ValueError, match="meta|did not play"):
        v.report(tmp_path / "t", pool, series, _labels(_r()))


def test_report_refuses_pools_of_different_caps(tmp_path, monkeypatch):
    from evolved_rules.g10 import validate as v
    pa, sa = _vpool(tmp_path, [_vm(450)], name="a")
    pb, sb = _vpool(tmp_path, [_vm(451)], name="b", meta=_vmeta(cap=1800.0))
    with pytest.raises(ValueError, match="cap"):                             # _check_meta: not the tables' 3600
        v.report(tmp_path / "t", [pa, pb], [sa, sb], _labels(_r()))
    monkeypatch.setattr(v, "_check_meta", lambda pool, meta: float(meta["cap"]))   # past it: the cross-pool check
    with pytest.raises(ValueError, match="different caps"):
        v.report(tmp_path / "t", [pa, pb], [sa, sb], _labels(_r()))


def test_a_pool_without_meta_json_is_refused(tmp_path):
    from evolved_rules.g10 import validate as v
    pool, series = _vpool(tmp_path, [_vm(450)])
    (pool / "meta.json").unlink()
    with pytest.raises(ValueError, match="meta.json"):
        v.jobs_for([_r()], pool, series, tmp_path / "out")


def test_bad_base_or_series_rows_drop_the_map_for_every_rule_and_are_listed(tmp_path):
    from evolved_rules.g10 import validate as v

    def bad_base(rows):
        rows[1] = {"policy": "f0", "city": "Tokyo", "seed": 451, "error": "RuntimeError: x"}
        return rows
    pool, series = _vpool(tmp_path, [_vm(450), _vm(451), _vm(452), _vm(453)], edit=bad_base)
    _games(series, [_series_row(450, 21, policy="f0", margin=1.5), _series_row(451, 21, policy="f0", margin=1.5),
                    _series_row(452, 21, policy="f0", margin=1.5, mismatch={"step": 3})])      # 453 has no series row
    assert [j["seed"] for j in v.jobs_for([_r()], pool, series, tmp_path / "out")] == [450]
    rep = v.report(_vresults(tmp_path, _outcomes({("prio_gp3", 5): [10]}, [450])), pool, series, _labels(_r()))
    assert rep["maps"]["usable"] == 1
    assert sorted((x["map"], x["kind"], x["reason"]) for x in rep["maps"]["excluded"]) == [
        ("Tokyo|451", "base", "error"), ("Tokyo|452", "series", "mismatch"), ("Tokyo|453", "series", "missing")]
    assert rep["claim"]["complete"] is False


def test_series_row_of_another_policy_or_map_is_rejected(tmp_path):
    from evolved_rules.g10 import validate as v
    pool, series = _vpool(tmp_path, [_vm(450)])
    _games(series, [_series_row(450, 21, policy="other")])
    with pytest.raises(ValueError, match="policy"):
        v.jobs_for([_r()], pool, series, tmp_path / "out")
    _games(series, [_series_row(451, 21, policy="f0")])                      # a valid seed, but not in the pool
    with pytest.raises(ValueError, match="not in the pool"):
        v.jobs_for([_r()], pool, series, tmp_path / "out")


_NOISE = [0, 3, -2, 5, -4, 1, 2, -3, 4, -1, 6, -5]


def _claim_setup(tmp_path, time_only_gain):
    from evolved_rules.g10.trigger import Always, Rule
    seeds = list(range(450, 462))
    pool, series = _vpool(tmp_path, [_vm(s) for s in seeds])
    spec = {("prio_gp3", 5): [40 + x for x in _NOISE],                       # top1
            ("prio_cma7", 5): [100 + x for x in _NOISE],                     # top2: far better on these maps
            ("hold_gp3", 0): [10 + x for x in reversed(_NOISE)],             # (b), static
            ("upg_gp3", 3): [time_only_gain + x for x in _NOISE[3:] + _NOISE[:3]]}    # (c), time-only
    rules = {"top1": _r(), "top2": _r("prio_cma7"), "static": Rule(Always(), 0, "hold_gp3"),
             "time_only": Rule(Always(), 3, "upg_gp3")}
    return pool, series, rules, spec, seeds


def test_claim_needs_the_primary_and_both_secondaries(tmp_path):
    import numpy as np
    from scipy import stats
    from evolved_rules.g10 import validate as v
    pool, series, rules, spec, seeds = _claim_setup(tmp_path, 10)
    rep = v.report(_vresults(tmp_path, _outcomes(spec, seeds)), pool, series, rules)
    c = rep["claim"]
    d_best = np.array(spec[("prio_gp3", 5)], float)
    d_static = np.array(spec[("hold_gp3", 0)], float)
    d_time = np.array(spec[("upg_gp3", 3)], float)
    for key, d in (("primary", d_best), ("secondary_static", d_best - d_static), ("secondary_time_only", d_best - d_time)):
        ref = stats.ttest_1samp(d, 0.0, alternative="greater")
        assert c[key]["n"] == 12 and c[key]["mean"] == pytest.approx(d.mean())
        assert c[key]["se"] == pytest.approx(d.std(ddof=1) / np.sqrt(12))
        assert c[key]["p"] == pytest.approx(ref.pvalue) and c[key]["pass"] is True
    assert c["state_triggering_helps"] is True and c["best"] == "top1" and c["alpha"] == 0.05
    assert c["complete"] is False                                            # 12 maps, 800 planned
    assert v.report(tmp_path / "twins", pool, series, rules, planned_maps=12)["claim"]["complete"] is True
    # the other rules get the same statistics; top2 beating top1 on these maps does not change the claim's rule
    assert rep["rules"]["top2"]["mean"] > rep["rules"]["top1"]["mean"] + 50
    assert c["primary"]["mean"] == rep["rules"]["top1"]["mean"]
    assert rep["rules"]["static"]["vs_static"]["mean"] == 0 and rep["rules"]["top2"]["vs_time_only"]["p"] < 1e-6


def test_claim_fails_when_one_secondary_does_not_pass_although_the_primary_does(tmp_path):
    from evolved_rules.g10 import validate as v
    pool, series, rules, spec, seeds = _claim_setup(tmp_path, 60)            # (c) gains 60 > top1's 40
    c = v.report(_vresults(tmp_path, _outcomes(spec, seeds)), pool, series, rules)["claim"]
    assert c["primary"]["pass"] is True and c["secondary_static"]["pass"] is True
    assert c["secondary_time_only"]["pass"] is False and c["secondary_time_only"]["mean"] < 0
    assert c["state_triggering_helps"] is False


def test_claim_fails_when_the_primary_does_not_pass(tmp_path):
    from evolved_rules.g10 import validate as v
    pool, series, rules, spec, seeds = _claim_setup(tmp_path, 10)
    spec[("prio_gp3", 5)] = list(_NOISE)                                     # top1 gains nothing over C*
    c = v.report(_vresults(tmp_path, _outcomes(spec, seeds)), pool, series, rules)["claim"]
    assert c["primary"]["pass"] is False and c["state_triggering_helps"] is False


def test_a_single_map_never_passes_and_the_statistics_edge_cases(tmp_path):
    import json
    import math
    from evolved_rules.g10 import validate as v
    # closed form: df = 1, t = 2 -> one-sided p = 1/2 - atan(t)/pi
    t = v._test([1, 3])
    assert (t["n"], t["mean"], t["se"], t["t"]) == (2, 2.0, pytest.approx(1.0), pytest.approx(2.0))
    assert t["p"] == pytest.approx(0.5 - math.atan(2.0) / math.pi)
    assert v._test([]) == {"n": 0, "mean": None, "se": None, "t": None, "p": None}
    one = v._test([50])
    assert one == {"n": 1, "mean": 50.0, "se": None, "t": None, "p": None} and not v._passes(one, 0.05)
    flat = v._test([2, 2, 2])
    assert flat["t"] is None and flat["p"] == 0.0 and flat["se"] == 0.0 and v._passes(flat, 0.05)
    assert v._test([0, 0, 0])["p"] == 1.0 and not v._passes(v._test([0, 0, 0]), 0.05)
    assert v._test([-3, -1, -2, -4])["p"] > 0.95                              # a loss is never evidence of a gain
    json.dumps([one, flat, v._test([])], allow_nan=False)                     # no nan / inf reaches the JSON
    pool, series = _vpool(tmp_path, [_vm(450)])
    rep = v.report(_vresults(tmp_path, [_vtwin(450, 5, "prio_gp3", 990)]), pool, series, _labels(_r()))
    assert rep["claim"]["primary"]["pass"] is False and rep["claim"]["state_triggering_helps"] is False
    json.dumps(rep, allow_nan=False)


def test_report_over_two_machines_and_the_same_map_in_two_pools(tmp_path):
    from evolved_rules.g10 import validate as v
    rules = _labels(_r())
    pa, sa = _vpool(tmp_path, [_vm(450), _vm(451)], name="a")
    pb, sb = _vpool(tmp_path, [_vm(452), _vm(453, margin=5.0)], name="b")
    ra = _vresults(tmp_path, _outcomes({("prio_gp3", 5): [10, 20]}, [450, 451]), name="ta")
    rb = _vresults(tmp_path, _outcomes({("prio_gp3", 5): [30]}, [452]), name="tb")
    rep = v.report([ra, rb], [pa, pb], [sa, sb], rules)
    assert rep["maps"]["usable"] == 4 and rep["rules"]["top1"]["n"] == 4 and rep["rules"]["top1"]["fired"] == 3
    assert rep["rules"]["top1"]["mean"] == 15.0
    with pytest.raises(ValueError, match="two pools"):
        v.report([ra, rb], [pa, pa], [sa, sa], rules)
    with pytest.raises(ValueError, match="one series dir per pool"):
        v.report([ra, rb], [pa, pb], [sa], rules)
    with pytest.raises(ValueError, match="two results dirs"):
        v.report([ra, ra], [pa], [sa], rules)


def test_report_needs_the_three_labels(tmp_path):
    from evolved_rules.g10 import validate as v
    pool, series = _vpool(tmp_path, [_vm(450)])
    with pytest.raises(ValueError, match="time_only"):
        v.report(tmp_path / "t", pool, series, {"top1": _r(), "static": _r()})


def _search_json(path, tops, static, time_only, search=(400, 437), select=(438, 449)):
    import json
    from evolved_rules.g10.trigger import to_json
    path.write_text(json.dumps({
        "seeds": {"search": list(search), "select": list(select)},
        "top": [{"rule": to_json(r)} for r in tops],
        "baselines": {"static": {"rule": to_json(static)}, "time_only": {"rule": to_json(time_only)}}}), encoding="utf-8")
    return path


def test_load_rules_labels_follow_the_search_order_and_refuse_validation_seeds(tmp_path):
    from evolved_rules.g10 import validate as v
    from evolved_rules.g10.trigger import Always, Rule
    a, b = _r(), _r("hold_gp3")
    b0 = Rule(Always(), 0, "upg_gp3")
    rules = v.load_rules(_search_json(tmp_path / "s.json", [a, b], b0, b0))
    assert list(rules) == ["top1", "top2", "static", "time_only"]
    assert rules["top1"] == a and rules["top2"] == b and rules["static"] == rules["time_only"] == b0
    for bad in (dict(select=(438, 450)), dict(search=(400, 460)), dict(select=(450, 460)), dict(search=(399, 437))):
        with pytest.raises(ValueError, match="unseen"):
            v.load_rules(_search_json(tmp_path / "bad.json", [a], b0, b0, **bad))
    (tmp_path / "junk.json").write_text('{"top": []}', encoding="utf-8")
    with pytest.raises(ValueError, match="not a g10.search output"):
        v.load_rules(tmp_path / "junk.json")
    with pytest.raises(ValueError, match="no top rules"):
        v.load_rules(_search_json(tmp_path / "empty.json", [], b0, b0))


def test_cli_report_prints_the_verdict_and_writes_strict_json(tmp_path, capsys):
    import json
    from evolved_rules.g10 import validate as v
    pool, series, rules, spec, seeds = _claim_setup(tmp_path, 10)
    results = _vresults(tmp_path, _outcomes(spec, seeds))
    search = _search_json(tmp_path / "s.json", [rules["top1"], rules["top2"]], rules["static"], rules["time_only"])
    out = tmp_path / "rep.json"
    assert v.main(["report", "--search", str(search), "--pool", str(pool), "--series", str(series),
                   "--results", str(results), "--out", str(out)]) == 0
    text = capsys.readouterr().out
    assert "state triggering helps: YES" in text and "INCOMPLETE" in text and "12 usable of 800 planned" in text
    rep = json.loads(out.read_text(encoding="utf-8"), parse_constant=lambda c: pytest.fail(f"{c} in the JSON"))
    assert rep["claim"]["state_triggering_helps"] is True and set(rep["rules"]) == {"top1", "top2", "static", "time_only"}
    with pytest.raises(SystemExit) as e:                                      # a missing twin row: refuse, exit 2
        v.main(["report", "--search", str(search), "--pool", str(pool), "--series", str(series),
                "--results", str(tmp_path / "empty")])
    assert e.value.code == 2


def test_cli_run_hands_exactly_the_jobs_to_s0twin_run_and_refuses_bad_seeds(tmp_path, monkeypatch, capsys):
    from evolved_rules.g10 import validate as v
    from evolved_rules.g10.trigger import Always, Rule
    from evolved_rules.host import RANDOMNESS_ENV
    from evolved_rules.ops import s01, s0twin
    monkeypatch.setenv("PYTHONHASHSEED", "0")                                  # restored by monkeypatch afterwards
    monkeypatch.setenv(RANDOMNESS_ENV, "keyed")
    calls = []
    monkeypatch.setattr(s0twin, "_run", lambda *a: calls.append(a) or 0)
    monkeypatch.setattr(s01, "_meta", lambda a, argv, extra: {"argv": list(argv), **extra})
    pool, series = _vpool(tmp_path, [_vm(450), _vm(451, margin=5.0)])
    b0 = Rule(Always(), 0, "upg_gp3")
    search = _search_json(tmp_path / "s.json", [_r()], b0, b0)
    out = tmp_path / "twins"
    assert v.main(["run", "--search", str(search), "--pool", str(pool), "--series", str(series), "--out", str(out),
                   "--workers", "2", "--resume"]) == 0
    (fn, jobs, workers, out_dir, meta, resume), = calls
    assert fn is s0twin._twin_job and (workers, out_dir, resume) == (2, out, True)
    assert jobs == v.jobs_for(list(v.load_rules(search).values()), pool, series, out)
    assert len(jobs) == 3 and {j["variant"] for j in jobs} == {"edit@prio_gp3", "edit@upg_gp3"}   # 450 and 451 at minute 0
    assert meta["rules"].keys() == {"top1", "static", "time_only"} and meta["cap"] == 3600.0 and meta["tool"] == "g10.validate"
    # no rule fires anywhere: nothing is run, and that is not an error
    calls.clear()
    nothing = _search_json(tmp_path / "n.json", [_r(thr=-9.0)], _r(thr=-9.0), _r(thr=-9.0))
    assert v.main(["run", "--search", str(nothing), "--pool", str(pool), "--series", str(series), "--out", str(out)]) == 0
    assert calls == [] and "nothing to play" in capsys.readouterr().out
    # a pool with a search seed: refused before anything is played
    bad_pool, bad_series = _vpool(tmp_path, [_vm(450), _vm(420)], name="bad")
    with pytest.raises(SystemExit) as e:
        v.main(["run", "--search", str(search), "--pool", str(bad_pool), "--series", str(bad_series), "--out", str(out)])
    assert e.value.code == 2 and calls == []


def test_load_rules_reads_what_search_main_really_writes(tmp_path):
    import json
    from evolved_rules.g10 import table as tbl, validate as v
    from evolved_rules.g10.search import main
    from evolved_rules.g10.trigger import from_json
    tbl.save(_planted_table(), tmp_path / "t.json")
    out = tmp_path / "out.json"
    assert main(["--table", str(tmp_path / "t.json"), "--search", "400-409", "--select", "410-413", "--top", "5",
                 "--out", str(out), "--candidates", "20", "--gp-pop", "20", "--gp-gens", "2"]) == 0
    res = json.loads(out.read_text(encoding="utf-8"))
    rules = v.load_rules(out)
    assert list(rules) == ["top1", "top2", "top3", "top4", "top5", "static", "time_only"]
    assert [rules[f"top{i}"] for i in range(1, 6)] == [from_json(t["rule"]) for t in res["top"]]
    assert rules["static"] == from_json(res["baselines"]["static"]["rule"])
    assert rules["time_only"] == from_json(res["baselines"]["time_only"]["rule"])


def test_jobs_equal_the_jobs_that_s0twin_twin_builds_for_the_same_cells(tmp_path, monkeypatch):
    from evolved_rules.g10 import validate as v
    from evolved_rules.g10.library import BASE, LIBRARY
    from evolved_rules.host import RANDOMNESS_ENV
    from evolved_rules.ops import s01, s0twin
    monkeypatch.setenv("PYTHONHASHSEED", "0")                                  # restored by monkeypatch afterwards
    monkeypatch.setenv(RANDOMNESS_ENV, "keyed")
    calls = []
    monkeypatch.setattr(s0twin, "_run", lambda *a: calls.append(a) or 0)       # nothing is played
    monkeypatch.setattr(s01, "_meta", lambda a, argv, extra: dict(extra))      # no host DLL needed
    pool, series = _vpool(tmp_path, [_vm(450), _vm(451)])
    entry = next(e for e in LIBRARY if e.name == "prio_gp3")
    out = tmp_path / "out"
    assert s0twin.main(["twin", "--base", str(pool), "--policy", f"f0={BASE}", "--minutes", "5", "--variants",
                        "edit@prio_gp3", "--edit-tree", entry.tree, "--edit-from", entry.donor, "--out", str(out)]) == 0
    (_, theirs, *_), = calls
    assert len(theirs) == 2 and v.jobs_for([_r()], pool, series, out) == theirs


# ---- amendments A1-A3 (2026-12-01) -----------------------------------------------------------------------------

def test_a1_validation_seeds_are_450_499_and_70000_70149():
    from evolved_rules.g10 import validate as v
    assert len(v.VALIDATION_SEEDS) == 200 and v.PLANNED_MAPS == 800
    assert 450 in v.VALIDATION_SEEDS and 499 in v.VALIDATION_SEEDS
    assert 70000 in v.VALIDATION_SEEDS and 70149 in v.VALIDATION_SEEDS
    assert 500 not in v.VALIDATION_SEEDS and 70150 not in v.VALIDATION_SEEDS and 10000 not in v.VALIDATION_SEEDS


def test_a1_new_seeds_are_accepted_and_reported_per_range(tmp_path):
    from evolved_rules.g10 import validate as v
    pool, series = _vpool(tmp_path, [_vm(450), _vm(451), _vm(70000), _vm(70149)])
    jobs = v.jobs_for([_r()], pool, series, tmp_path / "out")
    assert [j["seed"] for j in jobs] == [450, 451, 70000, 70149]
    rows = _outcomes({("prio_gp3", 5): [10, 30, -20, -40]}, [450, 451, 70000, 70149])
    rep = v.report(_vresults(tmp_path, rows), pool, series, _labels(_r()))
    sub = rep["claim"]["subsets"]
    assert sub["450-499"]["primary"]["n"] == 2 and sub["450-499"]["primary"]["mean"] == 20.0
    assert sub["70000-70149"]["primary"]["n"] == 2 and sub["70000-70149"]["primary"]["mean"] == -30.0
    assert rep["rules"]["top1"]["mean"] == -5.0
    assert "seeds 70000-70149: vs C* -30.0" in v.format_report(rep, _labels(_r()))


def test_a3_unfinished_maps_raise_by_default_and_are_dropped_for_every_rule_with_the_cutoff(tmp_path):
    from evolved_rules.g10 import validate as v
    pool, series = _vpool(tmp_path, [_vm(450), _vm(451), _vm(452)])
    rules = {"top1": _r(), "static": _r("hold_gp3", 0, thr=99.0), "time_only": _r()}
    rows = (_outcomes({("prio_gp3", 5): [10, 30, 50]}, [450, 451, 452])
            + _outcomes({("hold_gp3", 0): [1, 2]}, [450, 451]))               # 452's static twin is not done
    res = _vresults(tmp_path, rows)
    with pytest.raises(ValueError, match="no result row"):
        v.report(res, pool, series, rules)
    rep = v.report(res, pool, series, rules, allow_unfinished=True)
    assert rep["maps"]["unfinished"] == ["Tokyo|452"] and rep["maps"]["usable"] == 2
    assert all(r["n"] == 2 for r in rep["rules"].values())                    # the same maps for every rule
    assert rep["rules"]["top1"]["mean"] == 20.0 and rep["claim"]["complete"] is False
    assert "1 unfinished at the cutoff" in v.format_report(rep, rules)


def test_a2_gate_finds_the_planted_cell_and_runs_r4():
    from evolved_rules.g10.gate import gate
    from evolved_rules.g10.search import split
    t = _planted_table()
    search_maps, _ = split(t, range(400, 410), range(410, 414))
    g = gate(t, search_maps, flips=2000, seed=0)
    b = g["best_time_only"]
    assert (b["minute"], b["entry"], b["mean"]) == (7, "prio_gp3", 20.0)
    assert g["cells"] == 88 and g["maps"] == 40 and g["passes_bar"] is False   # +20 is not > +20
    assert g["null_max"]["median"] < 20.0 and g["run_r4"] is True
    assert g["hindsight"]["mean"] >= 20.0


def test_a2_gate_skips_r4_when_every_cell_is_below_the_null_median():
    from evolved_rules.g10.gate import gate
    from evolved_rules.g10.search import split
    t = _planted_table(planted=False)
    for k in t.diff:
        t.diff[k] = -5
    search_maps, _ = split(t, range(400, 410), range(410, 414))
    g = gate(t, search_maps, flips=2000, seed=0)
    assert g["best_time_only"]["mean"] == -5.0 and g["run_r4"] is False
    assert g["hindsight"]["mean"] == 0.0 and g["null_max"]["p_value"] == 1.0


def test_a2_gate_leaves_an_excluded_cell_out_of_its_mean():
    from evolved_rules.g10.gate import time_only_matrix
    from evolved_rules.g10.search import split
    import math
    t = _planted_table(planted=False)
    key = t.maps[0]
    del t.diff[(key, 3, "upg_gp3")]
    t.excluded.append({"kind": "twin", "map": key, "minute": 3, "entry": "upg_gp3", "reason": "error"})
    search_maps, _ = split(t, range(400, 410), range(410, 414))
    cells, v = time_only_matrix(t, search_maps)
    assert math.isnan(v[0, cells.index((3, "upg_gp3"))])
