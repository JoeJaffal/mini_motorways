"""gp-10 S0.1 tooling (ops/s01.py): the re-implemented loop plays agent.play_game's games, and each check
detects a planted difference. Real-host tests play short games (cap 240 s)."""
from __future__ import annotations

import gzip
import json
from pathlib import Path

import pytest

from evolved_rules.host import ROOT
from evolved_rules.ops import s01

CSTAR = ROOT / "evolved_rules" / "final" / "gp8" / "challengers" / "cstar.txt"
CAP = "240"


def test_first_diff_finds_the_first_step():
    a = {"digests": ["r", "x", "y", "z"], "requests": [None, {"command": "draw"}, None], "accepted": [True] * 3}
    assert s01.first_diff(a, json.loads(json.dumps(a))) is None
    b = json.loads(json.dumps(a))
    b["digests"][2] = "q"
    assert s01.first_diff(a, b) == {"step": 2, "what": "observation digest"}
    c = json.loads(json.dumps(a))
    c["accepted"][0] = False
    assert s01.first_diff(a, c)["step"] == 1
    d = {**a, "digests": a["digests"][:3], "requests": a["requests"][:2], "accepted": a["accepted"][:2]}
    assert s01.first_diff(a, d)["step"] == 3  # a shorter log differs where it ends


def test_obs_digest_ignores_key_order_only():
    assert s01.obs_digest({"a": 1, "b": [1.5, 2]}) == s01.obs_digest({"b": [1.5, 2], "a": 1})
    assert s01.obs_digest({"a": 1}) != s01.obs_digest({"a": 1.0000000000000002})


def _play(out: Path, *extra, policy=CSTAR, name="cstar", seeds="1-2", cities="LosAngeles,Tokyo"):
    assert s01.main(["play", "--policy", f"{name}={policy}", "--cities", cities, "--seeds", seeds, "--cap", CAP,
                     "--workers", "2", "--out", str(out), *extra]) == 0


@pytest.mark.host
def test_loop_plays_probe_gp8s_games(tmp_path, monkeypatch):
    monkeypatch.setenv("PYTHONHASHSEED", "0")
    _play(tmp_path / "a")
    from evolved_rules.ops import probe_gp8
    assert probe_gp8.main(["--policy", f"cstar={CSTAR}", "--cities", "LosAngeles,Tokyo", "--seeds", "1-2",
                           "--cap", CAP, "--workers", "2", "--out", str(tmp_path / "probe.jsonl")]) == 0
    probe = {(r["city"], r["seed"]): r for r in map(json.loads, (tmp_path / "probe.jsonl").read_text().splitlines())}
    games = s01.load_games(tmp_path / "a")
    assert len(games) == 4
    for g in games.values():
        p = probe[(g["city"], g["seed"])]
        assert (g["trips"], g["seconds"], g["commands"], g["rejected"], g["trace"]) == \
               (p["trips"], p["seconds"], p["commands"], p["rejected"], p["trace"])
        assert g["simulator_version"].endswith("-keyed")


@pytest.mark.host
def test_aa_replay_and_twins_pass_and_planted_differences_fail(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    _play(a, "--snap-minutes", "1,2")
    _play(b, "--order", "shuffle")
    assert s01.main(["compare", str(a), str(b)]) == 0

    # policy-free replay passes; a tampered digest is caught at its step
    assert s01.main(["replay", "--base", str(a), "--workers", "2", "--out", str(tmp_path / "r")]) == 0
    assert s01.main(["compare", "--kind", "replay", str(a), str(tmp_path / "r")]) == 0
    t = tmp_path / "t"
    t.mkdir()
    (t / "games.jsonl").write_text((a / "games.jsonl").read_text())
    (t / "meta.json").write_text((a / "meta.json").read_text())
    (t / "steps").mkdir()
    for f in (a / "steps").iterdir():
        steps = s01.read_steps(f)
        steps["digests"][100] = "0" * 16
        with gzip.open(t / "steps" / f.name, "wt") as fh:
            json.dump(steps, fh)
    assert s01.main(["replay", "--base", str(t), "--workers", "2", "--out", str(tmp_path / "rt")]) == 0
    rep = s01.compare_replay(t, tmp_path / "rt")
    assert rep["different"] == 4 and all(r["mismatch"]["step"] == 100 for r in rep["rows"])

    # both twin mechanisms reproduce the unbranched games
    for mode in ("refeed", "playto"):
        out = tmp_path / mode
        assert s01.main(["twin", "--base", str(a), "--mode", mode, "--minutes", "1,2", "--policy", f"cstar={CSTAR}",
                         "--workers", "2", "--out", str(out)]) == 0
        rep = s01.compare_twins(a, out)
        assert rep["games"] == 8 and rep["different"] == 0, rep
        assert all(r["branch"]["time"] >= 60.0 for r in rep["rows"])

    # a different policy under the same name is caught, with a first differing step
    planted = tmp_path / "planted.txt"  # one priority weight flipped: routes differ from the first decisions
    text = CSTAR.read_text(encoding="utf-8")
    assert "mul(4.2948, is_separated)" in text
    planted.write_text(text.replace("mul(4.2948, is_separated)", "mul(-4.2948, is_separated)"), encoding="utf-8")
    _play(tmp_path / "x", policy=planted)
    rep = s01.compare_dirs(a, tmp_path / "x")
    assert rep["different"] >= 1
    assert any(r["key"] == "<conditions>" and "policies" in r["detail"] for r in rep["rows"])  # caught by meta too
    game_rows = [r for r in rep["rows"] if r["key"] != "<conditions>" and not r["ok"]]
    assert game_rows and all(r["first_diff"]["step"] >= 1 for r in game_rows)


@pytest.mark.host
def test_snapshot_has_no_host_and_no_caches(tmp_path):
    import pickle
    _play(tmp_path / "a", "--snap-minutes", "2", seeds="3", cities="DarEsSalaam")
    snap = pickle.loads(next((tmp_path / "a" / "snaps").iterdir()).read_bytes())
    s = snap["session"]
    assert s.host is None and s.memory._analysis is None and s.memory._net is None
    assert snap["step"] == len(s.recorder.requests) and snap["time"] >= 120.0
