"""Build the report tables (tables/*.md) from the committed result records. No result value is typed in by hand.

    python tools/make_tables.py            # (re)write tables/*.md
    python tools/make_tables.py --check    # regenerate in memory and compare with tables/*.md (exit 1 on any difference)

Every table names the committed file(s) it was read from. A value that no committed record holds is printed as
"not recorded" (with the missing path when a whole input is absent); nothing is filled in from memory.
Needs numpy and scipy (evolved_rules/requirements.txt) only for the -s2 paired t intervals, Wilcoxon tests and the
24-map paired t-test.
"""
import argparse
import csv
import json
import math
import re
import statistics as st
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "tables"
FINAL = ROOT / "evolved_rules" / "final"
TD = ROOT / "docs" / "training"
ARCH = TD / "harare-adapted-gp-2026-12-02"
TRANSFER = TD / "transfer-contribution-2026-12-03"
EXT = TD / "gp8-external-test-2026-12-01"
DNDP = TD / "dndp-2026-12-01"
PUBLISHED = TD / "kdd-2023-table3-published.json"
# run records keep the commit they were played from; docs/commit-map.txt maps it to the published history
_CM = ROOT / "docs" / "commit-map.txt"
COMMIT_MAP = ({o: n for o, n in (l.split() for l in _CM.read_text(encoding="utf-8").splitlines()[1:] if l.strip())
               if n.strip("0")} if _CM.exists() else {})
MAPS = ["Epworth_Demo", "CapeTown1", "CapeTown2", "india"]
LABEL = {"Epworth_Demo": "Harare", "CapeTown1": "Cape Town A", "CapeTown2": "Cape Town B", "india": "Mumbai"}
KDD_KEY = {"Epworth_Demo": "Harare", "CapeTown1": "CapeTown1", "CapeTown2": "CapeTown2", "india": "Mumbai"}
NR = "not recorded"


def rel(p):
    return Path(p).relative_to(ROOT).as_posix()


def load(p):
    p = Path(p)
    if not p.exists():
        return None
    if p.suffix == ".jsonl":
        return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]
    if p.suffix == ".csv":
        with p.open(encoding="utf-8", newline="") as f:
            return list(csv.DictReader(f))
    return json.loads(p.read_text(encoding="utf-8"))


def missing(p):
    return f"{NR} (missing `{rel(p)}`)"


def f(x, d=1, sign=False):
    if x is None:
        return NR
    if isinstance(x, float) and math.isinf(x):
        return "inf"
    return f"{x:+.{d}f}" if sign else f"{x:.{d}f}"


def num(x, d=3):
    """Integers (counts, steps) without decimals, everything else with d decimals."""
    return f(x, 0) if isinstance(x, (int, float)) and not math.isinf(x) and float(x).is_integer() else f(x, d)


def ci(c, d=1):
    return f"[{c[0]:+.{d}f}, {c[1]:+.{d}f}]"


def p_(x):
    return f"{x:.2g}"


def table(header, rows):
    out = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    out += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return "\n".join(out)


def src(*paths):
    return "Source: " + ", ".join(f"`{rel(p)}`" for p in paths) + "."


# (a) in-game head-to-head --------------------------------------------------------------------------------------
def games(run):
    rows = load(FINAL / "runs" / run / "games.jsonl")
    return None if rows is None else {int(r["scenario_seed"]): float(r["trips"]) for r in rows}


def paired_rows(rec, names):
    rows = []
    for k, c in rec["comparisons"].items():
        a, b = (names[x.strip()] for x in k.split(" - "))
        rows.append([f"{a} − {b}", c["n"], f(c["mean_diff"], 1, True), ci(c["boot_ci"]), ci(c["t_ci"]),
                     p_(c["wilcoxon_p"]), f"{c['better']} / {c['worse']} / {c['ties']}"])
    return rows


