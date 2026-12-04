# Does road planning learned in a strategy game transfer to real settlement maps? A null-controlled test

Aya Khalil, Mohammad "Joe" Jaffal, Yehya Ghosn · EECE 490 · December 2026

Every table marked "generated" is copied verbatim from `tables/*.md`, which `tools/make_tables.py` builds from committed JSON, CSV and JSONL records. `python tools/make_tables.py --check` confirms the tables match the records. Every other number names its source file. On the KDD maps, lower is better for every metric; in the game, more trips is better.

## Abstract

We rebuilt the game Mini Motorways as a fast simulator and trained road-building rules in it. A\* proposes candidate routes, and a scoring formula found by genetic programming (GP) and CMA-ES picks one. We then ran the champion rule, C\*, frozen, on all four settlement maps released with the KDD 2023 road-planning benchmark (Zheng et al. [1]). It ran through a route adapter developed on Harare only. To compare each result directly with its published baseline, we used the same road-segment budget and the same three metrics as Table 3 of Zheng et al.

C\* beats the published HS-MC heuristic on 11 of 12 map-metric comparisons. It beats the published DRL-GNN, which is trained on each map, on 4 of 12, with 1 tie.

GP-MO, our multi-objective GP planner (C\* tuned further in the game for distance, cost, roads and trips; gp8.2 run 1, generation 7), is an exploratory result: it was chosen after both gp8.2 candidates' results on these maps were seen. Through the same adapter it scores 11 / 0 / 1 against HS-MC and 3 / 1 / 8 against the published DRL-GNN, with a lower mean distance than C\* (1.133 vs 1.158). The null control below was preregistered for C\*, so its verdict applies to C\* only.

A preregistered null control fed random weightings of the same seven route features through the same adapter. The preregistered claim that game training adds signal beyond the adapter is **not supported on any metric**. On final distance C\* beats at least 99.4% of Gaussian random-direction weightings. Against permutations of its own weight magnitudes the result is borderline: on each map 3.2-10.0% of permutations do at least as well (5.1% pooled, exploratory), so the preregistered threshold is missed on three of four maps, and transfer is neither credited nor ruled out. Permutations that keep the largest weight on the distance-gain input match C\*. Exploratory analysis links C\*'s edge to that one coefficient, whose effect depends on the adapter's units.

C\* also loses through two independent per-segment interfaces, on Sioux Falls lane widening and on network design at a 25% budget; there it trails greedy, cheapest-first or congestion-rule controls, or the published GNN.

The contribution has two parts:
- a sound negative result about attribution;
- a protocol and an audited evaluator that let others test claims that a policy transfers from a game to a real task.

## 1. Problem, community and gap

