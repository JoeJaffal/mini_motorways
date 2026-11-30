"""S0.6(ii-b) / G6 with the plan's second model class (boosted trees), using s0analyze's own windows, design and
folds, so it is the ridge reference model with only the regressor swapped."""
import sys, statistics as st, warnings
import numpy as np
warnings.filterwarnings("ignore")
sys.path.insert(0, ".")
from evolved_rules.ops import s0analyze as A
from sklearn.ensemble import HistGradientBoostingRegressor
from pathlib import Path
P = [("../gp10-m4-in/s01-main/a", "../gp10-m4-in/rest-main"), ("../gp10-m4-in/s01-m4-pool/a", "../gp10-m4-in/rest-m4"),
     ("../gp10-teammate-in/s01-main/s01-main/a", "../gp10-teammate-in/rest-main/rest-main")]
data = A.load([Path(a) for a, _ in P], [Path(b) for _, b in P])
base_rows = []
for (tag, city, seed), br in data.get("series_rows", {}).items():
    if "state" not in br: continue
    fold = A._fold(tag, city, seed)
    for r in A._windows(br["series"], br["state"], city, range(2, 40)):
        r["fold"] = fold; base_rows.append(r)
keys = sorted(base_rows[0]["g"]); cities = sorted({r["city"] for r in base_rows})
fit = [r for r in base_rows if r["fold"] in (0, 1, 2)]; held = [r for r in base_rows if r["fold"] == 4]
Xf, yf = A._design(fit, keys, cities); Xh, yh = A._design(held, keys, cities)
m = HistGradientBoostingRegressor(max_iter=300, learning_rate=0.05, max_leaf_nodes=31, min_samples_leaf=20,
                                  l2_regularization=1.0, random_state=0).fit(Xf, yf)
ph = m.predict(Xh); r2_f0 = A._r2(yh, ph)
off = []
for mm in (5, 10, 15):
    for r in A.twins_of(data, "edit", mm):
        if "state" in r: off += A._windows(r["series"], r["state"], r["city"], range(r["minute"] + 5, 40))
Xo, yo = A._design(off, keys, cities); r2_off = A._r2(yo, m.predict(Xo))
groups = {}
for i, r in enumerate(held): groups.setdefault((r["city"], r["m"], r["w"]), []).append(i)
rp, ry = [], []
for idx in groups.values():
    if len(idx) < 2: continue
    mp, my = st.mean(float(ph[i]) for i in idx), st.mean(float(yh[i]) for i in idx)
    rp += [float(ph[i]) - mp for i in idx]; ry += [float(yh[i]) - my for i in idx]
rho = st.correlation(rp, ry)
print(f"boosted-tree reference model: fit windows {len(fit)}, held-out {len(held)}, off-f0 {len(off)}; "
      f"R2 held-out f0 {r2_f0:.3f}, R2 off-f0 {r2_off:.3f}; partial rho {rho:.3f} (bar 0.7); "
      f"G6 {'passes' if r2_f0 >= 0.5 and r2_off >= 0.5 else 'fails'}")
