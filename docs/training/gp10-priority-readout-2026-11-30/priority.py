"""Prioritize reusable cells in the pinned local production cache and report the frozen probe."""
import json
import os
import pickle
import time
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
from pathlib import Path

import numpy as np
from scipy.stats import t as student
from evolved_rules import evaluate
from evolved_rules.features import global_features
from evolved_rules.online_gp.checkpoints import branch_group
from evolved_rules.online_gp.library import BASE, ENTRIES, entry_text
from evolved_rules.online_gp.table import VERSION, CITIES, digest, file_digest
from evolved_rules.online_gp.trigger import FEATURES
from evolved_rules.online_gp.validate import paired
from evolved_rules.host import default_host_dll, simulator_version
from evolved_rules.ops import s01

OUT=Path('../s0-out/g10-priority')
ROOT=Path('../s0-out/g10-rig400-437')
POOL=ROOT/'pool'
CACHE=ROOT/'checkpoint-groups'
NAMES=('prio_cma7','prio_gp7','upg_cma7','upg_gp3')
MINUTES=(0,5,9,13,17)
MAPS=[(c,s) for s in range(400,408) for c in CITIES]
def put(path, data):
    s01._write_atomic(path,(json.dumps(data,indent=1)+'\n').encode())
def path_for(city,seed,m):
    return CACHE/(s01.key_of('f0',city,seed,m)+'.json')
def state(g,m):
    snap=pickle.loads((POOL/'snaps'/(s01.key_of('f0',g['city'],g['seed'],m)+'.pkl')).read_bytes())
    assert snap['step']==g['snaps'][str(m)]['step']
    return {k:round(float(v),4) for k,v in global_features(snap['session'].state,None).items()}
def score(v):
    v=np.asarray(v,dtype=float)
    r=paired(v)
    margin=float(student.ppf(.975,len(v)-1))*r['se']
    return dict(n=len(v),mean=r['mean'],se=r['se'],ci95=[r['mean']-margin,r['mean']+margin])
def dataset(keys):
    games=s01.load_games(POOL)
    data=[]
    for city,seed in keys:
        g=games[s01.key_of('f0',city,seed)]
        cells,states={},{}
        for m in MINUTES:
            path=path_for(city,seed,m)
            if str(m) in g['snaps']:
                states[m]=state(g,m)
                if path.exists():
                    r=json.loads(path.read_text()); assert r['base_chain']==g['chain']
                    cells[m]={e:v['trips']-g['trips'] for e,v in r['results'].items()}
        data.append((city,seed,g['trips'],states,cells))
    return data
def probe(keys,rule):
    rows=[]
    for city,seed,base,states,cells in dataset(keys):
        s=states.get(5)
        f=bool(s and (s[rule['feature']]>rule['threshold'] if rule['op']=='>' else s[rule['feature']]<rule['threshold']))
        delta=cells[5][rule['entry']] if s else 0
        rows.append(dict(city=city,seed=seed,base=base,fired=f,rule=delta if f else 0,
                         timed=cells[5][rule['control']] if s else 0,static=cells[0][rule['entry']]))
    return dict(rule=rule,fires=sum(r['fired'] for r in rows),vs_base=score([r['rule'] for r in rows]),
                vs_timed=score([r['rule']-r['timed'] for r in rows]),vs_static=score([r['rule']-r['static'] for r in rows]),maps=rows)
def screen():
    data=dataset(MAPS)
    fit,test=data[:16],data[16:]
    def values(rows,e,start,cond=None):
        vals=[];fires=0
        for _,_,_,states,cells in rows:
            m=next((m for m in MINUTES if m>=start and m in states and
                    (cond is None or (states[m][cond[0]]<cond[2] if cond[1]=='<' else states[m][cond[0]]>cond[2]))),None)
            vals.append(0 if m is None else cells[m][e])
            fires+=m is not None
        return np.array(vals),fires
    choices=[(e,m) for e in NAMES for m in MINUTES]
    timed=max(choices,key=lambda x:values(fit,*x)[0].sum())
    static=max([(e,0) for e in NAMES],key=lambda x:values(fit,*x)[0].sum())
    best=None
    for feature in FEATURES:
        if feature=='time': continue
        v=[s[feature] for row in fit for s in row[3].values()]
        for q in np.unique(np.quantile(v,np.arange(1,10)/10)):
            for op in ('<','>'):
                for e,m in choices:
                    cond=(feature,op,float(q));d,n=values(fit,e,m,cond)
                    if n>=2 and (best is None or d.sum()>best[0]):best=(int(d.sum()),e,m,cond)
    _,e,m,cond=best
    d,n=values(test,e,m,cond)
    return dict(rule=[e,m,cond],fit_mean=best[0]/len(fit),timed=timed,static=static,fires=n,
                vs_base=score(d),vs_timed=score(d-values(test,*timed)[0]),vs_static=score(d-values(test,*static)[0]),
                maps=[dict(city=r[0],seed=r[1],delta=int(x)) for r,x in zip(test,d)])
def dispatch(ex,keys,minutes,names):
    outstanding=[(c,s,m) for c,s in keys for m in minutes]
    pending={}
    while outstanding or pending:
        games=s01.load_games(POOL)
        for item in outstanding.copy():
            if len(pending)>=40:break
            c,s,m=item;g=games.get(s01.key_of('f0',c,s))
            if g is None:continue
            outstanding.remove(item)
            if str(m) not in g['snaps']:continue
            path=path_for(c,s,m)
            old=json.loads(path.read_text()) if path.exists() else None
            if old: assert old['base_chain']==g['chain']
            missing=[e for e in names if not old or e not in old['results']]
            if missing:
                f=ex.submit(branch_group,POOL,3600,c,s,m,missing)
                pending[f]=(path,g,old)
        if pending:
            done,_=wait(pending,return_when=FIRST_COMPLETED,timeout=30)
            for f in done:
                path,g,old=pending.pop(f);r=f.result();r['base_chain']=g['chain']
                if old:r['results'].update(old['results'])
                put(path,r)
                print(path.stem,len(r['results']),flush=True)
        elif outstanding:time.sleep(5)
def main():
    assert os.environ['PYTHONHASHSEED']=='0' and simulator_version()==VERSION
    os.environ[s01.RANDOMNESS_ENV]='keyed'
    rule=json.loads((OUT/'frozen.json').read_text())['rule']
    meta=s01.load_meta(POOL)
    assert meta['cap']==3600 and meta['randomness']=='keyed' and meta['policies']=={'f0':digest(BASE.read_text())}
    sig=dict(host_sha256=file_digest(default_host_dll()),cap=meta['cap'],simulator=VERSION,base=digest(BASE.read_text()),
             edits={e.name:digest(entry_text(BASE.read_text(),e)) for e in ENTRIES.values()})
    manifest=CACHE/'manifest.json'
    if manifest.exists():assert json.loads(manifest.read_text())==sig
    put(manifest,sig)
    with ProcessPoolExecutor(32,mp_context=evaluate.MP_CONTEXT,initializer=evaluate._init_worker) as ex:
        for keys,stage in [(MAPS[:8],'first8'),(MAPS,'probe32')]:
            dispatch(ex,keys,(0,5),list(dict.fromkeys([rule['entry'],rule['control']])))
            put(OUT/(stage+'.json'),probe(keys,rule))
            print(stage,'ready',flush=True)
        dispatch(ex,MAPS,MINUTES,NAMES)
    put(OUT/'screen32.json',screen())
    print('screen32 ready',flush=True)
if __name__=='__main__':main()