**Who needs the answer.** Settlement-upgrading teams plan access roads parcel by parcel under a fixed construction budget.
- The KDD 2023 benchmark poses this problem on real settlements; we use all four maps released with the benchmark: Zheng et al., "Road Planning for Slums via Deep Reinforcement Learning", [arXiv 2305.13060](https://arxiv.org/pdf/2305.13060) [1], with parcels from Brelsford et al. (2018) [2].
- The task is to build one parcel-boundary segment per turn until every parcel has road access, then to shorten travel.
- Two communities need the answer:
  - urban computing (KDD applied data science, spatial optimisation);
  - ML researchers asking whether policies learned in games transfer to real tasks.

**Operating constraint.** The operating constraint is the construction limit: the same road-segment budget used in the paper's main comparison, Table 3 of Zheng et al. In the released environment this is half of the initially unbuilt segments (archive [protocol.json](docs/training/harare-adapted-gp-2026-12-02/protocol.json)). Network reach (NR, segments built until every parcel has access), accessibility as average distance (AD) and road cost (SC) are the outcomes measured under that budget. Planning time per map is the operating cost that motivates the question: DRL-GNN needs an estimated 14.6 CPU-hours of training per Harare seed, extrapolated from a sizing run, while frozen C\* plans a map in 2.6 / 2.9 / 27.6 / 50.4 s (section 6). The paper's separate construction-cost experiments are outside this comparison. Section 8 covers what is known when the budget and interface change.

**Gap.** The paper's best method, DRL-GNN, trains a separate policy on every map, and its final checkpoint was not available to us.
- **Cost of per-map training.** We sized the authors' released training configuration on our hardware ([training-budget.json](docs/training/harare-adapted-gp-2026-12-02/training-budget.json)).
  - Four Harare episodes and one update took 1.747 s.
  - The configured 120,000 episodes would therefore take about **14.6 single-process CPU-hours for one Harare seed**, before the larger maps.
  - This is an estimate extrapolated from a measured sizing run, not a measured full training.
- **Amortisation.** C\*'s training is one-off. Its committed ledgers record 29,992 charged games and 90.7 h of wall clock for cma-8, after cma-7 (22,128 games, 574 worker-hours) and gp-7 (16,976 games, 393 worker-hours) (section 3). The frozen rule is then reused on every map with no further training. DRL-GNN is retrained for each map, and the 14.6 CPU-hour estimate covers one Harare seed only.
- **Our local GNN is under-trained.** The local reproduction ran 100 iterations x 8 episodes = 800 episodes, 0.67% of that exposure. All claims below are therefore against the **published** Table 3 rows, not our GNN.
- **Open questions in the literature.**
  - The benchmark literature has not established whether a planner trained once elsewhere can replace per-map training.
  - No control separates "the training transferred" from "the hand-built translation layer did the work".

**Documented contradiction and the decision it informs.**
- The raw comparison says the planner transfers: 11 of 12 against HS-MC (section 6).
- The preregistered null control says this cannot be credited to game training: on final distance C\* beats at least 99.4% of Gaussian random-direction weightings, but against permutations of its own weight magnitudes the evidence is only borderline (3.2-10.0% of permutations do at least as well on each map; section 4).
- Which reading is right decides whether to invest in game-trained planners for real planning, and what evidence a transfer claim must carry.

**Related work.** Learned solvers for combinatorial problems, such as attention models for routing [6], often fail to generalise beyond the instance sizes and distributions they were trained on [5]. In robotics, sim-to-real transfer is pursued by randomising the simulator so that the real task looks like one more variation [3]; a transfer claim then rests on performance on the target task. Hyper-heuristic research [4] searches for rules that score and select among candidate moves, which is what our GP and CMA-ES searches do. For settlement road planning, Zheng et al. [1] train a graph-network policy on each map, using parcels from Brelsford et al. [2]. None of these lines supplies a control that separates the contribution of the training source from that of the hand-built translation layer. This report adds one, and applies it to a planner trained in a game.

## 2. Questions and tests

H1-H3 are the project's three questions; H4 is the in-game generalisation check. A rule is listed as "fixed in advance" only where a committed file shows it.

| | Question | Comparison and outcome | Scope | Rule fixed in advance | Result | What each outcome permits |
|---|---|---|---|---|---|---|
| H1 | Can a planner learn to play in the game? | GP rule (`gp3_final`) vs hand rule, separated rule and CMA-ES weights on LA 7000-7099; vs one MaskablePPO checkpoint on LA 9000-9099. Outcome: trips per game, paired per-map difference, BCa 95% CI. | LA, simulator of 2026-11-07, n = 100 per comparison | The planning document's success criterion, quoted in [final/README.md](evolved_rules/final/README.md): beat the hand rule **and** the best CMA-ES weights, with a paired 95% CI excluding 0. PPO: no pass rule (descriptive). | Met for the hand rule only (+75.1); GP ties CMA-ES (-4.7); GP beats this PPO checkpoint (+44.6). | Positive: learned scoring over A\* proposals beats hand rules in this simulator. A tie with CMA-ES means structure search adds nothing over weight tuning on the same inputs. Inconclusive below the n = 100 detection limit (about 25-30 trips). |
| H2 | Does the frozen strategy transfer to real maps? | Frozen C\* through the adapter vs the published HS-MC and DRL-GNN rows of Table 3: 4 maps x {NR, AD, SC}, with our value rounded to the published precision. | All four maps released with the KDD benchmark; the road-segment budget of Table 3 of Zheng et al. (half the unbuilt edges); one deterministic plan per map | Archive [protocol.json](docs/training/harare-adapted-gp-2026-12-02/protocol.json): develop on Harare only; freeze candidate generation, proxies, tie rule, training budget and heuristics before the other three maps; use no published distances for tuning. No numeric pass threshold was set. | 11/0/1 vs HS-MC; 4/1/7 vs GNN. | Positive: a frozen game policy plus an adapter reaches heuristic-level plans on new maps without per-map training. This does not say why (H3). Under the reversed tie rule only the Cape Town B AD edge over the GNN becomes a tie (3/2/7; section 10). |
| H3 | Is the transfer due to game training rather than the adapter? | C\*'s percentile among 1,000 Gaussian and 1,000 permutation weightings of the same features through the same adapter, per map and metric. | Same 4 maps and evaluator; route generator held fixed | [protocol.json](docs/training/transfer-contribution-2026-12-03/protocol.json) (commit f283c1b, before the null run): per metric, percentile >= 0.95 under **both** nulls on >= 3 of 4 maps. | **Not supported** on any metric. On final AD the permutation null is borderline: share of permutations at least as good as C\* = 0.032 / 0.100 / 0.056 / 0.065 per map, 0.051 pooled (exploratory; Table 2a). | The preregistered rule had two outcomes. Supported would credit game training; not supported means the credit is not established. Observed: not supported. An inconclusive reading is what final AD shows: C\* beats at least 99.4% of Gaussian draws on every map (only 1.3-4.4% of draws beat local HS-MC), but it is only borderline against permutations of its own weight magnitudes, and permutations that keep the largest weight on the distance-gain input match it. That permits neither claim: transfer is neither credited nor ruled out. Access and cost sit at the 61st-92nd percentile under both nulls. Passing on some maps only would not support an attribution claim. |
| H4 | Does training on four cities beat training on one? | C\* (four cities) vs B7 (gp-7 final, LA only) on 800 unseen test maps (200 per city); one-sided paired t. Secondaries: per city and tools-off, Holm-corrected. | Four training cities, unseen scenario seeds; simulator 2026-11-21.f35, keyed | gp-8 plan section 5, first committed in c8dbd1b9 before training started, quoted in [gp8/FREEZE.md](evolved_rules/final/gp8/FREEZE.md) | +33.8, p = 0.0029; significant only in Beijing and Dar es Salaam. The gain did not replicate on a later 24-map check: −146.0, seed-block bootstrap [−310.1, +10.1], paired t 95% CI [−284.3, −7.7], p = 0.039. | Positive on the preregistered 800-map test: multi-city training helped on unseen maps of the training cities; unseen cities were not tested. The four-city gain did not replicate on the 24-map check. That check is small (24 maps in 6 seed blocks) and ran on a different runtime revision, and its own README calls it insufficient to overturn the larger test. The gain therefore holds on the preregistered test only, and its size and sign on new panels are uncertain. Per-city nulls are inconclusive (detection limit 55-81 trips). |

**Observations that separate the explanations for H2.** Each explanation predicts a different pattern:
- **Game training explains the transfer:** C\* sits at or above the 95th percentile under both nulls.
- **The adapter does the work:** random weightings reach C\*'s level, especially C\*'s own weights shuffled across features.
- **Ranking does not matter at all:** most random weightings beat HS-MC.

What we observed:
- On final distance, C\* beats at least 99.4% of Gaussian draws but only 90.0-96.8% of permutations.
- Only 1.3-4.4% of Gaussian draws beat HS-MC.

Ranking therefore matters, but the game-trained weights are only borderline-distinguishable from rearrangements of themselves (5.1% of permutations do at least as well pooled over the four maps; exploratory).

## 3. Comparators

**In the game** ([evolved_rules/final/](evolved_rules/final/README.md)).
- **Hand and separated rules.** These are hand-written scoring rules for the same planner; the separated rule is the stronger one.
- **CMA-ES.** It tunes the 81 weights of a fixed linear rule over the same inputs GP sees. It is the control for "does GP structure beat weight tuning on identical inputs?". It was chosen the same way as the GP rule, on 200 unused maps (4000-4199).
- **MaskablePPO.** One planner-aided checkpoint by Mohammad Jaffal (`final/ppo/validation-best.zip`, sha256 `d069ff97…`), trained for about 100k environment steps.
  - It was played with its author's own evaluator (`training/evaluate_checkpoint.py`, commit 5b69369), in sampled and deterministic modes.
  - Settings: sampling seed 43 + map offset, cap 3,600 s, on the same 100 maps as GP (9000-9099).
- **Limits of the PPO comparison:**
  1. **Unequal training budgets.** PPO had about 100k steps. The GP's training games (gp-1 to gp-3.3) were never logged, so its budget is unknown. This compares two policies, not two methods.
  2. **Different candidate generators.** We use our own A\*; PPO uses its author's router. A win therefore mixes planner quality and learner quality.
  3. **Different inputs.** GP also reads per-building current-state fields (demand, reservations, capacity) that PPO's channel list omits. Neither reads future or RNG information.
  4. **Single runs.** Each side was run once. PPO's evaluator does not verify replays; ours verified 100/100.
  5. **Not C\*.** The head-to-head policy is the 2026-11-07 GP rule. Section 12 reruns C\*, gp-3, CMA-ES, the hand and separated rules and this PPO checkpoint on C\*'s simulator (f35).
- **Later training budgets**, from each run's `status.json`:

| Run | Games charged | Wall clock | Source |
|---|---:|---:|---|
| cma-7 | 22,128 | 348,194 s (96.7 h); 574 worker-hours | `evolved_rules/final/gp7/runs/cma-7/status.json`, `final/gp7/README.md` |
| gp-7 | 16,976 | 329,554 s (91.5 h); 393 worker-hours | `evolved_rules/final/gp7/runs/gp-7/status.json`, `final/gp7/README.md` |
| cma-8 (C\*) | 29,992 | 326,685 s (90.7 h), 3 workers configured | `evolved_rules/final/gp8/runs/cma-8/status.json`, `config.json` |
| gp-3 (played PPO) | not recorded | not recorded | `evolved_rules/final/README.md` |
| PPO checkpoint | about 100k environment steps | not recorded here | `evolved_rules/final/README.md` |


**On the KDD maps** ([tables/kdd.md](tables/kdd.md)).
- **Published rows (primary).** HS-MC and DRL-GNN from Table 3 of Zheng et al., transcribed in [kdd-2023-table3-published.json](docs/training/kdd-2023-table3-published.json). Our goal was a direct comparison with these published baselines, so we evaluated on all four maps released with the benchmark, under the same road-segment budget and with the same three metrics. We compare against the published rows because the authors' final GNN checkpoint and HS-MC trajectory driver were unavailable.
- **Same evaluator.** Every plan is scored by the authors' released environment (`tsinghua-fib-lab/road-planning-for-slums` at a3d86fbb). A separately written evaluator replays the archived C\* builds and its 230 tie-break builds, and reproduces every distance, cost and first-access value ([CONTRIBUTION.md](docs/training/transfer-contribution-2026-12-03/CONTRIBUTION.md), "Robustness and reproducibility").
- **Local HS-MC (3 seeds).** We reconstructed it with the authors' helper code.
  - Its access step was checked against the original source on 34 decision states, 762 candidate paths and 102 identical weighted draws ([hs-validation.json](docs/training/harare-adapted-gp-2026-12-02/measurements/hs-validation.json)).
  - Its means land near, but not on, the published row: Harare 11.33 / 0.627 / 4.79 against 13 / 0.62 / 5.31. This is another reason to report against the published values.
- **Local DRL-GNN** (3 seeds, 0.67% of the configured exposure) and a **cheapest-legal-segment control** are shown for transparency only.
- **Random-formula nulls (H3).** They use the same adapter, route generator, tie rule and seven features, so information and candidate routes are matched exactly; only the weights differ.
  - Gaussian null: random directions on standardised features.
  - Permutation null: C\*'s own standardised effective weights, shuffled across features.
  - What remains different: the nulls test the scorer only. They cannot say whether a different adapter would let game training matter.

## 4. Contribution and ablation

**Prior work used:**
- Zheng et al.'s benchmark environment, evaluator and HS-MC heuristic code.
- Brelsford et al.'s parcels.
- The game rules of Mini Motorways (Dinosaur Polo Club).
- The open-source MiniMotorwaysRL environment (https://github.com/KTK-Jadoo/mini_motorways_rl), which has A\* pathfinding but no trained agent.
- DEAP for GP, and pycma for CMA-ES.

**Team contributions:**
- The rebuilt simulator (C# core, .NET headless host).
- The A\*-proposal planner with evolved or tuned scoring rules.
- The route adapter, developed on Harare and frozen.
- The preregistered null-control protocol, with an offline verdict checker.
- Two independent per-segment KDD interfaces.
- The network-design and external-task adaptations.

**Ablation 1: the preregistered null (H3).** C\*'s percentile for each map and metric is in the null-percentile table of [tables/kdd.md](tables/kdd.md).

**Table 1. H3 (claim C3): does game training add signal beyond the route adapter? Preregistered verdicts** (generated: [tables/h3.md](tables/h3.md))

Rule (fixed in `protocol.json` before any null run): For each metric separately: game training adds signal on that metric if C*'s percentile is >= 0.95 under BOTH nulls on at least 3 of the 4 maps. Every metric gets a verdict and every verdict is reported.

| Metric | Maps passing | Count | Verdict |
|---|---|---|---|
| final_ad | Harare | 1 / 4 | **NOT supported** |
| first_access | none | 0 / 4 | **NOT supported** |
| unserved_area | none | 0 / 4 | **NOT supported** |
| cost | none | 0 / 4 | **NOT supported** |

**Table 2. Share of null draws whose final AD beats local HS-MC** (generated: [tables/h3.md](tables/h3.md))

| Map | Gaussian null | Permutation null |
|---|---|---|
| Harare | 0.044 | 0.160 |
| Cape Town A | 0.015 | 0.136 |
| Cape Town B | 0.013 | 0.107 |
| Mumbai | 0.017 | 0.123 |

**Table 2a. Final AD under the permutation null: share of draws at least as good as C\*** (generated: [tables/h3.md](tables/h3.md))

| Map | C* percentile (recorded) | 1 - percentile |
|---|---|---|
| Harare | 0.968 | 0.032 |
| Cape Town A | 0.900 | 0.100 |
| Cape Town B | 0.944 | 0.056 |
| Mumbai | 0.935 | 0.065 |

Exploratory, computed after the verdicts. The preregistered rule used the percentiles only. Pooled over the four maps: permutation draw i uses the same weights on every map, so per-map values are dependent and are not combined by Fisher's or Stouffer's method. Instead each draw's final AD is compared with C*'s by the sum over maps of log(draw AD / C* AD); draws with a sum <= 0 are at least as good as C*: 51 of 1000 draws (0.051). Source: `docs/training/transfer-contribution-2026-12-03/measurements/null`.

**Ablation 2: coefficient dose-response.** This analysis is exploratory and was run after the verdicts ([exploratory.json](docs/training/transfer-contribution-2026-12-03/measurements/exploratory.json), summarised in [CONTRIBUTION.md](docs/training/transfer-contribution-2026-12-03/CONTRIBUTION.md)).
- **C\* is exactly linear under the adapter.** The largest deviation is 9e-16 over 49,019 routes.
- **One weight dominates, but only after scaling.** In the game `shop_unassigned` counts unassigned shop demand; the adapter writes projected distance gain into it. C\*'s effective coefficient on it is 0.0103, only the fourth largest in magnitude (`pair_connected` is −0.0904). The adapter's distance-gain values spread widely, with a standard deviation of 19.28 over candidate routes against 0.50-1.09 for the other six features. Its standardised weight (0.198) is therefore the largest ([cstar-effective-weights.json](docs/training/transfer-contribution-2026-12-03/measurements/cstar-effective-weights.json)).
- **Most game inputs are silent.** The adapter sets 30 of the 43 terminals in C\*'s priority tree to zero; the other 13 receive route or map values (archive [METHODS.md](docs/training/harare-adapted-gp-2026-12-02/METHODS.md)).
- **Scaling that coefficient degrades AD, with access unchanged** (Harare / Cape Town A / Cape Town B / Mumbai):
  - C\* as trained: 0.532 / 1.032 / 1.490 / 1.576.
  - Coefficient x0.1: 0.576 / 1.488 / 2.492 / 1.670.
  - Coefficient x0.01: 0.779 / 1.668 / 2.601 / 1.924.
- **Permutations that put the largest weight on the same input do as well.** 138 of the 1,000 permutations do this, and among them C\* is ordinary (percentiles 0.775 / 0.283 / 0.594 / 0.529). Because the distance-gain input dominates only through the adapter's scale, a permutation that keeps the largest weight there ranks routes much as C\* does.
- **Reading (exploratory).** C\*'s edge over random directions comes mainly from one large positive coefficient on the distance-gain input. The adapter's unit choice sets its effect, and permutations that keep the largest weight on that input do about as well as C\*.

**Ablation 3: GP structure vs weight tuning (in game).**
- On the same planner and inputs, GP − CMA-ES = −4.7 [−22.9, +13.1] (Table 5).
- gp-7's dynamic-GP epochs raced 14 trees and inserted none ([gp7/README.md](evolved_rules/final/gp7/README.md)). The champion C\* is therefore a CMA-ES-tuned linear rule (cma-8's final mean).
- Structure search explains none of the result; the planner and the weights do.

**Ablation 4: tools and interface.**
- **Tools.** Turning traffic lights and roundabouts off changes C\* by +0.005 trips (Table 7). C\* places 0 lights and 0.0025 roundabouts per test game ([headline8.json](evolved_rules/final/gp8/headline8.json)). The tools go unused, so this ablation does not locate the skill.
- **Interface.** Without an adapter, raw C\* has no valid action on Harare: all 12 masked candidates tie on the three inputs that can be estimated ([harare-road-building-2026-12-02/README.md](docs/training/harare-road-building-2026-12-02/README.md)).

## 5. Data and test validity

**KDD data.** We use all four maps released with the benchmark: Harare = `Epworth_Demo`, Cape Town A = `CapeTown1`, Cape Town B = `CapeTown2`, Mumbai = `india`. The metrics are defined in the [H3 protocol](docs/training/transfer-contribution-2026-12-03/protocol.json):
- `first_access` (NR): the build at which no parcel lacks access.
- `final_ad` (AD): the official mean parcel-to-parcel road distance after the full budget.
- `cost` (SC): total road cost.
- `unserved_area`: the number of parcels still without access, summed over builds.

**What "held out" means.**
- The three non-Harare maps were held out from **adapter development** only.
- C\* never trained on any KDD map; it trained only in the game.
- Before the freeze, an interface audit inspected the schemas of all four layouts (recorded in the archive folder).
- C\*'s results on all four maps were seen before the H3 preregistration.
- Each method gives one deterministic plan per map, so inference comes from the null distributions and tie-rule sensitivity, not from seed variance.

**In-game evaluation units and seed blocks.** Maps are scenario seeds per city.

| Block | Seeds | Used for |
|---|---|---|
| Training (gp-7, cma-7, cma-8) | 0-999 per city | search only |
| Phase-2 validation / selection / test | 1500-1549 / 4000-4199 / 7000-7099 | gp-3 era ([final/README.md](evolved_rules/final/README.md)) |
| PPO head-to-head | 9000-9099 | once, both sides |
| gp-7 L choice / validation / test | 5100-5299 / 1550-1749 / 6100-6999 | [gp7/FREEZE.md](evolved_rules/final/gp7/FREEZE.md) |
| gp-8 validation / test | 9500-9549 / 9600-9799 per city | [gp8/FREEZE.md](evolved_rules/final/gp8/FREEZE.md) |
| gp-8 smoke and calibration | 9000-9019, 9900-9999 | never validation or test |

**Direct checks of material threats.**
1. **Seed leakage.**
   - **C\*'s lineage, rechecked.** We read every training seed in the `generations.jsonl` files of cma-7, gp-7 and cma-8 (596, 471 and 1,046 distinct seeds). None falls in 7000-7099, 9000-9099, 9500-9549 or 9600-9799.
   - **gp-3 era, documented but not rechecked.** The training seeds of `gp3_final` and `cma_final` were not logged. [final/README.md](evolved_rules/final/README.md) states that no GP rule had played the test maps 7000-7099 or the head-to-head maps before the test.
   - Disclosure: gp-8 smoke and calibration games used 9000-9019, which overlap the section 12 reruns. They did not select C\*, which was fixed by rule at the stop.
2. **Selection bias, found and fixed.**
   - gp-2's rule was the best of about 43 rule sets on the 50 validation maps. It scored 245.1 there but 240 on 100 unused maps.
   - Final selection therefore moved to 200 unused maps (4000-4199).
   - Picking the best of five there still flatters the winner (257.2), so we report the test value (245.9) instead ([final/README.md](evolved_rules/final/README.md)).
3. **Input integrity.** `verdicts.py` checks the archived C\* and HS-MC trajectories against the archive's sha256 manifest. It also checks every null draw's weights against the protocol's random generator, to under 1e-12.
4. **Chance selection in gp-10.** The best within-game switching cell (+12.96 trips) fell below the median of the best cell under sign-flip nulls (38.70). By the frozen rule, validation was therefore skipped ([g10/PILOT.md](evolved_rules/g10/PILOT.md)).

**Freezes.**
- `gp3_final` was locked on 2026-11-06 and `cma_final` on 2026-11-07, before the test and the head-to-head.
- gp-7 preregistration: [PREREGISTRATION.md](evolved_rules/final/gp7/PREREGISTRATION.md).
- gp-8 evaluation rule: commit c8dbd1b9.
- H3 protocol: commit f283c1b, before the aggregated null run.
- KDD adapter: frozen on Harare (archive `protocol.json`).

**Simulator validity.** Every in-game result is a claim about this simulator, not the commercial game.

**Table 3. Simulator fidelity against the two recorded LA games** (generated: [tables/simulator.md](tables/simulator.md))

| Recording | Real score | Build | Mean simulated score | Runs | Difference (%) |
|---|---|---|---|---|---|
| Development recording (replay v21d, 60 phase sets) | 835 | f31 | 795.4 | 60 | -4.7 |
| Development recording (replay v21d, 60 phase sets) | 835 | f34 | 752.7 | 60 | -9.9 |
| Second recording, fitted replay (60 phase sets fitted to this game) | 601 | f31 | 608.3 | 60 | +1.2 |
| Second recording, fitted replay (60 phase sets fitted to this game) | 601 | f34 | 591.5 | 60 | -1.6 |
| Second recording, fitted replay (60 phase sets fitted to this game) | 601 | f34, 0.1 s step | 582.0 | 60 | -3.2 |

The second recording's phase sets were fitted to that same game's score curve, so its agreement is in-sample. Source: `docs/training/fidelity-aya-2026-11-10/measurements`, `docs/training/la-game2-reconstruction-2026-11-12/measurements`.

- **835-trip LA recording.** This was the development target the rules were tuned toward. Build f34 scores 752.7 on it (−9.9%) and ends early.
- **601-trip recording.** It was reconstructed later and is replayed with 60 demand-phase sets fitted to that same game ([la-game2-reconstruction README](docs/training/la-game2-reconstruction-2026-11-12/README.md)). The network has about 20% extra road tiles and unlimited stock. Its −1.6% is therefore in-sample agreement, not validation.
- **Why f34 and not f31.** Build f31 is closer on both recordings. We kept f34 for rule parity:
  - its target braking ports the original game's code (decision 123);
  - its arrivals at a lot match the video: about 2.25 s on the last tile, against 2.5-2.6 s real. f31 takes 1.0 s.
- **Build used by each result.**
  - The PPO head-to-head and the 7000-7099 test ran on the engine of 2026-11-07, before the 8-9 November repairs.
  - gp-7 ran on f34.
  - **C\* was trained and tested on 2026-11-21.f35 with keyed randomness** ([VERSIONS.md](simulation/Docs/VERSIONS.md)). In keyed mode every random draw is keyed by seed, purpose and keys. f35's default stream mode reproduces f34's games exactly.

## 6. Results

**In game, H1.** `python evolved_rules/final/recompute_paired.py` recomputes these tables from the per-game rows.

**Table 4. GP vs PPO head-to-head, seeds 9000-9099 (GP-side code commit 99d980bf, published as ee725e1c)** (generated: [tables/ingame.md](tables/ingame.md))

| Policy | n | Mean trips | Median trips | Replays verified |
|---|---|---|---|---|
| GP (gp3_final) | 100 | 245.35 | 258.0 | 100/100 |
| PPO deterministic | 100 | 193.44 | 165.5 | not recorded |
| PPO sampled | 100 | 200.70 | 191.5 | not recorded |

| Comparison (A − B) | n | Mean diff | 95% BCa CI | 95% paired-t CI | Wilcoxon p (two-sided) | A better / worse / tied |
|---|---|---|---|---|---|---|
| GP (gp3_final) − PPO deterministic | 100 | +51.9 | [+31.7, +73.3] | [+30.6, +73.2] | 4e-06 | 66 / 34 / 0 |
| GP (gp3_final) − PPO sampled | 100 | +44.6 | [+24.9, +64.1] | [+24.4, +64.9] | 2.5e-05 | 70 / 29 / 1 |

One GP policy against one MaskablePPO checkpoint (`final/ppo/validation-best.zip`); the two were trained at unequal and partly unrecorded budgets, so this compares two policies, not two methods. PPO replays are not verified by its evaluator. Source: `evolved_rules/final/h2h_ppo_9000-9099.json`.

**Table 5. One-time test, seeds 7000-7099 (GP-side code commit 1e394801, published as c3e6c296)** (generated: [tables/ingame.md](tables/ingame.md))

| Policy | n | Mean trips | Median trips | Replays verified |
|---|---|---|---|---|
| GP (gp3_final) | 100 | 245.87 | 252.5 | 100/100 |
| CMA-ES (cma_final) | 100 | 250.60 | 250.0 | 100/100 |
| Hand rule | 100 | 170.75 | 149.0 | 100/100 |
| Separated rule | 100 | 216.27 | 207.5 | 100/100 |

| Comparison (A − B) | n | Mean diff | 95% BCa CI | 95% paired-t CI | Wilcoxon p (two-sided) | A better / worse / tied |
|---|---|---|---|---|---|---|
| GP (gp3_final) − Hand rule | 100 | +75.1 | [+54.8, +95.5] | [+54.4, +95.9] | 3.4e-10 | 83 / 17 / 0 |
| GP (gp3_final) − CMA-ES (cma_final) | 100 | -4.7 | [-22.9, +13.1] | [-23.2, +13.7] | 0.64 | 46 / 53 / 1 |
| GP (gp3_final) − Separated rule | 100 | +29.6 | [+9.9, +49.5] | [+9.5, +49.7] | 0.0057 | 63 / 36 / 1 |
| CMA-ES (cma_final) − Hand rule | 100 | +79.8 | [+58.8, +100.3] | [+58.8, +100.9] | 3.6e-10 | 80 / 20 / 0 |
| Separated rule − Hand rule | 100 | +45.5 | [+24.0, +67.3] | [+23.6, +67.5] | 8.9e-05 | 69 / 30 / 1 |

Each policy played each map once. Source: `evolved_rules/final/test_7000-7099.json`.

**Table 6. gp-7 preregistered headline (LA, test n as recorded)** (generated: [tables/ingame.md](tables/ingame.md))

| Comparison | n | Mean diff | CI | p | Means |
|---|---|---|---|---|---|
| gp7_final − L (test) | 900 | +256.5 | BCa90 [+232.2, +280.5] | one-sided t 6.4e-60 | 1243.2 vs 986.7 |
| gp7_final − hand (test) | 900 | +673.6 | BCa90 [+652.5, +694.9] | Holm 5.6e-276 | hand 569.6 |
| gp7_final − cma7_final (validation) | 200 | +23.7 | BCa95 [-38.1, +85.9] | two-sided t 0.46 | gp7_final = cma-7 gen-53 mean; cma7_final = gen-73 mean; ledgers 16,976 vs 22,128 charged games (23% apart) |

Decision: one-sided paired t p = 6.369e-60 < 0.05. Source: `evolved_rules/final/gp7/headline7.json`.

**Detection limits.**
- **n = 100.** A 100-seed test detects about 25-30 trips ([final/README.md](evolved_rules/final/README.md)).
- **gp-8.** Per-city SDs are 280.6-407.5 trips ([headline8.json](evolved_rules/final/gp8/headline8.json)). At 80% power and two-sided alpha 0.05 (2.8 SD / sqrt(n)), the detection limit is 55-81 trips per city at n = 200, and 34 trips pooled at n = 800.
- **Reading.** The LA (−22.5) and Tokyo (−8.6) differences are inconclusive, not evidence of harm.

**In game, H4.**

**Table 7. Four-city C* vs LA-only B7 (gp-8 preregistered headline, simulator 2026-11-21.f35, keyed randomness)** (generated: [tables/cities.md](tables/cities.md))

| Panel | n | C* mean | B7 (or off) mean | Mean diff | CI | p | Holm p |
|---|---|---|---|---|---|---|---|
| All four cities (headline) | 800 | 1092.3 | 1058.5 | +33.8 | BCa90 [+14.0, +54.2] | one-sided t 0.0029 | – |
| test LosAngeles | 200 | 1281.0 | 1303.5 | -22.5 | not recorded | two-sided t 0.35 | 0.96 |
| test Beijing | 200 | 965.2 | 867.6 | +97.7 | not recorded | two-sided t 0.00085 | 0.0042 |
| test Tokyo | 200 | 825.0 | 833.6 | -8.6 | not recorded | two-sided t 0.67 | 0.96 |
| test DarEsSalaam | 200 | 1298.1 | 1229.5 | +68.7 | not recorded | two-sided t 0.0036 | 0.014 |
| validation (C* − C* with tools off) | 200 | 1110.9 | 1110.9 | +0.005 | not recorded | two-sided t 0.32 | 0.96 |

Decision recorded: C* > B7. Per-city intervals are not in the record. The four-city gain did not replicate on the fresh 24-map check (robustness.md): -146.0 trips, seed-block bootstrap interval [-310.1, +10.1], paired t-test 95% CI [-284.3, -7.7], p = 0.039. That check is small (n = 24 maps in 6 seed blocks) and ran on a different runtime revision; its own README calls it insufficient to overturn this test. Source: `evolved_rules/final/gp8/headline8.json`, `docs/training/gp8-external-test-2026-12-01/summary.json`, `docs/training/gp8-external-test-2026-12-01/local.jsonl`.

**On the KDD maps, H2.** Tallies round our value to the published precision and compare it with the published value.

Our goal was to compare our planner directly with the published baselines in Table 3 of Zheng et al. We therefore evaluated it on all four settlement maps released with the benchmark, using the same road-segment budget and the same three metrics. These choices were part of our evaluation plan and allow each result to be compared with its published baseline on the same map and under the same construction limit.

**Table 8. KDD 2023 settlement road planning: archived single configuration, four official maps** (generated: [tables/kdd.md](tables/kdd.md))

NR = segments built until every parcel has access (first access), AD = final mean travel distance, SC = final total road cost; lower is better. Local rows are this project's runs (HS-MC and GNN: mean of seeds 0-2; the local GNN's training budget is in the archive's training-budget.json). Published rows are KDD 2023 Table 3 (rounded as published). Ours = GP-MO, our multi-objective GP planner (gp8.2 run 1, generation 7): it starts from C* and was tuned further in the game with objective82 (average distance 0.35, cost 0.25, roads 0.20, trips 0.20, trips at least 0.85 of C*'s). We ran two gp8.2 models on these maps, run 1 generation 7 and run1d generation 27, each once per map through the same route adapter, unchanged. Generation 7 is reported as the headline and generation 27 alongside it (results.md); that choice was made after both results were known.

| Map | Method | NR | AD | SC |
|---|---|---|---|---|
| Harare | **GP-MO (ours)** through the route adapter | 10 | 0.547 | 4.39 |
| Harare | GP-MO (ours), ties broken last (robustness check) | 10 | 0.547 | 4.39 |
| Harare | C* (trips-only, before GP-MO) through the route adapter | 10 | 0.532 | 4.54 |
| Harare | C*, ties broken last (preregistered descriptive tie test) | 10 | 0.545 | 4.49 |
| Harare | Cheapest legal segment (control) | 11 | 0.840 | 3.85 |
| Harare | HS-MC, local reconstruction | 11.33 | 0.627 | 4.79 |
| Harare | DRL-GNN, local reproduction (reduced budget, see training-budget.json) | 10 | 0.557 | 4.77 |
| Harare | HS-MC, published | 13 | 0.62 | 5.31 |
| Harare | DRL-GNN, published | 9 | 0.50 | 4.60 |
| Cape Town A | **GP-MO (ours)** through the route adapter | 13 | 0.991 | 9.00 |
| Cape Town A | GP-MO (ours), ties broken last (robustness check) | 13 | 0.987 | 8.95 |
| Cape Town A | C* (trips-only, before GP-MO) through the route adapter | 13 | 1.032 | 8.81 |
| Cape Town A | C*, ties broken last (preregistered descriptive tie test) | 13 | 0.994 | 8.90 |
| Cape Town A | Cheapest legal segment (control) | 14 | 1.809 | 7.23 |
| Cape Town A | HS-MC, local reconstruction | 14.67 | 1.092 | 8.79 |
| Cape Town A | DRL-GNN, local reproduction (reduced budget, see training-budget.json) | 14 | 1.119 | 8.52 |
| Cape Town A | HS-MC, published | 16 | 1.09 | 9.09 |
| Cape Town A | DRL-GNN, published | 13 | 0.93 | 8.24 |
| Cape Town B | **GP-MO (ours)** through the route adapter | 30 | 1.438 | 17.27 |
| Cape Town B | GP-MO (ours), ties broken last (robustness check) | 30 | 1.438 | 17.27 |
| Cape Town B | C* (trips-only, before GP-MO) through the route adapter | 29 | 1.490 | 17.53 |
| Cape Town B | C*, ties broken last (preregistered descriptive tie test) | 29 | 1.510 | 17.61 |
| Cape Town B | Cheapest legal segment (control) | 35 | 2.216 | 14.29 |
| Cape Town B | HS-MC, local reconstruction | 32.67 | 1.556 | 17.36 |
| Cape Town B | DRL-GNN, local reproduction (reduced budget, see training-budget.json) | 32.67 | 1.648 | 16.21 |
| Cape Town B | HS-MC, published | 37 | 1.55 | 16.98 |
| Cape Town B | DRL-GNN, published | 31 | 1.51 | 15.62 |
| Mumbai | **GP-MO (ours)** through the route adapter | 32 | 1.558 | 22.98 |
| Mumbai | GP-MO (ours), ties broken last (robustness check) | 32 | 1.514 | 23.02 |
| Mumbai | C* (trips-only, before GP-MO) through the route adapter | 32 | 1.576 | 22.67 |
| Mumbai | C*, ties broken last (preregistered descriptive tie test) | 32 | 1.595 | 22.43 |
| Mumbai | Cheapest legal segment (control) | 45 | 2.812 | 19.28 |
| Mumbai | HS-MC, local reconstruction | 37.67 | 1.637 | 22.68 |
| Mumbai | DRL-GNN, local reproduction (reduced budget, see training-budget.json) | 30 | 1.573 | 22.82 |
| Mumbai | HS-MC, published | 43 | 1.61 | 23.00 |
| Mumbai | DRL-GNN, published | 29 | 1.51 | 22.82 |

Source: `docs/training/harare-adapted-gp-2026-12-02/measurements`, `docs/training/transfer-contribution-2026-12-03/measurements`, `docs/training/kdd-2023-table3-published.json`. Published rows: `published_hsmc` and `published_gnn` in the published-values record.

**Table 9. Tallies** (generated: [tables/kdd.md](tables/kdd.md))

Rule: our value rounded to the published precision (NR as an integer, AD and SC to 2 decimals) against the published value; lower wins, equal ties. 12 comparisons = 3 metrics x 4 maps.

| Comparison | wins / ties / losses (12) |
|---|---|
| GP-MO (ours) vs published HS-MC | 11 / 0 / 1 |
| GP-MO (ours) vs published DRL-GNN | 3 / 1 / 8 |
| C* (before GP-MO) vs published HS-MC | 11 / 0 / 1 |
| C* (before GP-MO) vs published DRL-GNN | 4 / 1 / 7 |

- **Ours, GP-MO (exploratory).** GP-MO, our multi-objective GP planner, is gp8.2 run 1 after generation 7. It starts from C\* and was tuned further in the game with objective82: average distance 0.35, cost 0.25, roads 0.20, trips 0.20, with trips held at least 0.85 of C\*'s. We ran two gp8.2 models on these maps, run 1 generation 7 and run1d generation 27, each once per map through the same adapter, unchanged. Generation 7 is reported as the headline and generation 27 alongside it; that choice was made after both results were known.
  - Against C\*, AD is lower on 3 of 4 maps: Cape Town A 0.991 vs 1.032, Cape Town B 1.438 vs 1.490, Mumbai 1.558 vs 1.576. The mean is 1.133 against 1.158. Cost is lower on Harare and Cape Town B and higher on the other two, with about the same mean.
  - Tallies: 11 / 0 / 1 against published HS-MC and 3 / 1 / 8 against the published GNN. It beats the published GNN on Cape Town B distance (1.438 vs 1.51) and access (30 builds vs 31), and on Harare cost (4.39 vs 4.60).
  - With ties broken last, its mean AD is 1.122.
  - Generation 27, the gp8.2 model with the best in-game score, gives mean AD 1.107 at a higher cost (tallies 9 / 0 / 3 and 3 / 1 / 8). Both models are in [results.md](docs/training/gp82-kdd-2026-12-04/results.md).
  - The preregistered H3 test (section 4) was fixed for C\* before GP-MO existed, so H3 and its percentiles apply to C\* only.
  - Full per-harness results: [docs/training/gp82-kdd-2026-12-04/results.md](docs/training/gp82-kdd-2026-12-04/results.md).
- **Against published HS-MC:** C\*'s AD is lower on 4 of 4 maps.
- **Against the published GNN:** C\* wins on Cape Town B access, on Cape Town B distance (1.490 vs 1.51), and on cost in Harare and Mumbai. It ties Cape Town A access and loses the other 7 cells.
- **With ties broken the other way:** the tally is unchanged against HS-MC (11/0/1) and becomes 3/2/7 against the GNN, because Cape Town B AD rounds to 1.51. We computed this from the tie-last rows above, using the same rounding rule.
- **Planning time:** 2.6 / 2.9 / 27.6 / 50.4 s per map in the regeneration run, with no training ([regen-timing.json](docs/training/transfer-contribution-2026-12-03/measurements/regen-timing.json)).
- **A held-out case.** Harare was the adapter's development map, so the clean case is one of the three held-out maps. On Cape Town B, C\* reaches full access after 29 builds, against 37 for published HS-MC and 31 for the published GNN. Its AD is 1.490, against 1.55 and 1.51, but its cost is higher (17.53 against 16.98 and 15.62). Under the reversed tie rule its AD is 1.510, a tie with the GNN at the published precision (Table 8).

**H3** (section 4): not supported on any metric; borderline on final AD under the permutation null (Table 2a).

## 7. Failures and rival explanations

The main rival explanation, "the adapter does the work", was tested directly (H3) and followed up (section 4, ablation 2). The boundaries we found follow. "GP8" in these generated tables means C\*'s rule (gp-8's champion, `evolved_rules/final/gp8/challengers/cstar.txt`).

