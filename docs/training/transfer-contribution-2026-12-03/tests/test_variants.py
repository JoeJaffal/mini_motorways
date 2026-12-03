import json
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
from variants import ARCHIVE, LAYOUTS, VariantAdapter, run_variant  # noqa: E402


def archived(method, layout):
    return json.loads((ARCHIVE / "measurements" / f"{method}-{layout}-0.json").read_text())


@pytest.mark.parametrize("layout", LAYOUTS)
@pytest.mark.parametrize("method", ["cstar", "simple"])
def test_first_tie_reproduces_archive(method, layout):
    want = archived(method, layout)
    got = run_variant(layout, VariantAdapter(method))
    assert [a["edge"] for a in got["actions"]] == [a["edge"] for a in want["actions"]]
    assert got["ad"] == want["ad"]
    assert got["cost"] == want["cost"]
    assert got["first_access"] == want["first_access"]
    assert got["unserved_area"] == sum(a["inaccessible"] for a in want["actions"])
