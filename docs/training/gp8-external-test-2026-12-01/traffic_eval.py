"""Sioux Falls DNDP 10-project suite at 50% budget with nonlinear equilibrium scoring."""
import json
import os
from pathlib import Path
import re
from zipfile import ZipFile

import cvxpy as cp
import numpy as np
from scipy.sparse import coo_matrix, csr_matrix
from scipy.sparse.csgraph import shortest_path
from evolved_rules.gp import PRIORITY7_TERMS, TreePolicy

root = Path(os.environ["DNDP_ROOT"]) / "Instances"
policy = TreePolicy(Path("evolved_rules/final/gp8/challengers/cstar.txt").read_text())
# Supplement, Table B.1: TAP column, 50% budget, in instance order.
published = [5680.2,5756.8,5448.4,5626.4,5359.0,5152.0,5650.4,5366.5,5377.4,5505.2]


def member(archive, suffix):
    with ZipFile(root/archive) as z:
        name, = [n for n in z.namelist() if n.endswith("/"+suffix)]
        return z.read(name).decode()


def read_demand():
    od = np.zeros((24,24))
    text = member("SiouxFalls_TNTP_data.zip","SiouxFalls_trips.txt")
    for block in re.split(r'Origin\s+',text)[1:]:
        origin, body = block.split('\n',1)
        for dest, amount in re.findall(r'(\d+)\s*:\s*([\d.]+)',body):
            od[int(origin)-1,int(dest)-1] = float(amount)/1000
    assert abs(od.sum()-360.6)<1e-6
    return od


def evaluate(arcs, od):
    a = np.array(arcs)
    u,v = a[:,:2].astype(int).T-1
    cap, free, alpha = a[:,2]/1000, a[:,4], a[:,5]
    assert np.all(a[:,6]==4)
    i = np.arange(len(a))
    incidence = coo_matrix((np.r_[np.ones(len(i)),-np.ones(len(i))],
                            (np.r_[u,v], np.r_[i,i])),shape=(24,len(a))).tocsr()
    demand = np.diag(od.sum(axis=1))-od.T
    flows = cp.Variable((len(a),24), nonneg=True)
    ratio = cp.Variable(len(a), nonneg=True)
    potential = (free*cap) @ ratio + (free*cap*alpha/5) @ cp.power(ratio,5)
    problem = cp.Problem(cp.Minimize(potential),
                         [incidence @ flows == demand, cp.sum(flows,axis=1) == cp.multiply(cap,ratio)])
    problem.solve(solver="CLARABEL",tol_gap_rel=1e-9,tol_feas=1e-9)
    assert problem.status in ("optimal","optimal_inaccurate")
    x = flows.value.sum(axis=1)
    residual = float(np.max(np.abs(incidence @ flows.value-demand)))
    times = free*(1+alpha*(x/cap)**4)
    tstt = float(times @ x)
    distances = shortest_path(csr_matrix((times,(u,v)),shape=(24,24)),directed=True)
    gap = float(1-(od*distances).sum()/tstt)
    assert residual < 1e-5 and abs(gap)<1e-4,(residual,gap)
    return dict(tstt=tstt,relative_equilibrium_gap=gap,flow_residual=residual)


def choose(arcs, method, budget):
    remaining = list(arcs)
    chosen = []
    f = dict.fromkeys(PRIORITY7_TERMS,0.0)
    while legal := [e for e in remaining if e[10] <= budget]:
        def score(e):
            if method == "cheapest":
                return -e[10]
            f.update(tiles_needed=e[10],path_len=e[3])
            return policy.priority(f)
        edge = max(legal,key=score)
        chosen.append(edge)
        remaining.remove(edge)
        budget -= edge[10]
    return chosen


if __name__ == "__main__":
    od = read_demand()
    rows = []
    cache = {}
    for idx in range(1,11):
        name = f"SF_DNDP_10_{idx}"
        text = member("SiouxFalls_DNDP_instances.zip",name+".txt")
        arcs = [tuple(map(float,line.strip().rstrip(";").split())) for line in text.splitlines()
                if re.match(r'^\s*\d',line)]
        base, candidates = arcs[:76], arcs[76:]
        budget = sum(e[10] for e in candidates)/2
        assert len(candidates)==10 and len(set((e[0],e[1]) for e in arcs))==86
        for method in ["GP8","cheapest","unchanged"]:
            built = [] if method=="unchanged" else choose(candidates,method,budget)
            network = tuple(sorted(base+built))
            if network not in cache:
                cache[network] = evaluate(network,od)
            rows.append(dict(instance=name,method=method,budget=budget,spent=sum(e[10] for e in built),
                             built=[list(map(int,e[:2])) for e in built],paper_tap=published[idx-1],**cache[network]))
    Path(__file__).with_name("traffic.json").write_text(json.dumps(rows,indent=1)+"\n")
