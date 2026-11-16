"""R21 lockstep check (strokeq.check_equivalent): network extraction, replay fidelity on a real w1-clean game, a tiny
end-to-end pass and a deliberately non-equivalent j reported as a mismatch."""
from __future__ import annotations

import copy
import json
import shutil
from pathlib import Path

import numpy as np
import pytest

import strokeq.check_equivalent as ce
from strokeq.actions import Action, decode, encode
from strokeq.gamefile import read_game
from strokeq.labels import _cells, _Walker
from strokeq.mask import legal_mask
from strokeq.tests.conftest import skip_without_host_dll
from strokeq.tests.helpers import WORKTREE

GAME = WORKTREE / "output" / "strokeq" / "games" / "w1-clean" / "50000.npz"  # a TRAIN seed


def _need_game() -> Path:
    if not GAME.exists():
        pytest.skip(f"w1-clean game file not here ({GAME})")
    return GAME


def _obs() -> dict:
    n = ce.W * ce.H
    return {
        "time": 12.0, "tripsCompleted": 3, "vehicles": [{"x": 1.5, "y": 2.0}],
        "infrastructure": [0] * n, "connections": [0] * n, "pendingRemovals": [False] * n, "terrain": [0] * n,
        "buildings": [
            {"id": 0, "isHouse": False, "cell": {"x": 14, "y": 15}, "width": 2, "height": 3, "drivewayDirection": 4,
             "entrance": {"x": 14, "y": 17}, "entrances": [{"x": 14, "y": 17}], "entranceDirections": [4],
             "demand": 2, "overcrowdedFor": 0.0},
            {"id": 1, "isHouse": True, "cell": {"x": 20, "y": 18}, "width": 1, "height": 1, "drivewayDirection": 0,
             "entrance": {"x": 20, "y": 18}, "entrances": [], "entranceDirections": [], "demand": 0,
             "overcrowdedFor": 0.0}],
        "roundabouts": [], "signals": [], "motorways": [],
        "inventory": [25, 1, 0, 0, 0, 0], "roadTilesAvailable": 25, "constructionSpent": 0,
    }


def test_network_state_reads_only_the_network():
    a = _obs()
    b = copy.deepcopy(a)
    b["time"], b["tripsCompleted"] = 13.0, 4
    b["vehicles"][0]["x"] = 9.0
    b["buildings"][0]["demand"], b["buildings"][0]["overcrowdedFor"] = 5, 3.5
    assert ce.network_state(a) == ce.network_state(b)
    assert ce.network_diff(ce.network_state(a), ce.network_state(b)) == {}

    c = copy.deepcopy(a)
    c["connections"][18 * ce.W + 21] = 1 << 4  # cell (21, 18) links west
    c["connections"][18 * ce.W + 20] = 1 << 0
    c["infrastructure"][18 * ce.W + 21] = 1
    c["buildings"][1]["drivewayDirection"] = 2
    c["inventory"][0], c["roadTilesAvailable"], c["constructionSpent"] = 24, 24, 1
    c["roundabouts"] = [{"center": {"x": 30, "y": 10}, "ring": [], "pendingRemoval": False, "planned": False}]
    na, nc = ce.network_state(a), ce.network_state(c)
    assert na != nc
    diff = ce.network_diff(na, nc)
    assert diff["connections"] == [[20, 18, 0, 1], [21, 18, 0, 16]]
    assert diff["infrastructure"] == [[21, 18, 0, 1]]
    assert diff["buildings"] == {"1": {"drivewayDirection": [0, 2]}}
    assert diff["stock"][1] == {"inventory": [24, 1, 0, 0, 0, 0], "roadTilesAvailable": 24, "constructionSpent": 1}
    assert "roundabouts" in diff and "signals" not in diff and "pendingRemovals" not in diff
    links, tiles, turns = ce.observed_effect(a, c)
    assert links == {((20, 18), (21, 18))} and tiles == {(21, 18)} and turns == {((20, 18), 2)}