**A different interface gives a different answer.** Two independent per-segment interfaces give C\* single segments instead of complete routes: Yehya Ghosn's `kdd_gp8` and Mohammad Jaffal's `parcel_eval`. Through both, C\* has higher AD than the published GNN on every map. The archived result therefore depends on the route adapter.

**Table 10. C* through two independent per-segment interfaces (NR / AD / SC)** (generated: [tables/robustness.md](tables/robustness.md))

| Map | kdd_gp8 harness | parcel_eval (50% budget stop) | DRL-GNN, published |
|---|---|---|---|
| Harare | 9 / 0.819 / 7.40 | 10 / 0.88 / 4.32 | 9 / 0.50 / 4.60 |
| Cape Town A | 14 / 1.367 / 12.11 | 14 / 1.68 / 7.60 | 13 / 0.93 / 8.24 |
| Cape Town B | 39 / 2.103 / 23.27 | 34 / 2.04 / 14.52 | 31 / 1.51 / 15.62 |
| Mumbai | 31 / 2.104 / 29.15 | 39 / 2.40 / 20.56 | 29 / 1.51 / 22.82 |

The two interfaces use different features and candidate segments, so their numbers differ. Source: `docs/training/kdd-gp8-harare/result.json`, `docs/training/kdd-gp8-harare/CapeTown1-result.json`, `docs/training/kdd-gp8-harare/CapeTown2-result.json`, `docs/training/kdd-gp8-harare/india-result.json`, `docs/training/gp8-external-test-2026-12-01/parcels.json`.

