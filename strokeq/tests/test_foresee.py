"""G0b tools (strokeq.foresee): the rank AUC and the game-level bootstrap of the AUC difference."""
import numpy as np
import pytest

pytest.importorskip("torch")

from strokeq.foresee import auc, delta_auc_ci  # noqa: E402


def test_auc_known():
    assert auc([0.1, 0.4, 0.35, 0.8], [0, 0, 1, 1]) == 0.75


def test_bootstrap_by_game():
    # 4 games of 100 rows; every row of a game shares its label: games 0 and 1 positive, 2 and 3 negative.
    games = np.repeat(np.arange(4), 100)
    labels = (games < 2).astype(int)
    model = labels.astype(float)  # perfect in every resample
    base = np.select([games == 0, games == 1], [0.2, 0.8], 0.5)  # AUC = share of the positive rows from game 1
    ci = delta_auc_ci(model, base, labels, games, n_boot=2000, seed=0)
    assert ci["model_auc"] == 1.0
    assert ci["baseline_auc"] == 0.5
    assert ci["delta"] == 0.5
    # Resampling games: a resample draws m positive games, k of them game 1, so the baseline AUC is k / m and spans
    # 0..1 (about a quarter of the resamples each give 0 and 1); resamples with no positive or no negative game
    # (2 / 16 of them) have no AUC and are dropped. Resampling rows would keep 100 of about 200 positive rows from
    # game 1, a delta CI of about 0.5 +- 0.07, and never lose a class.
    assert ci["lo"] <= 0.01
    assert ci["hi"] >= 0.99
    assert 1500 < ci["boot_valid"] < 2000
