# Evolved Rules: the locked phase-2 rules and their one-time tests

This folder holds the rules locked on 2026-11-06/07 (`gp3_final.txt`, `cma_final.txt`), how they were chosen, the
one-time test on LA 7000-7099, the head-to-head with Mohammad's MaskablePPO checkpoint on LA 9000-9099, and the
per-game rows behind every number. The later versions are in `gp7/` (gp-7 / cma-7), `gp8/` (cma-8, whose final mean
is the champion C\*) and `gp82/` (exploratory). The run-by-run lab log is [`../EXPERIMENTS.md`](../EXPERIMENTS.md).

**Simulator.** Everything in this file was played on the simulator as it was on 2026-11-07 (the engine of
`e6119eb`), before the simulator repairs of 8-9 November. The same rules were replayed later on simulator .7 and on
f34, where the gaps between rules changed (see "Limits" below). The champion C\* of the later versions is a
different rule: a CMA-ES-tuned linear rule (cma-8's final mean, started from gp-7's, which is cma-7's mean, because
gp-7's GP part never inserted a tree). **C\* never played PPO.**

## The model in one paragraph

A hand-built planner reads the map, uses A\* to list candidate moves (roads from houses to shops, upgrades,
waiting) and executes the one it picks. The **decision rules** that score those candidates were evolved by genetic
programming (DEAP). The final GP model is the planner plus one evolved rule set of **24 nodes** (`gp3_final.txt`,
`209634e8`):

```
priority: add(sub(neg(shop_demand), add(sub(path_cost_s, shop_demand), sub(path_cost_s, bridge_stock))), mul(15.625, is_separated))
hold:     sub(worst_margin, shops)
upgrade:  sub(sub(unserved_shops, amount), neg(unserved_houses))
remove:   -1.0
```

In plain words:
- **Priority:** prefer short, fast routes to shops that have demand, keep bridges in stock, and give a large bonus to
  routes that keep colours separated.
- **Hold:** wait while the worst shop still has slack.
- **Upgrade:** take offers that help reach unserved houses and shops.
- **Remove:** never remove a road.

The CMA-ES control (`cma_final.txt`) tunes the 81 weights of a fixed linear rule over the same inputs (3 trees).

## Final GP rule (locked 2026-11-06)

`gp3_final.txt` is the final evolved rule (`209634e826f274fd`, 24 nodes), from gp-3.3's hall of fame.

Chosen once, on 200 maps no run had used (LA 4000–4199): gp-2's rule and the four re-tested hall leaders each played every map, and the highest mean won (`selection_4000-4199.json`). It must not change after this point. The test maps 7000–7099 and the PPO head-to-head maps have not been played by any GP rule.

| Rule | Mean, 4000–4199 | vs gp-2's rule (± SE) |
|---|---|---|
| gp-2's rule | 238.5 | – |
| **209634e8 (final)** | **257.2** | **+18.7 ± 9.1** |
| 6a4a4540 | 256.0 | +17.5 ± 8.0 |
| 70ddd60b | 253.7 | +15.2 ± 7.7 |
| 1737ea1b | 249.9 | +11.4 ± 8.3 |

Picking the best of five on these maps flatters the winner slightly; the test-set numbers are the ones to report.

**Why selection moved off the validation maps.** gp-2's rule was chosen as the best of about 43 rule sets on the 50
validation maps (1500–1549), so it looked better there than it is: on 100 never-used maps it scored 240, and the
small gp-3.3 rules beat it by about 15. So the final rule was picked on the 200 unused maps above instead, and
CMA-ES's final weights were picked the same way.

## Final CMA-ES rule (locked 2026-11-07)

`cma_final.txt` is CMA-ES's final weight set (`fa7648c7352d9db2`, run `cma-1`, converged after 30 generations, its validation incumbent at 231.8 on 1500–1549). Chosen the same way as the GP rule: its four best validated weight sets played LA 4000–4199 and the highest mean won (`cma_selection_4000-4199.json`).

| CMA-ES candidate | Mean, 4000–4199 |
|---|---|
| **fa7648c7 (final)** | **249.2** |
| f1a6ac88 | 245.5 |
| 31de7d5d | 244.9 |
| d39401f1 | 244.0 |

Expectation written before the test: on 4000–4199 the GP final leads the CMA-ES final by +8.0 ± 9.1 trips. A 100-seed test detects about 25–30 trips, so GP vs CMA-ES will probably not exclude 0 on 7000–7099.

## How the search got there

"Best" is the best rule set's score on the 50 validation maps (1500–1549). "Average" is the mean over all 64 rule
sets on each generation's training maps; it moves with how hard those maps are.

| Run | Generations | Best on validation | Average, all 64 rule sets | What it taught us |
|---|---|---|---|---|
| Hand rule (phase 1) | – | 153.1 | – | the planner alone already works |
| Separated rule | – | 187.5 | – | the strongest hand-written rule |
| gp-1 | 6, paused | 222.0 | 94 → 190–305 (wild swings) | selection on 4 maps is mostly luck |
| gp-2 | 16, paused | 245.1 | 101 → about 170–200 | more maps per rule and a strict stop rule fixed the search |
| gp-3.1 / gp-3.2 | 1 / 8, stopped | 245.1 (kept from gp-2) | 92 → about 175–205 | new traffic moves; the search drifted as the best rule was lost to noise |
| gp-3.3 (hall of fame) | 12, paused | 245.1 on validation; leaders about +15 to +20 on fresh maps | 88 → about 165–218 | small rules beat gp-2's rule on fresh maps, but not on the validation maps |
| CMA-ES (control) | 30, converged | 231.8 | 238 (gen 29, its 16 candidates) | weight tuning reaches the same level |

The number of training games gp-1 to gp-3.3 played was not recorded in a ledger, so the GP's training compute for
`gp3_final.txt` is unknown (the later runs, gp-7 onwards, record it).

## Test set, LA 7000–7099 (run once, 2026-11-07)

Four locked policies, 100 maps each, every replay recorded and verified (400/400). Paired per-map differences: the mean difference with a 95% bootstrap CI (10,000 resamples) and the paired-t CI, plus a two-sided Wilcoxon signed-rank p as a secondary check. `test_7000-7099.json` has the full record.

| Policy | Mean | Median |
|---|---|---|
| CMA-ES final | 250.6 | 250.0 |
| GP final | 245.9 | 252.5 |
| Separated rule | 216.3 | 207.5 |
| Hand rule | 170.8 | 149.0 |

| Comparison | Mean diff | 95% bootstrap CI | paired-t CI | Wilcoxon p | better / worse |
|---|---|---|---|---|---|
| GP − hand | +75.1 | [+54.8, +95.5] | [+54.4, +95.9] | 3.4e-10 | 83 / 17 |
| GP − separated | +29.6 | [+9.9, +49.5] | [+9.5, +49.7] | 0.0057 | 63 / 36 |
| GP − CMA-ES | −4.7 | [−22.9, +13.1] | [−23.2, +13.7] | 0.64 | 46 / 53 |
| CMA-ES − hand | +79.8 | [+58.8, +100.3] | [+58.8, +100.9] | 3.6e-10 | 80 / 20 |
| separated − hand | +45.5 | [+24.0, +67.3] | [+23.6, +67.5] | 8.9e-05 | 69 / 30 |

**Verdict.** GP beats both hand-written rules with intervals that exclude 0. It does not beat CMA-ES: the two are statistically tied. The success criterion fixed in the plan before any run was that the final evolved rule set beats both the hand-written rule and the best CMA-ES-tuned weights on the test seeds, with a paired 95% interval that excludes 0 (not merely beating PPO). It is met for the hand rule only. Each method was run once (no run-to-run variance), so this compares these two rules, not the methods.

**Efficiency is about the same for every rule**, 2.6–2.8 trips per road tile. GP builds more road than CMA-ES and
ends its games with 24 tiles left on average; CMA-ES ends with 48. GP's extra trips come from using the whole tile
supply, not from using it better.

## Head-to-head with PPO, LA 9000–9099 (run once, 2026-11-07)

Maps agreed as fresh for both sides. GP final (replays verified, 100/100) against Mohammad's checkpoint `validation-best.zip` (MaskablePPO, about 100k steps), played with his own evaluator (`training/evaluate_checkpoint.py`, branch `mohammad` at a652042) in both modes. His sampling seed per map follows his protocol (43 + seed offset), split into 5 blocks of 20 seeds. Both sides use a 3600 s cap. His branch's simulator adds only read-only probes; the same three rules on three maps played identical games on both builds (9/9). His evaluator does not verify replays. `h2h_ppo_9000-9099.json` has the full record.

| Agent | Mean | Median |
|---|---|---|
| GP final | 245.3 | 258.0 |
| PPO, sampled | 200.7 | 191.5 |
| PPO, deterministic | 193.4 | 165.5 |

| Comparison | Mean diff | 95% bootstrap CI | paired-t CI | Wilcoxon p | better / worse |
|---|---|---|---|---|---|
| GP − PPO deterministic | +51.9 | [+31.7, +73.3] | [+30.6, +73.2] | 4.0e-06 | 66 / 34 |
| GP − PPO sampled | +44.6 | [+24.9, +64.1] | [+24.4, +64.9] | 2.5e-05 | 70 / 29 |

**Reading.** On these 100 maps this GP rule scores more than this one PPO checkpoint, in both PPO modes. This
compares two policies, not two methods: each side was trained once, PPO for about 100k environment steps, and the
GP's training games were not recorded, so the training budgets are unequal and partly unknown. Both agents get
candidate routes from a planner (ours is our own A\*; PPO's is Mohammad's router), so the comparison also mixes
planner quality with how well each learner chooses.

The checkpoint is committed as `ppo/validation-best.zip` (1,182,512 bytes, sha256
`d069ff97217c01d8b31e7c1cca3b5fbaec5ef53c818cadbcbe993bbf79510af5`).

## Why games end (autopsy, 20 non-test maps, LA 3000–3019, GP final)

- **Cause:** car shortage 13, slow arrival 5, unreachable cars 2. None ran out of tiles.
- **At failure:** the failing colour has about 11 houses, almost all connected, and 22 cars, of which 22 are busy
  and almost none at home. About a third of them are stuck in traffic.
- **About 23 road tiles are still unused.**
- **The remove tree never fires**, so evolution chose not to use removals.

The limit is **traffic near shops**, not road supply or connectivity. The rule cannot buy its way out of congestion
with the moves the planner offers.

## What this means

1. **The planner carries most of the performance.** GP and CMA-ES choose among the same candidates and reach the
   same level.
2. **Evolution found a much simpler rule.** 24 nodes against gp-2's 62 and CMA-ES's 81 weights, and it is readable.
3. **The next gains need new moves, not more search**, for example traffic lights, roundabouts or bypasses. These
   were left out on purpose in this phase. (The later versions added them; C\* places almost none, see
   `gp8/headline8.json`.)
4. **GP structure search did not change the champion later either.** gp-7's dynamic-GP epochs raced 14 trees and
   inserted none (`gp7/README.md`), so every later champion is a CMA-ES-tuned linear rule.

## Limits to state in the report

- **Each method was run once.** There is no run-to-run variance, so these results compare these rules, not GP
  against CMA-ES as methods.
- **Los Angeles only** in this phase.
- **PPO is one checkpoint** (`validation-best.zip`, about 100k steps), played with Mohammad's own evaluator. Our
  replays were verified (100/100); his evaluator does not verify replays. Both simulator builds play identical
  games (checked 9/9). GP training compute was not recorded.
- **Choosing the best of five** on 4000–4199 flatters the winner slightly. That is why the test numbers above are
  the ones to report, not 257.2.
- **The simulator changed afterwards, and so did the ranking of rules.** Replayed on simulator .7 (2026-11-09), GP
  final − separated on the test maps fell from +29.6 to **−4.1 [−29.4, +19.9]**; GP − CMA-ES stayed a tie (−6.9).
  On simulator f34 (2026-11-12) the CMA-ES final led the GP final by **+149.5 [+54.1, +235.9]**. The PPO
  head-to-head was not repeated on the newer simulators. Details: `../EXPERIMENTS.md`, entries of 2026-11-09 and
  2026-11-12; the per-game rows of the .7 replays are in `runs/*-s2/`.

## Recomputing the numbers

Every game behind the two comparison tables is committed as one row per map in `runs/<run>/games.jsonl` (with
`policy.txt` and `summary.json`): `h2h-gp`, `h2h-ppo-sampled`, `h2h-ppo-deterministic`, `test-gp`, `test-cma`,
`test-hand`, `test-separated`, and the simulator .7 replays `test-*-s2`. The `run_dir` fields in the two JSON
records point at these folders (the games were first written to `output/evolved_rules/runs/`).

```bash
python evolved_rules/final/recompute_paired.py
```

pairs the rows by `scenario_seed`, recomputes means, differences, BCa and paired-t intervals, Wilcoxon p and
better / worse counts, and checks them against `h2h_ppo_9000-9099.json` and `test_7000-7099.json` (offline, numpy
and scipy only; see the script's header for tolerances). Replaying a game needs the .NET headless simulator built
from a commit of that date (e.g. `c1d1f0cf`) and `python -m evolved_rules.evaluate --policy tree:<rule file>
--seeds <range> --verify`.

## Files in this folder

| File | What it is |
|---|---|
| `gp3_final.txt` | the final GP rule |
| `cma_final.txt` | the final CMA-ES weights |
| `selection_4000-4199.json`, `cma_selection_4000-4199.json` | how each final was chosen |
| `test_7000-7099.json` | the one-time test |
| `h2h_ppo_9000-9099.json` | the head-to-head with PPO |
| `runs/` | per-game rows of the test and head-to-head runs (and the simulator .7 replays) |
| `recompute_paired.py` | recomputes both comparison tables from `runs/` |
| `ppo/validation-best.zip` | the PPO checkpoint that played the head-to-head (sha256 above) |
| `gp7/`, `gp8/`, `gp82/` | later versions: gp-7 / cma-7, cma-8 (C\*), gp8.2 (exploratory) |
