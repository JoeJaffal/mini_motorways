"""Run frozen rules on fresh machine-local snapshots and report paired tests."""
import argparse
import json
import os
import platform
from pathlib import Path

import numpy as np
from scipy.stats import t as student
from evolved_rules.ops import s01, s0twin
from .library import BASE, ENTRIES, entry_text
from .table import build, map_ids
from .trigger import Always, Rule, fire_minute, from_json, to_json



def jobs_for(rules, pool, series, out):
    """Write the immutable expected outcomes, including no-fire maps, before dispatch."""
    games = s01.load_games(pool)
    if any(g["seed"] not in range(450, 500) for g in games.values()):
        raise ValueError("validation requires fresh seeds 450-499")
    t = build("validation", pool, series, {})
    text = BASE.read_text()
    indexed = {(g["city"], g["seed"]): g for g in games.values()}
    jobs = []
    expected = []
    for index, rule in enumerate(rules):
        directory = out / f"rule-{index}"
        predicted = {}
        for k in t.maps:
            _, city, seed = k.split("|")
            g = indexed[city, int(seed)]
            minute = fire_minute(rule, t.states[k])
            predicted[k] = None
            if minute is None:
                continue
            key = s01.key_of(g["policy"], city, int(seed), minute)
            if not (pool / "snaps" / f"{key}.pkl").is_file():
                raise ValueError(f"missing validation snapshot {key}")
            job = dict(policy=g["policy"], city=city, seed=int(seed), minute=minute, cap=t.cap,
                       text=text, edit_text=entry_text(text, ENTRIES[rule.entry]), variant="edit",
                       base=str(pool), out=str(directory))
            predicted[k] = s0twin.row_key(job)
            jobs.append(job)
        expected.append(predicted)
    manifest = dict(rules=list(map(to_json, rules)), expected=expected, base=t.base,
                    chains=t.chains, cap=t.cap)
    out.mkdir(parents=True, exist_ok=True)
    path = out / "manifest.json"
    if path.exists() and json.loads(path.read_text()) != manifest:
        raise ValueError("existing validation manifest differs")
    s01._write_atomic(path, json.dumps(manifest).encode())
    return jobs


def observations(results_dir, pool=None):
    manifest = json.loads((results_dir / "manifest.json").read_text())
    base = manifest["base"]
    if pool is not None:
        games = s01.load_games(pool).values()
        if {f"validation|{g['city']}|{g['seed']}": g["chain"] for g in games} != manifest["chains"]:
            raise ValueError("report pool differs from validation manifest")
    samples = []
    for i, expected in enumerate(manifest["expected"]):
        rows = s0twin.load_rows(results_dir / f"rule-{i}")
        if set(rows) != {v for v in expected.values() if v is not None}:
            raise ValueError(f"incomplete or unexpected results for rule {i}")
        pairs = {}
        for k, key in expected.items():
            if key is None:
                pairs[k] = (0, False)
                continue
            r = rows[key]
            if r.get("error") or r.get("prefix_mismatch") is not None or r.get("skipped"):
                raise ValueError(f"invalid validation twin {key}")
            pairs[k] = (r["trips"] - base[k], True)
        samples.append(pairs)
    return manifest, samples


def paired(delta):
    n = len(delta)
    mean = float(np.mean(delta))
    if n < 2:
        return dict(n=n, mean=mean, se=None, p=None)
    se = float(np.std(delta, ddof=1) / np.sqrt(n))
    p = float(student.sf(mean / se, n - 1)) if se else float(mean <= 0)
    return dict(n=n, mean=mean, se=se, p=p)


