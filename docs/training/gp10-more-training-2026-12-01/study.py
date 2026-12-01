"""Retrospective learning curves with whole-seed holdouts on the completed learning cache."""
import json
import random
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
from pathlib import Path

from evolved_rules.online_gp.library import BASE, ENTRIES, entry_text
from evolved_rules.online_gp.search import baselines, gp_search
from evolved_rules.online_gp.table import CITIES, VERSION, build, digest, file_digest, outcome
from evolved_rules.online_gp.trigger import GRID, fire_minute, to_json

HERE = Path(__file__).resolve().parent
ROOT = Path("../s0-out/g10-rig400-437")
SEEDS = (*range(400, 408), *range(412, 420))
TABLE = None


def learning_table():
    folder = ROOT / "checkpoint-groups"
    table = build("learning", ROOT/"pool", ROOT/"series", {})
    host = Path("simulation/Headless/bin/Release/net8.0/TrafficHost.dll")
    signature = dict(host_sha256=file_digest(host), cap=table.cap, simulator=VERSION,
                     base=digest(BASE.read_text()),
                     edits={e.name: digest(entry_text(BASE.read_text(), e)) for e in ENTRIES.values()})
    assert signature == json.loads((folder/"manifest.json").read_text())
    keys = [f"learning|{city}|{seed}" for seed in SEEDS for city in CITIES]
    assert set(keys) <= set(table.maps)
    table.maps = keys
    for key in keys:
        _, city, seed = key.split("|")
        for minute in GRID:
            if minute > table.ended[key]:
                continue
            assert str(minute) in table.states[key]
            src = folder / f"f0_{city}_{seed}_m{minute}.json"
            group = json.loads(src.read_text())
            assert (group["city"],group["seed"],group["minute"],group["base_chain"]) == (
                city,int(seed),int(minute),table.chains[key])
            assert set(group["results"]) == set(ENTRIES)
            for name, row in group["results"].items():
                table.diff[key,int(minute),name] = row["trips"] - table.base[key]
    return table


def cases():
    for fold in range(8):
        held = list(SEEDS[2*fold:2*fold+2])
        eligible = sorted(set(SEEDS)-set(held))
        for repeat in range(3):
            order = eligible.copy()
            random.Random(20261201 + 100*fold + repeat).shuffle(order)
            for size in (4, 8, 12):
                yield fold,repeat,sorted(order[:size]),held,40
        for generations in (40,160):
            yield fold,0,eligible,held,generations


def evaluate(case):
    fold,repeat,train,test,generations = case
    assert not set(train) & set(test)
    train_keys = [f"learning|{city}|{s}" for s in train for city in CITIES]
    rule, fit, _ = gp_search(TABLE,train_keys,pop=200,gens=generations,seed=0)[0]
    controls = baselines(TABLE,train_keys)
    minute, timed, _ = controls["time_only"]
    static, _ = controls["static"]
    rows = []
    for seed in test:
        for city in CITIES:
            key = f"learning|{city}|{seed}"
            fire = fire_minute(rule,TABLE.states[key])
            gain = outcome(TABLE,key,fire,rule.entry)
            rows.append(dict(seed=seed,city=city,vs_base=gain,fire=fire,
                             vs_timed=gain-outcome(TABLE,key,minute,timed),
                             vs_static=gain-outcome(TABLE,key,0,static)))
    return dict(fold=fold,repeat=repeat,train_seeds=train,held_seeds=test,generations=generations,
                rule=to_json(rule),training_gain=fit,rows=rows)


if __name__ == "__main__":
    TABLE = learning_table()
    with ProcessPoolExecutor(max_workers=8,mp_context=get_context("fork")) as ex:
        rows = list(ex.map(evaluate,cases()))
    (HERE/"fits.json").write_text(json.dumps(rows,separators=(",",":"))+"\n")
    print(f"{len(rows)} fits on {len(TABLE.maps)} maps, {len(TABLE.diff)} cached outcomes",flush=True)
