"""Run from the archive folder, with the repository root on PYTHONPATH."""
import argparse
import csv
import ctypes
import hashlib
import itertools
import json
import os
import random
import statistics
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
OUTPUT = Path(os.environ.get("SIOUX_OUTPUT", HERE.parents[2] / "output/sioux-falls-frozen-gp"))
CFG = json.loads((HERE / "protocol.json").read_text())
ZERO = (0,) * 5
PUBLISHED = (3, 0, 4, 3, 0)  # Evaluation only.
DOUBLE = np.ctypeslib.ndpointer(dtype=np.float64, flags="C_CONTIGUOUS")
INT = np.ctypeslib.ndpointer(dtype=np.int32, flags="C_CONTIGUOUS")


def save(name, data):
    OUTPUT.mkdir(parents=True, exist_ok=True)
    path = OUTPUT / name
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data, indent=2, allow_nan=False) + "\n")
    temp.replace(path)


class Evaluator:
    def __init__(self, seed):
        net = np.array([list(map(float, line.strip(" \t;\n").split())) for line in
                        (HERE / "inputs/SiouxFalls_net.tntp").read_text().splitlines()
                        if line.strip() and line.strip()[0].isdigit()])
        assert net.shape == (76, 10) and np.all(net[:, 5] == 0.15) and np.all(net[:, 6] == 4)
        self.tail, self.head = np.ascontiguousarray(net[:, :2].T - 1, dtype=np.int32)
        indexes = {(int(a), int(b)): i for i, (a, b) in enumerate(net[:, :2])}
        assert len(indexes) == 76
        self.pairs = np.array([[indexes[a,b], indexes[b,a]] for a,b in CFG["projects"]])
        self.cap = net[:, 2].copy()
        self.free = net[:, 4].copy()
        self.od = np.zeros((24,24))
        rng = random.Random(seed)
        with (HERE / "inputs/table_a1.csv").open() as f:
            for row in csv.DictReader(f):
                amount = float(row["demand"])
                if seed:
                    amount *= rng.uniform(0.75, 1.25)
                self.od[int(row["origin"])-1, int(row["destination"])-1] = amount
        assert np.count_nonzero(self.od) == 528 and (seed or self.od.sum() == 360600)
        self.assign = ctypes.CDLL(os.environ["SIOUX_SOLVER"]).assign
        self.assign.argtypes = [INT, INT, DOUBLE, DOUBLE, DOUBLE, ctypes.c_double, DOUBLE, DOUBLE]
        self.assign.restype = ctypes.c_int

    def solve(self, plan, tolerance=None):
        assert len(plan) == 5 and all(0 <= n <= CFG["max_lanes"] for n in plan)
        cap = self.cap.copy()
        cap[self.pairs] += CFG["increment_per_direction"] * np.array(plan)[:,None]
        flow, info = np.empty(76), np.empty(2)
        tol = CFG["solver_relative_gap"] if tolerance is None else tolerance
        sweeps = self.assign(self.tail, self.head, cap, self.free, self.od, tol, flow, info)
        assert sweeps > 0 and -1e-12 <= info[1] <= tol, (plan, sweeps)
        balance = np.bincount(self.tail,flow) - np.bincount(self.head,flow)
        assert np.max(abs(balance - (self.od.sum(axis=1) - self.od.sum(axis=0)))) < 1e-6
        assert flow.min() >= -1e-7
        return dict(hours=info[0] * CFG["hours_per_time_unit"], gap=info[1], sweeps=sweeps,
                    vc=(flow/cap)[self.pairs].tolist()), flow


def diagnostic():
    from evolved_rules.candidates import route_candidates
    from evolved_rules.features import candidate_features, global_features, GameMemory
    from evolved_rules.gp import TreePolicy
    from evolved_rules.planner7 import v7_features
    from evolved_rules.state import parse_observation
    from evolved_rules.tests.test_candidates import _layout

    policy = HERE.parents[2] / "evolved_rules/final/gp8/challengers/cstar.txt"
    assert hashlib.sha256(policy.read_bytes()).hexdigest() == CFG["policy_sha256"]
    tree = TreePolicy(policy.read_text())
    state = parse_observation(_layout())
    memory = GameMemory()
    memory.observe(state)
    route = route_candidates(state, state.houses()[0], state.shops())[0]
    context = {**global_features(state, memory), **candidate_features(state, route, memory), **v7_features(route)}
    return tree, context


def policy_run(ev, budget, method, get):
    plan = list(ZERO)
    trace = []
    if method == "diagnostic":
        tree, context = diagnostic()
        seconds = ev.free[ev.pairs].mean(axis=1) * CFG["hours_per_time_unit"] * 3600
    while sum(plan) < budget:
        legal = [i for i,n in enumerate(plan) if n < CFG["max_lanes"]]
        if not legal:
            break
        hold = None
        if method == "diagnostic":
            f = dict(context, road_stock=budget-sum(plan), tiles_needed=1)
            scores = [tree.priority(dict(f, path_cost_s=seconds[i])) for i in legal]
            hold = tree.hold(f)
        else:
            state = get(tuple(plan))
            scores = [max(state["vc"][i]) for i in legal]
        best = max(range(len(legal)), key=scores.__getitem__)
        choice = legal[best] if hold is None or scores[best] >= hold else None
        trace.append(dict(before=plan.copy(), eligible=[i+1 for i in legal], scores=scores,
                          hold=hold, choice=choice+1 if choice is not None else None))
        if choice is None:
            break
        plan[choice] += 1
    result = get(tuple(plan))
    return plan, result["hours"], trace


