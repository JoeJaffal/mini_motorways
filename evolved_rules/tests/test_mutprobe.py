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
