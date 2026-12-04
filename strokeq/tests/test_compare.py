"""Paired run comparison (strokeq.compare): BCa CI over per-seed (or per-seed-cluster) differences, wins, survival,
run loading for every run format, merging, and the refusals (mismatched seeds, FINAL seeds, --se-only)."""
import json
import sys
from pathlib import Path

import numpy as np
import pytest
from scipy import stats

from strokeq import compare
from strokeq.tests.helpers import WORKTREE

G1_A = WORKTREE / "output/strokeq/runs/g1-t13-main"
G1_B = WORKTREE / "output/evolved_rules/runs/sq-dev-cma1"


def _row(seed, trips, rep=None, status="ok", seconds=1000.0, terminated=True, rejected=0, commands=100, **extra):
    row = {"seed": seed, "status": status, "trips": trips, "seconds": seconds, "terminated": terminated,
           "rejected": rejected, "commands": commands, **extra}
    if rep is not None:
        row["rep"] = rep
    return row


def _keyed(trips_by_key):
    """{(seed, rep): trips} -> load_run-shaped dict."""
    return {k: {"trips": t, "seconds": 1000.0, "terminated": True, "rejected": 0, "commands": 100}
            for k, t in trips_by_key.items()}


def _write_jsonl(path, rows):
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))


def _play_run(tmp_path, name, rows):
    run = tmp_path / name
    run.mkdir()
    (run / "config.json").write_text(json.dumps({"seeds": "x"}))
    _write_jsonl(run / "games.jsonl", rows)
    return run


def test_paired_known():
    a = _keyed({(60000 + i, 0): t for i, t in enumerate([10, 20, 30, 40, 50])})
    b = _keyed({(60000 + i, 0): t for i, t in enumerate([12, 15, 30, 31, 45])})
    d = np.array([-2, 5, 0, 9, 5], dtype=float)
    out = compare.paired(a, b)
    assert out["n"] == 5
    assert out["a"]["mean"] == 30.0 and out["a"]["median"] == 30.0 and out["a"]["best"] == 50
    assert out["b"]["mean"] == pytest.approx(26.6) and out["b"]["best"] == 45
    assert out["diff"]["mean"] == pytest.approx(d.mean())
    assert out["diff"]["se"] == pytest.approx(d.std(ddof=1) / np.sqrt(5))
    assert out["wins"] == 3 and out["ties"] == 1 and out["losses"] == 1
    again = compare.paired(a, b)
    assert out["diff"]["ci"] == again["diff"]["ci"]
    ref = stats.bootstrap((d,), np.mean, n_resamples=10000, method="BCa", random_state=0).confidence_interval
    assert out["diff"]["ci"] == pytest.approx([ref.low, ref.high])


def test_reproduces_g1():
    if not (G1_A.exists() and G1_B.exists()):
        if sys.platform == "darwin":
            pytest.fail(f"G1 runs missing on a Mac: {G1_A}, {G1_B}")
        pytest.skip("G1 runs exist only on the Macs")
    out = compare.paired(compare.load_run(G1_A), compare.load_run(G1_B))
    assert out["n"] == 200
    assert round(out["diff"]["mean"], 1) == -278.6
    assert round(out["diff"]["se"], 1) == 27.7
    assert out["wins"] == 51
    lo, hi = out["diff"]["ci"]
    assert abs(lo - -332.8) <= 2 and abs(hi - -224.9) <= 2
    assert (round(out["a"]["mean"], 1), out["a"]["median"], out["a"]["best"]) == (556.8, 554.0, 1445)
    assert (round(out["b"]["mean"], 1), out["b"]["median"], out["b"]["best"]) == (835.4, 836.5, 1489)
    assert out["a"]["collapses_before_600s"] == 24 and out["b"]["collapses_before_600s"] == 0