**Other road-network tasks.**
- **Sioux Falls network design (DNDP), 25% budget.**
  - C\* never finds the minimum travel-time design; LeBlanc's method finds it 10/10.
  - C\* runs 7.7x faster than greedy, at +10.61% travel time.
  - In the ranking ablation on the fresh 20-project family, cheapest-first beats C\*'s ranking 9 of 10 times.
- **DNDP, 50% budget.** A separate study with a different adapter has C\* beat cheapest-first on 1 design and tie 9. The budget, adapter and scoring differ, so the two results do not contradict each other ([dndp README](docs/training/dndp-2026-12-01/README.md)).
- **Lane widening.** A widen-the-most-congested-road rule beats C\* in every case.

**Table 11. Sioux Falls DNDP, 10-project instances, 25% budget (held out: IDs 3-10)** (generated: [tables/robustness.md](tables/robustness.md))

| Quantity | Value | File in `docs/training/dndp-2026-12-01/` |
|---|---|---|
| GP8 plans matching the exhaustive minimum travel time | 0 / 10 | construction-cost-comparison.csv |
| LeBlanc plans matching the exhaustive minimum (IDs 1-10) | 10 / 10 | leblanc-rest.jsonl, development-target.jsonl (leblanc rows), exhaustive-designs.csv |
| Median GP8 travel time above LeBlanc, IDs 3-10 (%) | +10.88 | rest-results.csv |
| Median GP8 travel time above greedy, IDs 3-10 (%) | +10.61 | rest-results.csv |
| Median runtime ratio greedy / GP8, IDs 3-10 (x) | 7.70 | rest-results.csv |

