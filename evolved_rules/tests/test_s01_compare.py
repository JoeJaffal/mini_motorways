"""gp-10 S0.1 tooling (ops/s01.py): each comparison fails closed. Errored, missing and unjustifiably skipped games
fail, and so do differing run conditions. Pure-file tests (no host), plus one real-host test on a gp-9 policy that
exercises the remove and turn code (Tokyo seed 4 to its natural end, about 14 game-minutes)."""
from __future__ import annotations

import gzip
import json
from pathlib import Path

import pytest

from evolved_rules.host import ROOT
from evolved_rules.ops import s01


def _steps(n: int, tag: str = "d") -> dict:
    return {"requests": [None] * n, "accepted": [True] * n, "digests": [f"{tag}{i}" for i in range(n + 1)]}


def _write_dir(d: Path, rows: list[dict], meta: dict, steps: dict[str, dict] | None = None) -> Path:
    d.mkdir(parents=True)
    (d / "games.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    (d / "meta.json").write_text(json.dumps(meta))
    (d / "steps").mkdir()
    for k, s in (steps or {}).items():
        with gzip.open(d / "steps" / f"{k}.json.gz", "wt") as f:
            json.dump(s, f)
    return d


def _game(seed: int, **kw) -> dict:
    s = _steps(10)
    g = {"policy": "p", "city": "Tokyo", "seed": seed, "trips": 5, "seconds": 600.0, "commands": 10, "rejected": 0,
         "terminated": True, "steps": 10, "trace": "t", "chain": s01.chain_of(s["digests"]), "snaps": {"6": {}}}
    g.update(kw)
    return g


BMETA = {"snap_minutes": [6, 12], "expected": ["p_Tokyo_1", "p_Tokyo_2"], "commit": "c", "dirty": False,
         "simulator_version": "v-keyed", "randomness": "keyed", "pythonhashseed": "0", "cap": 3600.0,
         "policies": {"p": "h"}}


def _base(tmp_path: Path, rows=None) -> Path:
    rows = rows or [_game(1), _game(2)]
    return _write_dir(tmp_path / "base", rows, BMETA, {s01.row_key(r): _steps(10) for r in rows if "error" not in r})


def _twin(seed: int, m: int, **kw) -> dict:
    t = _game(seed, minute=m, mode="refeed", branch={"step": 3, "time": 360.0})
    t.pop("snaps")
    t.update(kw)
    return t


def _skip(seed: int, m: int, mode: str = "refeed") -> dict:
    return {"policy": "p", "city": "Tokyo", "seed": seed, "minute": m, "mode": mode, "skipped": "x"}


def test_compare_twins_passes_identical_and_counts_justified_skips(tmp_path):
    b = _base(tmp_path)
    rows = [_twin(1, 6), _twin(2, 6), _skip(1, 12), _skip(2, 12)]
    t = _write_dir(tmp_path / "tw", rows, {"expected": [s01.row_key(r) for r in rows]},
                   {s01.row_key(r): _steps(10) for r in rows[:2]})
    rep = s01.compare_twins(b, t)
    assert rep["different"] == 0 and rep["skipped"] == 2 and rep["games"] == 2


def test_compare_twins_fails_on_continuation_diff_missing_twin_bad_skip_and_base_error(tmp_path):
    b = _base(tmp_path, [_game(1, snaps={"6": {}, "12": {}}), _game(2),
                         {"policy": "p", "city": "Tokyo", "seed": 3, "error": "HostError: boom"}])
    changed = _steps(10)
    changed["digests"][7] = "zz"
    rows = [_twin(1, 6), _skip(1, 12)]
    t = _write_dir(tmp_path / "tw", rows, {"expected": ["p_Tokyo_1_m6", "p_Tokyo_1_m12", "p_Tokyo_2_m6"],
                                           "base_errors": ["p_Tokyo_3"]}, {"p_Tokyo_1_m6": changed})
    rep = s01.compare_twins(b, t)
    bad = {r["key"]: r for r in rep["rows"] if not r["ok"]}
    assert bad["p_Tokyo_1_m6"]["first_diff"]["step"] == 7
    assert bad["p_Tokyo_1_m12"]["why"] == "unjustified skip"  # the base row says minute 12 was reached
    assert bad["p_Tokyo_2_m6"]["why"] == "expected twin missing"
    assert bad["p_Tokyo_3"]["why"].startswith("base game errored")
    assert rep["different"] == 4


def test_playto_skip_off_the_snap_minutes_needs_a_base_game_shorter_than_the_minute(tmp_path):
    b = _base(tmp_path)  # base games last 600 s
    rows = [_skip(1, 5, "playto"), _skip(2, 20, "playto")]
    t = _write_dir(tmp_path / "tw", rows, {"expected": [s01.row_key(r) for r in rows]})
    bad = {r["key"]: r["why"] for r in s01.compare_twins(b, t)["rows"] if not r["ok"]}
    assert bad == {"p_Tokyo_1_m5": "unjustified skip"}  # minute 20 is after the 600 s game: justified


def test_compare_twins_fails_closed_without_expected_list(tmp_path):
    b = _base(tmp_path)
    t = _write_dir(tmp_path / "tw", [_twin(1, 6)], {}, {"p_Tokyo_1_m6": _steps(10)})
    assert s01.compare_twins(b, t)["different"] >= 1


def test_compare_replay_reports_base_errors(tmp_path):
    b = _base(tmp_path, [_game(1), {"policy": "p", "city": "Tokyo", "seed": 2, "error": "E"}])
    chain = s01.chain_of(_steps(10)["digests"])
    r = _write_dir(tmp_path / "r", [{"policy": "p", "city": "Tokyo", "seed": 1, "steps": 10, "mismatch": None,
                                     "replayed_chain": chain}], {"expected": ["p_Tokyo_1"]})
    rep = s01.compare_replay(b, r)
    assert rep["different"] == 1 and next(x for x in rep["rows"] if not x["ok"])["why"] == "base error"


def test_compare_dirs_fails_on_skips_missing_steps_and_conditions(tmp_path):
    a = _base(tmp_path)
    b = _write_dir(tmp_path / "b", [_game(1), _game(2, skipped="x")], {**BMETA, "commit": "other"},
                   {"p_Tokyo_1": _steps(10)})
    why = {r["key"]: r.get("why") for r in s01.compare_dirs(a, b)["rows"] if not r["ok"]}
    assert why == {"<conditions>": "run conditions differ", "p_Tokyo_2": "skipped"}
    c = _write_dir(tmp_path / "c", [_game(1), _game(2)], BMETA, {"p_Tokyo_1": _steps(10)})
    rep = s01.compare_dirs(a, c)
    assert [r["first_diff"]["what"] for r in rep["rows"] if not r["ok"]] == ["steps file missing"]
    assert s01.compare_dirs(a, _write_dir(tmp_path / "d", [_game(1), _game(2)], {**BMETA, "dirty": True},
                                          {"p_Tokyo_1": _steps(10), "p_Tokyo_2": _steps(10)}))["different"] == 1


def test_compare_dirs_subset_checks_only_bs_games_and_each_must_be_in_a(tmp_path):
    a = _base(tmp_path)  # games 1 and 2
    one = {**BMETA, "expected": ["p_Tokyo_1"]}
    b = _write_dir(tmp_path / "b", [_game(1)], one, {"p_Tokyo_1": _steps(10)})
    assert s01.compare_dirs(a, b, subset=True)["different"] == 0
    assert s01.compare_dirs(a, b)["different"] >= 1  # without subset, game 2 is missing in B
    c = _write_dir(tmp_path / "c", [_game(3)], {**BMETA, "expected": ["p_Tokyo_3"]}, {"p_Tokyo_3": _steps(10)})
    why = {r["key"]: r.get("why") for r in s01.compare_dirs(a, c, subset=True)["rows"] if not r["ok"]}
    assert list(why) == ["p_Tokyo_3"] and why["p_Tokyo_3"].endswith("missing in A")
    with pytest.raises(SystemExit):
        s01.main(["compare", "--kind", "replay", "--subset", str(a), str(b)])


def test_load_games_rejects_duplicates_and_ignores_a_torn_last_line(tmp_path):
    d = tmp_path / "d"
    d.mkdir()
    (d / "games.jsonl").write_text(json.dumps(_game(1)) + "\n" + '{"policy": "p", "ci')
    assert list(s01.load_games(d)) == ["p_Tokyo_1"]
    (d / "games.jsonl").write_text(json.dumps(_game(1)) + "\n" + json.dumps(_game(1)) + "\n")
    with pytest.raises(ValueError):
        s01.load_games(d)


def test_run_refuses_an_existing_out_dir_without_resume(tmp_path):
    (tmp_path / "o").mkdir()
    (tmp_path / "o" / "games.jsonl").write_text("")
    with pytest.raises(SystemExit):
        s01._run(s01._play_job, [{"policy": "p", "city": "Tokyo", "seed": 1}], 1, tmp_path / "o", {}, False)


@pytest.mark.host
def test_gp9_forced_policy_exercises_remove_and_turn_code_and_passes(tmp_path):
    """x0_forced (gp-9 seeds): removals always fire and driveway turns are on, so cma-9's new code paths run."""
    forced = ROOT / "evolved_rules" / "seeds" / "gp9" / "x0_forced.txt"
    a = tmp_path / "a"
    assert s01.main(["play", "--policy", f"f={forced}", "--cities", "Tokyo", "--seeds", "4", "--cap", "3600",
                     "--workers", "1", "--snap-minutes", "6,12", "--out", str(a)]) == 0
    from evolved_rules.ops import probe_gp8
    assert probe_gp8.main(["--policy", f"f={forced}", "--cities", "Tokyo", "--seeds", "4-4", "--cap", "3600",
                           "--workers", "1", "--out", str(tmp_path / "p.jsonl")]) == 0
    p = json.loads((tmp_path / "p.jsonl").read_text().splitlines()[0])
    g = s01.load_games(a)["f_Tokyo_4"]
    assert g["trace"] == p["trace"] and g["trips"] == p["trips"]
    assert p["removals_stub"] + p["removals_junction"] > 0, "forced removal never fired: not exercising gp-9 code"
    assert p["driveway_turns"] > 0, "no driveway turn: not exercising gp-9 code"
    assert g["seconds"] > 720.0 and g["snaps"].keys() == {"6", "12"}
    for mode in ("refeed", "playto"):
        out = tmp_path / mode
        assert s01.main(["twin", "--base", str(a), "--mode", mode, "--minutes", "6,12", "--policy", f"f={forced}",
                         "--workers", "2", "--out", str(out)]) == 0
        assert s01.main(["compare", "--kind", "twins", str(a), str(out)]) == 0
