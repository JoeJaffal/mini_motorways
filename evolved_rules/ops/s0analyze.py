"""gp-10 lean Stage 0 analysis: turns S0.1 pools and s0_run.sh outputs into the S0.3, S0.4, S0.5, S0.5b and S0.6
numbers (plan: evolved_rules/plans/2026-11-29-gp10-stage0-machines.md). Plays no games.

  PY -m evolved_rules.ops.s0analyze --pool POOL_A [--pool POOL_B] --rest REST_A [--rest REST_B] [--out report.json]

POOL is a machine's S0.1 base-game folder (e.g. ../s0-out/s01-main/a); REST is that machine's s0_run.sh output
(e.g. ../s0-out/rest-main), in the same order. Shards from several machines are pooled after each twin is paired
with its own machine's base game (plan rule 1). Every estimate carries a bootstrap interval over maps (2,000
resamples, fixed seed). Differences are twin minus base; trips are final trips; window rates are trips per minute.

Not computed here (they need data the lean runs do not record): S0.2 (exogenous draw alignment), RQ0(ii-b) (the
reference model needs game-state features at each window start), S0.7 (planted edits come after S0.4).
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
        for step in ("s04", "s05", "s06"):
            for r in s0twin.load_rows(rest / step).values():
                r["machine"] = tag
                data["twins"].append(r)
        tr = pool.parent / "tr"
        if (tr / "games.jsonl").exists():
            data["s01_tr"] += [g for g in s01.load_games(tr).values() if not g.get("error")]
    return data


def twins_of(data, variant, minute):
    out = []
    for r in data["twins"]:
        if r.get("variant") != variant or r.get("minute") != minute or r.get("error") or r.get("prefix_mismatch"):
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
        nul = [r for r in twins_of(data, "null1", m) if not r.get("skipped")]
        edi = twins_of(data, "edit", m)
        skipped = sum(1 for r in data["twins"] if r.get("variant") == "null1" and r.get("minute") == m and r.get("skipped"))
        dn = [r["trips"] - r["base_trips"] for r in nul]
        de = [r["trips"] - r["base_trips"] for r in edi]
        for r in edi:
            r["d"] = r["trips"] - r["base_trips"]
        dec = _center_by_city(edi, "d") if len(edi) > 1 else []
        sd_null, sd_edit = _sd(dn), _sd(dec)
        x = {"n_null": len(dn), "null_skipped_no_tie": skipped, "null_identical_to_base": sum(r["same"] for r in nul),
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
    und = [r for r in twins_of(data, "undo5", minute)]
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
    b2 = {(r["machine"], r["city"], r["seed"]): r for r in twins_of(data, "null1", minute) if not r.get("skipped")}
    e1 = {(r["machine"], r["city"], r["seed"]): r for r in twins_of(data, "edit", minute)}
    e2 = {(r["machine"], r["city"], r["seed"]): r for r in twins_of(data, "editnull1", minute) if not r.get("skipped")}
    rows = []
    for key in sorted(set(b2) & set(e1) & set(e2)):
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
    text = json.dumps(rep, indent=1, default=lambda o: None)
    if a.out:
        Path(a.out).write_text(text, encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