def t_ingame():
    from scipy import stats
    names = {"gp": "GP (gp3_final)", "cma": "CMA-ES (cma_final)", "hand": "Hand rule", "separated": "Separated rule",
             "ppo_det": "PPO deterministic", "ppo_sampled": "PPO sampled"}
    hdr = ["Comparison (A − B)", "n", "Mean diff", "95% BCa CI", "95% paired-t CI", "Wilcoxon p (two-sided)",
           "A better / worse / tied"]
    doc = ["# In-game results (Los Angeles, simulator builds as stated)", ""]
    def commit(run):
        s = load(FINAL / "runs" / run / "summary.json")
        c = (s or {}).get("config", {}).get("commit")
        if not c:
            return f"code commit {NR}"
        pub = COMMIT_MAP.get(c)
        return f"GP-side code commit {c[:8]}, published as {pub[:8]}" if pub else f"GP-side code commit {c[:8]}"
    for title, path, note in [
        (f"GP vs PPO head-to-head, seeds 9000-9099 ({commit('h2h-gp')})", FINAL / "h2h_ppo_9000-9099.json",
         "One GP policy against one MaskablePPO checkpoint (`final/ppo/validation-best.zip`); the two were trained "
         "at unequal and partly unrecorded budgets, so this compares two policies, not two methods. PPO replays are "
         "not verified by its evaluator."),
        (f"One-time test, seeds 7000-7099 ({commit('test-gp')})", FINAL / "test_7000-7099.json",
         "Each policy played each map once.")]:
        rec = load(path)
        doc += [f"## {title}", ""]
        if rec is None:
            doc += [missing(path), ""]
            continue
        doc += [table(["Policy", "n", "Mean trips", "Median trips", "Replays verified"],
                      [[names[k], r["n"], f(r["mean"], 2), f(r["median"], 1),
                        r["verified"] if r["verified"] != "None/None" else NR] for k, r in rec["runs"].items()]), "",
                table(hdr, paired_rows(rec, names)), "", note + " " + src(path), ""]
    # -s2: the same four test policies rerun on simulator .7 (version 2026-11-08.7, replayed 2026-11-09)
    runs = {k: games(f"test-{k}-s2") for k in ("gp", "cma", "hand", "separated")}
    doc += [f"## Same test policies rerun on simulator .7 (version 2026-11-08.7, replayed 2026-11-09; -s2 runs, seeds 7000-7099, {commit('test-gp-s2')})", ""]
    if any(v is None for v in runs.values()):
        doc += [missing(FINAL / "runs"), ""]
    else:
        seeds = sorted(set.intersection(*(set(v) for v in runs.values())))
        doc += [table(["Policy", "n", "Mean trips", "Median trips"],
                      [[names[k], len(seeds), f(st.fmean(v[s] for s in seeds), 2), f(st.median(v[s] for s in seeds), 1)]
                       for k, v in runs.items()]), ""]
        rows = []
        for a, b in [("gp", "cma"), ("gp", "separated"), ("gp", "hand"), ("cma", "hand"), ("separated", "hand")]:
            d = [runs[a][s] - runs[b][s] for s in seeds]
            m, se = st.fmean(d), st.stdev(d) / math.sqrt(len(d))
            h = stats.t.ppf(0.975, len(d) - 1) * se
            rows.append([f"{names[a]} − {names[b]}", len(d), f(m, 1, True), ci((m - h, m + h)),
                         p_(float(stats.wilcoxon(d).pvalue)),
                         f"{sum(x > 0 for x in d)} / {sum(x < 0 for x in d)} / {sum(x == 0 for x in d)}"])
        doc += [table(["Comparison (A − B)", "n", "Mean diff", "95% paired-t CI", "Wilcoxon p (two-sided)",
                       "A better / worse / tied"], rows), "",
                "Computed here from the per-game rows; no committed comparison record exists for these runs. "
                "GP − separated changes sign between the two simulator builds. "
                + src(*(FINAL / "runs" / f"test-{k}-s2" / "games.jsonl" for k in runs)), ""]
    # gp-7 headline
    path = FINAL / "gp7" / "headline7.json"
    h = load(path)
    doc += ["## gp-7 preregistered headline (LA, test n as recorded)", ""]
    if h is None:
        doc += [missing(path), ""]
    else:
        t, sv, g = h["test"], h["secondary_vs_hand_test"], h["secondary"]["gp7_vs_cma7_validation"]
        doc += [table(["Comparison", "n", "Mean diff", "CI", "p", "Means"], [
            [f"{h['headline']} − L (test)", t["n"], f(t["mean"], 1, True), "BCa90 " + ci(t["bca90"]),
             f"one-sided t {p_(t['p'])}", f"{f(t['mean_c'], 1)} vs {f(t['mean_L'], 1)}"],
            [f"{h['headline']} − hand (test)", sv["n"], f(sv["mean"], 1, True), "BCa90 " + ci(sv["bca90"]),
             f"Holm {p_(h['secondary']['holm']['headline_vs_hand'])}", f"hand {f(sv['mean_hand'], 1)}"],
            ["gp7_final − cma7_final (validation)", g["n"], f(g["mean"], 1, True), "BCa95 " + ci(g["bca95"]),
             f"two-sided t {p_(g['p'])}", g["note"]]]), "", f"Decision: {h['reason']}. " + src(path), ""]
    return doc


# (b) cities ------------------------------------------------------------------------------------------------------
def local24():
    """Paired t-test over the 24 maps of the fresh check, from its per-game rows (local.jsonl)."""
    path = EXT / "local.jsonl"
    if not path.exists():
        return None
    from scipy import stats
    rows = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]
    by = {}
    for r in rows:
        by.setdefault((r["city"], r["seed"]), {})[r["policy"]] = r["trips"]
    d = [v["GP8"] - v["B7"] for v in by.values()]
    t = stats.ttest_1samp(d, 0)
    c = t.confidence_interval(0.95)
    return dict(n=len(d), mean=st.fmean(d), lo=float(c.low), hi=float(c.high), p=float(t.pvalue),
                longest=max(float(r["seconds"]) for r in rows))


def local24_note():
    t = local24()
    if t is None:
        return "The per-game rows (local.jsonl) are missing, so no paired t-test is shown."
    return (f"A paired t-test over the {t['n']} maps gives {f(t['mean'], 1, True)}, 95% CI "
            f"[{f(t['lo'], 1, True)}, {f(t['hi'], 1, True)}], two-sided p = {p_(t['p'])}; it treats the maps as "
            f"independent although they share six seed IDs. The longest game lasted {t['longest']:,.1f} simulated s, "
            "far below the 86,400 s watchdog, which therefore never bound.")


