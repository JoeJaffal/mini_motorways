import sys
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
from run_null import EFFECTIVE, draw_weights, run_draw  # noqa: E402
from variants import FEATURES  # noqa: E402


def test_draws_are_reproducible_and_distinct():
    assert draw_weights("gauss", 7) == draw_weights("gauss", 7)
    assert draw_weights("gauss", 7) != draw_weights("gauss", 8)
    assert draw_weights("gauss", 7) != draw_weights("perm", 7)


def test_perm_draw_permutes_cstar_standardized_weights():
    s = EFFECTIVE["scales"]
    got = sorted(round(draw_weights("perm", 3)[k] * s[k], 12) for k in FEATURES)
    want = sorted(round(EFFECTIVE["weights"][k] * s[k], 12) for k in FEATURES)
    assert got == want


def test_disconnected_run_is_recorded():
    record = run_draw("Epworth_Demo", dict.fromkeys(FEATURES, 0.0) | {"tiles_needed": 1.0})
    assert isinstance(record["connected"], bool)
    assert len(record["edges"]) == 33
    if not record["connected"]:
        assert record["final_ad"] is None
