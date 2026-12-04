# gp8.2 models (exploratory)

**Exploratory, not a tested result.** The scores below are training-time objective ratios against C\* (objective82,
on each generation's training maps), and the generations were picked on those same scores. There is no held-out
test. The one outside check is the KDD route adapter
([`docs/training/gp82-kdd-2026-12-04/results.md`](../../../docs/training/gp82-kdd-2026-12-04/results.md)): there,
the run1 mean after generation 7 (`run1-gen7/final_mean.txt`) has mean average distance 1.133 against 1.158 for C\*
and 1.113 for the published DRL-GNN. The run1 mean after generation 7 is our KDD model, GP-MO. The robust pick below, run1d-gen27, is the second model there: mean average distance
1.107 there, with higher cost than C\* on all four maps.

How the files line up (checked across every generation of the run): the "mean policy" scored on generation N's line is the CMA mean saved after generation N-1, i.e. `rec[N].trend_monitor.hash == rec[N-1].final_mean_hash`. A run's `final_mean.*` after generation N is the next mean, not yet scored.

| Folder | File | Hash | Scored as mean policy on |
|---|---|---|---|
| run1-gen5 | final_mean.txt | c22636af3f73ec43 | gen 6: 1.0883 |
| run1-gen6 | final_mean.txt | b28b64180cff5e82 | gen 7: 1.0685 (the gp8.3 warm start) |
| run1-gen7 | final_mean.txt | 38314300f19d395b | gen 8: 1.0551 |
| run1d-gen18 | mean_policy_scored.txt | 5fc88bc695c465a2 | gen 18: 1.1192 (ad 1.104 cost 0.990 roads 0.735 trips 1.137) |
| run1d-gen20 | mean_policy_scored.txt | d4a4cb95b9c32313 | gen 20: 1.1452 (ad 1.124 cost 0.890 roads 0.608 trips 0.980) |
| run1d-gen22 | mean_policy_scored.txt | 055d3133a78510ad | gen 22: 1.1933 (ad 1.231 cost 0.850 roads 0.648 trips 1.023) |
| run1d-gen27 | mean_policy_scored.txt | d18a070168912db5 | gen 27: 1.2237 (ad 1.243 cost 0.855 roads 0.588 trips 1.099). The robust pick: beats C* on all four ratios, with a wide trips margin |
| run1d-gen30 | mean_policy_scored.txt | 5429f3be8755b94d | gen 30: 1.2483 (ad 1.291 cost 0.732 roads 0.459 trips 0.857), the highest score, but trips is only 0.007 above the 0.85 floor |
| run1d-gen33 | mean_policy_scored.txt | f6d2cfe9e9d7932e | gen 33: 1.1834 (ad 1.223 cost 0.899 roads 0.630 trips 1.030) |
| run1d-gen37 | mean_policy_scored.txt | cbaf245237216c0a | gen 37: 1.2233 (ad 1.241 cost 0.894 roads 0.599 trips 1.162), the widest trips margin among the top models |

The commit messages of run1-gen5/6/7 quote the numbers of the generation before. The table above is the correct pairing. In run1d-gen*, `final_mean.*` is the mean after that generation's update (scored one generation later). Objective: objective82 vs C* (w_ad 0.35, w_cost 0.25, w_roads 0.20, w_trips 0.20, trips floor 0.85). Run gp82-run1d: master ebcb2910 (feasibility-first ranking), workers fb81bed1.

The run gp82-run1d stopped after generation 42 (status budget, 2026-12-04 14:33, stopped by our decision); generations 0-42 were played.
