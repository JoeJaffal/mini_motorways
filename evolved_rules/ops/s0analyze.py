"""gp-10 lean Stage 0 analysis: turns S0.1 pools and s0_run.sh outputs into the S0.3, S0.4, S0.5, S0.5b and S0.6
numbers (plan: evolved_rules/plans/2026-11-29-gp10-stage0-machines.md). Plays no games.

  PY -m evolved_rules.ops.s0analyze --pool POOL_A [--pool POOL_B] --rest REST_A [--rest REST_B] [--out report.json]

POOL is a machine's S0.1 base-game folder (e.g. ../s0-out/s01-main/a); REST is that machine's s0_run.sh output
(e.g. ../s0-out/rest-main), in the same order. Shards from several machines are pooled after each twin is paired
with its own machine's base game (plan rule 1). Every estimate carries a bootstrap interval over maps (2,000
resamples, fixed seed). Differences are twin minus base; trips are final trips; window rates are trips per minute.

Also S0.2 (share of buildings that spawn identically after a branch), RQ0(ii-b) and G6 (D4's reference model:
ridge regression on the game state at each window start, fitted on base games; R2 on held-out base games and on
games after the edit) and S0.7 (oracle detectability of the two planted edits, thresholds set on null twins). The
pre-registered second model class (boosted trees) is not fitted: it needs scikit-learn, which the project
environment does not include.
"""
from __future__ import annotations

import argparse
import json
import math
import random
import statistics as st
from pathlib import Path

from evolved_rules.ops import s01, s0twin

B = 2000
WINDOWS = (2, 5, 10)


def _boot(vals, fn, seed=20261129, lo=0.05, hi=0.95):
    rng = random.Random(seed)
    n = len(vals)
    if n < 3:
        return None, None
    out = []
    for _ in range(B):
        s = [vals[rng.randrange(n)] for _ in range(n)]
        try:
            out.append(fn(s))
        except (ValueError, ZeroDivisionError, st.StatisticsError):
            continue
    out.sort()
    if not out:
        return None, None
    return out[int(lo * (len(out) - 1))], out[int(hi * (len(out) - 1))]


def _sd(x):
    return st.stdev(x) if len(x) > 1 else float("nan")


def _center_by_city(rows, key):
    by = {}
    for r in rows:
        by.setdefault(r["city"], []).append(r[key])
    means = {c: st.mean(v) for c, v in by.items()}
    return [r[key] - means[r["city"]] for r in rows]


def _rate(series: dict, start: int, w: int):
    a, b = series.get(str(start)), series.get(str(start + w))
    return None if a is None or b is None else (b - a) / w


def load(pools, rests):
    """Pairs every twin with its own machine's base game and base trip series."""
    data = {"base": {}, "series": {}, "twins": [], "s01_tr": [], "machines": []}
    for pool, rest in zip(pools, rests):
        pool, rest = Path(pool), Path(rest)
        tag = s01.load_meta(pool).get("machine", str(pool))
        data["machines"].append(tag)
        for k, g in s01.load_games(pool).items():
            if not g.get("error"):
                data["base"][(tag, g["city"], g["seed"])] = g
        for r in s0twin.load_rows(rest / "series").values():
            if not r.get("error") and not r.get("mismatch"):
                data["series"][(tag, r["city"], r["seed"])] = r["series"]
                data.setdefault("series_rows", {})[(tag, r["city"], r["seed"])] = r
        for step_dir in sorted(rest.iterdir()):
            if not step_dir.is_dir() or not step_dir.name.startswith("s0") or step_dir.name == "series":
                continue
            for r in s0twin.load_rows(step_dir).values():
                r["machine"], r["step"] = tag, step_dir.name
                data["twins"].append(r)
        tr = pool.parent / "tr"
        if (tr / "games.jsonl").exists():
            data["s01_tr"] += [g for g in s01.load_games(tr).values() if not g.get("error")]
    return data


def twins_of(data, variant, minute, step_prefix="s04"):
    out = []
    for r in data["twins"]:
        if r.get("variant") != variant or r.get("minute") != minute or r.get("error") or r.get("prefix_mismatch"):
            continue
        if step_prefix and not r.get("step", "").startswith(step_prefix):
            continue
        b = data["base"].get((r["machine"], r["city"], r["seed"]))
        if b is None:
            continue
        r = dict(r, base_trips=b["trips"], same=(r.get("chain") == b.get("chain")),
                 base_series=data["series"].get((r["machine"], r["city"], r["seed"])))
        out.append(r)
    return out