**Table 12. DNDP ranking ablation (GP8 ranking vs two control rankings, same budget rule)** (generated: [tables/robustness.md](tables/robustness.md))

| Instances | Control ranking | n | GP8 wins / ties / losses (travel time, tol 1e-4) | Median GP8 travel time above control (%) |
|---|---|---|---|---|
| 10-project | cheapest | 10 | 4 / 1 / 5 | +2.41 |
| 10-project | demand_per_cost | 10 | 0 / 9 / 1 | +0.00 |
| 20-project | cheapest | 10 | 1 / 0 / 9 | +12.25 |
| 20-project | demand_per_cost | 10 | 0 / 5 / 5 | +1.06 |

Positive = GP8 worse. Source: `docs/training/dndp-2026-12-01/ranking-pairs.csv`.

**Table 13. Sioux Falls DNDP at 50% budget (separate study: different budget, adapter and scoring)** (generated: [tables/robustness.md](tables/robustness.md))

| Quantity | Value |
|---|---|
| Mean total travel time: GP8 / cheapest-first / unchanged network | 6016.45 / 6039.27 / 7480.23 |
| GP8 vs cheapest-first, wins / ties / losses (4-decimal tolerance) | 1 / 9 / 0 |
| GP8 mean gap above the paper's NLP value for its design (%) | +9.50 |

Source: `docs/training/gp8-external-test-2026-12-01/traffic.json`.

**Table 14. Sioux Falls lane widening (frozen C* diagnostic vs widen-most-congested rule)** (generated: [tables/robustness.md](tables/robustness.md))

| Case | Lanes | C* diagnostic gap to exact minimum (%) | Congestion rule gap (%) |
|---|---|---|---|
| base | 10 | 5.254 | 0.386 |
| budget6 | 6 | 4.283 | 0.197 |
| budget8 | 8 | 4.511 | 0.348 |
| demand41 | 10 | 5.745 | 0.207 |
| demand73_budget8 | 8 | 4.111 | 0.651 |

Source: `docs/training/sioux-falls-frozen-gp-2026-12-02/cases.json`.

**Where C\* is roughly level:**
- Steiner-tree construction, where it is level with nearest-terminal greedy.
- An external synthetic Mini Motorways suite, where it ranks third of four.

**Table 15. Steiner-tree construction (GP8 route priority vs nearest-terminal greedy)** (generated: [tables/robustness.md](tables/robustness.md))

| Benchmark | Instances | Optima hit GP8 / greedy | Mean excess over optimum % GP8 / greedy | GP8 wins / ties / losses |
|---|---|---|---|---|
| PACE 2018 Track 1 | 200 | 18 / 17 | 4.57 / 4.61 | 8 / 179 / 13 |
| SteinLib B and C | 38 | 8 / 8 | 2.57 / 3.05 | 12 / 24 / 2 |
| Online Steiner, graph 0 | 10 sequences | not recorded | not recorded | identical total cost on 10 / 10 |

Source: `docs/training/gp8-external-test-2026-12-01/steiner.json`, `docs/training/gp8-external-test-2026-12-01/steinlib.json`, `docs/training/gp8-external-test-2026-12-01/online.json`.

**Table 16. External S18-H synthetic Mini Motorways suite** (generated: [tables/robustness.md](tables/robustness.md))

| Entrant | Mean deliveries | Median | Episodes surviving to decision 600 |
|---|---|---|---|
| A greedy | 148.03 | 163.0 | 24 |
| B resource | 154.81 | 168.5 | 27 |
| B+ | 156.58 | 175.5 | 28 |
| GP8 route+hold | 151.03 | 176.5 | 28 |

GP8 here is C*'s route priority and build threshold inside B+'s executor. Source: `docs/training/gp8-external-test-2026-12-01/summary.json`.

**In-game boundaries.**
- **24-map replication check.** The four-city gain did not replicate on a fresh 24-map check: −146.0 trips, 9 wins and 15 losses. The seed-block bootstrap interval is [−310.1, +10.1]; a paired t-test over the 24 maps gives 95% CI [−284.3, −7.7], p = 0.039, treating the maps as independent although they share six seed IDs. The longest game lasted 1,697.4 simulated s, so the 86,400 s watchdog never bound. The check is small and ran on a different runtime revision, and its own [README](docs/training/gp8-external-test-2026-12-01/README.md) calls it insufficient to overturn the larger test.
- **Only two cities.** In the headline itself, only Beijing (+97.7, Holm p 0.0042) and Dar es Salaam (+68.7, Holm p 0.014) are significant (Table 7).
- **London.** London has trains and stations, which the planner never saw. Its one smoke game (gp-7 final, f35 stream) ended at 184 s with 6 trips. London was never retested, so no result covers it ([gp8/FREEZE.md](evolved_rules/final/gp8/FREEZE.md)).

**Table 17. Fresh 24-map check in our simulator: full GP8 (C*) vs B7** (generated: [tables/robustness.md](tables/robustness.md))

| n | C* mean | B7 mean | Paired mean | Seed-block 95% interval | C* wins / ties / losses | City mean differences |
|---|---|---|---|---|---|---|
| 24 | 975.79 | 1121.79 | -146.0 | [-310.1, +10.1] | 9 / 0 / 15 | Beijing -292.2, DarEsSalaam -28.8, LosAngeles -79.3, Tokyo -183.7 |

The four-city gain of the 800-map gp-8 headline (cities.md) did not replicate here. The seed-block bootstrap interval (whole seed IDs resampled, as in summarize.py) includes 0. A paired t-test over the 24 maps gives -146.0, 95% CI [-284.3, -7.7], two-sided p = 0.039; it treats the maps as independent although they share six seed IDs. The longest game lasted 1,697.4 simulated s, far below the 86,400 s watchdog, which therefore never bound. The check is small (n = 24 maps in 6 seed blocks) and ran on a different runtime revision; the study's own README calls it insufficient to overturn the larger test. Source: `docs/training/gp8-external-test-2026-12-01/summary.json`, `docs/training/gp8-external-test-2026-12-01/local.jsonl`.

**Learning-method failures.**
- **StrokeQ** ([SUMMARY-plan2.md](strokeq/SUMMARY-plan2.md); [tables/strokeq.md](tables/strokeq.md)).
  - The imitation student never matched its teacher: −223.4 [−261.0, −186.9].
  - DAgger beat a matched behaviour-cloning control by +53.5 [+13.5, +91.8] on the single-seed FINAL panel.
  - The preregistered seed-averaged replication gave +7.2 [−11.1, +25.3] and was not accepted.