def test_cluster_by_seed():
    rng = np.random.default_rng(1)
    a = _keyed({(60000 + s, r): int(rng.integers(300, 900)) for s in range(3) for r in range(4)})
    b = _keyed({(60000 + s, r): int(rng.integers(300, 900)) for s in range(3) for r in range(4)})
    out = compare.paired(a, b, cluster_by="seed")
    assert out["n"] == 3 and out["pairs"] == 12
    a_m = _keyed({(60000 + s, 0): np.mean([a[(60000 + s, r)]["trips"] for r in range(4)]) for s in range(3)})
    b_m = _keyed({(60000 + s, 0): np.mean([b[(60000 + s, r)]["trips"] for r in range(4)]) for s in range(3)})
    ref = compare.paired(a_m, b_m)
    assert out["diff"]["ci"] == pytest.approx(ref["diff"]["ci"])
    assert out["diff"]["se"] == pytest.approx(ref["diff"]["se"])
    assert out["diff"]["mean"] == pytest.approx(ref["diff"]["mean"])
    # A seed missing one rep in one arm: refused unclustered and clustered; --intersect drops the whole seed.
    a_short = {k: v for k, v in a.items() if k != (60001, 2)}
    with pytest.raises(compare.Refused):
        compare.paired(a_short, b, cluster_by="seed")
    a_i, b_i, dropped = compare.intersect(a_short, b, cluster_by="seed")
    assert dropped == {"a_only": 0, "b_only": 1, "seeds_dropped": 1}
    assert sorted({s for s, _ in a_i}) == [60000, 60002] == sorted({s for s, _ in b_i})
    assert compare.paired(a_i, b_i, cluster_by="seed")["n"] == 2
    with pytest.raises(compare.Refused):  # unequal reps per seed in both arms
        compare.paired({k: v for k, v in a.items() if k != (60001, 2)},
                       {k: v for k, v in b.items() if k != (60001, 2)}, cluster_by="seed")


def test_level_widens():
    rng = np.random.default_rng(2)
    a = _keyed({(60000 + i, 0): int(rng.integers(200, 1200)) for i in range(40)})
    b = _keyed({(60000 + i, 0): int(rng.integers(200, 1200)) for i in range(40)})
    lo95, hi95 = compare.paired(a, b)["diff"]["ci"]
    lo975, hi975 = compare.paired(a, b, level=0.975)["diff"]["ci"]
    assert lo975 < lo95 and hi975 > hi95


def test_merge_runs_disjoint(tmp_path):
    r1 = _play_run(tmp_path, "r1", [_row(60000, 500), _row(60001, 600)])
    r2 = _play_run(tmp_path, "r2", [_row(60002, 700)])
    r3 = _play_run(tmp_path, "r3", [_row(60001, 650)])
    merged = compare.merge_runs([compare.load_run(r1), compare.load_run(r2)])
    assert sorted(merged) == [(60000, 0), (60001, 0), (60002, 0)]
    with pytest.raises(compare.Refused):
        compare.merge_runs([compare.load_run(r1), compare.load_run(r3)])


def test_refuses_mismatched_seeds(tmp_path):
    a = _play_run(tmp_path, "a", [_row(60000, 500), _row(60001, 600), _row(60002, 700)])
    b = _play_run(tmp_path, "b", [_row(60000, 400), _row(60001, 650)])
    out = tmp_path / "out.json"
    with pytest.raises(compare.Refused):
        compare.paired(compare.load_run(a), compare.load_run(b))
    assert compare.main(["--a", str(a), "--b", str(b), "--out", str(out)]) == 2
    assert not out.exists()
    assert compare.main(["--a", str(a), "--b", str(b), "--intersect", "--out", str(out)]) == 0
    res = json.loads(out.read_text())
    assert res["n"] == 2 and res["intersect"] == {"a_only": 1, "b_only": 0}


def test_refuses_final(tmp_path):
    a = _play_run(tmp_path, "a", [_row(61000, 500), _row(61001, 600)])
    b = _play_run(tmp_path, "b", [_row(61000, 400), _row(61001, 650)])
    out = tmp_path / "out.json"
    assert compare.main(["--a", str(a), "--b", str(b), "--out", str(out)]) == 2
    assert compare.main(["--a", str(a), "--b", str(b), "--se-only", "--out", str(out)]) == 2
    assert not out.exists()


def test_load_run_offtraj(tmp_path):
    rows = [_row(60500, 400, rep=0, seconds=900.0, rejected=1), _row(60500, 410, rep=1),
            _row(60501, 500, rep=0, status="stall", seconds=None), _row(60501, 520, rep=1, terminated=False,
                                                                       seconds=3600.0)]
    run = tmp_path / "offtraj-s"
    run.mkdir()
    _write_jsonl(run / "games.jsonl", rows)
    got = compare.load_run(run)
    assert sorted(got) == [(60500, 0), (60500, 1), (60501, 1)]
    assert got[(60500, 0)]["trips"] == 400 and got[(60500, 0)]["seconds"] == 900.0
    assert got[(60500, 0)]["rejected"] == 1 and got[(60500, 0)]["terminated"] is True
    assert got[(60501, 1)]["terminated"] is False