def s04(data):
    rep = {}
    minutes = sorted({r["minute"] for r in data["twins"] if r.get("variant") in ("null1", "edit")})
    for m in minutes:
        nul_all = [r for r in twins_of(data, "null1", m) if not r.get("skipped")]
        nul = [r for r in nul_all if not r["same"]]  # a nudge that left the game unchanged measures nothing
        edi = twins_of(data, "edit", m)
        skipped = sum(1 for r in data["twins"] if r.get("variant") == "null1" and r.get("minute") == m and r.get("skipped"))
        dn = [r["trips"] - r["base_trips"] for r in nul]
        de = [r["trips"] - r["base_trips"] for r in edi]
        for r in edi:
            r["d"] = r["trips"] - r["base_trips"]
        dec = _center_by_city(edi, "d") if len(edi) > 1 else []
        sd_null, sd_edit = _sd(dn), _sd(dec)
        x = {"n_null": len(dn), "null_skipped_no_tie": skipped,
             "null_identical_to_base_excluded": sum(r["same"] for r in nul_all),
             "sd_null_final": sd_null, "sd_null_ci90": _boot(dn, _sd),
             "n_edit": len(de), "edit_identical_to_base": sum(r["same"] for r in edi),
             "edit_mean": st.mean(de) if de else None, "edit_mean_ci95": _boot(de, st.mean, lo=0.025, hi=0.975),
             "sd_edit_final_city_centred": sd_edit, "sd_edit_ci90": _boot(dec, _sd)}
        if dn and dec:
            ratio = sd_edit / sd_null if sd_null else float("nan")
            x["real_edit_ratio"] = ratio
            x["real_edit_rule_triggers"] = bool(ratio > 1.2)
        for w in WINDOWS:
            wn = [v for v in ((_rate(r.get("series", {}), m, w), _rate(r["base_series"] or {}, m, w)) for r in nul)
                  if v[0] is not None and v[1] is not None]
            if len(wn) > 2:
                diffs = [a - b for a, b in wn]
                x[f"sd_null_window{w}"] = _sd(diffs)
        rep[str(m)] = x
    m10 = rep.get("10", {}).get("sd_null_final")
    if m10 is not None and not math.isnan(m10):
        rep["ladder_minute10"] = ("<=150: strong twins" if m10 <= 150 else "<=250: twins useful" if m10 <= 250
                                  else "250-310: partial value" if m10 < 310 else ">=310: twins add no variance reduction")
    return rep


def s05b(rep04, d_c=0.2, t1=1000):
    out = {}
    base = rep04.get("5", {}).get("edit_mean")
    for m, x in rep04.items():
        if not isinstance(x, dict) or x.get("edit_mean") is None:
            continue
        sd = x.get("sd_null_final") or float("nan")
        mde = 2.8 * sd * math.sqrt(d_c / t1)
        y = {"edit_mean": x["edit_mean"], "mde_at_1000_maps_dc0.2": mde}
        if base:
            y["rho_vs_minute5"] = x["edit_mean"] / base
        out[m] = y
    return out


def s05(data, minute=10, delta_final=15.0):
    und = [r for r in twins_of(data, "undo5", minute, "s05")]
    edi = {(r["machine"], r["city"], r["seed"]): r for r in twins_of(data, "edit", minute)}
    if not und:
        return {"n": 0}
    curve = {}
    for k in range(0, 16):
        start = minute + 5 + k
        diffs = []
        for r in und:
            a, b = _rate(r.get("series", {}), start, 1), _rate(r["base_series"] or {}, start, 1)
            if a is not None and b is not None:
                diffs.append(a - b)
        if len(diffs) > 2:
            curve[str(k)] = {"n": len(diffs), "mean": st.mean(diffs), "ci90": _boot(diffs, st.mean)}
    on = []
    for key, r in edi.items():
        a, b = _rate(r.get("series", {}), minute, 5), _rate(r["base_series"] or {}, minute, 5)
        if a is not None and b is not None:
            on.append(a - b)
    on_effect = st.mean(on) if on else None
    final = [r["trips"] - r["base_trips"] for r in und]
    lo, hi = _boot(final, st.mean)
    return {"n": len(und), "identical_to_base": sum(r["same"] for r in und), "on_period_rate_effect": on_effect,
            "delta_w": None if on_effect is None else 0.1 * abs(on_effect),
            "shift_curve_minutes_after_undo": curve, "final_shift_mean": st.mean(final), "final_shift_ci90": (lo, hi),
            "final_equivalent_within_15": None if lo is None else bool(-delta_final < lo and hi < delta_final)}


