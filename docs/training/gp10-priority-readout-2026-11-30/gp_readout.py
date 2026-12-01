"""Apply the original seeded DEAP search to the smaller, complete grid."""
import json
import numpy as np
from evolved_rules.online_gp.search import gp_search
from evolved_rules.online_gp.table import Table, outcome
from evolved_rules.online_gp.trigger import fire_minute,to_json
from priority import MAPS,MINUTES,NAMES,OUT,dataset,put,score

def main(probe=False):
    grid=(0,5) if probe else MINUTES
    entries=('prio_cma7',) if probe else NAMES
    t=Table()
    for city,seed,base,states,cells in dataset(MAPS):
        key=f"rig400-437|{city}|{seed}"
        t.maps.append(key)
        t.base[key]=base
        t.states[key]={str(m):s for m,s in states.items() if m in grid}
        t.ended[key]=max(states)
        for m,scores in cells.items():
            if m in grid:
                for e in entries:t.diff[key,m,e]=scores[e]
    fit,check=t.maps[:16],t.maps[16:]
    rule,mean,rate=gp_search(t,fit,grid=grid,entries=entries)[0]
    if probe and (OUT/'probe_gp_fit_only.json').exists():
        frozen=json.loads((OUT/'probe_gp_fit_only.json').read_text())
        assert frozen['rule']==to_json(rule) and frozen['fit_mean']==mean
    def fitted_control(choices):
        return max(choices,key=lambda x:sum(outcome(t,k,x[1],x[0]) for k in fit))
    baseline=dict(timed=fitted_control([(e,m) for e in entries for m in grid]),
                  static=fitted_control([(e,0) for e in entries]))
    measures=[]
    for k in check:
        m=fire_minute(rule,t.states[k])
        measures.append(dict(map=k,fire=m,delta=outcome(t,k,m,rule.entry),
                             timed=outcome(t,k,baseline['timed'][1],baseline['timed'][0]),
                             static=outcome(t,k,0,baseline['static'][0])))
    d=np.array([r['delta'] for r in measures])
    put(OUT/('gp_probe32.json' if probe else 'gp32.json'),dict(rule=[to_json(rule)],fit_mean=mean,fit_fire_rate=rate,
        timed=baseline['timed'],static=baseline['static'],
        fires=sum(r['fire'] is not None for r in measures),vs_base=score(d),
        vs_timed=score(d-[r['timed'] for r in measures]),
        vs_static=score(d-[r['static'] for r in measures]),maps=measures))
if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument('--probe',action='store_true')
    main(parser.parse_args().probe)