def test_load_run_wave_progress(tmp_path):
    wave = tmp_path / "games" / "dagger-r1"
    wave.mkdir(parents=True)
    _write_jsonl(wave / "progress.jsonl", [_row(57500, 600), _row(57501, 0, status="failed"), _row(57501, 610)])
    _write_jsonl(wave / "progress-m4.jsonl", [_row(57600, 700), _row(57601, 0, status="timeout")])
    got = compare.load_run(wave)
    assert sorted(got) == [(57500, 0), (57501, 0), (57600, 0)]
    assert got[(57501, 0)]["trips"] == 610
    _write_jsonl(wave / "progress-m4.jsonl", [_row(57600, 700), _row(57500, 650)])
    with pytest.raises(compare.Refused):
        compare.load_run(wave)


def test_se_only_hides_estimate(tmp_path, capsys):
    rows_a = [_row(60000 + i, 500 + 37 * i) for i in range(6)]
    rows_b = [_row(60000 + i, 520 + 11 * (i % 3)) for i in range(6)]
    a = _play_run(tmp_path, "a", rows_a)
    b = _play_run(tmp_path, "b", rows_b)
    out = tmp_path / "se.json"
    capsys.readouterr()
    assert compare.main(["--a", str(a), "--b", str(b), "--se-only", "--out", str(out)]) == 0
    res = json.loads(out.read_text())
    assert set(res) == {"n", "se"}
    d = np.array([ra["trips"] - rb["trips"] for ra, rb in zip(rows_a, rows_b)], dtype=float)
    assert res["n"] == 6 and res["se"] == pytest.approx(d.std(ddof=1) / np.sqrt(6))
    printed = capsys.readouterr().out
    assert f"{d.mean():.1f}" not in printed and "wins" not in printed.lower() and "ci" not in printed.lower()


# --- compare --final (Plan 2 Task 18) ------------------------------------------------------------------------------

def _final_setup(tmp_path, prereg: dict, trips: dict, *, prereg_sha=None, n=6):
    """A prereg file, final-headline / final-partner runs whose config.json holds its sha256 (or prereg_sha), and an
    evolved_rules.evaluate cma-1 run in the prereg's cma1.run_dir. trips: {arm: [trips per seed]}."""
    import hashlib
    runs = tmp_path / "runs"
    runs.mkdir()
    cma1 = tmp_path / "evolved_rules" / "final-cma1"
    prereg["cma1"]["run_dir"] = str(cma1)
    prereg["cma1"]["rerun_dir"] = str(tmp_path / "evolved_rules" / "final-cma1-r2")
    path = tmp_path / "final-panel.json"
    path.write_text(json.dumps(prereg, indent=1))
    sha = prereg_sha or hashlib.sha256(path.read_bytes()).hexdigest()
    seeds = [61000 + i for i in range(n)]
    for arm in ("headline", "partner"):
        if arm not in trips:
            continue
        run = _play_run(runs, f"final-{arm}", [_row(s, t) for s, t in zip(seeds, trips[arm])])
        spec = prereg["arms"][arm]
        (run / "config.json").write_text(json.dumps({"arm": arm, "name": spec["name"], "rehearsal": False,
                                                     "prereg_sha256": sha, "model_sha256": spec["sha256"]}))
    cma1.mkdir(parents=True)
    _write_jsonl(cma1 / "games.jsonl", [{"scenario_seed": s, "trips": t, "seconds": 3600.0, "terminated": False,
                                         "rejected_actions": 0, "commands": 100}
                                        for s, t in zip(seeds, trips["cma1"])])
    (cma1 / "summary.json").write_text("{}")
    return path, runs


