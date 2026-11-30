"""Paired validation analysis for the night pilot (D5). Usage: val_analyze.py BLOCK [BLOCK...] where each BLOCK is
POOL_DIR:M5_TWIN_DIR:STATIC_DIR (games.jsonl in each). Prints arm means vs C* and switch vs static, overall and per city."""
import json, sys, math, statistics as st
from pathlib import Path

def rows(d):
    out = {}
    p = Path(d) / "games.jsonl"
    if not p.exists():
        return out
    for l in open(p):
        r = json.loads(l)
        if r.get("error") or r.get("prefix_mismatch") or r.get("mismatch"):
            continue
        out[(r["city"], r["seed"])] = r["trips"]
    return out

def summ(name, diffs):
    if len(diffs) < 2:
        print(f"{name}: n={len(diffs)}"); return
    m, se = st.mean(diffs), st.stdev(diffs) / math.sqrt(len(diffs))
    t = m / se if se else float("nan")
    p1 = 0.5 * math.erfc(t / math.sqrt(2))  # one-sided, normal approx
    print(f"{name}: n={len(diffs)} mean={m:+.1f} SE={se:.1f} t={t:.2f} p1~{p1:.3f}")

base, sw, sta = {}, {}, {}
for blk in sys.argv[1:]:
    a, b, c = blk.split(":")
    base.update(rows(a)); sw.update(rows(b)); sta.update(rows(c))
for label, pick in (("all", lambda k: True), ("LA+Tokyo", lambda k: k[0] in ("LosAngeles", "Tokyo")),
                    *[(c, (lambda c: lambda k: k[0] == c)(c)) for c in ("LosAngeles", "Tokyo", "DarEsSalaam", "Beijing")]):
    print(f"--- {label}")
    summ(" switch@5 - C*", [sw[k] - base[k] for k in sw if k in base and pick(k)])
    summ(" static   - C*", [sta[k] - base[k] for k in sta if k in base and pick(k)])
    summ(" switch@5 - static", [sw[k] - sta[k] for k in sw if k in sta and pick(k)])