def s06(data, minute=10):
    b2 = {(r["machine"], r["city"], r["seed"]): r for r in twins_of(data, "null1", minute)
          if not r.get("skipped") and not r["same"]}
    e1 = {(r["machine"], r["city"], r["seed"]): r for r in twins_of(data, "edit", minute)}
    e2 = {(r["machine"], r["city"], r["seed"]): r for r in twins_of(data, "editnull1", minute, "s06")
          if not r.get("skipped")}
    rows = []
    for key in sorted(set(b2) & set(e1) & set(e2)):
        if e2[key].get("chain") == e1[key].get("chain"):
            continue  # the nudge after the edit changed nothing
        rows.append({"city": key[1], "e1": e1[key]["trips"] - e1[key]["base_trips"],
                     "e2": e2[key]["trips"] - b2[key]["trips"]})
    if len(rows) < 5:
        return {"n": len(rows)}
    c1, c2 = _center_by_city(rows, "e1"), _center_by_city(rows, "e2")
    pairs = list(zip(c1, c2))

    def cov(p):
        a = [x for x, _ in p]
        b = [y for _, y in p]
        ma, mb = st.mean(a), st.mean(b)
        return sum((x - ma) * (y - mb) for x, y in p) / (len(p) - 1)

    c = cov(pairs)
    lo, _ = _boot(pairs, cov, lo=0.05, hi=0.95)
    rng = random.Random(7)
    boots = sorted(cov([pairs[rng.randrange(len(pairs))] for _ in pairs]) for _ in range(B))
    p_le0 = sum(1 for v in boots if v <= 0) / len(boots)
    noise = st.variance([x - y for x, y in pairs]) / 2
    return {"n": len(rows), "var_tau": c, "sd_tau": math.sqrt(c) if c > 0 else 0.0,
            "sd_tau_lower95": math.sqrt(lo) if lo and lo > 0 else 0.0, "p_one_sided_var_tau_le_0": p_le0,
            "heterogeneity_detected_5pct": p_le0 < 0.05, "edit_noise_sd": math.sqrt(noise)}


def rq0_ii_a(data, window=3, starts=(5, 10, 15)):
    """Does a window's trip rate predict final trips beyond minute and city? Partial r on base games."""
    pts = []
    for (tag, city, seed), ser in data["series"].items():
        b = data["base"].get((tag, city, seed))
        if b is None:
            continue
        for s0 in starts:
            r = _rate(ser, s0, window)
            if r is not None:
                pts.append({"city": city, "m": s0, "rate": r, "final": b["trips"]})
    if len(pts) < 10:
        return {"n": len(pts)}
    for k in ("rate", "final"):
        groups = {}
        for p in pts:
            groups.setdefault((p["city"], p["m"]), []).append(p[k])
        means = {g: st.mean(v) for g, v in groups.items()}
        for p in pts:
            p[k + "_r"] = p[k] - means[(p["city"], p["m"])]
    x, y = [p["rate_r"] for p in pts], [p["final_r"] for p in pts]
    r = st.correlation(x, y) if _sd(x) > 0 and _sd(y) > 0 else float("nan")
    return {"n": len(pts), "window_min": window, "partial_r_minute_city": r, "passes_0.3": bool(r >= 0.3)}


def s03(data):
    rows = [g for g in data["s01_tr"] if isinstance(g.get("wall"), dict) and "prefix" in g["wall"]]
    if not rows:
        return {}
    per = []
    for g in rows:
        b = g.get("branch") or {}
        if b.get("time") and g.get("seconds") and g["seconds"] > b["time"]:
            pre = g["wall"]["prefix"] / b["time"]
            rest = g["wall"]["rest"] / (g["seconds"] - b["time"])
            if rest > 0:
                per.append(pre / rest)
    return {"n": len(per), "replay_vs_live_cost_per_game_second": st.median(per) if per else None}


def _built_after(spawns: dict, m: int, last: int) -> set:
    out = set()
    for k, v in spawns.items():
        if m < int(k) <= last:
            out.update(tuple(b) for b in v)
    return out


def s02(data):
    """Share of the base game's buildings that spawn after the branch and also spawn in the twin (same kind, cell,
    colour), compared up to the last minute both games reach. Null twins and edit twins separately."""
    out = {}
    for variant in ("null1", "edit"):
        shares = []
        for m in sorted({r["minute"] for r in data["twins"] if r.get("variant") == variant}):
            for r in twins_of(data, variant, m):
                br = data.get("series_rows", {}).get((r["machine"], r["city"], r["seed"]))
                if not br or "spawns" not in r or "spawns" not in br:
                    continue
                last = min(max(int(k) for k in r["spawns"]), max(int(k) for k in br["spawns"]))
                b, t = _built_after(br["spawns"], m, last), _built_after(r["spawns"], m, last)
                if b:
                    shares.append(len(b & t) / len(b))
        if shares:
            out[variant] = {"n": len(shares), "mean_aligned_share": st.mean(shares),
                            "share_fully_aligned": sum(1 for x in shares if x == 1.0) / len(shares)}
    return out


