"""Nonlinear trained-judge feasibility (no games). Same twins and labels as trained_judge.py.
Inputs at window W after the edit, two information levels:
  oracle = twin minus the unchanged game (upper bound; a real judge never sees the twin)
  own    = the edited game's own observations (what a deployed judge sees)
and two input shapes: snapshot (state at M+W) and path (every minute M+1..M+W of 5 key signals + trips per minute).
Models (settings fixed in advance, not tuned on test maps): ridge, boosted trees, random forest, MLP, k-NN.
5-fold cross-validation grouped by map. Score: R2 of held-out predictions WITHIN edit type x city (prediction and
label centred per cell), plus harm (final <= -50) AUC within type for the boosted-tree classifier."""
import json, sys, warnings
import numpy as np
from sklearn.model_selection import GroupKFold
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.linear_model import Ridge
from sklearn.ensemble import HistGradientBoostingRegressor, RandomForestRegressor, HistGradientBoostingClassifier
from sklearn.neural_network import MLPRegressor
from sklearn.neighbors import KNeighborsRegressor
from sklearn.metrics import roc_auc_score

warnings.filterwarnings("ignore")
W = int(sys.argv[1]) if len(sys.argv) > 1 else 10
G, M4, TM = "gp10-night", "gp10-m4-in", "gp10-teammate-in"
KEY = ["worst_margin", "stuck_cars", "most_stuck_near_shop", "unserved_houses", "road_stock"]


def rows(f):
    try:
        for l in open(f):
            r = json.loads(l)
            if not r.get("error") and not r.get("prefix_mismatch") and not r.get("mismatch"):
                yield r
    except FileNotFoundError:
        return


def keyed(fs, tag):
    return {(tag, r["city"], r["seed"]): r for f in fs for r in rows(f)}


SETS = [
    ("s0", [f"{M4}/s01-main/a/games.jsonl", f"{M4}/s01-m4-pool/a/games.jsonl"],
     [f"{M4}/rest-main/series/games.jsonl", f"{M4}/rest-m4/series/games.jsonl"],
     [(f"{M4}/rest-main/s04m5/games.jsonl", "gp3prio"), (f"{M4}/rest-m4/s04m5/games.jsonl", "gp3prio"),
      (f"{M4}/rest-m4/s04m10/games.jsonl", "gp3prio"), (f"{M4}/rest-m4/s04m15/games.jsonl", "gp3prio")]),
    ("s0t", [f"{TM}/s01-main/s01-main/a/games.jsonl"], [f"{TM}/rest-main/rest-main/series/games.jsonl"],
     [(f"{TM}/rest-main/rest-main/s04m10/games.jsonl", "gp3prio"),
      (f"{TM}/rest-main/rest-main/s04m15/games.jsonl", "gp3prio")]),
    ("val", [f"{G}/val-pool/games.jsonl"], [f"{G}/val-series/games.jsonl"],
     [(f"{G}/val-m5/games.jsonl", "gp3prio"), (f"{G}/val-negprio/games.jsonl", "negprio"),
      (f"{G}/val-negupg/games.jsonl", "negupg"), (f"{G}/val-upg3-m5/games.jsonl", "upg3"),
      (f"{G}/val-upg3-m10/games.jsonl", "upg3")]),
]