def test_compare_final_requires_prereg(tmp_path):
    from strokeq.tests.test_final import prereg_dict
    trips = {"headline": [500, 520, 610, 480, 700, 655], "partner": [450, 530, 560, 470, 610, 600],
             "cma1": [800, 820, 790, 860, 900, 810]}
    path, runs = _final_setup(tmp_path, prereg_dict(), trips, prereg_sha="0" * 64)
    out = tmp_path / "claims.json"
    final_argv = ["--final", str(path), "--runs", str(runs), "--out", str(out)]
    assert compare.main(final_argv) == 2  # the runs were played under another prereg
    assert not out.exists()
    # Plain compare still refuses the FINAL runs, prereg or not.
    assert compare.main(["--a", str(runs / "final-headline"), "--b", str(runs / "final-partner"),
                         "--out", str(out)]) == 2
    with pytest.raises(SystemExit):  # --final names its own runs
        compare.main(final_argv + ["--a", str(runs / "final-headline")])
    (tmp_path / "ok").mkdir()
    path_ok, runs_ok = _final_setup(tmp_path / "ok", prereg_dict(), trips)
    assert compare.main(["--final", str(path_ok), "--runs", str(runs_ok), "--out", str(out)]) == 0
    # A run of another model under that prereg, or a rehearsal run, is refused.
    config_path = runs_ok / "final-partner" / "config.json"
    config = json.loads(config_path.read_text())
    for bad in ({"model_sha256": "0" * 64}, {"rehearsal": True}, {"arm": "headline"}):
        config_path.write_text(json.dumps({**config, **bad}))
        assert compare.main(["--final", str(path_ok), "--runs", str(runs_ok), "--out", str(out)]) == 2, bad
    config_path.write_text(json.dumps(config))
    # A cma-1 folder without summary.json is no result, and the rerun_dir is used only when it is complete.
    (Path(json.loads(path_ok.read_text())["cma1"]["run_dir"]) / "summary.json").unlink()
    assert compare.main(["--final", str(path_ok), "--runs", str(runs_ok), "--out", str(out)]) == 2


def test_compare_final_claim_direction(tmp_path):
    """Branch B: C2 = partner - headline as written in claims (the DAgger-Markov arm minus its matched control),
    C1 = headline - cma-1; C2 is computed first, and C1 is tested only when C2 is accepted."""
    from strokeq.tests.test_final import prereg_dict
    prereg = prereg_dict(branch="B", headline=("p2-c2", "c" * 64), partner=("p2-r2", "b" * 64))
    trips = {"headline": [500, 520, 610, 480, 700, 655, 540, 590],
             "partner": [560, 600, 640, 530, 760, 700, 600, 655],
             "cma1": [800, 820, 790, 860, 900, 810, 770, 880]}
    path, runs = _final_setup(tmp_path, prereg, trips, n=8)
    out = tmp_path / "claims.json"
    assert compare.main(["--final", str(path), "--runs", str(runs), "--out", str(out)]) == 0
    res = json.loads(out.read_text())
    assert list(res["claims"]) == ["C2", "C1"]
    c2, c1 = res["claims"]["C2"], res["claims"]["C1"]
    d2 = np.array(trips["partner"]) - np.array(trips["headline"])
    d1 = np.array(trips["headline"]) - np.array(trips["cma1"])
    assert (c2["a"], c2["b"], c2["label"]) == ("partner", "headline", "DAgger-Markov - matched control")
    assert (c2["a_name"], c2["b_name"]) == ("p2-r2", "p2-c2")
    assert c2["result"]["diff"]["mean"] == pytest.approx(d2.mean()) and c2["result"]["wins"] == 8
    assert c2["result"]["diff"]["level"] == 0.95
    assert c2["tested"] is True and c2["accepted"] is True  # every pair is a win
    assert (c1["a"], c1["b"]) == ("headline", "cma1")
    assert c1["result"]["diff"]["mean"] == pytest.approx(d1.mean())
    assert c1["tested"] is True and c1["accepted"] is False
    assert c1["matches"]["level"] == 0.90 and c1["matches"]["inside"] is False and c1["matches"]["margin"] == 50
    assert res["n"] == 8 and res["prereg_sha256"]
    # Swapping the arms of C2 in the prereg's claims would flip the sign: the direction comes from claims alone.
    ref = compare.paired(compare.load_run(runs / "final-partner"), compare.load_run(runs / "final-headline"))
    assert c2["result"]["diff"]["ci"] == pytest.approx(ref["diff"]["ci"])
