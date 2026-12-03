"""gp8.2: objective82 scoring and gitsync bookkeeping (no host DLL needed)."""
import json
import subprocess

import pytest

from evolved_rules import evolve7
from evolved_rules.gitsync import Git, assign, load_config, text_hash
from evolved_rules.objective82 import Objective


def game(trips=1000, connected=70, road=200, bridge=10, roads=250, **kw):
    return {"trips": trips, "houses_connected_end": connected, "road_tiles_end": road, "bridge_tiles_end": bridge,
            "roads_drawn": roads, **kw}


OBJ = Objective(baseline="evolved_rules/final/gp8/challengers/cstar.txt")


def test_baseline_scores_one():
    g = game()
    assert OBJ.score(g, g) == pytest.approx(1.0)
    c = OBJ.candidate([g, game(trips=500)], [g, game(trips=500)])
    assert c["objective"] == pytest.approx(1.0) and c["feasible"]


def test_directions():
    base = game()
    assert OBJ.score(game(connected=80), base) > 1  # more houses per tile
    assert OBJ.score(game(road=180, connected=70), base) > 1  # fewer tiles: higher ad and lower cost
    assert OBJ.score(game(roads=200), base) > 1  # fewer roads drawn
    assert OBJ.score(game(trips=1100), base) > 1
    assert OBJ.score(game(bridge=20), base) < 1  # bridges cost 3 and add tiles


def test_raw_values():
    r = OBJ.raw(game(connected=77, road=237, bridge=7, roads=249, trips=1221))
    assert r["ad"] == pytest.approx(77 / 244) and r["cost"] == 237 + 3 * 7 and r["roads"] == 249


def test_floor_and_penalty():
    base = game()
    cheap = game(trips=800, road=50, bridge=0, roads=60, connected=30)  # builds little, dies early
    c = OBJ.candidate([cheap], [base])
    assert c["r_trips"] == pytest.approx(0.8) and not c["feasible"]
    v_cheap = evolve7._obj_value(OBJ, [cheap], [base])
    v_base = evolve7._obj_value(OBJ, [base], [base])
    assert v_cheap[0] < v_base[0]  # infeasible ranks below the baseline despite its cost/roads ratios
    # gp83-fix: among infeasible candidates the one nearest the floor ranks first, not the cheapest
    deeper = game(trips=700, road=30, bridge=0, roads=40, connected=30)  # cheaper still, but further below
    assert OBJ.score(deeper, base) > OBJ.score(cheap, base)
    assert evolve7._obj_value(OBJ, [cheap], [base]) > evolve7._obj_value(OBJ, [deeper], [base])


def test_ratio_edges():
    assert OBJ.ratios(game(road=0, bridge=0, connected=0), game(road=0, bridge=0, connected=0))["ad"] == 1.0
    assert OBJ.ratios(game(roads=10), game(roads=0))["roads"] == 3.0


def test_bad_weights():
    with pytest.raises(ValueError):
        Objective(baseline="x", w_ad=0.5)
    with pytest.raises(ValueError):
        OBJ.raw({"trips": 1})


def test_assign_proportional_and_complete():
    plan = assign(100, {"m4": 0.25, "rig": 0.6, "lab": 0.15})
    assert sorted(i for v in plan.values() for i in v) == list(range(100))
    assert [len(plan[m]) for m in ("lab", "m4", "rig")] == [15, 25, 60]
    assert assign(3, {"a": 1, "b": 0}) == {"a": [0, 1, 2], "b": []}


def test_config_checks(tmp_path):
    p = tmp_path / "c.json"
    p.write_text(json.dumps({"url": "x", "master": "m4", "shares": {"rig": 1}}))
    with pytest.raises(ValueError):
        load_config(p)
    p.write_text(json.dumps({"url": "x", "master": "m4", "shares": {"m4": 1, "rig": 2}}))
    assert load_config(p)["prefix"] == "gp82"


def _repo(path):
    subprocess.run(["git", "init", "-q", str(path)], check=True)
    subprocess.run(["git", "-C", str(path), "config", "user.email", "t@t"], check=True)
    subprocess.run(["git", "-C", str(path), "config", "user.name", "t"], check=True)
    return path


