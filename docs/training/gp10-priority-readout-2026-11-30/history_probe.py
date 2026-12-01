"""Select the probe from historical data before measuring any of the 32 new maps."""
import json
from pathlib import Path
import zipfile
import numpy as np
from evolved_rules.online_gp.library import ENTRIES, BASE, entry_text
from evolved_rules.online_gp.table import digest
from evolved_rules.online_gp.trigger import FEATURES
from evolved_rules.online_gp.validate import paired

ROOT = Path('evolved_rules/analysis/gp10/data/stage0/gp10-m4-in')
OUT = Path('../s0-out/g10-priority')
DONORS = {'prio_cma7':'priority-cma7','prio_gp7':'priority-gp7','upg_cma7':'upgrade-cma7','upg_gp3':'upgrade-gp3'}
def rows(lines):
    return {(r['city'], r['seed']): r for r in map(json.loads, lines)}
def main():
    base, states, edits = {}, {}, {e:{} for e in DONORS}
    with zipfile.ZipFile(Path('../m4-games.zip')) as z:
        for source, series in [('s01-main','rest-main'),('s01-m4-pool','rest-m4')]:
            meta=json.loads((ROOT/source/'a/meta.json').read_text())
            assert meta['policies']['f0']==digest(BASE.read_text())
            base.update(rows((ROOT/source/'a/games.jsonl').read_text().splitlines()))
            states.update(rows((ROOT/series/'series/games.jsonl').read_text().splitlines()))
            for e,n in DONORS.items():
                name=f'm4-games/screen/{n}-m5-{source}'
                assert json.loads(z.read(name+'/meta.json'))['edit_sha']==digest(entry_text(BASE.read_text(),ENTRIES[e]))
                edits[e].update(rows(z.read(name+'/games.jsonl').splitlines()))
    keys=sorted(base)
    assert len(keys)==128
    for k in keys:
        assert states[k]['mismatch'] is None and states[k]['final_trips']==base[k]['trips']
        for e in edits:
            r=edits[e][k]
            assert r['variant']=='edit' and r['minute']==5 and r['branch']==base[k]['snaps']['5']
            assert r['state']['5']==edits['prio_cma7'][k]['state']['5']
        states[k]['state']['5']=edits['prio_cma7'][k]['state']['5']
    fit=[k for k in keys if k[1]<=16]
    test=[k for k in keys if k[1]>16]
    def deltas(e,ks):
        return np.array([edits[e][k]['trips']-base[k]['trips'] for k in ks])
    control=max(DONORS,key=lambda e: deltas(e,fit).mean())
    best=None
    for e in DONORS:
        d=deltas(e,fit)
        for f in FEATURES:
            if f=='time': continue
            v=np.array([states[k]['state']['5'][f] for k in fit])
            for q in np.unique(np.quantile(v,np.arange(1,10)/10)):
                for op,mask in [('<',v<q),('>',v>q)]:
                    gain=float(np.mean(d*mask))
                    if mask.mean()>=.1 and (best is None or gain>best[0]):
                        best=(gain,e,f,op,float(q))
    gain,e,f,op,q=best
    rule=dict(entry=e,feature=f,op=op,threshold=q,minute=5,control=control)
    def result(ks):
        v=np.array([states[k]['state']['5'][f] for k in ks])
        fire=v<q if op=='<' else v>q
        d=deltas(e,ks)*fire
        return dict(fires=int(fire.sum()),vs_base=paired(d),vs_unconditional=paired(d-deltas(control,ks)))
    out=dict(rule=rule,fit=result(fit),historical_check=result(test))
    (OUT/'frozen.json').write_text(json.dumps(out,indent=2)+'\n')
    print(json.dumps(out))
if __name__=='__main__':main()
