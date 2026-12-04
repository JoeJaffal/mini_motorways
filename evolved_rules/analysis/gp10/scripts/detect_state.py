"""Oracle detectability of a minute-M edit from game-state signals (overflow / congestion), false alarms measured.
usage: detect_state.py M --edit T.jsonl.. --edit-base POOL.jsonl.. --edit-series SER.jsonl..
                         --null T.jsonl.. --null-base POOL.jsonl.. --null-series SER.jsonl..
For signal f and window w: d = twin.state[M+w][f] - base.state[M+w][f], signed so that larger = worse (direction fixed
a priori below). Threshold: smallest t with null false alarms (d > t) <= 10%. Reports detection among edit twins
that lost >= 50 trips. Base state comes from the policy-free replay series of the base game."""
import json, sys

WORSE_UP = {"worst_overcrowded": 1, "stuck_cars": 1, "most_stuck_near_shop": 1, "unserved_houses": 1,
            "unserved_shops": 1, "disconnected_components": 1, "worst_margin": -1}
M = int(sys.argv[1])
g = {k: [] for k in ("--edit", "--edit-base", "--edit-series", "--null", "--null-base", "--null-series")}
cur = None
for a in sys.argv[2:]:
    if a in g:
        cur = a
    else:
        g[cur].append(a)


def rows(fs):
    for f in fs:
        for l in open(f):
            r = json.loads(l)
            if not r.get("error") and not r.get("prefix_mismatch") and not r.get("mismatch"):
                yield r


def keyed(fs):
    return {(r["city"], r["seed"]): r for r in rows(fs)}


eb, es = keyed(g["--edit-base"]), {k: r["state"] for k, r in keyed(g["--edit-series"]).items() if "state" in r}
nb, ns = keyed(g["--null-base"]), {k: r["state"] for k, r in keyed(g["--null-series"]).items() if "state" in r}
nul = [r for r in rows(g["--null"]) if r.get("variant") == "null1" and r.get("minute") == M and not r.get("skipped")
       and (r["city"], r["seed"]) in nb and r["chain"] != nb[(r["city"], r["seed"])]["chain"]]
edi = [r for r in rows(g["--edit"]) if r.get("variant") == "edit" and r.get("minute") == M
       and (r["city"], r["seed"]) in eb]
harm = [r for r in edi if r["trips"] - eb[(r["city"], r["seed"])]["trips"] <= -50]
gain = [r for r in edi if r["trips"] - eb[(r["city"], r["seed"])]["trips"] > 0]
print(f"minute {M}: {len(nul)} changed null twins; {len(edi)} edit twins, {len(harm)} lost >= 50")


def d(r, base_state, f, w):
    s, b = r.get("state", {}).get(str(M + w)), base_state.get((r["city"], r["seed"]), {}).get(str(M + w))
    if s is None or b is None or f not in s or f not in b:
        return None
    return WORSE_UP[f] * (s[f] - b[f])


for w in (2, 5, 10):
    out = []
    for f in WORSE_UP:
        v = sorted(x for x in (d(r, ns, f, w) for r in nul) if x is not None)
        if len(v) < 20:
            continue
        cands = sorted(set(v))
        t = min(c for c in cands if sum(x > c for x in v) <= 0.10 * len(v))
        fa = sum(x > t for x in v) / len(v)
        h = [x for x in (d(r, es, f, w) for r in harm) if x is not None]
        gg = [x for x in (d(r, es, f, w) for r in gain) if x is not None]
        if h:
            out.append(f"{f} {sum(x > t for x in h) / len(h):.0%} (fa {fa:.0%}, n {len(h)}; gained-games flag "
                       f"{(sum(x > t for x in gg) / len(gg)) if gg else float('nan'):.0%} of {len(gg)})")
    print(f"  w={w:2d}: " + "; ".join(out))