def test_replay_reaches_the_stored_frames_and_the_merged_replay_the_same_observation(host):
    path = str(_need_game())
    scan = ce.scan_game(path, max_step=90)
    checks = [{"path": path, "seed": scan["seed"], **c} for c in scan["candidates"]]
    assert len(checks) >= 4 and checks[-1]["s"] > 60  # past the 60-s demand / trip windows
    results = ce.trunk(host, path, checks)
    assert [r["ok"] for r in results] == [True] * len(checks), [r.get("reason") for r in results]
    assert all(r["accepted_i"] and r["changed_i"] for r in results)
    # A fresh merged-wait replay to the last check reaches the very same raw observation, and an equivalent j
    # gives the same network.
    last, tr = checks[-1], results[-1]
    pr = ce.pair(host, path, last["s"], last["js"][0], tr["pre_hash"])
    assert pr["ok"], pr.get("reason")
    row = ce.judge(last, tr, pr, last["js"][0])
    assert row["equal"] and not row["rejected_or_noop"]
    # A wrong pre-state hash is a divergence, never a check.
    bad = ce.pair(host, path, last["s"], last["js"][0], "0" * 64)
    assert not bad["ok"] and "differs" in bad["reason"]


def _one_game_dir(tmp_path: Path) -> Path:
    games = tmp_path / "games"
    games.mkdir()
    shutil.copy(_need_game(), games / GAME.name)
    return games


def test_end_to_end_tiny_run_passes(tmp_path):
    skip_without_host_dll()
    games = _one_game_dir(tmp_path)
    out = tmp_path / "out"
    code = ce.main(["--games", str(games), "--draws", "2", "--min-games", "1", "--max-step", "10",
                    "--workers", "1", "--seed", "0", "--out", str(out)])
    report = json.loads((out / "report.json").read_text(encoding="utf-8"))
    s = report["summary"]
    assert code == ce.EXIT_PASS, report
    assert s["n_draws"] == 2 and s["n_pairs"] == s["pairs_checked"] > 0
    assert s["mismatches"] == s["rejected_or_noop_j"] == s["replay_divergences"] == s["unchecked_pairs"] == 0
    assert (out / "mismatches.jsonl").read_text(encoding="utf-8") == ""
    assert len((out / "pairs.jsonl").read_text(encoding="utf-8").splitlines()) == s["n_pairs"]
    assert report["version"] and report["simulator"] and report["git_head"]


