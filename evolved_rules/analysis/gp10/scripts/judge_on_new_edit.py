"""Train judges on the old edit bank (all twins with state logs in nonlinear_judge.py), then judge an edit they have
never seen (default: random GP mutant 1 on the laptop's validation maps). Within-edit-type x city R2 of the held-out
predictions on the new edit, and harm (final <= -50) AUC. Same features, models and settings as nonlinear_judge.py."""
import sys, re
NEW = sys.argv[2] if len(sys.argv) > 2 else "val-mut1"
src = open("gp10-night/nonlinear_judge.py", encoding="utf-8").read()
# add the new edit as its own type, then stop before the cross-validation section
src = src.replace('(f"{G}/val-upg3-m10/games.jsonl", "upg3")]),',
                  f'(f"{{G}}/val-upg3-m10/games.jsonl", "upg3"), (f"{{G}}/{NEW}/games.jsonl", "NEW")]),')
src = src.replace('n_jobs=8', 'n_jobs=2')
head = src.split("gkf = GroupKFold")[0]
exec(head)
new = types == "NEW"; old = ~new
print(f"train on {int(old.sum())} old-bank twins, judge {int(new.sum())} twins of {NEW}")
yn = y[new]; cn = cell[new]
for feat in ("oracle-snapshot", "oracle-path", "own-snapshot", "own-path"):
    X = np.array([d[feat] + [1.0 if d["city"] == c else 0.0 for c in cities] for d in data], float)
    line = []
    for name, mk in MODELS.items():
        m = mk(); m.fit(X[old], y[old]); p = m.predict(X[new])
        pc, yc = p.copy(), yn.copy()
        for c in set(cn):
            i = cn == c
            pc[i] -= p[i].mean(); yc[i] -= yn[i].mean()
        r = np.corrcoef(pc, yc)[0, 1]
        line.append(f"{name} R2 {r*r if r > 0 else 0:.3f} (r {r:+.2f})")
    lab = (y <= -50).astype(int)
    c = HistGradientBoostingClassifier(max_iter=200, learning_rate=0.05, max_leaf_nodes=15, min_samples_leaf=20,
                                       l2_regularization=1.0, random_state=0).fit(X[old], lab[old])
    auc = roc_auc_score(lab[new], c.predict_proba(X[new])[:, 1]) if 0 < lab[new].sum() < new.sum() else float("nan")
    print(f"{feat:16s} " + "; ".join(line) + f"; harm AUC {auc:.2f} ({int(lab[new].sum())} hurt of {int(new.sum())})")
