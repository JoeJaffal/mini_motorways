"""Sensitivity study using the production exhaustive/GP shortlist and inner selection."""
import json
import random
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context

from evolved_rules.online_gp.search import Landscape, baselines, exhaustive, gp_search, rank
from evolved_rules.online_gp.table import CITIES, outcome
from evolved_rules.online_gp.trigger import GRID, Rule, fire_minute, to_json
from study import HERE, SEEDS, learning_table

TABLE = None


def keys(seeds):
    return [f"learning|{city}|{seed}" for seed in sorted(seeds) for city in CITIES]


def designs():
    for fold in range(8):
        test = list(SEEDS[2*fold:2*fold+2])
        for repeat in range(3):
            order = sorted(set(SEEDS)-set(test))
            random.Random(20261201 + 100*fold + repeat).shuffle(order)
            selection, rest = sorted(order[:3]), order[3:]
            for count in (4,8,11):
                yield fold,repeat,sorted(rest[:count]),selection,test


def score(case):
    fold,rep,train,select,test = case
    assert not (set(train)&set(select) or set(train)&set(test) or set(select)&set(test))
    training = keys(train)
    candidates = {r for r,_,_ in exhaustive(TABLE,training) + gp_search(TABLE,training)}
    fit_controls = baselines(TABLE,training)
    land = Landscape(TABLE,keys(select))
    # Same candidate set, condition order, selection ranking and stable tie order as search.main.
    ranked = []
    for cond in sorted({r.cond for r in candidates},key=repr):
        mask = land.mask(cond)
        for start,m in enumerate(GRID):
            means,rate = land.scores(mask,start)
            for e,v in zip(land.names,means):
                r = Rule(cond,m,e)
                if r in candidates:
                    ranked.append((r,float(v),rate))
    winner,selection_score,_ = max(ranked,key=rank)
    tm,te,timed_gain = fit_controls["time_only"]
    se,_ = fit_controls["static"]
    rows = []
    for s in test:
        for c in CITIES:
            k = f"learning|{c}|{s}"
            m = fire_minute(winner,TABLE.states[k])
            gain = outcome(TABLE,k,m,winner.entry)
            rows.append(dict(city=c,seed=s,vs_base=gain,vs_timed=gain-outcome(TABLE,k,tm,te),
                             vs_static=gain-outcome(TABLE,k,0,se)))
    return dict(fold=fold,repeat=rep,train_seeds=train,selection_seeds=select,held_seeds=test,
                gate_passed=bool(timed_gain>20),winner=to_json(winner),inner_selection_gain=selection_score,rows=rows)


if __name__ == "__main__":
    TABLE = learning_table()
    with ProcessPoolExecutor(max_workers=6,mp_context=get_context("fork")) as ex:
        data = list(ex.map(score,designs()))
    (HERE/"selection-fits.json").write_text(json.dumps(data,separators=(",",":"))+"\n")
    print(f"{len(data)} nested fits completed")
