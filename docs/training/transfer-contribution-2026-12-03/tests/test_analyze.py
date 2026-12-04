import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
from analyze import archive_metrics, percentile  # noqa: E402

UNSERVED = {  # C*, simple, HS-MC mean, GNN mean (computed from the archived measurements)
    "Epworth_Demo": (51, 51, 61.33, 52),
    "CapeTown1": (83, 91, 100.33, 91),
    "CapeTown2": (445, 491, 527.67, 517),
    "india": (702, 681, 879, 686.33),
}


@pytest.mark.parametrize("layout", sorted(UNSERVED))
def test_unserved_area_matches_archive(layout):
    got = [archive_metrics(m, layout)["unserved_area"] for m in ("cstar", "simple", "hs", "gnn")]
    assert got == pytest.approx(UNSERVED[layout], abs=0.01)


def test_percentile_counts_ties_half_and_inf_as_worst():
    assert percentile(1.0, [2.0, 1.0, 0.5, float("inf")]) == pytest.approx((2 + 0.5) / 4)
