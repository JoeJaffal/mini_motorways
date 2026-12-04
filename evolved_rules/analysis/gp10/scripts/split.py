"""Split each twin's final-trip change into (a) the difference in cumulative trips at the last minute both games
reach and (b) the longer game's tail. Also the mean cumulative difference by minute after the edit.
usage: split.py M TWINS.jsonl.. --base POOL.jsonl.. --series SER.jsonl.."""
import json, sys, statistics as st
M = int(sys.argv[1]); g = {"t": [], "--base": [], "--series": []}; cur = "t"
for a in sys.argv[2:]:
    if a in g: cur = a
    else: g[cur].append(a)
def rows(fs):
    for f in fs:
        for l in open(f):
            r = json.loads(l)
            if not r.get("error") and not r.get("prefix_mismatch") and not r.get("mismatch"): yield r
base = {(r["city"], r["seed"]): r for r in rows(g["--base"])}
ser = {(r["city"], r["seed"]): r["series"] for r in rows(g["--series"])}
A, B, T, curve = [], [], [], {}
for r in rows(g["t"]):
    if r.get("variant") != "edit" or r.get("minute") != M: continue
    k = (r["city"], r["seed"]); s, b = r.get("series"), ser.get(k)
    if not s or not b: continue
    last = min(max(map(int, s)), max(map(int, b)))
    a = s[str(last)] - b[str(last)]; t = r["trips"] - base[k]["trips"]
    A.append(a); B.append(t - a); T.append(t)
    for m in range(M, last + 1):
        if str(m) in s and str(m) in b: curve.setdefault(m - M, []).append(s[str(m)] - b[str(m)])
print(f"n={len(T)} dT mean {st.mean(T):+.1f}: same-minute part {st.mean(A):+.1f}, tail part {st.mean(B):+.1f}; "
      f"var share same-minute {st.pvariance(A)/st.pvariance(T):.2f}, tail {st.pvariance(B)/st.pvariance(T):.2f}")
print("mean cumulative difference by minutes after the edit (n):",
      " ".join(f"{d}:{st.mean(v):+.0f}({len(v)})" for d, v in sorted(curve.items()) if d in (1, 2, 3, 5, 7, 10, 12, 15, 18, 20, 25)))
