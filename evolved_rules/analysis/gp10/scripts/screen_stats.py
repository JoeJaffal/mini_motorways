import sys, statistics as st, math
v = [int(x) for x in sys.stdin.read().replace('[', '').replace(']', '').replace(',', ' ').split()]
s = sorted(v); k = len(v) // 10
print(f"n={len(v)} mean={st.mean(v):+.1f} SE={st.stdev(v)/math.sqrt(len(v)):.1f} median={st.median(v):+.0f} "
      f"gained/lost/same={sum(x>0 for x in v)}/{sum(x<0 for x in v)}/{v.count(0)} trim10={st.mean(s[k:len(v)-k]):+.1f}")
