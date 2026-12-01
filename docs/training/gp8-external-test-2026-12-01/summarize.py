"""Verify recorded panels and summarize without rerunning a policy."""
from pathlib import Path
import json
from statistics import mean, median

import numpy as np

root = Path(__file__).resolve().parent

def read(name):
    return json.loads((root/name).read_text())


def trip_comparison(rows):
    paired = {}
    for row in rows:
        pair = paired.setdefault((row["city"],row["seed"]),{})
        assert row["policy"] not in pair
        pair[row["policy"]] = row["trips"]
    assert len(paired)==24 and all(set(p)=={"GP8","B7"} for p in paired.values())
    cities = sorted({c for c,_ in paired})
    deltas = np.array([[paired[c,s]["GP8"]-paired[c,s]["B7"] for s in range(61201,61207)] for c in cities])
    # Same six seed IDs in each city; resample whole seed blocks to preserve that pairing.
    rng = np.random.default_rng(20261201)
    boot = deltas.mean(axis=0)[rng.integers(6,size=(20000,6))].mean(axis=1)
    return dict(n=24, gp8=mean(p["GP8"] for p in paired.values()), b7=mean(p["B7"] for p in paired.values()),
                paired_mean=float(deltas.mean()),wins=int((deltas>0).sum()),ties=int((deltas==0).sum()),
                losses=int((deltas<0).sum()),seed_block_interval=np.quantile(boot,[.025,.975]).tolist(),
                city_mean_differences=dict(zip(cities,deltas.mean(axis=1).tolist())))


if __name__ == "__main__":
    synthetic = read("external.json")
    methods = sorted({r["policy"] for r in synthetic})
    assert len(synthetic)==144 and len({(r["policy"],r["idx"],r["seed"]) for r in synthetic})==144
    result = {"synthetic":{}}
    for name in methods:
        rr = [r for r in synthetic if r["policy"]==name]
        assert len(rr)==36
        result["synthetic"][name] = dict(mean=mean(r["deliveries"] for r in rr),
                                         median=median(r["deliveries"] for r in rr),
                                         survived=sum(r["survived_600"] for r in rr))
    for file,n in [("steiner.json",200),("steinlib.json",38)]:
        rr=read(file)
        assert len({r["instance"] for r in rr})==len(rr)==n
        assert all(r["GP8"]>=r["optimum"] and r["greedy"]>=r["optimum"] for r in rr)
        result[file]={m:dict(optima=sum(r[m]==r["optimum"] for r in rr),
                             mean_gap_pct=mean(100*(r[m]/r["optimum"]-1) for r in rr)) for m in ["GP8","greedy"]}
    rr=read("online.json")
    assert {r["seed"] for r in rr}==set(range(10)) and all(r["terminals"]==2000 for r in rr)
    result["online_ties"]=sum(r["gp8"]==r["greedy"] for r in rr)
    rr=read("traffic.json")
    assert len({(r["instance"],r["method"]) for r in rr})==len(rr)==30
    assert all(r["spent"]<=r["budget"] and abs(r["relative_equilibrium_gap"])<1e-4 for r in rr)
    result["traffic"]={m:mean(r["tstt"] for r in rr if r["method"]==m) for m in ["GP8","cheapest","unchanged"]}
    rr=read("parcels.json")
    assert len({(r["layout"],r["method"]) for r in rr})==len(rr)==8 and all(r["remaining"]==0 for r in rr)
    masked_cost={"india":(45,2.81,19.28),"CapeTown2":(35,2.22,14.29),"CapeTown1":(14,1.81,7.23),"Epworth_Demo":(11,.84,3.85)}
    for r in rr:
        if r["method"]=="cheapest":
            assert (r["segments"],round(r["final_distance"],2),round(r["final_cost"],2))==masked_cost[r["layout"]]
    result["local"]=trip_comparison([json.loads(line) for line in (root/"local.jsonl").read_text().splitlines()])
    (root/"summary.json").write_text(json.dumps(result,indent=2)+"\n")
