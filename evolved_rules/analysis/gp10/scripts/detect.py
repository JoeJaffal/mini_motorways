"""Oracle detectability of an edit at minute M with the null false-alarm rate measured, not assumed.
usage: detect.py M EDIT_TWINS.jsonl [...] --pools POOL/games.jsonl [...] --series SERIES/games.jsonl [...] --nulls NULLTWINS.jsonl [...]
d(w) = twin trips gained in (M, M+w] minus the base game's (policy-free replay series). Threshold per w: the largest
c with null false alarms (d < c) <= 10%. Reports detection among all edit twins and among those that lost >= 50."""
import json, sys
M = int(sys.argv[1]); groups = {"edit": [], "--pools": [], "--series": [], "--nulls": []}; cur = "edit"
for a in sys.argv[2:]:
    if a in groups: cur = a
    else: groups[cur].append(a)
def rows(fs):
    for f in fs:
        for l in open(f):
            r = json.loads(l)
            if not r.get("error") and not r.get("prefix_mismatch"): yield r
base = {(r["city"], r["seed"]): r for r in rows(groups["--pools"])}
ser = {(r["city"], r["seed"]): r["series"] for r in rows(groups["--series"])}
def d(r, w):
    s, b = r.get("series", {}), ser.get((r["city"], r["seed"]))
    if b is None or str(M + w) not in s or str(M + w) not in b or str(M) not in s or str(M) not in b: return None
    return (s[str(M + w)] - s[str(M)]) - (b[str(M + w)] - b[str(M)])
nul = [r for r in rows(groups["--nulls"]) if r.get("variant") == "null1" and r.get("minute") == M and not r.get("skipped")
       and r["chain"] != base[(r["city"], r["seed"])]["chain"]]
edi = [r for r in rows(groups["edit"]) if r.get("minute") == M and r.get("variant") == "edit"]
print(f"minute {M}: {len(nul)} changed null twins, {len(edi)} edit twins; edit mean final {sum(r['trips']-base[(r['city'],r['seed'])]['trips'] for r in edi)/len(edi):+.1f}")
W = (2, 5, 10); c = {}
for w in W:
    v = sorted(x for x in (d(r, w) for r in nul) if x is not None)
    cands = sorted(set(v)) + [max(v) + 1]
    c[w] = max(t for t in cands if sum(x < t for x in v) <= 0.10 * len(v))
    fa = sum(x < c[w] for x in v) / len(v)
    de = [x for x in (d(r, w) for r in edi) if x is not None]
    harm = [d(r, w) for r in edi if r["trips"] - base[(r["city"], r["seed"])]["trips"] <= -50 and d(r, w) is not None]
    print(f"  w={w:2d} min: threshold d < {c[w]}, null false alarms {fa:.0%}, detected {sum(x < c[w] for x in de)/len(de):.0%} of all edits, "
          f"{sum(x < c[w] for x in harm)/max(1,len(harm)):.0%} of {len(harm)} harmful (>=50 lost)")