def local24_short():
    lo = (load(EXT / "summary.json") or {}).get("local")
    t = local24()
    if lo is None or t is None:
        return NR
    return (f"{f(lo['paired_mean'], 1, True)} trips, seed-block bootstrap interval {ci(lo['seed_block_interval'])}, "
            f"paired t-test 95% CI [{f(t['lo'], 1, True)}, {f(t['hi'], 1, True)}], p = {p_(t['p'])}")


def t_cities():
    path = FINAL / "gp8" / "headline8.json"
    h = load(path)
    doc = ["# Four-city C* vs LA-only B7 (gp-8 preregistered headline, simulator 2026-11-21.f35, keyed randomness)", ""]
    if h is None:
        return doc + [missing(path)]
    hd, ds = h["headline"], h["describe"]
    rows = [["All four cities (headline)", hd["n"], f(ds["test"]["C*"]["mean"], 1), f(ds["test"]["B7"]["mean"], 1),
             f(hd["mean"], 1, True), "BCa90 " + ci(hd["bca90"]), f"one-sided t {p_(hd['p'])}", "–"]]
    for k, s in h["secondaries"].items():
        name = k.split(":")[0]
        d = ds.get(name, {})
        a, b = (("C*", "B7") if "B7" in k else ("C*", "C* off"))
        rows.append([name + ("" if "B7" in k else " (C* − C* with tools off)"), s["n"],
                     f(d.get(a, {}).get("mean"), 1) if d else NR, f(d.get(b, {}).get("mean"), 1) if d else NR,
                     f(s["mean"], 3 if abs(s["mean"]) < 1 else 1, True), NR, f"two-sided t {p_(s['p'])}", p_(s["p_holm"])])
    return doc + [table(["Panel", "n", "C* mean", "B7 (or off) mean", "Mean diff", "CI", "p", "Holm p"], rows), "",
                  f"Decision recorded: {hd['decision']}. Per-city intervals are not in the record. The four-city gain did not "
                  "replicate on the fresh 24-map check (robustness.md): " + local24_short() + ". That check is small (n = 24 maps in 6 seed blocks) "
                  "and ran on a different runtime revision; its own README calls it insufficient to overturn this test. "
                  + src(path, EXT / "summary.json", EXT / "local.jsonl")]


# (c) KDD -------------------------------------------------------------------------------------------------------
def traj(path):
    r = load(path)
    if r is None:
        return None
    ad = math.inf if r["ad"] is None else float(r["ad"])
    fa = math.inf if r["first_access"] is None else float(r["first_access"])
    return dict(fa=fa, ad=ad, cost=float(r["cost"]),
                unserved=float(sum(a["inaccessible"] for a in r["actions"])) if "actions" in r else None)


def archive_mean(method, layout, seeds):
    runs = [traj(ARCH / "measurements" / f"{method}-{layout}-{s}.json") for s in seeds]
    if any(r is None for r in runs):
        return None
    return {k: st.fmean(r[k] for r in runs) for k in ("fa", "ad", "cost")}


GP82_KDD = TD / "gp82-kdd-2026-12-04" / "measurements"
GP82_NAME = "gp82-gen7"


def gp82_route(L, tie="first"):
    return traj(GP82_KDD / f"route-{GP82_NAME}-{tie}-{KDD_KEY[L]}.json")


