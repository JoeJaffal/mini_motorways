"""A2 judge test on the acting random GP mutants (laptop validation maps + M4 Stage 0 maps). Unchanged games (same
chain as the base game) are left out: an edit that changed nothing needs no judging. Two tests:
 (1) train on the old edit bank with every test map removed, judge the mutants (never seen);
 (2) train and test within the mutants, 5-fold grouped by map.
Within-type x city centring is per mutant. Same features, models and settings as nonlinear_judge.py.
Usage: judge_on_mutants.py W mut1,mut8[,...]"""
import sys
W = sys.argv[1] if len(sys.argv) > 1 else "10"
MUTS = (sys.argv[2] if len(sys.argv) > 2 else "mut1,mut8").split(",")
D = "mm-gp10-s01/evolved_rules/analysis/gp10/data/m4"
src = open("gp10-night/nonlinear_judge.py", encoding="utf-8").read()
val_add = "".join(f', (f"{{G}}/val-{m}/games.jsonl", "NEW_{m}")' for m in MUTS)
m4_add = "".join(f', ("{D}/{m}/games.jsonl", "NEW_{m}")' for m in MUTS)
src = src.replace('(f"{G}/val-upg3-m10/games.jsonl", "upg3")]),', '(f"{G}/val-upg3-m10/games.jsonl", "upg3")' + val_add + ']),')
src = src.replace('(f"{M4}/rest-m4/s04m15/games.jsonl", "gp3prio")]),', '(f"{M4}/rest-m4/s04m15/games.jsonl", "gp3prio")' + m4_add + ']),')
src = src.replace('            if v == "null1" and r["chain"] == b["chain"]:\n                continue',
                  '            if v == "null1" and r["chain"] == b["chain"]:\n                continue\n'
                  '            if etype.startswith("NEW") and r["chain"] == b["chain"]:\n                continue')
M1 = "gp10-m1-in"   # the M1's fresh maps 350-362 (hand-copied from the M1; only mut1 so far)
m1_twins = ", ".join(f'("{M1}/m1-{m}/games.jsonl", "NEW_{m}")' for m in MUTS)
src = src.replace("\n]\n\ndata = []",
                  f'\n    ("m1", ["{M1}/m1-pool/games.jsonl"], ["{M1}/m1-series/games.jsonl"], [{m1_twins}]),\n]\n\ndata = []')
src = src.replace("n_jobs=8", "n_jobs=4")
sys.argv = [sys.argv[0], W]
exec(src.split("gkf = GroupKFold")[0])
new = np.array([t.startswith("NEW") for t in types])
lab = (y <= -50).astype(int)
print(f"acting mutant games: {int(new.sum())} " + str({t: int((types == t).sum()) for t in sorted(set(types[new]))})
      + f"; hurt (lost >= 50): {int(lab[new].sum())}")


def within_r(p, sel):
    yt, ct = y[sel], cell[sel]; pc, yc = p.copy(), yt.copy()
    for c in set(ct):
        i = ct == c
        pc[i] -= p[i].mean(); yc[i] -= yt[i].mean()
    return np.corrcoef(pc, yc)[0, 1]


def clf():
    return HistGradientBoostingClassifier(max_iter=200, learning_rate=0.05, max_leaf_nodes=15, min_samples_leaf=20,
                                          l2_regularization=1.0, random_state=0)


test_maps = set(groups[new])
train = (~new) & np.array([g not in test_maps for g in groups])
print(f"--- (1) trained on {int(train.sum())} old-bank games on other maps, judging the mutants")
for feat in ("oracle-snapshot", "oracle-path", "own-snapshot", "own-path"):
    X = np.array([d[feat] + [1.0 if d["city"] == c else 0.0 for c in cities] for d in data], float)
    rs = []
    for name, mk in MODELS.items():
        m = mk(); m.fit(X[train], y[train]); rs.append(f"{name} {within_r(m.predict(X[new]), new):+.2f}")
    auc = roc_auc_score(lab[new], clf().fit(X[train], lab[train]).predict_proba(X[new])[:, 1])
    print(f"  {feat:16s} harm AUC {auc:.2f} | within-mutant r: " + ", ".join(rs))

print("--- (2) trained and tested within the mutants (5-fold, grouped by map)")
idx = np.where(new)[0]
for feat in ("oracle-snapshot", "oracle-path", "own-snapshot", "own-path"):
    X = np.array([d[feat] + [1.0 if d["city"] == c else 0.0 for c in cities] for d in data], float)[idx]
    yy, gg, ll = y[idx], groups[idx], lab[idx]
    rs = []
    for name, mk in MODELS.items():
        p = np.zeros(len(idx))
        for tr, te in GroupKFold(n_splits=5).split(X, yy, gg):
            m = mk(); m.fit(X[tr], yy[tr]); p[te] = m.predict(X[te])
        full = np.zeros(len(y)); full[idx] = p
        rs.append(f"{name} {within_r(p, new):+.2f}")
    pr = np.zeros(len(idx))
    for tr, te in GroupKFold(n_splits=5).split(X, yy, gg):
        pr[te] = clf().fit(X[tr], ll[tr]).predict_proba(X[te])[:, 1]
    print(f"  {feat:16s} harm AUC {roc_auc_score(ll, pr):.2f} | within-mutant r: " + ", ".join(rs))