def report(results_dir, pool=None, additional=()):
    manifest, samples = observations(results_dir, pool)
    for path in additional:
        other, rows = observations(path)
        if (other["rules"] != manifest["rules"] or other["cap"] != manifest["cap"]
                or samples[0].keys() & rows[0].keys()):
            raise ValueError("overlapping shards or inconsistent frozen rules/cap")
        for existing, fresh in zip(samples, rows):
            existing.update(fresh)
    keys = sorted(samples[0])
    values = [np.array([s[k][0] for k in keys]) for s in samples]
    if len(values) < 3:
        raise ValueError("report requires a selected rule and both frozen baselines")
    reports = []
    for i, (rule, delta) in enumerate(zip(manifest["rules"], values)):
        role = "selected"
        if i == len(values) - 2:
            role = "static"
        elif i == len(values) - 1:
            role = "time_only"
        reports.append(dict(rule=rule, role=role, fire_rate=sum(samples[i][k][1] for k in keys)/len(keys),
                            vs_cstar=paired(delta), vs_static=paired(delta-values[-2]),
                            vs_time_only=paired(delta-values[-1])))
    full = set(keys) == {f"validation|{city}|{seed}" for city, seed in map_ids(range(450, 500))}
    passed = all(reports[0][key]["mean"] > 0 and reports[0][key]["p"] < .05
                 for key in ("vs_cstar", "vs_static", "vs_time_only")) if full else False
    return dict(rules=reports, complete=full, state_triggering_helps=passed)


def run_unique(jobs, rules, out, workers, meta):
    """Evaluate each (donor, city, seed, minute) once, then fan out paired observations."""
    from collections import defaultdict
    per_entry = defaultdict(dict)
    for job in jobs:
        key = s0twin.row_key(job)
        per_entry[job["edit_text"]][key] = job
    shared = {}
    for rule in rules:
        text = entry_text(BASE.read_text(), ENTRIES[rule.entry])
        group = per_entry.pop(text, {})
        if not group:
            continue
        directory = out / "unique" / rule.entry
        if s0twin._run(s0twin._twin_job, list(group.values()), workers, directory, meta, resume=True):
            raise RuntimeError(f"failed validation twins for {rule.entry}")
        rows = s0twin.load_rows(directory)
        if set(rows) != set(group) or any(r.get("prefix_mismatch") is not None or r.get("error")
                                          or r.get("skipped") for r in rows.values()):
            raise ValueError(f"incomplete or invalid validation group {rule.entry}")
        shared[text] = rows

    outputs = defaultdict(list)
    for job in jobs:
        outputs[job["out"]].append(shared[job["edit_text"]][s0twin.row_key(job)])
    for directory, rows in outputs.items():
        payload = "".join(json.dumps(r) + "\n" for r in rows)
        s01._write_atomic(Path(directory) / "games.jsonl", payload.encode())
    print(f"{sum(map(len, shared.values()))} unique games for {len(jobs)} fired rule/map pairs")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run")
    for name in ("rules", "pool", "series", "out"):
        run.add_argument("--"+name, type=Path, required=True)
    run.add_argument("--workers", type=int, default=3)
    rep = sub.add_parser("report")
    rep.add_argument("--results", type=Path, nargs="+", required=True)
    rep.add_argument("--pool", type=Path)
    rep.add_argument("--out", type=Path, required=True)
    a = p.parse_args()
    if a.command == "report":
        result = report(a.results[0], a.pool, a.results[1:])
        s01._write_atomic(a.out, (json.dumps(result, indent=2) + "\n").encode())
        return
    data = json.loads(a.rules.read_text())
    if not data["validation_gate_passed"]:
        p.error("search headroom gate failed")
    rules = list(map(from_json, data["rules"]))
    static = data["baselines"]["static"][0]
    minute, entry, _ = data["baselines"]["time_only"]
    rules.extend([Rule(Always(), 0, static), Rule(Always(), minute, entry)])
    meta = s01.load_meta(a.pool)
    if meta["cap"] != data["cap"]:
        p.error("validation and search must use the same time cap")
    from evolved_rules.host import simulator_version
    if meta["machine"] != platform.node() or simulator_version() != meta["simulator_version"]:
        p.error("run twins on the base pool machine with its f35 host")
    if os.environ.get("PYTHONHASHSEED") != "0":
        p.error("start Python with PYTHONHASHSEED=0")
    os.environ[s01.RANDOMNESS_ENV] = "keyed"
    jobs = jobs_for(rules, a.pool, a.series, a.out)
    run_unique(jobs, rules, a.out, a.workers, meta)
    observations(a.out, a.pool)


if __name__ == "__main__":
    main()
