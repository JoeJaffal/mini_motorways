"""Trained-judge feasibility (no games). For each twin (edit or null) with per-minute state, features at minute M+w:
  oracle: twin minus base game (state signals and trips gained since the edit)   -> upper bound (needs the twin)
  own:    the edited game's own state and trips at M+w, plus time and city        -> what a deployed judge sees
Label: final trip difference vs the base game. Ridge regression, 5-fold cross-validation grouped by map.
Reports held-out correlation of prediction with the label, pooled and WITHIN edit type (prediction and label
centred by edit type x city), and harm AUC within edit type (label <= -50)."""
import json, math, random, statistics as st, sys
import numpy as np

W = int(sys.argv[1]) if len(sys.argv) > 1 else 5
G = "gp10-night"; M4 = "gp10-m4-in"; TM = "gp10-teammate-in"


def rows(f):
    try:
        for l in open(f):
            r = json.loads(l)
            if not r.get("error") and not r.get("prefix_mismatch") and not r.get("mismatch"):
                yield r
    except FileNotFoundError:
        return


def keyed(fs, tag):
    out = {}
    for f in fs:
        for r in rows(f):
            out[(tag, r["city"], r["seed"])] = r
    return out


# (tag, base pools, series files, twin files, edit-type name for 'edit' rows)
SETS = [
    ("s0", [f"{M4}/s01-main/a/games.jsonl", f"{M4}/s01-m4-pool/a/games.jsonl"],
     [f"{M4}/rest-main/series/games.jsonl", f"{M4}/rest-m4/series/games.jsonl"],
     [(f"{M4}/rest-main/s04m5/games.jsonl", "gp3prio"), (f"{M4}/rest-m4/s04m5/games.jsonl", "gp3prio"),
      (f"{M4}/rest-m4/s04m10/games.jsonl", "gp3prio"), (f"{M4}/rest-m4/s04m15/games.jsonl", "gp3prio")]),
    ("s0t", [f"{TM}/s01-main/s01-main/a/games.jsonl"], [f"{TM}/rest-main/rest-main/series/games.jsonl"],
     [(f"{TM}/rest-main/rest-main/s04m10/games.jsonl", "gp3prio"), (f"{TM}/rest-main/rest-main/s04m15/games.jsonl", "gp3prio")]),
    ("val", [f"{G}/val-pool/games.jsonl"], [f"{G}/val-series/games.jsonl"],
     [(f"{G}/val-m5/games.jsonl", "gp3prio"), (f"{G}/val-negprio/games.jsonl", "negprio"),
      (f"{G}/val-negupg/games.jsonl", "negupg"), (f"{G}/val-upg3-m5/games.jsonl", "upg3"),
      (f"{G}/val-upg3-m10/games.jsonl", "upg3")]),
]

data = []
for tag, pools, sers, twins in SETS:
    base = keyed(pools, tag)
    ser = keyed(sers, tag)
    for f, etype in twins:
        for r in rows(f):
            v = r.get("variant")
            if v not in ("edit", "null1") or r.get("skipped"):
                continue
            k = (tag, r["city"], r["seed"])
            b, s = base.get(k), ser.get(k)
            M = r.get("minute")
            if b is None or s is None or "state" not in r or "state" not in s:
                continue
            if v == "null1" and r["chain"] == b["chain"]:
                continue
            m = str(M + W)
            ts, bs = r["state"].get(m), s["state"].get(m)
            if ts is None or bs is None or m not in r["series"] or m not in s["series"] or str(M) not in r["series"]:
                continue
            keys = sorted(k2 for k2 in ts if k2 != "time")
            gained_t = r["series"][m] - r["series"][str(M)]
            gained_b = s["series"][m] - s["series"][str(M)]
            data.append({
                "map": k, "city": r["city"], "type": etype if v == "edit" else "null", "M": M,
                "oracle": [ts[x] - bs[x] for x in keys] + [gained_t - gained_b],
                "own": [ts[x] for x in keys] + [gained_t, r["series"][m], M],
                "y": r["trips"] - b["trips"]})

cities = sorted({d["city"] for d in data})
print(f"window {W} min after the edit: {len(data)} twins;",
      {t: sum(d['type'] == t for d in data) for t in sorted({d['type'] for d in data})})


def design(kind):
    X = np.array([d[kind] + [1.0 if d["city"] == c else 0.0 for c in cities] for d in data], float)
    return X


def ridge_cv(X, y, groups, lam):
    maps = sorted(set(groups)); rng = random.Random(3); rng.shuffle(maps)
    fold = {m: i % 5 for i, m in enumerate(maps)}
    pred = np.zeros(len(y))
    for k in range(5):
        tr = np.array([fold[g] != k for g in groups]); te = ~tr
        mu, sd = X[tr].mean(0), X[tr].std(0); sd[sd == 0] = 1
        Z = (X[tr] - mu) / sd; ym = y[tr].mean()
        beta = np.linalg.solve(Z.T @ Z + lam * np.eye(Z.shape[1]), Z.T @ (y[tr] - ym))
        pred[te] = ((X[te] - mu) / sd) @ beta + ym
    return pred


def auc(score, pos):
    p = [s for s, q in zip(score, pos) if q]; n = [s for s, q in zip(score, pos) if not q]
    if not p or not n:
        return float("nan")
    return sum((a > b) + 0.5 * (a == b) for a in p for b in n) / (len(p) * len(n))


y = np.array([d["y"] for d in data], float)
groups = [d["map"] for d in data]
cell = [(d["type"], d["city"]) for d in data]
for kind in ("oracle", "own"):
    X = design(kind)
    best = None
    for lam in (1.0, 10.0, 100.0, 1000.0):
        p = ridge_cv(X, y, groups, lam)
        r = float(np.corrcoef(p, y)[0, 1])
        if best is None or r > best[0]:
            best = (r, lam, p)
    r, lam, p = best
    # within edit type x city: centre both
    pc, yc = p.copy(), y.copy()
    for c in set(cell):
        idx = [i for i, x in enumerate(cell) if x == c]
        pc[idx] -= p[idx].mean(); yc[idx] -= y[idx].mean()
    rw = float(np.corrcoef(pc, yc)[0, 1])
    print(f"{kind:6s} judge (ridge, penalty {lam:g}): held-out r with final difference {r:.2f}; "
          f"within edit type x city r {rw:.2f} (R2 {rw*rw:.2f})")
    for t in sorted({d["type"] for d in data}):
        idx = [i for i, d in enumerate(data) if d["type"] == t]
        a = auc([-p[i] for i in idx], [y[i] <= -50 for i in idx])
        rt = float(np.corrcoef(pc[idx], yc[idx])[0, 1]) if len(idx) > 5 else float("nan")
        print(f"    {t:8s} n {len(idx):4d}: within-type r {rt:+.2f}, harm (<= -50) AUC {a:.2f}")
