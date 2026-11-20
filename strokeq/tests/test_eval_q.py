"""The pilot's Q calibration monitor (strokeq.eval_q) and the step-ladder probe (strokeq.pilot_probe), Plan 2 Task 16:
R_bin on synthetic Q and returns, the 20-game bin floor, the policy change rate, B6's ladder and clock fit (and the
nb subcommand with a frozen clock), rho on stub losses with known gradient norms, and the probe's --mask-cache
refusal.

The modules are imported inside each test, so a missing module fails every test. No game is played; every write goes
under tmp_path."""
import datetime as dt
import json
import math

import numpy as np
import pytest

torch = pytest.importorskip("torch")


def _eval_q():
    from strokeq import eval_q
    return eval_q


def _probe():
    from strokeq import pilot_probe
    return pilot_probe


def _game(times, q, g):
    return {"t": np.asarray(times, dtype=float), "q": np.asarray(q, dtype=float), "g": np.asarray(g, dtype=float)}


# --- R_bin ------------------------------------------------------------------------------------------------------

def test_rbin_known():
    """Q = 2 G in every 100-s bin of 200-1400 s: R_bin 2 with a degenerate CI; |mean Q - mean G| = mean G; times
    outside 200-1400 s are not binned."""
    ev = _eval_q()
    rng = np.random.default_rng(1)
    games = []
    for j in range(25):
        t = np.arange(0.0, 1600.0, 10.0)  # 100 s .. 1590 s: also before 200 and after 1400
        g = 50.0 + 0.01 * t + rng.normal(0, 1, len(t)) + j
        games.append(_game(t, 2.0 * g, g))
    table = ev.rbin_table(games, n_boot=2000)
    bins = table["bins"]
    assert [(b["lo"], b["hi"]) for b in bins] == [(lo, lo + 100) for lo in range(200, 1400, 100)]
    for b in bins:
        assert b["counted"] and b["games"] == 25 and b["decisions"] == 25 * 10
        assert b["r_bin"] == pytest.approx(2.0, abs=1e-12)
        assert b["ci"][0] == pytest.approx(2.0, abs=1e-12) and b["ci"][1] == pytest.approx(2.0, abs=1e-12)
        assert b["abs_diff"] == pytest.approx(b["mean_g"], rel=1e-12)
        sel = [x for gm in games for x, t in zip(gm["g"], gm["t"]) if b["lo"] <= t < b["hi"]]
        assert b["mean_g"] == pytest.approx(float(np.mean(sel)), rel=1e-12)
    assert table["r_bin_min"] == pytest.approx(2.0) and table["r_bin_max"] == pytest.approx(2.0)

    # a known ratio of means with spread across games: the CI covers it and is not degenerate
    games2 = [_game([250.0, 260.0], [g1 * f, g2 * f], [g1, g2])
              for g1, g2, f in zip(rng.uniform(10, 20, 40), rng.uniform(10, 20, 40), rng.uniform(0.5, 1.5, 40))]
    b = ev.rbin_table(games2, n_boot=4000)["bins"][0]
    want = sum(gm["q"].sum() for gm in games2) / sum(gm["g"].sum() for gm in games2)
    assert b["r_bin"] == pytest.approx(want, rel=1e-12)
    assert b["ci"][0] < want < b["ci"][1]
    assert ev.rbin_table(games2, n_boot=4000)["bins"][0]["ci"] == b["ci"]  # seed 0: reproducible


def test_rbin_bins_min_20_games():
    """A bin counts only with >= 20 games having a decision in it; uncounted bins report their values but no
    verdict range."""
    ev = _eval_q()
    games = [_game([250.0, 350.0], [3.0, 3.0], [1.0, 1.0]) for _ in range(20)]  # bins 200 and 300: 20 games
    games += [_game([450.0], [1.0], [1.0]) for _ in range(19)]  # bin 400: 19 games
    table = ev.rbin_table(games, n_boot=500)
    by_lo = {b["lo"]: b for b in table["bins"]}
    assert by_lo[200]["counted"] and by_lo[300]["counted"] and by_lo[200]["games"] == 20
    assert not by_lo[400]["counted"] and by_lo[400]["games"] == 19 and by_lo[400]["r_bin"] == pytest.approx(1.0)
    assert not by_lo[500]["counted"] and by_lo[500]["games"] == 0 and by_lo[500]["r_bin"] is None
    assert table["counted_bins"] == [200, 300]
    assert table["r_bin_min"] == pytest.approx(3.0) and table["r_bin_max"] == pytest.approx(3.0)  # counted only


def test_policy_change_rate(tmp_path):
    """Delta = the share of decisions whose argmax is not in equivalent_set(argmax W) (synthetic sets), on the fixed
    subsample (_check_subsample)."""
    ev = _eval_q()
    ref_sets = [np.array([5, 6, 7]), np.array([1]), np.array([2, 9]), np.array([4]), np.array([8, 3])]
    assert ev.policy_change_rate([6, 1, 9, 4, 3], ref_sets) == 0.0
    assert ev.policy_change_rate([5, 2, 9, 0, 3], ref_sets) == pytest.approx(2 / 5)
    assert ev.policy_change_rate([0, 0, 0, 0, 0], ref_sets) == 1.0
    assert ev.policy_change_rate([], []) is None
    with pytest.raises(ValueError):
        ev.policy_change_rate([1, 2], ref_sets)
    _check_subsample(tmp_path)


