import json
from dataclasses import replace

import pytest

from evolved_rules.online_gp import search, validate
from evolved_rules.online_gp.library import BASE, ENTRIES, LIBRARY, entry_text
from evolved_rules.online_gp.table import Table, build, digest, load, merge, outcome, save
from evolved_rules.online_gp.trigger import (
    Always, And, FEATURES, GRID, Leaf, Or, Rule, fire_minute, from_json, holds, size, to_json,
)
from evolved_rules.gp import TreePolicy
from evolved_rules.ops import s01, s0twin


def test_library():
    assert len(ENTRIES) == len(LIBRARY) == 8
    for e in LIBRARY:
        original = BASE.read_text()
        edited = entry_text(original, e)
        TreePolicy(edited)
        assert [x.split(":")[0] for x, y in zip(original.splitlines(), edited.splitlines())
                if x != y] == [e.tree]


def test_trigger():
    leaf = Leaf("worst_margin", "<", 2)
    r = Rule(leaf, 5, "prio_gp3")
    states = {str(m): {"worst_margin": 5-m*.3} for m in range(25)}
    assert fire_minute(r, states) == 11
    assert fire_minute(r, {"5": {"worst_margin": 2}}) is None
    assert fire_minute(replace(r, cond=Always(), min_minute=0), {"0": {}}) == 0
    complex_rule = replace(r, cond=And(leaf, Or(leaf, leaf)))
    assert size(complex_rule.cond) == 5
    assert from_json(to_json(complex_rule)) == complex_rule
    with pytest.raises(KeyError):
        holds(leaf, {})


def write_rows(directory, rows, meta):
    directory.mkdir(exist_ok=True)
    (directory / "meta.json").write_text(json.dumps(meta))
    (directory / "games.jsonl").write_text("".join(json.dumps(r)+"\n" for r in rows))


def fixture_pool(root, seeds):
    pool, series, twins = (root / n for n in ("pool", "series", "twins"))
    games, series_rows, twin_rows = [], [], []
    for i, seed in enumerate(seeds):
        head = dict(policy="f0", city="Tokyo", seed=seed)
        snaps = {str(m): {"time": m*60., "step": m*60} for m in (0, 3)}
        games.append(dict(head, trips=90, chain=str(seed), snaps=snaps, simulator_version="2026-11-21.f35-keyed"))
        states = {m: {"stuck_cars": i, "time": snaps[m]["time"]} for m in snaps}
        series_rows.append(dict(head, variant="series", minute=None, state=states, final_trips=90, mismatch=None))
        for m in (0, 3):
            twin_rows.append(dict(head, minute=m, variant="edit", trips=100, chain="twin"))
    meta = dict(machine="test", cap=3600, simulator_version="2026-11-21.f35", randomness="keyed",
                pythonhashseed="0", policies={"f0": digest(BASE.read_text())}, snap_minutes=GRID,
                expected=[s01.row_key(g) for g in games])
    write_rows(pool, games, meta)
    (pool / "snaps").mkdir()
    for g in games:
        for m in (0, 3):
            (pool / "snaps" / (s01.key_of("f0", "Tokyo", g["seed"], m)+".pkl")).touch()
    source = dict(meta, base=str(pool))
    write_rows(series, series_rows, source)
    e = ENTRIES["prio_gp3"]
    write_rows(twins, twin_rows, dict(source, edit_sha=digest(entry_text(BASE.read_text(), e))))
    return pool, series, twins


def test_table(tmp_path):
    pool, series, twins = fixture_pool(tmp_path, [400, 401])
    rows = list(s0twin.load_rows(twins).values())
    rows[2]["error"] = "failed"
    rows[3]["prefix_mismatch"] = {"step": 8}
    write_rows(twins, rows, s01.load_meta(twins))
    t = build("s", pool, series, {"prio_gp3": twins})
    k = "s|Tokyo|400"
    assert t.states[k]["3"]["stuck_cars"] == 0
    assert len(t.excluded) == 2
    assert outcome(t, k, 3, "prio_gp3") == 10
    assert outcome(t, k, 5, "prio_gp3") == outcome(t, k, None, "prio_gp3") == 0
    with pytest.raises(KeyError):
        outcome(t, "s|Tokyo|401", 3, "prio_gp3")
    path = tmp_path / "table.json"
    save(t, path)
    assert load(path) == t
    with pytest.raises(ValueError):
        merge([t, build("other-machine", pool, series, {})])