def t_kdd():
    fin_p = PUBLISHED
    fin = load(fin_p)
    summ_p = TRANSFER / "measurements" / "summary.json"
    summ = load(summ_p)
    doc = ["# KDD 2023 settlement road planning: archived single configuration, four official maps", "",
           "NR = segments built until every parcel has access (first access), AD = final mean travel distance, "
           "SC = final total road cost; lower is better. Local rows are this project's runs (HS-MC and GNN: mean "
           "of seeds 0-2; the local GNN's training budget is in the archive's training-budget.json). Published rows are KDD 2023 "
           "Table 3 (rounded as published). Ours = GP-MO, our multi-objective GP planner (gp8.2 run 1, generation 7): it starts from C* and was tuned further "
           "in the game with objective82 (average distance 0.35, cost 0.25, roads 0.20, trips 0.20, trips at least 0.85 of "
           "C*'s). We ran two gp8.2 models on these maps, run 1 generation 7 and run1d generation 27, each once per map through "
           "the same route adapter, unchanged. Generation 7 is reported as the headline and generation 27 alongside it (results.md); "
           "that choice was made after both results were known.", ""]
    methods = [("**GP-MO (ours)** through the route adapter", gp82_route),
               ("GP-MO (ours), ties broken last (robustness check)", lambda L: gp82_route(L, "last")),
               ("C* (trips-only, before GP-MO) through the route adapter", lambda L: archive_mean("cstar", L, [0])),
               ("C*, ties broken last (preregistered descriptive tie test)", lambda L: traj(TRANSFER / "measurements" / f"tie-last-cstar-{L}.json")),
               ("Cheapest legal segment (control)", lambda L: archive_mean("greedy", L, [0])),
               ("HS-MC, local reconstruction", lambda L: archive_mean("hs", L, [0, 1, 2])),
               ("DRL-GNN, local reproduction (reduced budget, see training-budget.json)", lambda L: archive_mean("gnn", L, [0, 1, 2]))]
    if fin is not None:
        for key, name in (("published_hsmc", "HS-MC, published"), ("published_gnn", "DRL-GNN, published")):
            methods.append((name, lambda L, key=key: dict(zip(("fa", "ad", "cost"), map(float, fin[key][L])))))
    rows = []
    for L in MAPS:
        for name, fn in methods:
            v = fn(L)
            d = 2 if name.endswith("published") else 3
            rows.append([LABEL[L], name] + ([NR] * 3 if v is None else
                                            [num(v["fa"], 2), f(v["ad"], d), f(v["cost"], 2)]))
    doc += [table(["Map", "Method", "NR", "AD", "SC"], rows), "",
            src(ARCH / "measurements", TRANSFER / "measurements", fin_p) + " Published rows: `published_hsmc` and "
            "`published_gnn` in the published-values record.", ""]
    # tallies
    if fin is not None:
        cs = {L: archive_mean("cstar", L, [0]) for L in MAPS}
        g8 = {L: gp82_route(L) for L in MAPS}

        def tally(ours, pub):
            w = t = l = 0
            for L in MAPS:
                for i, k in enumerate(("fa", "ad", "cost")):
                    a = ours[L][k] if k == "fa" else round(ours[L][k], 2)
                    b = float(pub[L][i])
                    w, t, l = w + (a < b), t + (a == b), l + (a > b)
            return f"{w} / {t} / {l}"
        doc += ["## Tallies", "",
                "Rule: our value rounded to the published precision (NR as an integer, AD and SC to 2 decimals) "
                "against the published value; lower wins, equal ties. 12 comparisons = 3 metrics x 4 maps.", "",
                table(["Comparison", "wins / ties / losses (12)"], [
                    ["GP-MO (ours) vs published HS-MC", tally(g8, fin["published_hsmc"])],
                    ["GP-MO (ours) vs published DRL-GNN", tally(g8, fin["published_gnn"])],
                    ["C* (before GP-MO) vs published HS-MC", tally(cs, fin["published_hsmc"])],
                    ["C* (before GP-MO) vs published DRL-GNN", tally(cs, fin["published_gnn"])]]), ""]
    # parcel waiting
    def waiting(method, L, seeds):
        runs = [traj(ARCH / "measurements" / f"{method}-{L}-{s}.json") for s in seeds]
        return None if any(r is None or r["unserved"] is None for r in runs) else st.fmean(r["unserved"] for r in runs)
    wm = [("C* through the route adapter", "cstar", [0]), ("HS-MC, local reconstruction", "hs", [0, 1, 2]),
          ("DRL-GNN, local reproduction", "gnn", [0, 1, 2]), ("Cheapest legal segment (control)", "greedy", [0])]
    rows = [[name] + [NR if (v := waiting(m, L, sd)) is None else num(v, 1) for L in MAPS] for name, m, sd in wm]
    rows.insert(0, ["GP-MO (ours) through the route adapter"] +
                [NR if (v := gp82_route(L)) is None or v["unserved"] is None else num(v["unserved"], 1) for L in MAPS])
    doc += ["## Parcel waiting: parcels without road access, summed over builds (unserved_area)", "",
            "Lower means parcels wait fewer builds for access. Each archived build records how many parcels still "
            "lack access; the sum over a plan's builds is the area under the parcels-waiting curve. Local HS-MC and "
            "GNN: mean of seeds 0-2. The published Table 3 has no such column.", "",
            table(["Method"] + [LABEL[L] for L in MAPS], rows), "", src(ARCH / "measurements", GP82_KDD), ""]
    # null percentiles
    doc += ["## Random-formula nulls (H3): C*'s percentile per map and metric", "",
            "The preregistered H3 test was fixed for C* before GP-MO existed, so these percentiles are C*'s only.", ""]
    if summ is None:
        return doc + [missing(summ_p)]
    rows = []
    for m in ("final_ad", "first_access", "unserved_area", "cost"):
        for L in MAPS:
            g, pm = summ["null"][m][L]["gauss"], summ["null"][m][L]["perm"]
            rows.append([m, LABEL[L], num(g["cstar"]), f(g["percentile"], 3), f(pm["percentile"], 3),
                         f"{num(g['median'])} [{num(g['p05'])}, {num(g['p95'])}]",
                         f"{num(pm['median'])} [{num(pm['p05'])}, {num(pm['p95'])}]"])
    return doc + [table(["Metric", "Map", "C*", "Percentile, Gaussian null", "Percentile, permutation null",
                         "Gaussian null median [5%, 95%]", "Permutation null median [5%, 95%]"], rows), "",
                  f"{summ['protocol_draws']} draws per null and map. " + src(summ_p)]