def test_git_commit_push_fetch_roundtrip(tmp_path):
    bare = tmp_path / "hub.git"
    subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True)
    a, b = Git(_repo(tmp_path / "a"), str(bare)), Git(_repo(tmp_path / "b"), str(bare))
    own = "refs/gp82/own/x-jobs"
    a.adopt(own, "x-jobs")
    a.commit(own, {"rounds/r1.json": b"{}"}, "r1")
    a.commit(own, {"rounds/r1.done": b"done\n"}, "done")
    a.push(own, "x-jobs")
    assert b.fetch("x-jobs")
    assert b.ls("refs/gp82/remote/x-jobs", "rounds") == ["r1.done", "r1.json"]
    assert b.show("refs/gp82/remote/x-jobs", "rounds/r1.json") == b"{}"
    assert b.fetch("missing-branch") == ""
    # a restarted writer (fresh clone) continues the published branch
    c = Git(_repo(tmp_path / "c"), str(bare))
    c.adopt(own, "x-jobs")
    c.commit(own, {"rounds/r2.json": b"[]"}, "r2")
    c.push(own, "x-jobs")
    assert b.fetch("x-jobs") and "r2.json" in b.ls("refs/gp82/remote/x-jobs", "rounds")


def test_text_hash_stable():
    assert text_hash("abc") == text_hash("abc") and len(text_hash("abc")) == 16


# --- gp82-fix: restarted master, shares re-read, rescue rounds, worker_commit (no host: _run is stubbed) -------

from evolved_rules import engine as engine_mod
from evolved_rules import gitsync
from evolved_rules.gitsync import GitEngine, check_worker_commit


@pytest.fixture
def hub(tmp_path, monkeypatch):
    monkeypatch.setattr(engine_mod, "cache_version", lambda: "v-test")
    monkeypatch.setattr(engine_mod, "check_simulator", lambda *a, **k: None)
    monkeypatch.setattr(gitsync.time, "sleep", lambda s: None)
    bare = tmp_path / "hub.git"
    subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True)
    return bare


class Clock:
    """A fake wall clock: every call advances `step` seconds and runs the events that are due."""

    def __init__(self, step=60.0):
        self.t, self.step, self.events = 0.0, step, []

    def at(self, t, fn):
        self.events.append((t, fn))

    def __call__(self):
        self.t += self.step
        due = [e for e in self.events if e[0] <= self.t]
        self.events = [e for e in self.events if e[0] > self.t]
        for _, fn in due:
            fn()
        return self.t


def make_master(tmp_path, bare, shares, clock, name="m", **extra):
    cfgp = tmp_path / f"sync-{name}.json"
    cfgp.write_text(json.dumps({"url": str(bare), "master": "m4", "shares": shares, "poll_s": 0,
                                "absent_s": 900, "grace_s": 900, **extra}))
    cfg = load_config(cfgp)
    played = []

    class Fake(GitEngine):
        def _run(self, tasks, on_result):
            for i, t in enumerate(tasks):
                played.append(t[2][1])  # the seed
                on_result(i, {"trips": t[2][1]})
    eng = Fake(workers=1, cap_s=3600.0, sync=cfg, repo=_repo(tmp_path / f"master-{name}"), log=lambda *a: None,
               clock=clock)
    return eng, cfgp, played


def keys(n, cap=3600.0):
    return [("v-test", "text", 1000 + i, cap) for i in range(n)]


class FakeWorker:
    def __init__(self, tmp_path, bare, name):
        self.name, self.git = name, Git(_repo(tmp_path / f"w-{name}"), str(bare))
        self.own = f"refs/gp82/own/gp82-res-{name}"
        self.git.adopt(self.own, f"gp82-res-{name}")

    def rounds(self):
        self.git.fetch("gp82-jobs")
        ref = "refs/gp82/remote/gp82-jobs"
        names = self.git.ls(ref, "rounds")
        done = {n[:-5] for n in names if n.endswith(".done")}
        return {n[:-5]: json.loads(self.git.show(ref, f"rounds/{n}")) for n in names
                if n.endswith(".json") and n[:-5] not in done}

    def play_all(self):
        for rid, doc in self.rounds().items():
            mine = [j for j in doc["jobs"] if j[0] in doc["assign"].get(self.name, [])]
            if not mine or self.git.show(self.own, f"results/{rid}.jsonl"):  # a non-empty file: already played
                continue
            lines = b"".join(json.dumps({"i": i, "hash": h, "seed": s, "result": {"trips": s}}).encode() + b"\n"
                             for i, h, s in mine)
            self.git.commit(self.own, {f"results/{rid}.jsonl": lines}, f"{self.name} {rid}")
            self.git.push(self.own, f"gp82-res-{self.name}")