def _windows(series: dict, state: dict, city: str, starts, ws=(2, 3, 4, 5)):
    rows = []
    for s0 in starts:
        g = state.get(str(s0))
        prev = _rate(series, s0 - 1, 1)
        if g is None or prev is None:
            continue
        for w in ws:
            y = _rate(series, s0, w)
            if y is None:
                continue
            rows.append({"city": city, "m": s0, "w": w, "prev": prev, "cum": series[str(s0)], "g": g, "y": y})
    return rows


def _design(rows, keys, cities):
    import numpy as np
    X = []
    for r in rows:
        x = [r["m"], r["w"], r["prev"], r["cum"], *[r["g"].get(k, 0.0) for k in keys]]
        x += [1.0 if r["city"] == c else 0.0 for c in cities]
        x += [r["m"] * (1.0 if r["city"] == c else 0.0) for c in cities]
        X.append(x)
    return np.array(X, dtype=float), np.array([r["y"] for r in rows], dtype=float)


def _ridge_fit(X, y, lam):
    import numpy as np
    mu, sd = X.mean(0), X.std(0)
    sd[sd == 0] = 1.0
    Z = (X - mu) / sd
    ym = y.mean()
    beta = np.linalg.solve(Z.T @ Z + lam * np.eye(Z.shape[1]), Z.T @ (y - ym))
    return lambda X2: ((X2 - mu) / sd) @ beta + ym


def _r2(y, p):
    ss = float(((y - y.mean()) ** 2).sum())
    return float("nan") if ss == 0 else 1.0 - float(((y - p) ** 2).sum()) / ss


def _fold(tag, city, seed) -> int:
    import hashlib
    return int(hashlib.md5(f"{tag}|{city}|{seed}".encode()).hexdigest()[:8], 16) % 5


def reference_model(data):
    """D4's reference model (plan 5(a), "Reference model"), ridge class only. Fit on never-switched windows of base
    games (seeds in folds 0-2, 60%), penalty by 5-fold CV on the fit windows, R2 on the held-out seeds (fold 4, 20%;
    G6's f0 test) and on windows from edit twins starting 5 minutes after the edit (G6's off-f0 test). Also
    RQ0(ii-b): the correlation of prediction and realised window rate after removing (city, minute, w) means."""
    base_rows = []
    for (tag, city, seed), br in data.get("series_rows", {}).items():
        if "state" not in br:
            continue
        fold = _fold(tag, city, seed)
        for r in _windows(br["series"], br["state"], city, range(2, 40)):
            r["fold"] = fold
            base_rows.append(r)
    if len(base_rows) < 50:
        return {"n_windows": len(base_rows)}
    keys = sorted(base_rows[0]["g"])
    cities = sorted({r["city"] for r in base_rows})
    fit = [r for r in base_rows if r["fold"] in (0, 1, 2)]
    held = [r for r in base_rows if r["fold"] == 4]
    if len(fit) < 20 or len(held) < 10:
        return {"n_windows": len(base_rows), "note": "too few seeds for the 60/20/20 split"}
    Xf, yf = _design(fit, keys, cities)
    best = None
    for lam in (0.1, 1.0, 10.0, 100.0, 1000.0):
        errs = []
        for k in range(5):
            tr = [i for i in range(len(fit)) if i % 5 != k]
            te = [i for i in range(len(fit)) if i % 5 == k]
            pred = _ridge_fit(Xf[tr], yf[tr], lam)(Xf[te])
            errs.append(float(((yf[te] - pred) ** 2).mean()))
        e = st.mean(errs)
        if best is None or e < best[0]:
            best = (e, lam)
    model = _ridge_fit(Xf, yf, best[1])
    Xh, yh = _design(held, keys, cities)
    ph = model(Xh)
    r2_f0 = _r2(yh, ph)
    off = []
    for m in (5, 10, 15):
        for r in twins_of(data, "edit", m):
            if "state" in r:
                off += _windows(r["series"], r["state"], r["city"], range(r["minute"] + 5, 40))
    r2_off = None
    if len(off) >= 20:
        Xo, yo = _design(off, keys, cities)
        r2_off = _r2(yo, model(Xo))
    groups = {}
    for i, r in enumerate(held):
        groups.setdefault((r["city"], r["m"], r["w"]), []).append(i)
    rp, ry = [], []
    for idx in groups.values():
        if len(idx) < 2:
            continue
        mp, my = st.mean(float(ph[i]) for i in idx), st.mean(float(yh[i]) for i in idx)
        rp += [float(ph[i]) - mp for i in idx]
        ry += [float(yh[i]) - my for i in idx]
    rho = st.correlation(rp, ry) if len(rp) > 2 and _sd(rp) > 0 and _sd(ry) > 0 else float("nan")
    return {"class": "ridge (boosted trees not fitted: no scikit-learn in the environment)", "penalty": best[1],
            "n_fit_windows": len(fit), "n_heldout_windows": len(held), "n_off_f0_windows": len(off),
            "r2_heldout_f0": r2_f0, "r2_off_f0": r2_off,
            "g6_passes": bool(r2_f0 >= 0.5 and r2_off is not None and r2_off >= 0.5),
            "rq0_ii_b_partial_rho": rho, "rq0_ii_b_passes_0.7": bool(rho >= 0.7)}