# (d) H3 verdicts -------------------------------------------------------------------------------------------------
def t_h3():
    summ_p, prot_p = TRANSFER / "measurements" / "summary.json", TRANSFER / "protocol.json"
    summ, prot = load(summ_p), load(prot_p)
    doc = ["# H3 (claim C3): does game training add signal beyond the route adapter? Preregistered verdicts", ""]
    if summ is None or prot is None:
        return doc + [missing(summ_p if summ is None else prot_p)]
    rows = [[m, ", ".join(LABEL[L] for L in v["maps_passing"]) or "none", f"{len(v['maps_passing'])} / 4",
             "supported" if v["supported"] else "**NOT supported**"] for m, v in summ["verdicts"].items()]
    doc += [f"Rule (fixed in `protocol.json` before any null run): {prot['decision_rule']}", "",
            table(["Metric", "Maps passing", "Count", "Verdict"], rows), ""]
    rows = [[LABEL[L], f(summ["null"]["beats_hsmc_final_ad"][L]["gauss"], 3), f(summ["null"]["beats_hsmc_final_ad"][L]["perm"], 3)]
            for L in MAPS]
    doc += ["## Share of null draws whose final AD beats local HS-MC", "",
            table(["Map", "Gaussian null", "Permutation null"], rows), ""]
    rows, pooled = [], None
    perm = {}
    for L in MAPS:
        fp = TRANSFER / "measurements" / "null" / f"perm-{L}.jsonl"
        if fp.exists():
            for x in fp.read_text(encoding="utf-8").splitlines():
                if x.strip():
                    r = json.loads(x)
                    perm.setdefault(r["i"], {})[L] = r["final_ad"]
    cs = {L: summ["null"]["final_ad"][L]["perm"]["cstar"] for L in MAPS}
    for L in MAPS:
        pc = summ["null"]["final_ad"][L]["perm"]["percentile"]
        rows.append([LABEL[L], f(pc, 3), f(1 - pc, 3)])
    if perm and all(len(v) == 4 and all(a is not None for a in v.values()) for v in perm.values()):
        k = sum(sum(math.log(v[L] / cs[L]) for L in MAPS) <= 0 for v in perm.values())
        pooled = f"{k} of {len(perm)} draws ({f(k / len(perm), 3)})"
    doc += ["## Final AD under the permutation null: share of draws at least as good as C*", "",
            table(["Map", "C* percentile (recorded)", "1 - percentile"], rows), "",
            "Exploratory, computed after the verdicts. The preregistered rule used the percentiles only. Pooled over the "
            "four maps: permutation draw i uses the same weights on every map, so per-map values are dependent and are "
            "not combined by Fisher's or Stouffer's method. Instead each draw's final AD is compared with C*'s by the sum "
            "over maps of log(draw AD / C* AD); draws with a sum <= 0 are at least as good as C*: "
            + (pooled or NR) + ". " + src(TRANSFER / "measurements" / "null"), ""]
    rows = []
    for meth, per in summ["tie_test"].items():
        for L in MAPS:
            a, b = per[L]["first"], per[L]["last"]
            rows.append([meth, LABEL[L]] + [f"{num(a[k])} → {num(b[k])}" for k in ("final_ad", "first_access", "unserved_area", "cost")])
    return doc + ["## Tie-rule test (descriptive): first-tied route → last-tied route", "",
                  table(["Rule", "Map", "final_ad", "first_access", "unserved_area", "cost"], rows), "",
                  "Recheck offline: `python docs/training/transfer-contribution-2026-12-03/verdicts.py`. " + src(summ_p, prot_p)]


# (e) robustness, external tasks ----------------------------------------------------------------------------------
def wtl(a, b, tol=0.0):
    w = sum(x < y - tol for x, y in zip(a, b))
    l = sum(x > y + tol for x, y in zip(a, b))
    return f"{w} / {len(a) - w - l} / {l}"