def test_search():
    t = Table()
    for i in range(39):
        k = f"s|Tokyo|{400+i}"
        t.maps.append(k)
        t.ended[k] = 7
        t.states[k] = {}
        for m in GRID[:4]:
            t.states[k][str(m)] = dict.fromkeys(FEATURES, 0.)
            signal = m == 7 and i % 2
            t.states[k][str(m)]["stuck_cars"] = int(signal)*5
            for e in ENTRIES:
                t.diff[k, m, e] = (100 if signal else -90) if e == "prio_gp3" else 0
    with pytest.raises(ValueError):
        search.split(t, range(400, 440), range(438, 450))
    maps, _ = search.split(t, range(400, 438), range(438, 450))
    rule, mean, rate = search.exhaustive(t, maps)[0]
    assert (rule.entry, rule.cond.feature, rule.cond.op) == ("prio_gp3", "stuck_cars", ">")
    assert (mean, rate) == search.fitness(rule, t, maps) == (50, .5)
    results = search.gp_search(t, maps, pop=50, gens=5)
    assert results and all(r >= .1 and size(g.cond) <= 15 for g, _, r in results)
    assert results == search.gp_search(t, maps, pop=50, gens=5)
    b = search.baselines(t, maps)
    assert b["time_only"] == (7, "prio_gp3", 5)
    assert b["static"][1] == 0 and b["hindsight"] == 50


def test_validation(tmp_path):
    pool, series, _ = fixture_pool(tmp_path, [450, 451, 452])
    out = tmp_path / "results"
    rules = [Rule(Leaf("stuck_cars", ">", 0), 3, "prio_gp3"),
             Rule(Always(), 0, "prio_gp3"), Rule(Always(), 3, "prio_gp3")]
    jobs = validate.jobs_for(rules, pool, series, out)
    assert len(jobs) == 8
    with pytest.raises(ValueError):
        validate.report(out, pool)
    for i in range(3):
        d = out / f"rule-{i}"
        rows = [dict(j, trips=90 + (6 if i == 0 else i)) for j in jobs if j["out"] == str(d)]
        write_rows(d, rows, {})
    r = validate.report(out, pool)
    first = r["rules"][0]
    assert first["fire_rate"] == 2/3 and first["vs_cstar"]["mean"] == 4
    assert first["vs_static"]["mean"] == 3 and first["vs_time_only"]["mean"] == 2
    assert first["vs_cstar"]["p"] == pytest.approx(.0917517)
    assert not r["complete"]
    (pool / "snaps" / "f0_Tokyo_451_m3.pkl").unlink()
    with pytest.raises(ValueError, match="snapshot"):
        validate.jobs_for(rules, pool, series, out)


def test_validation_rejects_reused_seeds(tmp_path):
    pool, series, _ = fixture_pool(tmp_path, [420])
    with pytest.raises(ValueError, match="fresh"):
        validate.jobs_for([], pool, series, tmp_path/"out")


@pytest.mark.host
def test_live_matches_lookup_at_minute_seven(tmp_path, host_dll, monkeypatch):
    from evolved_rules.online_gp.live import check
    pool, series, twins = [tmp_path / k for k in ("pool", "series", "twins")]
    monkeypatch.setenv(s01.RANDOMNESS_ENV, "keyed")
    policy = "f0=" + str(BASE)
    assert s01.main(["play", "--policy", policy, "--cities", "Tokyo", "--seeds", "400",
                     "--snap-minutes", ",".join(map(str, GRID)), "--cap", "428", "--out", str(pool),
                     "--workers", "2"]) == 0
    common = ["--base", str(pool), "--workers", "2"]
    assert s0twin.main(["series", *common, "--out", str(series)]) == 0
    donor = BASE.parents[3] / "online_gp/donors/prio_gp3.txt"
    assert s0twin.main(["twin", *common, "--policy", policy, "--minutes", "7", "--variants", "edit",
                         "--edit-tree", "priority", "--edit-from", str(donor), "--out", str(twins)]) == 0
    t = build("test", pool, series, {"prio_gp3": twins})
    state = t.states[t.maps[0]]
    threshold = (state["5"]["time"] + state["7"]["time"]) / 2
    rule = Rule(Leaf("time", ">", threshold), 3, "prio_gp3")
    assert fire_minute(rule, state) == 7
    never = Rule(Always(), 21, "prio_gp3")
    assert fire_minute(never, state) is None
    check(t, [rule, never], t.maps)
    from evolved_rules.online_gp.checkpoints import branch_group
    record = branch_group(pool, t.cap, "Tokyo", 400, 7, ["upg_gp3", "prio_gp3"])
    reference, = s0twin.load_rows(twins).values()
    assert all(record["results"]["prio_gp3"][key] == reference[key] for key in s01.FIELDS)