data = []
for tag, pools, sers, twins in SETS:
    base, ser = keyed(pools, tag), keyed(sers, tag)
    for f, etype in twins:
        for r in rows(f):
            v = r.get("variant")
            if v not in ("edit", "null1") or r.get("skipped"):
                continue
            k = (tag, r["city"], r["seed"])
            b, s = base.get(k), ser.get(k)
            if b is None or s is None or "state" not in r or "state" not in s:
                continue
            if v == "null1" and r["chain"] == b["chain"]:
                continue
            M = r["minute"]
            mins = [str(M + i) for i in range(0, W + 1)]
            if any(m not in r["state"] or m not in s["state"] or m not in r["series"] or m not in s["series"]
                   for m in mins):
                continue
            ts, bs = r["state"], s["state"]
            keys = sorted(x for x in ts[mins[-1]] if x != "time")
            snap_o = [ts[mins[-1]][x] - bs[mins[-1]][x] for x in keys] + [
                (r["series"][mins[-1]] - r["series"][mins[0]]) - (s["series"][mins[-1]] - s["series"][mins[0]])]
            snap_w = [ts[mins[-1]][x] for x in keys] + [r["series"][mins[-1]] - r["series"][mins[0]],
                                                         r["series"][mins[-1]], M]
            path_o, path_w = [], []
            for a, m in zip(mins[:-1], mins[1:]):
                path_o += [ts[m][x] - bs[m][x] for x in KEY]
                path_o.append((r["series"][m] - r["series"][a]) - (s["series"][m] - s["series"][a]))
                path_w += [ts[m][x] for x in KEY] + [r["series"][m] - r["series"][a]]
            data.append({"map": "|".join(map(str, k)), "city": r["city"], "type": etype if v == "edit" else "null",
                         "y": r["trips"] - b["trips"], "M": M,
                         "oracle-snapshot": snap_o, "oracle-path": snap_o + path_o,
                         "own-snapshot": snap_w, "own-path": snap_w + path_w + [M]})

cities = sorted({d["city"] for d in data})
y = np.array([d["y"] for d in data], float)
groups = np.array([d["map"] for d in data])
cell = np.array([f"{d['type']}|{d['city']}" for d in data])
types = np.array([d["type"] for d in data])
print(f"window {W} min: {len(data)} twins", {t: int((types == t).sum()) for t in sorted(set(types))})

MODELS = {
    "ridge": lambda: make_pipeline(StandardScaler(), Ridge(alpha=100.0)),
    "boosted trees": lambda: HistGradientBoostingRegressor(max_iter=200, learning_rate=0.05, max_leaf_nodes=15,
                                                           min_samples_leaf=20, l2_regularization=1.0, random_state=0),
    "random forest": lambda: RandomForestRegressor(n_estimators=300, min_samples_leaf=10, n_jobs=8, random_state=0),
    "MLP": lambda: make_pipeline(StandardScaler(), MLPRegressor(hidden_layer_sizes=(32, 16), alpha=1.0,
                                                                max_iter=2000, early_stopping=True, random_state=0)),
    "k-NN": lambda: make_pipeline(StandardScaler(), KNeighborsRegressor(n_neighbors=25)),
}


def within_r2(p):
    pc, yc = p.copy(), y.copy()
    for c in set(cell):
        i = cell == c
        pc[i] -= p[i].mean(); yc[i] -= y[i].mean()
    r = np.corrcoef(pc, yc)[0, 1]
    return r, (r * r if r > 0 else 0.0)


gkf = GroupKFold(n_splits=5)
for feat in ("oracle-snapshot", "oracle-path", "own-snapshot", "own-path"):
    X = np.array([d[feat] + [1.0 if d["city"] == c else 0.0 for c in cities] for d in data], float)
    line = []
    for name, mk in MODELS.items():
        p = np.zeros(len(y))
        for tr, te in gkf.split(X, y, groups):
            m = mk(); m.fit(X[tr], y[tr]); p[te] = m.predict(X[te])
        r, r2 = within_r2(p)
        line.append(f"{name} {r2:.3f}")
    # harm classifier, AUC within each edit type
    pr = np.zeros(len(y)); lab = (y <= -50).astype(int)
    for tr, te in gkf.split(X, y, groups):
        c = HistGradientBoostingClassifier(max_iter=200, learning_rate=0.05, max_leaf_nodes=15, min_samples_leaf=20,
                                           l2_regularization=1.0, random_state=0)
        c.fit(X[tr], lab[tr]); pr[te] = c.predict_proba(X[te])[:, 1]
    aucs = []
    for t in sorted(set(types)):
        i = types == t
        if 0 < lab[i].sum() < i.sum():
            aucs.append(f"{t} {roc_auc_score(lab[i], pr[i]):.2f}")
    print(f"{feat:16s} within-type R2: " + ", ".join(line))
    print(f"{'':16s} harm AUC (boosted classifier): " + ", ".join(aucs))
