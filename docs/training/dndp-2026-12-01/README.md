# Frozen C\* on the Sioux Falls discrete network design problem (DNDP)

Results of the frozen game-trained policy C\* (GP-8 final, `evolved_rules/final/gp8/challengers/cstar.txt`, SHA256 `7140f960fe396c30cd50a620deb98fade61f09bc82e3053bc02f4c1dbb5c6b10`) on a published traffic network design benchmark. No training and no tuning on these instances. Work done 1-2 December 2026 on Yehya Ghosn's generalization work (bases da89cb1 and 156c738, in this repository's history); the dated working log that this file replaces is kept in the team's archive.

**Summary.** At a 25% budget on the ten 10-project instances, C\* found the minimum-travel-time design on **0 of 10**. The published LeBlanc solver found it on 10 of 10. On the held-out IDs 3-10, C\*'s median travel time was **10.88% above LeBlanc** and **10.61% above a local greedy rule**, while C\* ran about **7.7 times faster** than greedy. In the ranking ablation, C\*'s priority lost to cheapest-first on the fresh 20-project family (**1 win, 0 ties, 9 losses**).

## What DNDP is

The discrete network design problem picks a set of new road links, within a construction budget, that minimizes total travel time once traffic settles. The Sioux Falls network has 24 zones, 76 existing directed links and a fixed trip table. Each instance offers a menu of candidate directed links with construction costs. Traffic is assigned to user equilibrium: drivers with the same origin and destination have no faster alternative at the prevailing flows. The score is the sum over links of flow times congested travel time, in scaled benchmark units; lower is better. For instance 1, the existing roads score 7473.02 and the best affordable design (links 11 to 15 and 15 to 11, 900 each, budget 2250) scores 6219.67.

