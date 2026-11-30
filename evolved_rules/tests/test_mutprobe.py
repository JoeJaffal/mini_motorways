import math

from evolved_rules.ops.mutprobe import first_max, offer_choice, pass_decision


def test_first_max_keeps_the_earliest_and_skips_non_finite():
    assert first_max([1.0, 3.0, 3.0, -math.inf]) == 1
    assert first_max([math.nan, -math.inf]) is None


def test_pass_decision_builds_only_when_best_clears_hold():
    assert pass_decision([1.0, 2.5], 2.0) == (True, 1)
    assert pass_decision([1.0, 2.5], 3.0) == (False, 1)
    assert pass_decision([1.0, 2.5], math.nan) == (False, 1)
    assert pass_decision([], 0.0) == (False, None)


def test_offer_choice_prefers_lower_index_on_ties_and_ranks_nan_lowest():
    assert offer_choice([2.0, 2.0, 1.0]) == 0
    assert offer_choice([math.nan, 0.5]) == 1


def test_replicate_pick_is_seeded_and_near_the_fraction():
    from evolved_rules.ops.mutprobe import replicate_pick
    picks = [replicate_pick("m2001", "Tokyo", s, 0.25) for s in range(2000)]
    assert picks == [replicate_pick("m2001", "Tokyo", s, 0.25) for s in range(2000)]
    assert 0.21 < sum(picks) / len(picks) < 0.29


def test_tagged_variant_parses_as_its_kind():
    from evolved_rules.ops.s0twin import _parse_variant
    assert _parse_variant("edit@m2041") == ("edit", 0)
    assert _parse_variant("editnull1@m2041") == ("editnull", 1)
