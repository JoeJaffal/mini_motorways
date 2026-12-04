"""Judges trained on the old edit bank, tested on random GP mutant 1 (never seen), with every test map removed from
training (no edit on a test map is used to train). Test sets: laptop (validation maps 300-312), M4 (Stage 0 seeds 1-12),
and both. Same features, models and settings as nonlinear_judge.py. Usage: judge_on_mut.py W"""
import sys
W = sys.argv[1] if len(sys.argv) > 1 else "10"
M4MUT = "mm-gp10-s01/evolved_rules/analysis/gp10/data/m4/mut1/games.jsonl"
src = open("gp10-night/nonlinear_judge.py", encoding="utf-8").read()
src = src.replace('(f"{G}/val-upg3-m10/games.jsonl", "upg3")]),',
                  '(f"{G}/val-upg3-m10/games.jsonl", "upg3"), (f"{G}/val-mut1/games.jsonl", "NEW")]),')
src = src.replace('(f"{M4}/rest-m4/s04m15/games.jsonl", "gp3prio")]),',
                  f'(f"{{M4}}/rest-m4/s04m15/games.jsonl", "gp3prio"), ("{M4MUT}", "NEW")]),')
src = src.replace("n_jobs=8", "n_jobs=2")
sys.argv = [sys.argv[0], W]
exec(src.split("gkf = GroupKFold")[0])
assert (types == "NEW").sum() > 0
tag = np.array([d["map"].split("|")[0] for d in data])
lab = (y <= -50).astype(int)
for label, sel in (("laptop maps", (types == "NEW") & (tag == "val")), ("M4 maps", (types == "NEW") & (tag == "s0")),
                   ("both", types == "NEW")):
    test_maps = set(groups[sel])
    train = (types != "NEW") & np.array([g not in test_maps for g in groups])
    print(f"--- test: mutant 1 on {label}: {int(sel.sum())} twins ({int(lab[sel].sum())} hurt); "
          f"train: {int(train.sum())} old-bank twins on other maps")
    for feat in ("oracle-snapshot", "oracle-path", "own-snapshot", "own-path"):
        X = np.array([d[feat] + [1.0 if d["city"] == c else 0.0 for c in cities] for d in data], float)
        rs = []
        for name, mk in MODELS.items():
            m = mk(); m.fit(X[train], y[train]); p = m.predict(X[sel]); yt = y[sel]; ct = cell[sel]
            pc, yc = p.copy(), yt.copy()
            for c in set(ct):
                i = ct == c
                pc[i] -= p[i].mean(); yc[i] -= yt[i].mean()
            rs.append(f"{name} {np.corrcoef(pc, yc)[0, 1]:+.2f}")
        c = HistGradientBoostingClassifier(max_iter=200, learning_rate=0.05, max_leaf_nodes=15, min_samples_leaf=20,
                                           l2_regularization=1.0, random_state=0).fit(X[train], lab[train])
        auc = roc_auc_score(lab[sel], c.predict_proba(X[sel])[:, 1])
        print(f"  {feat:16s} harm AUC {auc:.2f} | within-type r: " + ", ".join(rs))