Instances, trips and the assignment code come from [DNDP-path](https://github.com/davidrey123/DNDP-path) at `1478f7d77a9514eec94d96c6d47c6460f5c219b4` (copied into [`generalization/dndp/`](../../../generalization/dndp/README.md); only unused `llist` imports were removed). The 25% budget and flow/time scaling follow the authors' Sioux Falls experiments. [LeBlanc (1975)](https://doi.org/10.1287/trsc.9.3.183) branch-and-bound, in the authors' [implementation](https://github.com/davidrey123/DNDP-path/blob/1478f7d77a9514eec94d96c6d47c6460f5c219b4/src/Leblanc.py), branches on building or skipping each project and stops at a 1% gap between upper and lower bounds. Rey and Levin report that LeBlanc, branch-and-cut, branch-and-price-and-cut (BPC) and FS_NETS reach the same travel times on IDs 1-3 of this class, in 3.3-32.9 s under the 1% gap ([preprint, Table 2](https://optimization-online.org/wp-content/uploads/2024/11/Preprint_v2.pdf#page=18); [journal article](https://doi.org/10.1016/j.trb.2026.103563)).

## How C\* plays it

The `gp8` policy of [`generalization/dndp/run.py`](../../../generalization/dndp/run.py) loads C\* through the game's TreePolicy and uses its native priority scaling, its hold tree and the native build threshold; this is the policy in the held-out comparison, the LeBlanc comparison, the exhaustive check and the rerun. The ranking ablation instead uses C\*'s priority alone, with hold disabled, so all three rankings fill the budget the same way. The fixed translation treats 1000 project-cost units as one game tile, remaining budget (same units) as road stock, free-flow time as path cost, and scaled incoming trips at the link's endpoint as demand. Each candidate is a direct link; missing game-only features are zero. These are engineering proxies. The planner, placement and upgrades are not used, and the benchmark supplies the candidate links, so C\*'s own route generator is bypassed. On the development IDs 1-2, the frozen B7 baseline through the same adapter chose the same designs as C\* ([`b7-development.jsonl`](b7-development.jsonl)). The greedy comparator adds the project with the largest marginal equilibrium travel-time reduction per unit cost and stops when no project improves. Runtimes are fresh-process wall clock, including Python start-up, loading, selection and final equilibrium scoring.

## Protocols

- [`heldout-protocol.md`](heldout-protocol.md), recorded before IDs 3-10 were scored: C\* vs greedy on IDs 3-10, four fresh CLI timings per policy and instance in alternating order; plus a secondary development-only time-to-target check against LeBlanc on IDs 1-2 (target 5% above the published score).
- [`ranking-protocol.md`](ranking-protocol.md), recorded before the controls were scored: C\*'s priority vs cheapest-first vs endpoint demand per cost, hold disabled, identical file-order ties, maximal fill and one final equilibrium solve, on the 10-project family (diagnostic, already seen) and the previously unscored 20-project family (fresh).
- After those, unplanned follow-ups on the same instances: LeBlanc at its default 1% tolerance on IDs 3-10, an exhaustive check of every affordable design, a speed audit, and a rerun.

## Results

| Comparison | Instances | Result |
|---|---|---|
| C\* finds the minimum-travel design (exhaustive check) | 10-project, IDs 1-10 | 0 of 10 |
| LeBlanc finds the minimum-travel design | 10-project, IDs 1-10 | 10 of 10 (IDs 1-2 vs the exhaustive minimum; IDs 3-10 at its 1% tolerance, each matching the exhaustive minimum exactly) |
| C\* travel time above LeBlanc | held-out IDs 3-10 | median +10.88% (range +2.40% to +18.65%); higher on 8 of 8 |
| C\* travel time above local greedy | held-out IDs 3-10 | median +10.61%; greedy better on 8 of 8 (greedy itself matched LeBlanc on 5 of 8 and was worse on IDs 5, 7, 10) |
| Greedy / C\* runtime ratio | held-out IDs 3-10 | median of per-instance ratios 7.70x on the repeat (range 2.04x-13.01x; original run 7.57x). Ratio of total elapsed times 6.07x (original 6.11x). With per-process caching of exact designs for both methods: median 6.88x, total 5.32x. C\* uses 1 equilibrium solve; greedy 21-29 (19-26 distinct with caching) |
| A strictly cheaper design with strictly lower travel time than C\*'s exists | IDs 1-10 | 10 of 10 |
| Time-to-target vs LeBlanc (5% above published score) | development IDs 1-2 | ID 2: C\* hit in 0.778 s vs LeBlanc 4.095 s, LeBlanc's design better; ID 1: C\* missed, LeBlanc hit in 4.323 s |
| Ranking ablation: C\* priority vs cheapest-first (W/T/L) | 10-project diagnostic, IDs 1-10 | 4/1/5; median paired travel time 2.41% higher |
| Ranking ablation: C\* priority vs demand per cost (W/T/L) | 10-project diagnostic, IDs 1-10 | 0/9/1; median tie |
| Ranking ablation: C\* priority vs cheapest-first (W/T/L) | fresh 20-project, IDs 1-10 | 1/0/9; median 12.25% higher |
| Ranking ablation: C\* priority vs demand per cost (W/T/L) | fresh 20-project, IDs 1-10 | 0/5/5; median 1.06% higher |
| Rerun on 2 December (C\* with hold, all ten instances, one process) | 10-project, IDs 1-10 | all ten designs reproduced the archived links, cost, budget and travel time exactly, one equilibrium solve each; 2.40% to 18.65% above the exhaustive minima, median 10.88% |

Per instance (10-project, 25% budget; travel time in scaled units; IDs 1-2 were development cases):

| ID | Affordable designs | Minimum (= LeBlanc) | C\* | C\* above minimum | Greedy | Greedy / C\* time (repeat) |
|---:|---:|---:|---:|---:|---:|---:|
| 1 | 56 | 6219.67 | 7321.33 | +17.71% | | |
| 2 | 56 | 6530.37 | 6778.27 | +3.80% | | |
| 3 | 61 | 6219.49 | 6872.42 | +10.50% | 6219.49 | 13.01 |
| 4 | 69 | 6060.96 | 6500.07 | +7.25% | 6060.96 | 2.04 |
| 5 | 67 | 5896.42 | 6547.28 | +11.04% | 5965.37 | 9.26 |
| 6 | 59 | 5834.03 | 6855.79 | +17.51% | 5834.03 | 7.45 |
| 7 | 61 | 5896.42 | 6756.83 | +14.59% | 5906.80 | 7.96 |
| 8 | 60 | 5896.42 | 6995.91 | +18.65% | 5896.42 | 5.32 |
| 9 | 55 | 6354.64 | 7035.47 | +10.71% | 6354.64 | 6.56 |
| 10 | 61 | 6354.39 | 6506.65 | +2.40% | 6496.99 | 8.75 |

**Exhaustive check.** Every affordable subset of the ten candidate projects was scored with a freshly initialized assignment (605 instance/design pairs including the empty designs, confirmed by an independent enumeration of the 1024 bit masks per instance). Every archived C\* design reproduced its exact score. Each instance had a unique minimum, equal to the archived LeBlanc score, also on IDs 3, 5, 9 and 10 where LeBlanc stopped with a positive gap below 1%. This holds for this numerical evaluator only.

**Construction spending.** C\* spent less than the minimum-travel design on IDs 1, 6, 8 and 9 and more on the other six. On ID 1 it spent 1575 vs 1800 and scored 7321.33, while link 11 to 15 alone (cost 900) scored 6876.94. See [`construction-cost-comparison.csv`](construction-cost-comparison.csv).

**Why C\* misses (retrospective, hindsight diagnostics).** C\*'s first pick always went to the endpoint with the highest incoming demand. The first pick was in the unique optimum on 3 of 10 instances and ranked first for single-road travel-time savings on 0 of 10 (median rank 5 of 10). Summed over the ten instances, 74.92% of the gap to the minimum arose after the first pick. A single-road design beat C\*'s whole design on IDs 1, 3, 6, 7, 8 and 9. Endpoint demand, cost and free-flow time are the only inputs that separate candidates: existing route costs, network-wide rerouting benefit and the change in marginal value after a pick are absent, and the budget term shifts every candidate equally. The demand-per-cost control chose the same final link set on 9 of 10 instances. See [`gp8-pick-comparison.csv`](gp8-pick-comparison.csv) and [`first-road-gap.csv`](first-road-gap.csv).

**A different setup with a different outcome.** A separate study ([`../gp8-external-test-2026-12-01/`](../gp8-external-test-2026-12-01/README.md)) ran C\* on ten 10-project Sioux Falls instances at a **50%** budget, with a different adapter (C\* sees project cost and length) and an independent equilibrium solver. There C\* beat cheapest-first on 1 design and tied 9, and averaged 9.50% above the paper's nonlinear-assignment result. The budget, adapter and scoring differ, so the two results do not contradict each other.

## Limits

- One network and one trip table; the 10- and 20-project menus overlap. All ten 10-project instances informed the diagnosis, so only the 20-project family was fresh for the ranking ablation.
- The speed comparison is between two specific implementations that return designs of different quality. It is not inference-only, and there is no matched-quality or matched-deadline timing against LeBlanc or BPC (BPC was not run locally).
- Equilibrium flows are computed numerically. Other menus, budgets and evaluator settings are untested.

## Files and commands

Data: [`heldout-results.jsonl`](heldout-results.jsonl) and [`heldout-summary.csv`](heldout-summary.csv) (original held-out timing; figure [`heldout-speed-quality.png`](heldout-speed-quality.png)), [`top-level-repeat.jsonl`](top-level-repeat.jsonl) (repeat), [`leblanc-rest.jsonl`](leblanc-rest.jsonl) and [`rest-results.csv`](rest-results.csv) (three methods on IDs 3-10), [`exhaustive-designs.csv`](exhaustive-designs.csv), [`speed-audit.csv`](speed-audit.csv) and [`speed-audit-cache.jsonl`](speed-audit-cache.jsonl), [`ranking-results.jsonl`](ranking-results.jsonl) and [`ranking-pairs.csv`](ranking-pairs.csv), [`gp8-rerun-2026-12-02.jsonl`](gp8-rerun-2026-12-02.jsonl), development rows [`gp8-development.jsonl`](gp8-development.jsonl), [`gp8-efficiency-development.jsonl`](gp8-efficiency-development.jsonl), [`b7-development.jsonl`](b7-development.jsonl), [`development-target.jsonl`](development-target.jsonl) and [`baseline.jsonl`](baseline.jsonl).

Run from the repository root with Python and `deap==1.4.4`. LeBlanc and the ranking script also need a clone of DNDP-path at the pinned revision in `generalization/upstream/DNDP-path` (not committed):

```bash
git clone https://github.com/davidrey123/DNDP-path generalization/upstream/DNDP-path
git -C generalization/upstream/DNDP-path checkout 1478f7d77a9514eec94d96c6d47c6460f5c219b4

(cd generalization/dndp && python -m unittest -q)                                       # harness tests
python generalization/dndp/run.py --instances 1 2 3 4 5 6 7 8 9 10 --policies gp8      # the rerun
python docs/training/dndp-2026-12-01/run_heldout.py --output heldout-repeat.jsonl      # C* vs greedy timing
python docs/training/dndp-2026-12-01/run_leblanc_rest.py leblanc-repeat.jsonl        # LeBlanc, IDs 3-10
python docs/training/dndp-2026-12-01/run_rankings.py --output ranking-repeat.jsonl     # ranking ablation
python docs/training/dndp-2026-12-01/enumerate_designs.py exhaustive-repeat.csv        # exhaustive check
python docs/training/dndp-2026-12-01/summarize_rest.py                                # rewrites rest-results.csv from the archived rows
python docs/training/dndp-2026-12-01/summarize_speed_audit.py                         # rewrites speed-audit.csv
```

Use fresh output paths so the archived files are not overwritten; the two summarize scripts rebuild their CSVs from the archived JSONL, so `git diff` should show no change. Timings depend on the host.