- **gp-10: judging edits within a game** ([EXPERIMENTS.md](evolved_rules/EXPERIMENTS.md), 2026-11-30 entries; [g10/PILOT.md](evolved_rules/g10/PILOT.md)).
  - One nudge moves final trips by SD 230-250, and 92-98% of an edit's effect lies in which game ends first.
  - Trained and nonlinear judges explain at most 3% of which games an edit hurts, even with the unchanged twin, and at most 0.4% without it.
  - A judge that could actually be deployed ranks hurt games at chance (AUC about 0.53).
  - The preregistered mid-game swap gave −14.2 (SE 17.8) on 200 fresh maps.
  - The trigger gate's best cell fell below its null median, and the late-game pilot gave −5.3 (SE 5.6).

**Remaining uncertainty.**
- Whether any adapter design lets game training matter; the nulls hold the route generator fixed.
- Whether multi-city training helps on unseen cities; London is untested.
- The size, and possibly the sign, of the in-game multi-city gain, given the failed 24-map replication check.

## 8. Operating constraint

The operating constraint is the construction limit: the same road-segment budget used in the paper's main comparison, Table 3 of Zheng et al. NR, AD and SC are the outcomes measured under that budget. Planning time per map is the operating cost that motivates the question: C\* plans a map in 2.6 / 2.9 / 27.6 / 50.4 s, against an estimated 14.6 CPU-hours of DRL-GNN training per Harare seed, extrapolated from a sizing run (section 1). The paper's separate construction-cost experiments are outside this comparison. We did not vary the KDD budget itself in this report. The evidence on behaviour under a changed budget comes from the Sioux Falls lane-widening and network-design studies below.

**Why the KDD budget is held at the Table 3 value.**
- **It is the only budget with published baselines.** HS-MC and DRL-GNN are published only at the Table 3 budget. At any other budget there is no published row to compare with, and our local reconstructions already differ from the published values at the Table 3 budget (Table 8). Varying the budget would therefore replace a direct comparison with an unanchored one.
- **The constraint is varied where a ground truth exists.**
  - On Sioux Falls, the lane budget takes three levels (10, 8 and 6 lanes), each scored against the exact minimum.
  - On network design, the budget takes two levels (25% and 50%).
  - These are the settings where a change of constraint can be judged against a known optimum or a published family of instances.
- **The changed-constraint results change the recommendation.** Under tighter or cost-denominated budgets, C\* was no better than budget-aware controls (below). The conditions for use are therefore limited to the Table 3 budget on these four maps.

**How the budget enters each experiment.**
- **In the game:** a finite stock of road tiles and bridges.
- **On the KDD maps:** a segment budget of half the initially unbuilt edges (archive [protocol.json](docs/training/harare-adapted-gp-2026-12-02/protocol.json)).
- **On Sioux Falls:** a lane budget and a project-cost budget.

**Measured effect under realistic conditions.**
- **Game: the budget is not what binds.** Source: [final/README.md](evolved_rules/final/README.md).
  - In an autopsy of 20 games, car shortage ended 13, slow arrival 5 and unreachable cars 2; none ran out of tiles.
  - Every rule earns 2.6-2.8 trips per tile.
  - GP ends with 24 tiles left on average and CMA-ES with 48. GP's extra trips come from using more of the supply, not from using it better.
- **KDD: C\* spends more than the published GNN on the two Cape Town maps** (8.81 vs 8.24; 17.53 vs 15.62) and less on Harare and Mumbai (Table 8).

**Changing the constraint.**
- **Sioux Falls lane budget, 10 → 8 → 6 lanes.** C\* loses to the congestion rule at every budget: 5.254%, 4.511% and 4.283% above the exact minimum, against 0.386%, 0.348% and 0.197% (Table 14).
- **DNDP budget, 25% vs 50%.**
  - At 25%, C\*'s ranking loses to cheapest-first on the 20-project family (1/0/9) and splits the 10-project family (4/1/5).
  - At 50%, with a different adapter, it is level (1/9/0).
- **KDD at a smaller budget (approximation from the committed plans).** We cut each committed full-budget plan after 50% and 75% of its segments and read full access and road cost at that point (Table 15a). All three planners reach full access within half the Table 3 budget on every map. C\* and GP-MO keep that result when the budget is halved; at the 50% and 75% cuts, local HS-MC has built more cheaply on every map.
  - **Why this is an approximation:** the adapter checks that a route fits the remaining budget, so a planner given a smaller budget from the start could choose differently. Final distance is recorded only at the end of a plan, so AD is not shown. A rerun at a changed budget needs a changed environment configuration and is not in this report.

**Table 15a. Plan prefixes at 50%, 75% and 100% of the Table 3 budget: full access reached?, road cost so far** (from `harare-adapted-gp-2026-12-02/measurements` and `gp82-kdd-2026-12-04/measurements`)

| Map | Plan | Budget (segments) | 50% of budget | 75% of budget | 100% (Table 3) |
|---|---|---|---|---|---|
| Harare | C\* | 33 | yes, SC 2.45 | yes, SC 3.42 | yes, SC 4.54 |
| Harare | GP-MO | 33 | yes, SC 2.29 | yes, SC 3.33 | yes, SC 4.39 |
| Harare | HS-MC, local (seed 0) | 33 | yes, SC 2.16 | yes, SC 3.16 | yes, SC 4.68 |
| Cape Town A | C\* | 38 | yes, SC 4.66 | yes, SC 7.10 | yes, SC 8.81 |
| Cape Town A | GP-MO | 38 | yes, SC 4.66 | yes, SC 7.30 | yes, SC 9.00 |
| Cape Town A | HS-MC, local (seed 0) | 38 | yes, SC 4.17 | yes, SC 6.42 | yes, SC 8.51 |
| Cape Town B | C\* | 72 | yes, SC 9.02 | yes, SC 12.99 | yes, SC 17.53 |
| Cape Town B | GP-MO | 72 | yes, SC 8.56 | yes, SC 13.14 | yes, SC 17.27 |
| Cape Town B | HS-MC, local (seed 0) | 72 | yes, SC 7.81 | yes, SC 12.60 | yes, SC 17.11 |
| Mumbai | C\* | 87 | yes, SC 11.18 | yes, SC 17.38 | yes, SC 22.67 |
| Mumbai | GP-MO | 87 | yes, SC 11.18 | yes, SC 17.84 | yes, SC 22.98 |
| Mumbai | HS-MC, local (seed 0) | 87 | yes, SC 10.60 | yes, SC 16.90 | yes, SC 22.64 |

**Conditions for use.**
- The KDD comparison with the published baselines holds at the half-edge segment budget on these four maps. The plan-prefix approximation (Table 15a) shows full access retained at half that budget.
- In every setting we tested with tighter or cost-denominated budgets, C\* was no better than basic budget-aware controls (congestion rule, cheapest-first, greedy).

## 9. Responsible ML

**1. Data provenance.**
- We use all four maps released with the KDD 2023 benchmark, a public release built from the parcel data of Brelsford et al. [2].
- The released files describe parcel and road geometry only. They contain no personal data.
- We use the maps only to evaluate. No planner in this report was trained or tuned on them: C\* and GP-MO were trained in the game, and the route adapter was frozen on Harare before the other three maps were run.

**2. Representativeness.**
- **Coverage.** The four maps come from three countries: Harare (Zimbabwe), two Cape Town settlements (South Africa) and Mumbai (India). They span 33 to 87 budgeted segments.
- **What the metrics leave out.** The KDD metrics are graph distances between parcels, segment counts and road cost in graph units ([protocol.json](docs/training/transfer-contribution-2026-12-03/protocol.json)). There are no observed trips, no resident preferences and no measure of land take or displacement. A plan that scores well can still serve people badly.
- **What this limits.** Results may not hold for settlement layouts unlike these four, so every conclusion in this report is limited to maps like them.

**3. Compute cost.**
- **GNN.** Per-map training projects to about 14.6 CPU-hours per Harare seed (section 1).
- **C\*.** It plans a map in 2.6-50.4 s. Its training cost about 30,000 simulated games (cma-8: 29,992 games, 90.7 h of wall clock; section 3), on top of the gp-7 lineage (574 and 393 worker-hours). That cost is paid once: the frozen rule is reused on every map, whereas per-map training is repeated for each new map.
- **H3 control.** It adds 8,000 plans (1,000 draws x 2 nulls x 4 maps).

**Most consequential risk and its audit.**
- **The risk.** A plan that looks good on average can leave some parcels without road access for much longer than others.
- **The audit.** Each archived build records how many parcels still lack access, so we measured how long parcels wait: the number of parcels without access, summed over builds (Table 17a). This uses the committed trajectories; no new runs were needed.
- **The finding.**
  - GP-MO and C\* leave parcels waiting less than local HS-MC and the cheapest-segment control on all four maps.
  - C\* waits less than the local GNN on three maps. The local GNN is lower on Mumbai (686.3 vs 702).
  - GP-MO ties C\* for the lowest value on Harare (51). It matches C\* on Cape Town A and Mumbai (84 vs 83, 701 vs 702). On Cape Town B it waits longer than C\* (474 vs 445), but less than every baseline.
  - The published GNN reaches full access sooner on Harare (9 vs 10) and Mumbai (29 vs 32).
- **What this limits.** We report access timing next to the average-distance metrics, and we do not claim a planner is better for residents on average distance alone.

**Table 17a. Parcel waiting: parcels without road access, summed over builds (unserved_area)** (generated: [tables/kdd.md](tables/kdd.md))

Lower means parcels wait fewer builds for access. Each archived build records how many parcels still lack access; the sum over a plan's builds is the area under the parcels-waiting curve. Local HS-MC and GNN: mean of seeds 0-2. The published Table 3 has no such column.

| Method | Harare | Cape Town A | Cape Town B | Mumbai |
|---|---|---|---|---|
| GP-MO (ours) through the route adapter | 51 | 84 | 474 | 701 |
| C* through the route adapter | 51 | 83 | 445 | 702 |
| HS-MC, local reconstruction | 61.3 | 100.3 | 527.7 | 879 |
| DRL-GNN, local reproduction | 52 | 91 | 517 | 686.3 |
| Cheapest legal segment (control) | 62 | 92 | 575 | 1140 |

Source: `docs/training/harare-adapted-gp-2026-12-02/measurements`, `docs/training/gp82-kdd-2026-12-04/measurements`.

## 10. Robustness of the claim