def _check_subsample(tmp_path):
    """The fixed subsample (train_q.heldout_subsample, used by train_q and eval_q alike): command decisions only
    (never a wait), drawn with seed 0, in path then decision order, independent of the order the files are given."""
    ev = _eval_q()
    from strokeq.train_bc import WAIT_1
    paths = []
    for j, intended in enumerate(([3, WAIT_1, 7, WAIT_1 + 2, 0], [WAIT_1, 11, 12, 13])):
        p = tmp_path / f"{59900 + j}.npz"
        np.savez(p, intended_B=np.asarray(intended, dtype=np.int32))
        paths.append(p)
    every = ev.heldout_subsample(paths, n=100)
    assert every == [(str(paths[0]), 0), (str(paths[0]), 2), (str(paths[0]), 4), (str(paths[1]), 1),
                     (str(paths[1]), 2), (str(paths[1]), 3)]
    some = ev.heldout_subsample(paths[::-1], n=4)
    assert len(some) == 4 and set(some) <= set(every) and some == sorted(some, key=every.index)
    assert ev.heldout_subsample(paths, n=4) == some


# --- the ladder and the clock fit -------------------------------------------------------------------------------

def test_probe_ladder():
    """B6's lock with T_A = 0.35 h and r_C = 10 steps/s."""
    pp = _probe()
    t_a = 0.35
    assert pp.n_cap(t_a, 5.0, 10.0) == 60_000
    assert pp.n_cap(t_a, 4.99, 10.0) == 45_000
    assert pp.n_cap(t_a, 3.5, 10.0) == 45_000
    assert pp.n_cap(t_a, 2.5, 10.0) == 30_000
    assert pp.n_cap(t_a, 1.85, 10.0) == 20_000
    assert pp.n_cap(t_a, 1.84, 10.0) is None
    assert pp.n_cap(t_a, 5.0, 5.0) == 45_000


def test_n_b_by_clock(tmp_path, monkeypatch, capsys):
    """B6's case-B example, then the nb subcommand on a synthetic probe.json with a frozen clock, which refuses to
    overwrite its nb.json."""
    pp = _probe()
    assert pp.n_b_by_clock(0.35, 5, 10, 60_000, [9.5 - 3.0 - 0.36]) == 45_000
    assert pp.n_b_by_clock(0.35, 5, 10, 60_000, [2.0]) is None
    assert pp.n_b_by_clock(0.35, 5, 10, 60_000, [3.0, 1.0]) == 30_000
    assert pp.n_b_by_clock(0.35, 5, 10, 30_000, [20.0]) == 30_000  # never above N_cap
    assert pp.n_b_by_clock(0.35, 5, 10, None, [20.0]) is None  # a cancelled probe

    probe = tmp_path / "pilot-probe" / "probe.json"
    probe.parent.mkdir()
    probe.write_text(json.dumps({"r_a": 10_000 / (0.35 * 3600), "r_p": 5.0, "r_c": 10.0, "t_a_h": 0.35,
                                 "rho_probe": 0.125, "lambda_td": 4.0, "n_cap": 60_000, "cancelled": False}))
    nb = tmp_path / "pilot-probe" / "nb.json"
    # 00:50: (07:15 - 00:50) - 0.25 h = 6.1667 h tonight; with no later night 1.2 * 5.35 = 6.42 h does not fit
    monkeypatch.setattr(pp, "_now", lambda: dt.datetime(2026, 11, 23, 0, 50))
    assert pp.main(["nb", "--probe", str(probe), "--future-h-left", "--out", str(nb)]) == 0
    got = json.loads(nb.read_text())
    assert got["cancelled"] is False and got["n_b"] == 45_000 and got["td_weight"] == 4.0
    assert got["h_left_tonight"] == pytest.approx(6.0 + 25 / 60 - 0.25) and got["h_left"] == [got["h_left_tonight"]]
    assert got["now"].startswith("2026-11-23T00:50") and got["probe_sha256"]
    # a second run refuses to overwrite nb.json (exit 2), so N_B never changes after P starts
    before = nb.read_bytes()
    assert pp.main(["nb", "--probe", str(probe), "--future-h-left", "9.5", "--out", str(nb)]) == 2
    assert nb.read_bytes() == before and "exists" in capsys.readouterr().err
    # 22:00 with a later night of 9.5 h: 60,000; a 21:30 queue start that reached P's line at 05:00 with nothing
    # later: 2.0 h, cancelled
    monkeypatch.setattr(pp, "_now", lambda: dt.datetime(2026, 11, 22, 22, 0))
    nb2 = tmp_path / "nb2.json"
    assert pp.main(["nb", "--probe", str(probe), "--future-h-left", "9.5", "--out", str(nb2)]) == 0
    got = json.loads(nb2.read_text())
    assert got["n_b"] == 60_000 and got["h_left"] == [pytest.approx(9.0), 9.5]
    monkeypatch.setattr(pp, "_now", lambda: dt.datetime(2026, 11, 23, 5, 0))
    nb3 = tmp_path / "nb3.json"
    assert pp.main(["nb", "--probe", str(probe), "--out", str(nb3)]) == 0
    got = json.loads(nb3.read_text())
    assert got["cancelled"] is True and got.get("n_b") is None