def test_search_cli_requires_live_check_and_freezes_separate_controls(tmp_path, monkeypatch):
    import sys
    from evolved_rules.online_gp.table import file_digest, live_receipt, map_ids

    t = Table()
    states = {"0": dict.fromkeys(FEATURES, 0.)}
    for city, seed in sorted(map_ids(range(400, 450))):
        k = f"s|{city}|{seed}"
        t.maps.append(k)
        t.states[k] = states
        t.ended[k] = 0
        for e in ENTRIES:
            t.diff[k, 0, e] = 30 if e == "prio_gp3" else 0
    # Planted thresholds need two distinct search observations.
    for k in t.maps[::2]:
        t.states[k] = {"0": dict(states["0"], shops=1.)}
    path, out = tmp_path / "t.json", tmp_path / "frozen.json"
    save(t, path)
    monkeypatch.setattr(sys, "argv", ["search", "--table", str(path), "--out", str(out)])
    with pytest.raises(SystemExit):
        search.main()
    live_receipt(path).write_text(json.dumps(dict(table_sha256=file_digest(path), maps=t.maps[:8])))
    search.main()
    data = json.loads(out.read_text())
    assert data["baselines"]["time_only"] == [0, "prio_gp3", 30.]
    assert data["validation_gate_passed"]
    assert len(data["rules"]) == 5
    assert len(data["search_maps"]) == 152 and len(data["selection_maps"]) == 48


def test_live_boundary_uses_recorded_precision_and_first_sample(monkeypatch):
    from types import SimpleNamespace
    from evolved_rules.online_gp import live

    state = SimpleNamespace(time=180., margin=1.00004)
    session = SimpleNamespace(state=state)
    monkeypatch.setattr(live, "global_features", lambda st, _: {"worst_margin": st.margin})
    trigger = live.TriggerPolicy(Rule(Leaf("worst_margin", ">", 1.), 3, "prio_gp3"))
    assert trigger.boundary(session, None) is None
    state.margin = 2.
    assert trigger.boundary(session, None) is None
    state.time = 300.
    assert trigger.boundary(session, None) is s01.STOP and trigger.fired_at == 5


def test_validation_plays_shared_cell_once(tmp_path, monkeypatch):
    pool, series, _ = fixture_pool(tmp_path, [450, 451, 452])
    out = tmp_path/"results"
    rules = [Rule(Leaf("stuck_cars", ">", 0), 3, "prio_gp3"),
             Rule(Always(), 0, "prio_gp3"), Rule(Always(), 3, "prio_gp3")]
    jobs = validate.jobs_for(rules, pool, series, out)
    dispatched = []

    def run(fn, group, workers, directory, meta, resume):
        dispatched.extend(group)
        directory.mkdir(parents=True)
        write_rows(directory, [dict(j, trips=92) for j in group], meta)
        return 0

    monkeypatch.setattr(s0twin, "_run", run)
    validate.run_unique(jobs, rules, out, 3, s01.load_meta(pool))
    assert len(dispatched) == 6 and len(jobs) == 8
    report = validate.report(out, pool)
    assert report["rules"][0]["vs_time_only"]["mean"] == pytest.approx(-2/3)

def test_live_grid_when_a_decision_crosses_the_whole_minute(monkeypatch):
    from types import SimpleNamespace
    from evolved_rules.online_gp import live
    monkeypatch.setattr(live, "global_features", lambda st, _: {"time": st.time})
    trigger = live.TriggerPolicy(Rule(Always(), 5, "prio_gp3"))
    session = SimpleNamespace(state=SimpleNamespace(time=361.))
    assert trigger.boundary(session, None) is s01.STOP and trigger.fired_at == 5


def test_table_uses_state_at_actual_branch_boundary(tmp_path, monkeypatch):
    from types import SimpleNamespace
    import pickle
    from evolved_rules import features
    pool, series, _ = fixture_pool(tmp_path, [400])
    game, = s01.load_games(pool).values()
    game["snaps"]["3"] = {"time": 184., "step": 182}
    write_rows(pool, [game], s01.load_meta(pool))
    state = SimpleNamespace(time=184.)
    (pool/"snaps/f0_Tokyo_400_m3.pkl").write_bytes(pickle.dumps(
        dict(step=182, session=SimpleNamespace(state=state))))
    monkeypatch.setattr(features, "global_features", lambda st, _: {"time": st.time, "stuck_cars": 7})
    t = build("s", pool, series, {})
    assert t.states[t.maps[0]]["3"] == {"time": 184., "stuck_cars": 7.}
