"""gp-10 g10: the library of alternative trees for the trigger growth rule."""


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