# --- rho and the probe summary ----------------------------------------------------------------------------------

def test_probe_reports_rho(monkeypatch):
    """rho from gradient norms with respect to the logits: stub losses with known norms through train_q's
    rho_on_batch and grad_ratio; then the probe's summary of the four raw rho (median, lambda_TD = clip(0.5 / rho, 1,
    10), clipped at both ends) and its rates."""
    from strokeq import qnet, train_q
    from strokeq.model import StrokeNet
    pp = _probe()
    x = torch.randn(3, 7, requires_grad=True)
    assert train_q.grad_ratio(x, 3.0 * x.sum(), (2.0 * x).sum()) == pytest.approx(1.5)
    assert train_q.grad_ratio(x, 0.5 * (x ** 2).sum(), x.sum()) == pytest.approx(float(x.norm()) / math.sqrt(21))

    torch.manual_seed(0)
    q = qnet.QNet(StrokeNet(in_ch=70, n_glob=30, width=8, levels=2))
    batch = {"planes": torch.zeros(4, 70, 30, 50, dtype=torch.float16), "glob": torch.zeros(4, 30),
             "mask": torch.ones(4, 10, dtype=torch.bool), "target": torch.zeros(4, 1, dtype=torch.int64),
             "bc_weight": torch.ones(4)}
    monkeypatch.setattr(train_q, "td_terms", lambda qn, t, b, v, logits, *a: (0.3 * logits.sum(), {}))
    monkeypatch.setattr(train_q, "bc_loss", lambda logits, *a, **k: 2.0 * logits.sum())
    monkeypatch.setattr(train_q, "margin_loss", lambda logits, *a, **k: 1.0 * logits.sum())
    rho, raw = train_q.rho_on_batch(q, q, batch, torch.device("cpu"), td_weight=4.0, lam_b=0.5)
    assert raw == pytest.approx(0.1)  # ||0.3 * 1|| / ||(2 + 1) * 1||, the same sqrt(n) on both sides
    assert rho == pytest.approx(4.0 / 0.5 * 0.1)

    def rows(rhos, steps_a=1000, rate_a=8.0, rate_p=5.0):
        out = [{"kind": "train", "step": s, "time": 100.0 + s / rate_a} for s in range(100, steps_a + 1, 100)]
        t_a = 100.0 + steps_a / rate_a
        for j, s in enumerate(range(100, 401, 100)):
            out.append({"kind": "train", "step": steps_a + s, "time": t_a + s / rate_p, "rho_raw": rhos[j],
                        "rho": rhos[j] * 7})
        return out

    c_rows = [{"kind": "train", "step": s, "time": 50.0 + s / 10.0} for s in range(100, 401, 100)]
    s = pp.summarise(rows([0.2, 0.05, 0.1, 0.3]), c_rows)
    assert s["rho_raw"] == [0.2, 0.05, 0.1, 0.3] and s["rho_probe"] == pytest.approx(0.15)
    assert s["lambda_td"] == pytest.approx(0.5 / 0.15)
    assert s["r_a"] == pytest.approx(8.0) and s["r_p"] == pytest.approx(5.0) and s["r_c"] == pytest.approx(10.0)
    assert s["t_a_h"] == pytest.approx(10_000 / 8.0 / 3600)
    assert s["n_cap"] == pp.n_cap(s["t_a_h"], 5.0, 10.0)
    assert pp.summarise(rows([0.01, 0.02, 0.03, 0.04]), c_rows)["lambda_td"] == 10.0  # 0.5 / 0.025 = 20 -> 10
    assert pp.summarise(rows([0.9, 1.0, 2.0, 3.0]), c_rows)["lambda_td"] == 1.0  # 0.5 / 1.5 -> 1
    assert pp.lambda_td(0.5) == 1.0 and pp.lambda_td(0.05) == 10.0 and pp.lambda_td(0.1) == pytest.approx(5.0)


def test_probe_requires_mask_cache(tmp_path, capsys):
    pp = _probe()
    out = tmp_path / "pilot-probe"
    argv = ["--init-from", str(tmp_path / "w" / "model.pt"), "--labelled", str(tmp_path / "l"), "--explore",
            str(tmp_path / "x"), "--batch", "64", "--workers", "8", "--setting", "B", "--flood", "1", "--out", str(out)]
    assert pp.main(argv) == 2
    assert "--mask-cache" in capsys.readouterr().err
    assert not out.exists()