def t_robust():
    doc = ["# Robustness, external tasks and rival explanations", ""]
    fin = load(PUBLISHED)
    gnn = fin["published_gnn"] if fin else None
    # per-segment interfaces
    kg = TD / "kdd-gp8-harare"
    kfiles = {"Epworth_Demo": kg / "result.json", "CapeTown1": kg / "CapeTown1-result.json",
              "CapeTown2": kg / "CapeTown2-result.json", "india": kg / "india-result.json"}
    parcels = load(EXT / "parcels.json")
    rows = []
    for L in MAPS:
        k = load(kfiles[L])
        p = next((r for r in parcels or [] if r["layout"] == L and r["method"] == "GP8"), None)
        g = gnn[L] if gnn else None
        rows.append([LABEL[L],
                     " / ".join([str(k["metrics"]["NR"]), f(k["metrics"]["AD"], 3), f(k["metrics"]["SC"], 2)]) if k else missing(kfiles[L]),
                     " / ".join([str(p["segments"]), f(p["final_distance"], 2), f(p["final_cost"], 2)]) if p else NR,
                     " / ".join([str(int(g[0])), f(g[1], 2), f(g[2], 2)]) if g else NR])
    doc += ["## C* through two independent per-segment interfaces (NR / AD / SC)", "",
            table(["Map", "kdd_gp8 harness", "parcel_eval (50% budget stop)", "DRL-GNN, published"], rows), "",
            "The two interfaces use different features and candidate segments, so their numbers differ. "
            + src(*kfiles.values(), EXT / "parcels.json"), ""]
    # DNDP 25% budget
    rows = []
    ccc, rest, lb, ex, dev = (load(DNDP / n) for n in ("construction-cost-comparison.csv", "rest-results.csv",
                                                        "leblanc-rest.jsonl", "exhaustive-designs.csv", "development-target.jsonl"))
    ids = f"IDs {min(int(r['instance']) for r in rest)}-{max(int(r['instance']) for r in rest)}" if rest else NR
    if ccc:
        hit = sum(float(r["gp8_travel"]) <= float(r["min_travel"]) * (1 + 1e-9) for r in ccc)
        rows.append(["GP8 plans matching the exhaustive minimum travel time", f"{hit} / {len(ccc)}", "construction-cost-comparison.csv"])
    if lb and ex:
        best = {}
        for r in ex:
            if float(r["cost"]) <= float(r["budget"]):
                i = int(r["instance"])
                best[i] = min(best.get(i, math.inf), float(r["travel_time"]))
        lbt = {int(r["instance"]): float(r["verified_travel_time"]) for r in lb}
        for r in dev or []:
            if r["policy"] == "leblanc":
                lbt.setdefault(int(r["instance"]), float(r["travel_time"]))
        hit = sum(abs(t - best[i]) <= 1e-6 * best[i] for i, t in lbt.items())
        rows.append([f"LeBlanc plans matching the exhaustive minimum (IDs {min(lbt)}-{max(lbt)})", f"{hit} / {len(lbt)}",
                     "leblanc-rest.jsonl, development-target.jsonl (leblanc rows), exhaustive-designs.csv"])
    if rest:
        rows += [[f"Median GP8 travel time above LeBlanc, {ids} (%)", f(st.median(float(r["gp8_above_leblanc_pct"]) for r in rest), 2, True), "rest-results.csv"],
                 [f"Median GP8 travel time above greedy, {ids} (%)", f(st.median(float(r["gp8_above_greedy_pct"]) for r in rest), 2, True), "rest-results.csv"],
                 [f"Median runtime ratio greedy / GP8, {ids} (x)", f(st.median(float(r["speed_ratio"]) for r in rest), 2), "rest-results.csv"]]
    doc += [f"## Sioux Falls DNDP, 10-project instances, 25% budget (held out: {ids})", "",
            table(["Quantity", "Value", "File in `docs/training/dndp-2026-12-01/`"], rows or [[missing(DNDP), "", ""]]), ""]
    rp = load(DNDP / "ranking-pairs.csv")
    rows = []
    for n in sorted({r["projects"] for r in rp or []}, key=int):
        rr = [r for r in rp if r["projects"] == n]
        for c in ("cheapest", "demand_per_cost"):
            rows.append([f"{n}-project", c, len(rr), wtl([float(r["gp8"]) for r in rr], [float(r[c]) for r in rr], 1e-4),
                         f(0.0 - st.median(float(r[c + "_improvement_pct"]) for r in rr) + 0.0, 2, True)])
    doc += ["## DNDP ranking ablation (GP8 ranking vs two control rankings, same budget rule)", "",
            table(["Instances", "Control ranking", "n", "GP8 wins / ties / losses (travel time, tol 1e-4)",
                   "Median GP8 travel time above control (%)"], rows or [[missing(DNDP / "ranking-pairs.csv")] + [""] * 4]), "",
            "Positive = GP8 worse. " + src(DNDP / "ranking-pairs.csv"), ""]
    tr = load(EXT / "traffic.json")
    if tr:
        by = {m: {r["instance"]: r for r in tr if r["method"] == m} for m in ("GP8", "cheapest", "unchanged")}
        ids = sorted(by["GP8"])
        g, c = [by["GP8"][i]["tstt"] for i in ids], [by["cheapest"][i]["tstt"] for i in ids]
        gap = st.fmean(100 * (by["GP8"][i]["tstt"] / by["GP8"][i]["paper_tap"] - 1) for i in ids)
        rows = [["Mean total travel time: GP8 / cheapest-first / unchanged network",
                 " / ".join(f(st.fmean(by[m][i]["tstt"] for i in ids), 2) for m in ("GP8", "cheapest", "unchanged"))],
                ["GP8 vs cheapest-first, wins / ties / losses (4-decimal tolerance)", wtl([round(x, 4) for x in g], [round(x, 4) for x in c])],
                ["GP8 mean gap above the paper's NLP value for its design (%)", f(gap, 2, True)]]
        doc += ["## Sioux Falls DNDP at 50% budget (separate study: different budget, adapter and scoring)", "",
                table(["Quantity", "Value"], rows), "", src(EXT / "traffic.json"), ""]
    cases = load(TD / "sioux-falls-frozen-gp-2026-12-02" / "cases.json")
    if cases:
        rows = [[c["name"], c["budget"], f(c["methods"]["diagnostic"]["gap_pct"], 3), f(c["methods"]["congestion"]["gap_pct"], 3)]
                for c in cases]
        doc += ["## Sioux Falls lane widening (frozen C* diagnostic vs widen-most-congested rule)", "",
                table(["Case", "Lanes", "C* diagnostic gap to exact minimum (%)", "Congestion rule gap (%)"], rows), "",
                src(TD / "sioux-falls-frozen-gp-2026-12-02" / "cases.json"), ""]
    rows = []
    for name, fn in (("PACE 2018 Track 1", "steiner.json"), ("SteinLib B and C", "steinlib.json")):
        d = load(EXT / fn)
        if d is None:
            rows.append([name, missing(EXT / fn), "", "", ""])
            continue
        gp = [(r["GP8"] - r["optimum"]) / r["optimum"] * 100 for r in d]
        gr = [(r["greedy"] - r["optimum"]) / r["optimum"] * 100 for r in d]
        rows.append([name, len(d), f"{sum(r['GP8'] == r['optimum'] for r in d)} / {sum(r['greedy'] == r['optimum'] for r in d)}",
                     f"{f(st.fmean(gp), 2)} / {f(st.fmean(gr), 2)}", wtl([r["GP8"] for r in d], [r["greedy"] for r in d])])
    on = load(EXT / "online.json")
    if on:
        rows.append(["Online Steiner, graph 0", f"{len(on)} sequences", NR, NR,
                     f"identical total cost on {sum(r['gp8'] == r['greedy'] for r in on)} / {len(on)}"])
    doc += ["## Steiner-tree construction (GP8 route priority vs nearest-terminal greedy)", "",
            table(["Benchmark", "Instances", "Optima hit GP8 / greedy", "Mean excess over optimum % GP8 / greedy",
                   "GP8 wins / ties / losses"], rows), "", src(EXT / "steiner.json", EXT / "steinlib.json", EXT / "online.json"), ""]
    s = load(EXT / "summary.json")
    if s:
        rows = [[k, f(v["mean"], 2), f(v["median"], 1), v["survived"]] for k, v in s["synthetic"].items()]
        doc += ["## External S18-H synthetic Mini Motorways suite", "",
                table(["Entrant", "Mean deliveries", "Median", "Episodes surviving to decision 600"], rows), "",
                "GP8 here is C*'s route priority and build threshold inside B+'s executor. " + src(EXT / "summary.json"), ""]
        lo = s["local"]
        doc += ["## Fresh 24-map check in our simulator: full GP8 (C*) vs B7", "",
                table(["n", "C* mean", "B7 mean", "Paired mean", "Seed-block 95% interval", "C* wins / ties / losses",
                       "City mean differences"],
                      [[lo["n"], f(lo["gp8"], 2), f(lo["b7"], 2), f(lo["paired_mean"], 1, True), ci(lo["seed_block_interval"]),
                        f"{lo['wins']} / {lo['ties']} / {lo['losses']}",
                        ", ".join(f"{k} {f(v, 1, True)}" for k, v in sorted(lo["city_mean_differences"].items()))]]), "",
                "The four-city gain of the 800-map gp-8 headline (cities.md) did not replicate here. The seed-block "
                "bootstrap interval (whole seed IDs resampled, as in summarize.py) includes 0. " + local24_note() +
                " The check is small (n = 24 maps in 6 seed blocks) and ran on a different runtime revision; the study's "
                "own README calls it insufficient to overturn the larger test. "
                + src(EXT / "summary.json", EXT / "local.jsonl")]
    return doc