| Change | Effect on the claim | Source |
|---|---|---|
| Tie rule reversed (first-tied → last-tied route) | Access unchanged; AD moves by up to 4%; tally vs HS-MC stays 11/0/1, vs GNN becomes 3/2/7 | Table 18; [tables/kdd.md](tables/kdd.md) |
| Per-segment interface instead of route adapter (two implementations) | C\* AD above the published GNN on 4/4 maps in both | Table 10 |
| Adapter units (coefficient x0.1, x0.01) | At x0.01, AD moves most of the way to the Gaussian-null median on Harare, Cape Town A and Cape Town B; on Mumbai only about a third of the way (1.576 → 1.924 vs median 2.614) | section 4; [tables/kdd.md](tables/kdd.md) |
| No adapter | No valid action | section 4 |
| Simulator build (2026-11-07 → .7, version 2026-11-08.7) | GP − separated +29.6 → −4.1; GP − CMA-ES stays a tie | Table 19 |
| Simulator build f34 | CMA-ES final leads GP final by +149.5 [+54.1, +235.9] | [final/README.md](evolved_rules/final/README.md) (EXPERIMENTS.md, 2026-11-12) |
| Fresh seed panel (24 maps) | The four-city gain did not replicate: −146.0, seed-block bootstrap [−310.1, +10.1], paired t 95% CI [−284.3, −7.7], p = 0.039; 24 maps in 6 seed blocks, different runtime revision; its README calls it insufficient to overturn the 800-map test | Table 17 |
| City | Gain holds in Beijing and Dar es Salaam only | Table 7 |
| Training seed (StrokeQ) | +53.5 single seed → +7.2 seed-averaged | [tables/strokeq.md](tables/strokeq.md) |

**Table 18. Tie-rule test (descriptive): first-tied route → last-tied route** (generated: [tables/h3.md](tables/h3.md))

| Rule | Map | final_ad | first_access | unserved_area | cost |
|---|---|---|---|---|---|
| cstar | Harare | 0.532 → 0.545 | 10 → 10 | 51 → 51 | 4.537 → 4.490 |
| cstar | Cape Town A | 1.032 → 0.994 | 13 → 13 | 83 → 83 | 8.814 → 8.901 |
| cstar | Cape Town B | 1.490 → 1.510 | 29 → 29 | 445 → 445 | 17.529 → 17.614 |
| cstar | Mumbai | 1.576 → 1.595 | 32 → 32 | 702 → 702 | 22.673 → 22.429 |

Recheck offline: `python docs/training/transfer-contribution-2026-12-03/verdicts.py`. Source: `docs/training/transfer-contribution-2026-12-03/measurements/summary.json`, `docs/training/transfer-contribution-2026-12-03/protocol.json`.

**Table 19. Same test policies rerun on simulator .7 (version 2026-11-08.7, replayed 2026-11-09; -s2 runs, seeds 7000-7099, GP-side code commit 4d73f0b1, published as 00522c29)** (generated: [tables/ingame.md](tables/ingame.md))

| Policy | n | Mean trips | Median trips |
|---|---|---|---|
| GP (gp3_final) | 100 | 470.80 | 490.0 |
| CMA-ES (cma_final) | 100 | 477.67 | 478.0 |
| Hand rule | 100 | 364.84 | 367.5 |
| Separated rule | 100 | 474.88 | 485.5 |

| Comparison (A − B) | n | Mean diff | 95% paired-t CI | Wilcoxon p (two-sided) | A better / worse / tied |
|---|---|---|---|---|---|
| GP (gp3_final) − CMA-ES (cma_final) | 100 | -6.9 | [-30.5, +16.8] | 0.76 | 48 / 50 / 2 |
| GP (gp3_final) − Separated rule | 100 | -4.1 | [-28.8, +20.6] | 0.93 | 49 / 49 / 2 |
| GP (gp3_final) − Hand rule | 100 | +106.0 | [+80.8, +131.1] | 2.1e-11 | 82 / 17 / 1 |
| CMA-ES (cma_final) − Hand rule | 100 | +112.8 | [+90.2, +135.4] | 8e-13 | 85 / 15 / 0 |
| Separated rule − Hand rule | 100 | +110.0 | [+87.4, +132.7] | 8.4e-13 | 83 / 16 / 1 |

Computed here from the per-game rows; no committed comparison record exists for these runs. GP − separated changes sign between the two simulator builds. Source: `evolved_rules/final/runs/test-gp-s2/games.jsonl`, `evolved_rules/final/runs/test-cma-s2/games.jsonl`, `evolved_rules/final/runs/test-hand-s2/games.jsonl`, `evolved_rules/final/runs/test-separated-s2/games.jsonl`.

**Range of support.**
- C\*'s advantage over published HS-MC on NR and AD survives the tie rule on all four maps.
- Of its four single-cell wins over the published GNN, only Cape Town B AD becomes a tie (tally 3/2/7); Harare SC, Mumbai SC and Cape Town B NR survive.
- The attribution to game training does not pass the preregistered test under any condition tested; on final AD it is borderline under the permutation null.
- In the game, rankings between learned rules hold only within one simulator build. Rankings against the hand rule hold on every build.

## 11. Recommendation and decision trace

**Decision trace.**
1. **2026-12-02.** The frozen archive showed C\* beating published HS-MC on 11 of 12 cells, which read as transfer.
2. The adapter writes benchmark quantities into game inputs, so we preregistered H3 before any null draw (f283c1b).
3. H3 was not supported on any metric. On final AD the permutation null was borderline (0.032-0.100 per map, 0.051 pooled, exploratory).
4. The exploratory dose-response follow-up linked C\*'s edge over random directions to one coefficient, whose effect is set by the adapter's units.
5. Two independent per-segment interfaces, and the raw interface, confirmed that the result depends on the adapter.
6. The conclusion changed from "a game-trained planner transfers" to "the transfer cannot be credited to game training: C\* beats random directions, is only borderline against permutations of its own weight magnitudes, and the result depends on the route adapter".

The same pattern appeared in the game. Selection had flattered a validation-set winner, so selection moved to unused maps. GP then tied CMA-ES, so the champion became a tuned linear rule.

**For ML researchers claiming that a policy transfers from a game or simulator to a real task through a hand-built adapter:**
- Before crediting the training, run Gaussian and permutation weightings through the same adapter and route generator, with a rule fixed in advance.
- Report the share of null draws that beat the baseline. Here 1.3-4.4% of Gaussian draws beat local HS-MC, which shows the adapter alone is not enough.
- `verdicts.py` and the H3 protocol can serve as a template.

**For planning teams:**
- **What it does.** A training-free adapter that proposes complete candidate routes and scores them can draft a comparison layout per map in seconds to a minute, without per-map training.
- **How to use it.** As one draft beside published or map-trained baselines, on KDD-style parcel maps at the segment-count budget. Check access order and cost separately.
- **Not tied to C\*.** Permutations of C\*'s weights that keep the largest weight on the distance-gain input do about as well (C\* sits at their 28th-78th percentile), so we do not single out C\*. Random Gaussian directions do much worse, so the weighting is not arbitrary.
- **Withdraw the recommendation for:**
  - new map sources, or parcel data of different quality;
  - cost-capped budgets (untested);
  - lane widening or network design, where C\* lost;
  - per-segment interfaces without route proposals;
  - any siting or clearance decision taken without community input.

**Open questions.**
- Would a richer adapter let game training matter? Rerun H3 with it.
- Does multi-city training generalise to unseen cities?

## 12. In-game comparison on C\*'s own simulator (2026-11-21.f35)

**Why these reruns.** The original head-to-head pitted the 2026-11-07 GP rule (gp-3) against PPO on the pre-repair engine. C\* never played PPO, and it was trained on f35 with keyed randomness. These reruns put C\*, the older rules and PPO on C\*'s simulator build.

**How to read the rows.**
- **Setup.** Every row is LA, cap 3,600 s, simulator 2026-11-21.f35, 100 maps. The records are the run folders in `evolved_rules/final/runs-f35/`.
- **Frozen policies on C\*'s simulator.** C\* was tuned on f35 with keyed randomness. gp-3, CMA-ES and PPO were tuned on older simulator builds (f34 or earlier). These rows therefore measure each frozen policy on C\*'s simulator, not the merit of the training methods. On the 2026-11-07 build, GP and CMA-ES tied (−4.7, Table 5).
- **Stream vs keyed.** PPO's evaluator (`training/evaluate_checkpoint.py`) has no keyed option, so the PPO comparison uses stream randomness on both sides. Stream and keyed rows are not comparable: on seeds 9000-9029, C\* scores 117.0 trips less in stream mode than in keyed mode (38.6 less over all 100 seeds).
- No row is comparable with the 200.7 trips of the 2026-11-07 head-to-head, because the simulator repairs changed scores.
- **Leakage.** None of these maps was a C\* training map (checked against the 1,046 cma-8 training seeds). LA 9000-9019 were gp-8 smoke maps only (section 5).
- **Determinism.** 30 games (seeds 9000-9029, stream) were identical on a Windows laptop and a Mac mini.
- **Verification.** The replay format now records the randomness mode ([AiReplay.cs](simulation/Assets/Simulation/AiReplay.cs), [session.py](evolved_rules/session.py)), so replays of keyed games verify. These runs were played without `--verify`, like the gp-8 freeze baselines. PPO's evaluator does not verify replays.

| Policy | Randomness | Seeds | n | Mean trips | Median | Records (`runs-f35/`) |
|---|---|---|---:|---:|---:|---|
| PPO checkpoint, sampled | stream | LA 9000-9099 | 100 | 557.24 | 534.0 | [ppo-9000-stream](evolved_rules/final/runs-f35/ppo-9000-stream/README.md) |
| PPO checkpoint, deterministic | stream | LA 9000-9099 | 100 | 536.31 | 523.5 | same |
| C\* (matched partner of PPO) | stream | LA 9000-9099 | 100 | 1268.02 | 1269.0 | `cstar-9000-stream-a`, `-b` |
| C\* | keyed | LA 9000-9099 | 100 | 1306.63 | 1281.5 | `cstar-9000-keyed` |
| gp3_final | keyed | LA 9000-9099 | 100 | 914.25 | 928.5 | `gp3final-9000-keyed` |
| C\* | keyed | LA 7000-7099 | 100 | 1406.67 | 1386.0 | `cstar-7000-keyed` |
| gp3_final | keyed | LA 7000-7099 | 100 | 900.90 | 937.0 | `gp3-7000-keyed-a`, `-b` |
| CMA-ES (cma_final) | keyed | LA 7000-7099 | 100 | 1012.21 | 1020.5 | `cma-7000-keyed` |
| Hand rule | keyed | LA 7000-7099 | 100 | 554.44 | 546.0 | `hand-7000-keyed` |
| Separated rule | keyed | LA 7000-7099 | 100 | 892.55 | 917.0 | `separated-7000-keyed` |