def test_restart_closes_open_rounds_and_renames(tmp_path, hub):
    clock = Clock()
    old, _, _ = make_master(tmp_path, hub, {"m4": 1, "rig": 1}, clock, name="old")
    old._publish("abc", keys(4), {"m4": 1, "rig": 1}, "")  # the old process published, then was stopped
    new, _, _ = make_master(tmp_path, hub, {"m4": 1, "rig": 3}, clock, name="new")  # closes it at start
    w = FakeWorker(tmp_path, hub, "rig")
    assert w.rounds() == {}
    rid, plan = new._publish("abc", keys(4), {"m4": 1, "rig": 3}, "")
    assert rid == "abc-2" and len(plan["rig"]) == 3
    assert w.rounds()["abc-2"]["assign"] == plan  # the published doc is the one the master uses


def test_round_with_all_workers(tmp_path, hub):
    clock = Clock()
    eng, _, played = make_master(tmp_path, hub, {"m4": 1, "rig": 3}, clock)
    rig = FakeWorker(tmp_path, hub, "rig")
    clock.at(0, rig.play_all)
    ks = keys(8)
    eng._play_round(ks)
    assert all(k in eng._cache for k in ks)
    assert len(played) == 2 and eng.remote_games == 6 and eng.stolen_games == 0 and eng.rescued_games == 0
    assert rig.rounds() == {}  # closed


def test_absent_worker_is_rescued_by_a_finished_one(tmp_path, hub):
    clock = Clock()
    eng, _, played = make_master(tmp_path, hub, {"m4": 1, "rig": 2, "lab": 1}, clock)
    rig = FakeWorker(tmp_path, hub, "rig")
    for t in range(0, 4000, 300):  # the rig plays every open share it has (its rescue part too); no lab
        clock.at(t, rig.play_all)
    ks = keys(8)
    eng._play_round(ks)
    assert all(k in eng._cache for k in ks)
    assert eng.rescued_games == 2 and eng.stolen_games == 0
    assert len(played) == 2 + 1  # its own share, then its part of the rescue (the lab's 2 games: m4 1, rig 1)
    docs = [n for n in rig.git.ls("refs/gp82/remote/gp82-jobs", "rounds") if n.endswith(".json")]
    assert len(docs) == 2 and any("-r1" in n for n in docs)


def test_failed_rescue_falls_back_to_the_master(tmp_path, hub):
    clock = Clock()
    eng, _, played = make_master(tmp_path, hub, {"m4": 1, "rig": 2, "lab": 1}, clock)
    rig = FakeWorker(tmp_path, hub, "rig")
    clock.at(0, rig.play_all)  # the rig plays its first share only, never its rescue part
    ks = keys(8)
    eng._play_round(ks)
    assert all(k in eng._cache for k in ks)
    assert eng.rescued_games == 2 and eng.stolen_games == 1  # the rig's rescue game is played by the master
    assert len(played) == 2 + 1 + 1


def test_no_helper_means_the_master_plays(tmp_path, hub):
    clock = Clock()
    eng, _, played = make_master(tmp_path, hub, {"m4": 1, "lab": 1}, clock)
    ks = keys(4)
    eng._play_round(ks)
    assert all(k in eng._cache for k in ks) and eng.stolen_games == 2 and eng.rescued_games == 0


def test_shares_are_read_again_each_round(tmp_path, hub):
    clock = Clock()
    eng, cfgp, _ = make_master(tmp_path, hub, {"m4": 1, "rig": 1}, clock)
    assert eng._shares() == {"m4": 1, "rig": 1}
    d = json.loads(cfgp.read_text())
    d["shares"] = {"m4": 1, "rig": 3, "laptop": 1}
    cfgp.write_text(json.dumps(d))
    assert eng._shares() == {"m4": 1, "rig": 3, "laptop": 1}
    cfgp.write_text("{broken")
    assert eng._shares() == {"m4": 1, "rig": 3, "laptop": 1}  # last good shares kept
    d["master"] = "rig"
    cfgp.write_text(json.dumps(d))
    assert eng._shares() == {"m4": 1, "rig": 3, "laptop": 1}  # the master cannot change