def s07(data, minute=10, J=3, ws=(2, 5)):
    """Oracle detectability: the base game is the perfect expected curve. Threshold c(w) per window from null
    twins, so that a null window falls below -c(w) with probability <= 0.3/J; a planted edit is detected in a game
    if its window rate falls below -c(w) at w = 2 or 5 minutes; an edit type is judgeable if its mean window effect
    is at least c(w) below zero at some w <= 5 (plan S0.7; lean J = 3)."""
    def d(r, w):
        a, b = _rate(r.get("series", {}), minute, w), _rate(r["base_series"] or {}, minute, w)
        return None if a is None or b is None else a - b

    nul = [r for r in twins_of(data, "null1", minute) if not r.get("skipped") and not r["same"]]
    c = {}
    for w in ws:
        vals = sorted(v for v in (d(r, w) for r in nul) if v is not None)
        if len(vals) >= 10:
            c[w] = -vals[int((0.3 / J) * (len(vals) - 1))]
    out = {"thresholds_trips_per_min": c, "n_null": len(nul)}
    for name, prefix in (("fixed_edit_gp3_priority", "s04"), ("upgrade_edit_gp7", "s07")):
        tw = twins_of(data, "edit", minute, prefix)
        if not tw or not c:
            continue
        means = {}
        for w in c:
            vals = [v for v in (d(r, w) for r in tw) if v is not None]
            means[w] = st.mean(vals) if vals else None
        det = sum(1 for r in tw if any(d(r, w) is not None and d(r, w) <= -c[w] for w in c))
        final = [r["trips"] - r["base_trips"] for r in tw]
        harm = [r for r in tw if r["trips"] - r["base_trips"] <= -50]
        det_h = sum(1 for r in harm if any(d(r, w) is not None and d(r, w) <= -c[w] for w in c))
        out[name] = {"n": len(tw), "mean_final_effect": st.mean(final), "detected_share": det / len(tw),
                     "n_harmful_50": len(harm), "detected_share_of_harmful": det_h / len(harm) if harm else None,
                     "mean_window_effect": means,
                     "judgeable": any(means[w] is not None and -means[w] >= c[w] for w in c)}
    return out


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--pool", action="append", required=True)
    p.add_argument("--rest", action="append", required=True)
    p.add_argument("--out", default="")
    p.add_argument("--minute", type=int, default=10, help="onset of S0.5 and S0.6 (10 in the lean design)")
    a = p.parse_args(argv)
    if len(a.pool) != len(a.rest):
        raise SystemExit("give one --rest per --pool, in the same order")
    data = load(a.pool, a.rest)
    rep = {"machines": data["machines"], "n_base_games": len(data["base"]), "n_twins": len(data["twins"])}
    rep["s03_replay_cost"] = s03(data)
    rep["s04_drift"] = s04(data)
    rep["s05b_effect_vs_onset"] = s05b(rep["s04_drift"])
    rep["s05_carryover"] = s05(data, minute=a.minute)
    rep["s06_i_heterogeneity"] = s06(data, minute=a.minute)
    rep["s06_ii_a_window_signal"] = rq0_ii_a(data)
    rep["s06_ii_b_reference_model"] = reference_model(data)
    rep["s02_spawn_alignment"] = s02(data)
    rep["s07_detectability"] = s07(data, minute=a.minute)
    text = json.dumps(rep, indent=1, default=lambda o: None)
    if a.out:
        Path(a.out).write_text(text, encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