| Comparison (A − B) | Randomness | n | Mean diff | Bootstrap 95% CI | A better / worse / tied |
|---|---|---:|---:|---|---|
| C\* − PPO sampled | stream | 100 | +710.8 | [+638.2, +781.0] | 96 / 4 / 0 |
| C\* − PPO deterministic | stream | 100 | +731.7 | [+667.5, +795.0] | 99 / 1 / 0 |
| C\* − gp3_final, seeds 9000-9099 | keyed | 100 | +392.4 | [+323.4, +464.3] | 85 / 15 / 0 |
| C\* − gp3_final, seeds 7000-7099 | keyed | 100 | +505.8 | [+420.3, +589.9] | 89 / 11 / 0 |
| C\* − CMA-ES (cma_final) | keyed | 100 | +394.5 | [+319.3, +470.0] | 87 / 13 / 0 |
| C\* − Separated rule | keyed | 100 | +514.1 | [+436.5, +591.0] | 91 / 9 / 0 |
| C\* − Hand rule | keyed | 100 | +852.2 | [+778.8, +923.0] | 98 / 2 / 0 |
| CMA-ES (cma_final) − gp3_final, seeds 7000-7099 | keyed | 100 | +111.3 | [+46.8, +175.1] | 59 / 41 / 0 |

Percentile bootstrap over maps, 10,000 resamples, seed 12345. Paired t and Wilcoxon p are below 1e-13 for every C\* row; for CMA-ES − gp3_final they are 0.00099 and 0.004. [`paired_f35.py`](evolved_rules/final/runs-f35/paired_f35.py) recomputes both tables from the committed `games.jsonl` rows and writes `paired_f35.json`. On its own simulator, frozen C\* leads every older frozen policy by 392-852 trips and this PPO checkpoint by 711-732 trips. Among the older rules, CMA-ES leads gp-3 by +111.3 on f35, although the two tied on the 2026-11-07 build (Table 5). Given the caveats above, this ranks the frozen policies on f35 and says nothing about which training method is better.

## 13. Reproduction

**Tier 1, offline.** It takes about 2 minutes and needs Python 3.12 with numpy and scipy; no network and no .NET. Run from the repository root:

| Command | Recovers | Expected output and tolerance |
|---|---|---|
| `python docs/training/transfer-contribution-2026-12-03/verdicts.py` | H3 percentiles and verdicts, from the 8,000 committed draws (`measurements/null/*.jsonl`) and the archived trajectories | Four `NOT supported` lines (final_ad 1/4, the others 0/4), then `259 checks run. ALL CHECKS PASS`. Exact. |
| `python evolved_rules/final/recompute_paired.py` | In-game means, paired differences, BCa and t intervals, Wilcoxon p and W/L/T, from `evolved_rules/final/runs/*/games.jsonl` | `ALL CHECKS PASS`. Means and W/L/T exact; CI bounds within 0.2; p within 1%. |
| `python tools/make_tables.py --check` | Every generated table in this report | `all tables match` |

Optional: `PYTHONPATH=. python evolved_rules/ops/headline7.py OUT.json` rebuilds the gp-7 headline from `final/gp7/games/*.csv`. Counts, means and the decision equal `headline7.json`; p-values and BCa bounds agree to about 1e-15 relative.

**Tier 2, full reruns.**
- **KDD archive and H3.**
  - Requirements: Python 3.12 pins and two public clones, `tsinghua-fib-lab/road-planning-for-slums` @ a3d86fbb and `brelsford/topology` @ 2232a3da. The environment variables are in [CONTRIBUTION.md, Environment](docs/training/transfer-contribution-2026-12-03/CONTRIBUTION.md#environment).
  - In the archive folder, run `python audit.py <map> --source measurements` for each map (9-87 s each).
  - Then, in `docs/training/transfer-contribution-2026-12-03/`, run `python regen.py --workers 8 && python analyze.py`. This regenerates the 20 deterministic archived runs field by field (20/20 identical in `measurements/regen-timing.json`) and rebuilds `summary.json`.
  - The archive regenerated identically on three machines (x86 WSL, Apple M1, Apple M4); one machine's record is committed.
- **In-game.**
  - Requirement: the .NET 8 SDK. Build with `dotnet build simulation/Headless -c Release`, then run `python -m evolved_rules.evaluate --policy tree:<rule file> --seeds <range> --run <name> [--randomness keyed] [--city <City>] [--verify]`.
  - The 2026-11-07 games need the simulator of that date (for example commit 1cb49d40).
  - The gp-8 games need the frozen commit 7ac0cd65, with `--randomness keyed --cap 3600`.
  - The PPO command is in [runs-f35/ppo-9000-stream/README.md](evolved_rules/final/runs-f35/ppo-9000-stream/README.md).
  - Games are deterministic for a given commit and policy. The 2026-11-07 games were verified by replay. The replay format now records the randomness mode, so keyed games replay-verify too (section 12); the gp-8 plays and the section 12 reruns ran without `--verify`.
- **Recorded, not recomputable on main.** The gp-8 C\* run folders are not committed, so [headline8.json](evolved_rules/final/gp8/headline8.json) is a recorded result. The B7 and L baseline games are in `evolved_rules/gp8/baselines/`.
- **Other studies.**
  - Sioux Falls: `docs/training/sioux-falls-frozen-gp-2026-12-02/verify.py`.
  - DNDP: `generalization/dndp/run.py`; the commands are in the [DNDP README](docs/training/dndp-2026-12-01/README.md).
  - StrokeQ: reproduce it from commit 08b11f59 (branch `strokeq-experiments`), where its frozen teacher code is byte-identical.

**Inputs, settings, records and contributors for each comparison.**

| Comparison | Inputs and settings | Records | Contributors |
|---|---|---|---|
| GP vs PPO, GP vs CMA-ES, hand and separated rules | `final/gp3_final.txt`, `final/cma_final.txt`, `final/ppo/validation-best.zip`; LA, cap 3,600 s | `final/h2h_ppo_9000-9099.json`, `final/test_7000-7099.json`, `final/runs/` | Aya Khalil (GP, CMA-ES, evaluation); Mohammad Jaffal (PPO checkpoint and evaluator) |
| gp-7 and gp-8 headlines | `final/gp7/`, `final/gp8/challengers/cstar.txt` | `headline7.json`, `headline8.json`, `gp8/baselines/` | Aya Khalil |
| KDD transfer (H2) | archive `protocol.json` (adapter frozen on Harare); benchmark @ a3d86fbb | archive `measurements/` | Mohammad Jaffal (adapter, archive), Aya Khalil |
| H3 null | H3 `protocol.json` (f283c1b) | `measurements/summary.json`, `null/*.jsonl`, `exploratory.json` | Aya Khalil |
| Per-segment interfaces | `kdd_gp8/`; `docs/training/gp8-external-test-2026-12-01/` | `kdd-gp8-harare/*result.json`; `parcels.json` | Yehya Ghosn; Mohammad Jaffal |
| DNDP; Sioux Falls lanes; external tests | `generalization/dndp/`; `sioux-falls-frozen-gp-2026-12-02/`; `gp8-external-test-2026-12-01/` | CSV and JSON in each folder | Yehya Ghosn; Mohammad Jaffal; Mohammad Jaffal |
| Simulator fidelity | `docs/training/fidelity-aya-2026-11-10/`, `la-game2-reconstruction-2026-11-12/` | `measurements/bench*.txt` | Aya Khalil; Mohammad Jaffal (simulator) |

**Commit ids.** Commit ids cited in this report and in the study folders refer to this repository's history, which was condensed for publication: true authors and dates are kept, and working notes were removed. The history was condensed on 4 December 2026. [docs/commit-map.txt](docs/commit-map.txt) maps every earlier commit id to its published id, and run records keep the id they were played from, unchanged. A few cited commits held only those notes and no longer appear; they map to zeros. The team's full working history is archived and available to the instructor on request.

## 14. Other approaches (branches)

| Branch | Approach | Outcome |
|---|---|---|
| `ppo` | MaskablePPO on raw grid cells, then over planner routes (Mohammad Jaffal) | Raw-grid PPO learned one map: its best recorded game was 73 trips, on its training seed ([training/REWARD_SHAPING.md](training/REWARD_SHAPING.md)). Planner-aided PPO reached 207.4 trips (deterministic) on unseen LA maps 4000-4009 ([signals-fresh README](docs/training/signals-fresh-2026-10-29/README.md)). |
| `model-based-rl` | AlphaZero-style policy/value network with tree search over the simulator; it replaced an earlier MuZero-style learned-model version (Yehya Ghosn) | Demonstration-trained policies (normalized MSE/Huber targets) reached 211.5 trips on two Dar es Salaam validation seeds; in a continued run, three MCTS self-play episodes did not improve on the starting policy (207.5 before, 202.5 after). A separate single-state latency benchmark (one LA state, 32 rollouts, 1-4 workers) measured 1.8-3.6 s per search. Code in `mbrl/` on that branch; it ran on an earlier simulator. |
| `strokeq-experiments` | StrokeQ: a planner-free student that draws road strokes on the map, trained by behaviour cloning, DAgger and Q fine-tuning (Aya Khalil) | The single-seed DAgger gain did not replicate, and RL fine-tuning made play worse (section 7). The summary stays on main. |
| `online-gp` | A second implementation of within-game formula switching (Aya Khalil, Mohammad Jaffal) | Prospective 16-map checks scored −8.3, −33.9 and −145.9 trips vs C\*; the formal gate was not reached. |

## 15. Venue

- **Primary: a negative-results or protocol venue**, such as the NeurIPS "I Can't Believe It's Not Better" workshop or TMLR. This fits the null-controlled attribution result and the reusable verdict checker.
- **Also: an urban-computing venue**, such as a KDD applied data science track or an urban computing workshop. This fits the audited evaluator and the settlement-planning use.
- **Secondary: the IEEE Conference on Games**, for the simulator and the in-game learning results.

## References

1. Zheng et al. Road Planning for Slums via Deep Reinforcement Learning. KDD 2023.
2. Brelsford et al. Toward cities without slums: Topology and the spatial evolution of neighborhoods. Science Advances, 2018.
3. Tobin et al. Domain Randomization for Transferring Deep Neural Networks from Simulation to the Real World. IROS 2017.
4. Burke et al. Hyper-heuristics: a survey of the state of the art. Journal of the Operational Research Society, 2013.
5. Joshi et al. Learning the travelling salesperson problem requires rethinking generalization. Constraints, 2022.
6. Kool, van Hoof and Welling. Attention, Learn to Solve Routing Problems! ICLR 2019.
