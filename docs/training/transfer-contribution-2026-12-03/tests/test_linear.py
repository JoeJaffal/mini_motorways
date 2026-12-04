import json
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
from variants import ARCHIVE, FEATURES, LAYOUTS, LinearScorer, VariantAdapter, run_variant  # noqa: E402

WEIGHTS = json.loads((HERE / "measurements" / "cstar-effective-weights.json").read_text())


def test_cstar_is_linear_under_adapter():
    assert WEIGHTS["max_linear_residual"] < 1e-9
    assert WEIGHTS["max_phase_weight_gap"] < 1e-12


def test_scales_positive():
    assert all(WEIGHTS["scales"][k] > 0 for k in FEATURES)


@pytest.mark.parametrize("layout", LAYOUTS)
def test_linear_scorer_reproduces_cstar(layout):
    want = json.loads((ARCHIVE / "measurements" / f"cstar-{layout}-0.json").read_text())
    got = run_variant(layout, VariantAdapter(LinearScorer(WEIGHTS["weights"])))
    assert [a["edge"] for a in got["actions"]] == [a["edge"] for a in want["actions"]]
    assert got["ad"] == want["ad"]
