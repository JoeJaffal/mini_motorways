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