# (f) StrokeQ -----------------------------------------------------------------------------------------------------
def t_strokeq():
    path = ROOT / "strokeq" / "SUMMARY-plan2.md"
    doc = ["# StrokeQ (planner-free stroke-map student): results as recorded", ""]
    if not path.exists():
        return doc + [missing(path)]
    text = path.read_text(encoding="utf-8").splitlines()
    for heading in ("## Results", "## Exploratory follow-ups"):
        i = next((k for k, x in enumerate(text) if x.startswith(heading)), None)
        if i is None:
            doc += [f"{heading[3:]}: {NR}", ""]
            continue
        rows = []
        for x in text[i + 1:]:
            if x.startswith("## "):
                break
            if x.startswith("|"):
                rows.append(x)
            elif rows:
                break
        doc += [f"## {text[i][3:]}", ""] + rows + [""]
    return doc + ["StrokeQ keeps no machine-readable result file on main; these rows are copied verbatim from the "
                  "results tables of the kept summary. The single-seed FINAL gain did not replicate in the "
                  "preregistered seed-averaged test. " + src(path)]


# (g) gp8.2 exploratory -------------------------------------------------------------------------------------------
def t_gp82():
    base = FINAL / "gp82"
    doc = ["# gp8.2 (exploratory; objective82 ratios against C* on the training objective)", ""]
    if not base.exists():
        return doc + [missing(base)]
    recs = {}
    for d in sorted(base.iterdir()):
        if (d / "generations.jsonl").exists():
            run = d.name.split("-gen")[0]
            for r in load(d / "generations.jsonl"):
                recs.setdefault(run, {})[r["gen"]] = r
    rows = []
    for d in sorted((x for x in base.iterdir() if x.is_dir() and "-gen" in x.name),
                    key=lambda x: (x.name.split("-gen")[0], int(x.name.split("-gen")[1]))):
        run, gen = d.name.split("-gen")[0], int(d.name.split("-gen")[1])
        own = recs.get(run, {}).get(gen)
        if own is None:
            rows.append([d.name] + [NR] * 8)
            continue
        h = own["trend_monitor"]["hash"] if (d / "mean_policy_scored.txt").exists() else own["final_mean_hash"]
        r = next((x for x in recs[run].values() if x["trend_monitor"]["hash"] == h), None)
        if r is None:
            rows.append([d.name, h, f"{NR} (its scoring generation is not in the committed generations.jsonl)"] + [NR] * 6)
            continue
        o, tm = r["objective"], r["objective"]["trend_monitor"]
        rows.append([d.name, h, r["gen"], f(tm["objective"], 4), " / ".join(f(tm[k], 3) for k in ("r_ad", "r_cost", "r_roads", "r_trips")),
                     f(o["population_average"], 4), f(o["population_best"], 4), f"{o['feasible']} / {o['completed']}", r["ledger"]])
    doc += [table(["Saved model", "Policy hash", "Scored in gen", "Mean-policy objective", "Ratios ad / cost / roads / trips",
                   "Population average", "Population best", "Feasible / completed", "Ledger (games charged so far)"], rows), "",
            "Ratios > 1 favour the model over C* (trips floor 0.85). Training-objective scores on "
            f"{'/'.join(str(n) for n in sorted({len(x['seeds']) for r in recs.values() for x in r.values()}))} seeds per generation, not a "
            "held-out test. " + src(base), ""]
    kd = TD / "gp82-kdd-2026-12-04" / "measurements"
    rows = []
    for L in MAPS:
        k = KDD_KEY[L]
        cells = []
        for name in (f"kdd_gp8-cstar-{k}.json", f"kdd_gp8-{GP82_NAME}-{k}.json", f"kdd_gp8-gp82-run1d-gen27-{k}.json",
                     f"route-cstar-first-{k}.json", f"route-{GP82_NAME}-first-{k}.json", f"route-gp82-run1d-gen27-first-{k}.json"):
            r = load(kd / name)
            if r is None:
                cells.append(NR)
            elif "metrics" in r:
                cells.append(f"{r['metrics']['NR']} / {f(r['metrics']['AD'], 3)} / {f(r['metrics']['SC'], 2)}")
            else:
                cells.append(f"{r['first_access']} / {f(r['ad'], 3)} / {f(r['cost'], 2)}")
        rows.append([LABEL[L]] + cells)
    return doc + ["## GP-MO and other gp8.2 models on the KDD maps (NR / AD / SC)", "",
                  table(["Map", "C*, kdd_gp8", "GP-MO (gp8.2 run1 gen 7), kdd_gp8", "gp8.2 run1d gen 27, kdd_gp8", "C*, route adapter",
                         "GP-MO (gp8.2 run1 gen 7), route adapter", "gp8.2 run1d gen 27, route adapter"], rows), "",
                  src(kd)]