def test_worker_commit_allows_only_master_files(tmp_path):
    repo = _repo(tmp_path / "r")
    g = Git(repo, "unused")

    def commit(path, text):
        f = repo / path
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text)
        subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
        subprocess.run(["git", "-C", str(repo), "commit", "-qm", path], check=True)
        return g.run("rev-parse", "HEAD")
    base = commit("evolved_rules/engine.py", "a")
    master = commit("evolved_rules/gitsync.py", "b")
    assert check_worker_commit(g, master, None) == master
    assert check_worker_commit(g, master, base[:8]) == base
    game = commit("evolved_rules/engine.py", "c")
    with pytest.raises(ValueError, match="outside the master-only"):
        check_worker_commit(g, game, base)
    with pytest.raises(ValueError, match="not a commit"):
        check_worker_commit(g, game, "deadbeef")


def test_rescue_goes_to_a_worker_still_playing_its_share(tmp_path, hub):
    clock = Clock()
    eng, _, played = make_master(tmp_path, hub, {"m4": 1, "rig": 2, "lab": 1}, clock, absent_s=300)
    rig = FakeWorker(tmp_path, hub, "rig")
    clock.at(0, lambda: (rig.git.commit(rig.own, {f"results/{next(iter(rig.rounds()))}.jsonl": b""}, "started"),
                         rig.git.push(rig.own, "gp82-res-rig")))  # started, but slow
    for t in range(600, 4000, 300):  # the lab is absent at 300 s, while the rig is still playing its share
        clock.at(t, rig.play_all)
    ks = keys(8)
    eng._play_round(ks)
    assert all(k in eng._cache for k in ks)
    assert eng.rescued_games == 2 and eng.stolen_games == 0


def test_a_busy_helper_is_not_absent_from_its_rescue(tmp_path, hub):
    """The rescue part waits behind the worker's own share; only lateness after that share counts."""
    clock = Clock()
    eng, _, played = make_master(tmp_path, hub, {"m4": 1, "rig": 2, "lab": 1}, clock, absent_s=300, grace_s=2000)
    rig = FakeWorker(tmp_path, hub, "rig")
    first = {}

    def start():
        rid = next(iter(rig.rounds()))
        first["rid"] = rid
        rig.git.commit(rig.own, {f"results/{rid}.jsonl": b""}, "started")
        rig.git.push(rig.own, "gp82-res-rig")
    clock.at(0, start)
    for t in range(1500, 6000, 300):  # its own share takes until 1500 s, well past absent_s from the rescue
        clock.at(t, rig.play_all)
    ks = keys(8)
    eng._play_round(ks)
    assert all(k in eng._cache for k in ks)
    assert eng.rescued_games == 2 and eng.stolen_games == 0


def test_a_slow_but_delivering_worker_is_not_late(tmp_path, hub):
    clock = Clock()
    eng, _, played = make_master(tmp_path, hub, {"m4": 1, "rig": 3}, clock, grace_s=600)
    rig = FakeWorker(tmp_path, hub, "rig")
    state = {"n": 0}

    def part():  # the rig delivers its 6 games 2 at a time, every 500 s (each gap < grace_s)
        for rid, doc in rig.rounds().items():
            mine = [j for j in doc["jobs"] if j[0] in doc["assign"].get("rig", [])]
            state["n"] = min(len(mine), state["n"] + 2)
            lines = b"".join(json.dumps({"i": i, "hash": h, "seed": s, "result": {"trips": s}}).encode() + b"\n"
                             for i, h, s in mine[:state["n"]])
            rig.git.commit(rig.own, {f"results/{rid}.jsonl": lines}, "part")
            rig.git.push(rig.own, "gp82-res-rig")
    for t in (0, 500, 1000, 1500):
        clock.at(t, part)
    ks = keys(8)
    eng._play_round(ks)
    assert all(k in eng._cache for k in ks) and eng.stolen_games == 0 and eng.rescued_games == 0
    assert len(played) == 2