def test_non_equivalent_j_is_reported_as_a_mismatch(tmp_path, monkeypatch):
    skip_without_host_dll()
    games = _one_game_dir(tmp_path)
    g = read_game(GAME)
    k = 0  # the first decision: a draw at step 0
    i = int(g.intended["B"][k])
    frame = g.frame(int(g.decisions["B"][k, 0]))
    legal, walker = legal_mask(frame), _Walker(frame)
    a = decode(i)
    target = walker.effect(_cells(a.x, a.y, a.d, a.length))
    # A legal draw from the same start on the same line, longer, with a different effect.
    bad = next(encode(Action("draw", x=a.x, y=a.y, d=a.d, length=n)) for n in range(a.length + 1, 33)
               if legal[encode(Action("draw", x=a.x, y=a.y, d=a.d, length=n))]
               and walker.effect(_cells(a.x, a.y, a.d, n)) != target)

    real = ce.equivalent_set

    def widened(fr, idx, mask=None):
        eq = real(fr, idx, mask)
        return np.unique(np.append(eq, bad)) if idx == i else eq

    monkeypatch.setattr(ce, "equivalent_set", widened)  # --workers 1 scans in this process
    out = tmp_path / "out"
    code = ce.main(["--games", str(games), "--draws", "1", "--min-games", "1", "--max-step", "0",
                    "--workers", "1", "--out", str(out)])
    assert code == ce.EXIT_R21_FAIL
    rows = [json.loads(line) for line in (out / "mismatches.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [r["j"]["index"] for r in rows] == [bad]
    assert rows[0]["seed"] == 50000 and rows[0]["k"] == k and rows[0]["i"]["index"] == i
    assert not rows[0]["equal"] and rows[0]["diff_i_vs_j"]
    report = json.loads((out / "report.json").read_text(encoding="utf-8"))
    assert report["summary"]["mismatches"] >= 1 and report["verdict"] == "R21 fail"


# --- R33 parked minors (pre-Task-13 hardening item 10) -------------------------------------------------------------

def test_rejected_j_is_an_r21_fail(tmp_path, monkeypatch):
    """A j the host does not accept fails R21 (exit 3, rejected_or_noop_j >= 1) even when its network equals i's.
    The host's reply for one j is overridden to accepted = False; everything else is the real replay."""
    skip_without_host_dll()
    games = _one_game_dir(tmp_path)
    real = ce.pair
    seen = []

    def rejecting(host, path, s, j, pre_hash):
        r = real(host, path, s, j, pre_hash)
        if not seen and r["ok"]:
            seen.append(j)
            r = {**r, "accepted": False}
        return r

    monkeypatch.setattr(ce, "pair", rejecting)  # --workers 1 runs the pairs in this process
    out = tmp_path / "out"
    code = ce.main(["--games", str(games), "--draws", "1", "--min-games", "1", "--max-step", "0",
                    "--workers", "1", "--out", str(out)])
    report = json.loads((out / "report.json").read_text(encoding="utf-8"))
    s = report["summary"]
    assert code == ce.EXIT_R21_FAIL and report["verdict"] == "R21 fail", report
    assert s["rejected_or_noop_j"] >= 1 and s["rejected_not_accepted"] == 1 and s["mismatches"] == 0
    rows = [json.loads(line) for line in (out / "mismatches.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [r["j"]["index"] for r in rows] == seen and rows[0]["rejected_or_noop"] and rows[0]["equal"]


def test_worker_exception_in_a_pair_is_infrastructure(tmp_path, monkeypatch):
    skip_without_host_dll()
    games = _one_game_dir(tmp_path)

    def broken(*_args):
        raise RuntimeError("unexpected")

    monkeypatch.setattr(ce, "pair", broken)
    out = tmp_path / "out"
    code = ce.main(["--games", str(games), "--draws", "1", "--min-games", "1", "--max-step", "0",
                    "--workers", "1", "--out", str(out)])
    report = json.loads((out / "report.json").read_text(encoding="utf-8"))
    assert code == ce.EXIT_INFRA and report["verdict"] == "infrastructure failure"
    assert report["summary"]["host_errors"] >= 1 and report["summary"]["pairs_checked"] == 0


def test_unexpected_exception_still_writes_report(tmp_path, monkeypatch):
    """An exception outside the workers (here in select) gives exit 4 and a report.json, never exit 1 without one."""
    games = _one_game_dir(tmp_path)

    def broken(*_args, **_kwargs):
        raise KeyError("boom")

    monkeypatch.setattr(ce, "select", broken)
    out = tmp_path / "out"
    code = ce.main(["--games", str(games), "--draws", "1", "--min-games", "1", "--max-step", "0",
                    "--workers", "1", "--out", str(out)])
    report = json.loads((out / "report.json").read_text(encoding="utf-8"))
    assert code == ce.EXIT_INFRA and report["exit_code"] == ce.EXIT_INFRA
    assert report["verdict"] == "infrastructure failure" and "KeyError" in report["error"]


def test_post_step_differs_is_a_warning(tmp_path):
    """post_step_differs > 0 is listed under report.json's warnings and does not change the verdict."""
    import types
    args = types.SimpleNamespace(out=tmp_path)
    plan = {"n_pairs": 1, "games": [50000], "n_draws": 1, "n_near": 0, "args": {}, "scan_counts": {},
            "set_size_hist": [], "selection": {"games_ok": True, "draws_ok": True, "near_ok": True}}
    trunks = {(50000, 0): {"ok": True, "accepted_i": True, "changed_i": True, "effect_ok": True}}
    row = {"seed": 50000, "k": 0, "s": 5, "i": 3, "j": 4, "near": False, "ok": True, "wall_s": 0.1, "equal": True,
           "accepted": True, "changed": True, "rejected_or_noop": False, "post_step_equal": False, "calls": 3}
    assert ce._report(args, [], plan, trunks, [row], [], [], 0.0) == ce.EXIT_PASS
    report = json.loads((tmp_path / "report.json").read_text(encoding="utf-8"))
    assert report["summary"]["post_step_differs"] == 1
    assert report["warnings"][0]["warning"] == "post_step_differs" and report["warnings"][0]["count"] == 1
    assert report["warnings"][0]["examples"] == [{"seed": 50000, "k": 0, "s": 5, "i": 3, "j": 4}]
    row["post_step_equal"] = True
    ce._report(args, [], plan, trunks, [row], [], [], 0.0)
    assert json.loads((tmp_path / "report.json").read_text(encoding="utf-8"))["warnings"] == []


# --- --probe and fixed-label sampling (ruling R35) ----------------------------------------------------------------

R21_GAME = GAME.with_name("50899.npz")  # the R21 failure: decision k=338


def _plan(tmp_path, games, *extra) -> tuple[int, dict]:
    out = tmp_path / "out"
    code = ce.main(["--games", str(games), "--draws", "1", "--min-games", "1", "--max-step", "0", "--workers", "1",
                    "--out", str(out), "--plan-only", *extra])
    plan = json.loads((out / "plan.json").read_text(encoding="utf-8")) if (out / "plan.json").exists() else {}
    return code, plan


def test_probe_is_added_beyond_max_step_and_kept_apart(tmp_path):
    """A probe is checked although --max-step would drop it, is not part of the base sample, carries probe: true in
    plan.json, and a probe that the sample already holds is marked, not added twice."""
    games = _one_game_dir(tmp_path)
    code, plan = _plan(tmp_path, games, "--probe", "50000:6", "--probe", "50000:0", "--probe", "50000:6")
    assert code == ce.EXIT_PASS
    assert plan["selection"]["base_sample"] == 1 and plan["n_draws"] == 2 and plan["n_probes"] == 2
    assert [(c["k"], c["probe"]) for c in plan["checks"]] == [(0, True), (6, True)]
    assert [p["k"] for p in plan["probes"]] == [0, 6] and plan["probes"][1]["n_j"] >= 1
    assert plan["version"] == ce.STROKEQ_VERSION and "git_head" in plan
    code, plan = _plan(tmp_path, games)
    assert code == ce.EXIT_PASS and plan["n_probes"] == 0 and [c["probe"] for c in plan["checks"]] == [False]


@pytest.mark.parametrize("probe, reason", [("50000:1", "no pair"), ("50000:3", "not a draw"),
                                           ("50000:999999", "decisions 0.."), ("50001:0", "no 50001.npz"),
                                           ("59950:0", "not a TRAIN seed"), ("60500:0", "not a TRAIN seed")])
def test_probe_that_cannot_be_checked_is_refused(tmp_path, capsys, probe, reason):
    """A singleton set, a non-draw, a missing decision or game, or a seed outside TRAIN: exit 2, nothing written."""
    games = _one_game_dir(tmp_path)
    code, plan = _plan(tmp_path, games, "--probe", probe)
    assert code == ce.EXIT_REFUSED and not plan
    assert reason in capsys.readouterr().err


def test_probe_argument_format():
    assert ce._probe_arg("50899:338") == (50899, 338)
    for bad in ("50899", "50899:", ":338", "a:1", "1:-2"):
        with pytest.raises(Exception):
            ce._probe_arg(bad)


def test_sample_uses_the_fixed_equivalent_set(tmp_path):
    """The R21 failure decision, probed: its pairs come from the fixed labels (R35), so the four j's the host found
    different (lengths 2-3 reaching road cell (11,10)) are gone and only the host-equal j 143456 is left."""
    if not R21_GAME.exists():
        pytest.skip(f"w1-clean game file not here ({R21_GAME})")
    games = tmp_path / "games"
    games.mkdir()
    shutil.copy(R21_GAME, games / R21_GAME.name)
    check = ce.probe_check(str(games / R21_GAME.name), 338)
    assert check["i"] == 156128 and check["js"] == [143456] and check["probe"]
    code, plan = _plan(tmp_path, games, "--probe", "50899:338")
    assert code == ce.EXIT_PASS
    assert [p for p in plan["probes"] if p["k"] == 338] == [{"seed": 50899, "k": 338, "s": check["s"], "i": 156128,
                                                            "near": check["near"], "n_j": 1}]


def test_probe_pairs_count_in_the_verdict(tmp_path):
    """End to end on the host: the probe's pairs are checked and reported apart (summary.probes), its rows carry
    probe: true, and they are part of n_pairs and of the verdict."""
    skip_without_host_dll()
    games = _one_game_dir(tmp_path)
    out = tmp_path / "out"
    code = ce.main(["--games", str(games), "--draws", "1", "--min-games", "1", "--max-step", "0",
                    "--workers", "1", "--out", str(out), "--probe", "50000:6"])
    report = json.loads((out / "report.json").read_text(encoding="utf-8"))
    s = report["summary"]
    assert code == ce.EXIT_PASS, report
    (probe,) = s["probes"]
    assert probe["k"] == 6 and probe["reached"] and probe["effect_ok_i"] is True
    assert s["probe_draws"] == 1 and s["probe_pairs"] == s["probe_pairs_checked"] == probe["n_pairs"] > 0
    assert s["probe_failing_pairs"] == 0 and s["n_pairs"] == s["pairs_checked"] > s["probe_pairs"]
    rows = [json.loads(line) for line in (out / "pairs.jsonl").read_text(encoding="utf-8").splitlines()]
    assert sum(r["probe"] for r in rows) == s["probe_pairs"] and all(r["k"] == 6 for r in rows if r["probe"])


def test_failing_probe_pair_fails_the_verdict(tmp_path, monkeypatch):
    """A probe pair that is not equal makes the run an R21 fail, like any sampled pair (no host: _report alone)."""
    import types
    monkeypatch.setattr(ce, "load_recording", lambda path: (50000, "sim", ()))
    args = types.SimpleNamespace(out=tmp_path)
    plan = {"n_pairs": 1, "games": [50000], "n_draws": 1, "n_near": 0, "args": {}, "scan_counts": {},
            "set_size_hist": [], "selection": {"games_ok": True, "draws_ok": True, "near_ok": True}}
    check = {"path": "50000.npz", "seed": 50000, "k": 6, "s": 10, "i": 3, "near": False, "probe": True, "js": [4]}
    trunks = {(50000, 6): {"ok": True, "accepted_i": True, "changed_i": True, "effect_ok": True}}
    row = {"seed": 50000, "k": 6, "s": 10, "i": 3, "j": 4, "near": False, "probe": True, "ok": True, "wall_s": 0.1,
           "equal": False, "accepted": True, "changed": True, "rejected_or_noop": False, "post_step_equal": True,
           "calls": 3}
    assert ce._report(args, [check], plan, trunks, [row], [], [], 0.0) == ce.EXIT_R21_FAIL
    s = json.loads((tmp_path / "report.json").read_text(encoding="utf-8"))["summary"]
    assert s["probe_failing_pairs"] == s["mismatches"] == 1 and s["probes"][0]["failing_pairs"] == 1
