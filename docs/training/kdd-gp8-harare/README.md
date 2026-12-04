# Frozen GP-8 (C\*) on the KDD 2023 maps through the per-segment `kdd_gp8` adapter

Results of the frozen GP-8 policy, played through the independent per-segment adapter in [`kdd_gp8/`](../../../kdd_gp8/README.md) on the four maps of the KDD 2023 slum road-planning benchmark. No training, no fitting to these maps. Work done on branch `gp8-generalization` (code at base da89cb1, decision audit at 156c738; KDD inputs at revision `a3d86fbb201545415ddc1e09ea997b20089effd1`). Implementation and commands are in `kdd_gp8/README.md`.

## Adapter

One logical place per parcel, with two widely separated actual boundary junctions used for planning; the published geometry is kept. The frozen priority and hold heads choose among legal single segments and graph routes supplied by the adapter; each accepted segment is rechecked under the KDD mask. The five-tree model is loaded unchanged. There is no native game traffic and no retraining.

## Results

NR = builds until every parcel has access, AD = final average travel distance, SC = construction cost. Lower is better. DRL-GNN figures are the paper's rounded Table 3 values, not reruns.

| Map | Full budget | GP-8 NR / AD / SC | DRL-GNN (published) NR / AD / SC |
|---|---:|---|---|
| Harare (Epworth_Demo) | 33 | 9 / 0.8194 / 7.404 | 9 / 0.50 / 4.60 |
| Cape Town A (CapeTown1) | 38 | 14 / 1.3669 / 12.108 | 13 / 0.93 / 8.24 |
| Cape Town B (CapeTown2) | 72 | 39 / 2.1034 / 23.274 | 31 / 1.51 / 15.62 |
| Mumbai (india) | 87 | 31 / 2.1040 / 29.155 | 29 / 1.51 / 22.82 |

- **Harare.** The frozen heads selected 33 legal segments in 25 decisions, two of them multi-segment builds. Universal access after 9 builds, equal to DRL-GNN; distance and cost are worse. The original Harare evaluator independently replayed the actions to identical metrics. Full trace and graph: [`result.json`](result.json), [`harare-plan.png`](harare-plan.png).
- **Other three maps.** Same model, entrance rule and route policy as Harare, full budgets, no unreachable pairs. GP-8 loses to the published DRL-GNN on all three metrics on all three maps. Saved action replays and portable map counts were verified. [`CapeTown1-result.json`](CapeTown1-result.json), [`CapeTown2-result.json`](CapeTown2-result.json), [`india-result.json`](india-result.json).
- **Exact minimum NR on Harare.** An exhaustive depth search over reachable road-node sets under the released action mask excluded depths 0-7; a legal eight-step witness was replayed in the evaluator (NR 8). Road-node-neutral edges cannot affect parcel access or the access-priority mask. Both DRL-GNN and GP-8 reach access in 9. The oracle witness is separate from model performance and stops at access, before the 33-step AD/SC comparison. Sources: `kdd_gp8/minimum_access.py` and [`minimum-access.json`](minimum-access.json).

## Decision audit (2 December 2026)

At 156c738 we reconstructed the candidate menus and reproduced the top proposal, priority, hold, executable segments and final metrics for all 146 frozen decisions. After universal access, the chosen executable route was compared with the legal single segment giving the largest immediate AD reduction. Both were rechecked with the archived evaluator.

| Map | Post-access decisions | Best single saves more distance | Best single also costs less | False pending parcel, all decisions |
|---|---:|---:|---:|---:|
| Harare | 23 | 22 | 22 | 0/25 |
| Cape Town A (Khayelitsha 1) | 23 | 22 | 21 | 4/26 |
| Cape Town B (Khayelitsha 2) | 31 | 31 | 31 | 12/44 |
| Mumbai | 44 | 44 | 44 | 4/51 |

In all 119 post-access decisions with zero proxy demand, the selected proposal had the highest cost, allowing ties, among proposals of the same segment count. The frozen candidate-dependent score is `-0.0887 * segments / 64 + 0.2488 * (cost / median_edge_cost) / 1024 + 0.5483 * proxy_demand / 64`. The remaining terms are constant across proposals in a state. The adapter puts construction cost into the positively weighted path-cost input and maps both length inputs to segment count, so the policy prefers the more expensive route at equal segment count and demand.

At Cape Town B segment 40, the chosen route cost 1.30652 and cut AD by 0.05912. Legal candidate e100 cost 0.30852 and cut AD by 0.52221 from the same state. The adapter offers every legal single segment. These comparisons diagnose local choices; the gains cannot be summed to estimate another plan's final score.

DRL-GNN uses straightness (current road distance divided by Euclidean distance), true parcel-access status and parcel distance features. GP-8's route priority lacks current detour information. The KDD authors report that zeroing straightness increased AD by 22% in Harare and 49% on the Cape Town map in their ablation ([KDD paper, Table 1 and Figure 7](https://fi.ee.tsinghua.edu.cn/~dingjingtao/papers/RoadPlan-KDD23.pdf)). Separate tests for correcting the cost term, adding detour or marginal AD gain, and correcting the access proxy were proposed but not run. No baseline rerun, policy change or training.

Decision-level data: [`decision-audit.json`](decision-audit.json). Reproduce from the repository root with `python docs/training/kdd-gp8-harare/audit_decisions.py` (DEAP and NumPy; checked with NumPy 2.5.4).

## Why the earlier Harare adapter stalled

An earlier attempt (26 November) projected the 65 candidate segments of the Harare/Epworth instance onto a 50 by 30 game grid, ran GP-8's native route proposals, and admitted only complete legal graph corridors. Across 16 decisions, 550 of 603 proposal occurrences were off-corridor, 51 were masked and 2 were eligible (repeats counted). Only e077 was built, 1 of 33 available additions. The game's native overcrowding cutoff then ended the run at 150.15 simulated seconds with 11 places unserved, so universal access and average distance were undefined (one map, construction seed 0, policy hash ca8dbf764e44edab, host 2026-11-21.f35-keyed; a repeat gave the same outcome). The 26 November run report, design and evaluation files were never committed; this paragraph is the tracked record.

That run used components of ours, not the benchmark's: the grid embedding, synthetic house and destination roles, and a bridge that credits complete legal source corridors. The KDD source supplies 32 places, 20 existing road edges, 65 candidate edges, graph costs, legality rules and the released 33-addition protocol.

The 1 December adapter above instead starts from all legal single segments, adds graph routes, and rechecks each segment under the KDD mask; KDD graph evaluation has no game overcrowding cutoff. Both candidate generation and termination changed, so the records establish the two failure mechanisms of the older setup without isolating their effects in a controlled comparison.