def worker_init(seed):
    global evaluator
    evaluator = Evaluator(seed)


def worker_plan(plan):
    return evaluator.solve(plan)[0]


def allocations(budget):
    return [p for p in itertools.product(range(CFG["max_lanes"]+1), repeat=5) if sum(p) <= budget]


def benchmark():
    ev = Evaluator(0)
    plans = random.Random(809).sample(allocations(10), 12)
    start = time.perf_counter()
    rows = [ev.solve(p)[0] for p in plans]
    elapsed = time.perf_counter() - start
    save("benchmark.json", dict(plans=plans, seconds=elapsed, max_gap=max(r["gap"] for r in rows)))
    print("12 cold assignments in", elapsed, flush=True)


def validate():
    ev = Evaluator(0)
    zero, flow = ev.solve(ZERO)
    pub = ev.solve(PUBLISHED)[0]
    repeat = [ev.solve(p)[0]["hours"] for p in (ZERO,PUBLISHED)]
    deltas = [abs(a-b) for a,b in zip(repeat,[zero["hours"],pub["hours"]])]
    assert max(deltas) <= CFG["tie_vehicle_hours"]
    # Independent flow-file control uses TNTP's demand, transposed from A1.
    ev.od = ev.od.T.copy()
    control, flow = ev.solve(ZERO)
    ref = np.loadtxt(HERE / "inputs/SiouxFalls_flow.tntp", skiprows=1)
    assert np.array_equal(ref[:,:2]-1, np.stack((ev.tail,ev.head), axis=1))
    ref_hours = np.dot(ref[:,2], ref[:,3]) * CFG["hours_per_time_unit"]
    assert abs(control["hours"]-ref_hours) < CFG["tie_vehicle_hours"]
    save("validation.json", dict(base=zero, published=pub, saving=zero["hours"]-pub["hours"],
                                 repeat_deltas=deltas, tntp_control_hours=control["hours"],
                                 tntp_reference_hours=ref_hours, max_flow_difference=max(abs(flow-ref[:,2]))))
    print("Validation saved", flush=True)


def run(workers):
    cache = {}
    cases = []
    traces = {}
    for case in CFG["cases"]:
        name, budget, seed = case["name"],case["budget"],case["seed"]
        ev = Evaluator(seed)
        plans = allocations(budget)
        start = time.perf_counter()
        # Measure each exhaustive scan independently (even when budgets overlap).
        with ProcessPoolExecutor(workers, initializer=worker_init, initargs=(seed,)) as pool:
            records = dict(zip(plans, pool.map(worker_plan, plans, chunksize=8)))
        elapsed = time.perf_counter()-start
        for p,r in records.items():
            if (seed,p) in cache:
                assert abs(r["hours"]-cache[seed,p]["hours"]) <= CFG["tie_vehicle_hours"]
            cache[seed,p] = r
        best = min(r["hours"] for r in records.values())
        best_plans = [p for p in plans if records[p]["hours"]-best <= CFG["tie_vehicle_hours"]]
        actual_best = min(plans,key=lambda p: records[p]["hours"])
        base = records[ZERO]["hours"]
        def metrics(plan, hours, elapsed, calls, new):
            return dict(plan=plan, hours=hours, savings=base-hours, gap_pct=100*(hours/best-1),
                        exact=bool(hours-best <= CFG["tie_vehicle_hours"]), seconds=elapsed,
                        standalone_evals=calls, additional_after_enumeration=new)
        methods = {"exhaustive":metrics(actual_best,best,elapsed,len(records),0)}
        traces[name] = {}
        for method in ("diagnostic","congestion"):
            calls = []
            def cold(p):
                calls.append(p)
                return ev.solve(p)[0]
            start = time.perf_counter()
            plan, hours, trace = policy_run(ev,budget,method,cold)
            wall = time.perf_counter()-start
            hot = policy_run(ev,budget,method,records.__getitem__)
            assert hot == (plan,hours,trace)
            methods[method] = metrics(plan,hours,wall,len(calls),0)
            traces[name][method] = trace
        cases.append(dict(**case, total_demand=ev.od.sum(), base=base, optima=best_plans, methods=methods))
        print(name, len(records), round(elapsed,2), flush=True)
    OUTPUT.mkdir(parents=True, exist_ok=True)
    with (OUTPUT / "allocations.csv").open("w") as f:
        w = csv.writer(f,lineterminator="\n")
        w.writerow(["demand_seed","p1","p2","p3","p4","p5","vehicle_hours","ue_relative_gap","sweeps"] +
                   [f"vc_p{i}_{direction}" for i in range(1,6) for direction in ("forward","reverse")])
        for (seed,p),r in sorted(cache.items()):
            w.writerow([seed,*p,r["hours"],r["gap"],r["sweeps"],*itertools.chain.from_iterable(r["vc"])])
    save("cases.json", cases)
    save("traces.json", traces)
    save("native_context.json", diagnostic()[1])
    for k in ("diagnostic","congestion"):
        rows = [case["methods"][k] for case in cases[1:]]
        print(k, "median/worst/hits", statistics.median(r["gap_pct"] for r in rows),
              max(r["gap_pct"] for r in rows), sum(r["exact"] for r in rows))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", choices=["benchmark","validate","run"])
    ap.add_argument("--workers", type=int, default=12)
    args = ap.parse_args()
    if args.stage == "run":
        run(args.workers)
    else:
        {"benchmark":benchmark,"validate":validate}[args.stage]()