# extras: simulator fidelity ------------------------------------------------------------------------------------
def bench(path):
    if not path.exists():
        return None
    s = [float(x) for x in re.findall(r"score=([0-9.]+)", path.read_text(encoding="utf-8"))]
    return (st.fmean(s), len(s)) if s else None


def t_sim():
    fa = TD / "fidelity-aya-2026-11-10" / "measurements"
    lg = TD / "la-game2-reconstruction-2026-11-12" / "measurements"
    real835 = re.search(r"real (\d+) @", (fa / "bench-f31-replay-v21d-p21e.txt").read_text(encoding="utf-8")) \
        if (fa / "bench-f31-replay-v21d-p21e.txt").exists() else None
    tl = load(lg / "score_timeline_g2.csv")
    real601 = float(tl[-1]["score"]) if tl else None
    rows = []
    for rec, real, files in (("Development recording (replay v21d, 60 phase sets)", float(real835.group(1)) if real835 else None,
                              [("f31", fa / "bench-f31-replay-v21d-p21e.txt"), ("f34", fa / "bench-f34-replay-v21d-p21e.txt")]),
                             ("Second recording, fitted replay (60 phase sets fitted to this game)", real601,
                              [("f31", lg / "bench3-g4-f31.txt"), ("f34", lg / "bench3-g4-f34.txt"), ("f34, 0.1 s step", lg / "bench3-g4-f34-t01.txt")])):
        for build, p in files:
            b = bench(p)
            rows.append([rec, f(real, 0), build, f(b[0], 1) if b else missing(p), b[1] if b else NR,
                         f(100 * (b[0] / real - 1), 1, True) if b and real else NR])
    return ["# Simulator fidelity against the two recorded LA games", "",
            table(["Recording", "Real score", "Build", "Mean simulated score", "Runs", "Difference (%)"], rows), "",
            "The second recording's phase sets were fitted to that same game's score curve, so its agreement is "
            "in-sample. " + src(fa, lg)]


TABLES = {
    "ingame.md": t_ingame, "cities.md": t_cities, "kdd.md": t_kdd, "h3.md": t_h3, "robustness.md": t_robust,
    "strokeq.md": t_strokeq, "gp82.md": t_gp82, "simulator.md": t_sim,
}
HEADER = "<!-- Generated by tools/make_tables.py from committed records. Do not edit by hand. -->\n\n"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true", help="compare with tables/*.md instead of writing")
    a = ap.parse_args()
    bad = 0
    for name, fn in TABLES.items():
        text = HEADER + "\n".join(fn()).rstrip() + "\n"
        path = OUT / name
        if a.check:
            old = path.read_text(encoding="utf-8").replace("\r\n", "\n") if path.exists() else None
            ok = old == text
            bad += not ok
            print(f"{'match  ' if ok else 'DIFFERS'} tables/{name}" + ("" if old is not None else " (missing)"))
        else:
            OUT.mkdir(exist_ok=True)
            with path.open("w", encoding="utf-8", newline="\n") as fh:
                fh.write(text)
            print(f"wrote tables/{name} ({text.count(NR)} '{NR}' cells)")
    if a.check:
        print("all tables match" if not bad else f"{bad} table(s) differ")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
