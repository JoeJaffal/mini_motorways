# Training a policy for sequential road-network design under stochastic urban growth and limited construction resources through an online game

EECE 490 research project by Aya Khalil, Mohammad Jaffal and Yehya Ghosn.

**In one paragraph.** Learned road planners for informal settlements, such as the DRL-GNN of Zheng et al. (KDD 2023), are trained again for every new map. We asked whether a planning skill learned once, in a road-building game, can stand in for that per-map training. We trained C\*, a scoring rule for a route planner, only in our rebuilt Mini Motorways simulator. We then froze it and ran it, through a route adapter, on the KDD 2023 benchmark. **We evaluated it on the complete four-map benchmark under the same road budget as the reference paper's Table 3.** C\* beats the published HS-MC heuristic on 11 of 12 map-metric comparisons. A **preregistered null control**, random weightings of the same features through the same adapter, then shows that this advantage **cannot be credited to game training**: the preregistered test fails on every metric. That negative result, and the controls that establish it, is the main finding.

| Who needs this | What the repository gives them |
|---|---|
| ML researchers working on transfer from games or simulators to real planning tasks | A worked transfer test with the null control that separates "the trained policy transfers" from "the adapter does the work", with every number recomputable from committed records |
| Teams drafting access roads for settlement upgrading | A frozen planner that drafts a plan in seconds to a minute per map, with no per-map training, and an honest statement of where it is and is not better than the published baselines |

## Contents

- [Start here (instructor)](#start-here-instructor): play a game with C\* and watch it, then read the paper
- [Results](#results): the main comparison, a representative case and a difficult case
- [Constraint](#constraint)
- [Start here (grading agent)](#start-here-grading-agent): offline checks, full reruns, and the evidence for each of the 13 rubric criteria
- [Scale of the work](#scale-of-the-work), [Repository map](#repository-map), [Team](#team), [Other approaches](#other-approaches-branches)

## Start here (instructor)

About 15 minutes: watch C\* play one game, then read the paper.

**1. Play one game with C\*.** You need git, the .NET 8 SDK and Python 3.12 (64-bit). Get the code with `git clone https://github.com/JoeJaffal/mini_motorways.git`, not Download ZIP: `--verify` builds its replay checker from the git history. Run from the repository root:

```sh
python -m pip install -r evolved_rules/requirements.txt
dotnet build simulation/Headless -c Release
python -m evolved_rules.evaluate --policy tree:evolved_rules/final/gp8/challengers/cstar.txt --seeds 7000 --run demo --randomness keyed --cap 3600 --verify
```

Wait for `verified 1/1`, which means the recorded game replays exactly. This records C\* playing Los Angeles seed 7000, a map it never saw in training. It takes about 2 minutes on a laptop, including the one-time build of the replay checker. Open the **instructor** folder in the same repository on your computer and choose either viewer.

**2A · Unity on Windows.** Double-click **Watch in Unity.cmd**, then press **Play** in the **AI GAME REPLAY** panel. The first time, build the player once: open this repository’s `simulation/` folder in Unity Hub with Unity 6000.6.0f1 and select **Traffic Lab > Build Original Windows app**. The launcher opens your Part 1 recording automatically.

**2B · Browser.** Double-click **Watch in browser.html**, then press **Play**. The file includes the verified default game and works offline. You can drag the timeline or select **Final map** to see the 1,095-trip result. [Find the two viewer files](instructor/).

<details>
<summary>Watching a different seed or city</summary>

Choose a new `--run` name in Part 1 and change `--seeds` or `--city`. For Unity, drag the resulting JSON file onto **Watch in Unity.cmd**. For the browser, run the command below from the repository root, substituting your JSON path. Double-click the HTML file created beside it.

```sh
dotnet run --project simulation/Headless -c Release -- --browser-replay output/evolved_rules/runs/demo/replays/7000.json
```

</details>

**3. Read the paper.** The paper of record is [REPORT.md](REPORT.md): every number in it is regenerated from committed records, and it includes the null-control study. An earlier conference-style draft is kept at [docs/paper/paper.pdf](docs/paper/paper.pdf) for reference only. It predates the null control, and its Table II distances are not the verified values (for example 1.39 for Cape Town B, where the verified value is 1.490), so do not use it for results. The full research report, with every table and the evidence behind each number, is [REPORT.md](REPORT.md).

## Results

### Main comparison: all four benchmark maps against the published Table 3 baselines

Our goal was to compare our planner directly with the published baselines in Table 3 of Zheng et al. We therefore evaluated it on all four settlement maps released with the benchmark, using the same road-segment budget and the same three metrics. Lower is better on all three: **NR** = road segments built until every parcel has access, **AD** = final average travel distance, **SC** = total road cost.

| # | Result | Evidence |
|---|---|---|
| 1 | All four benchmark maps x 3 metrics. **Confirmatory (frozen C\*, the model the preregistered null control tests):** against published HS-MC **11 wins, 0 ties, 1 loss**; against the published DRL-GNN, which is trained on each map, 4 / 1 / 7. **Exploratory: GP-MO**, our multi-objective GP planner (C\* tuned further in the game for distance, cost, roads and trips; gp8.2 run 1, generation 7), chosen after both gp8.2 candidates' results on these maps were seen: 11 / 0 / 1 and 3 / 1 / 8. | [tables/kdd.md](tables/kdd.md) |
| 2 | H3, preregistered: "game training adds signal beyond the adapter" is **not supported** on any metric. On AD, C\* beats at least 99.4% of random-direction weightings on every map, but rearrangements of its own weights come close: it passes the rule on 1 of 4 maps for AD and 0 of 4 for the other metrics. | [tables/h3.md](tables/h3.md), [protocol.json](docs/training/transfer-contribution-2026-12-03/protocol.json) |
| 3 | In game, on C\*'s own simulator (f35), 100 unseen LA maps per comparison: C\* beats the MaskablePPO checkpoint by +710.8 trips [+638.2, +781.0] (96 of 100 maps) and the earlier CMA-ES rule by +394.5 [+319.3, +470.0]. The other rules were tuned on older simulator builds. | [figure below](#in-game-results-on-cs-simulator), [runs-f35/](evolved_rules/final/runs-f35/README.md) |
| 4 | Training on four cities: C\* beats the LA-only rule B7 by +33.8 trips, BCa90 [+14.0, +54.2], n = 800 test maps, with the gain coming from Beijing and Dar es Salaam. A fresh 24-map check did not replicate it (-146.0 trips). | [tables/cities.md](tables/cities.md), [tables/robustness.md](tables/robustness.md) |
| 5 | Limits: through two per-segment interfaces, C\* loses to the published GNN on distance. It also loses on Sioux Falls lane widening and on network design at a 25% budget. The simulator scores 9.9% low on its 835-trip development recording. | [tables/robustness.md](tables/robustness.md), [tables/simulator.md](tables/simulator.md) |

### Representative case: Cape Town B (held out from adapter development)

| Cape Town B | NR | AD | SC |
|---|---:|---:|---:|
| GP-MO, ours (frozen, through the adapter) | 30 | **1.438** | 17.27 |
| C\* before GP-MO (frozen, through the adapter) | **29** | 1.490 | 17.53 |
| HS-MC, published (baseline) | 37 | 1.55 | 16.98 |
| DRL-GNN, published (trained on this map) | 31 | 1.51 | **15.62** |
| 1,000 random weightings through the same adapter (Gaussian null), median | 33 | 2.752 | |

GP-MO and C\* both connect every parcel with fewer segments and reach a lower final distance than both published baselines, but their roads cost more. On AD, C\* beats 99.8% of random-direction weightings, yet only 94.4% of weightings that shuffle its own weights, short of the preregistered 95% bar. That gap is the H3 finding in one map. Harare, the map the adapter was developed on, is the only map where AD passes. All rows come from [tables/kdd.md](tables/kdd.md).

**Difficult case: Cape Town A.** C\* (AD 1.032) beats published HS-MC (1.09) but loses to the published GNN (0.93). It beats only 90.0% of shuffled weightings, the weakest result of the four maps.

### In-game results on C\*'s simulator

![Mean trips per game with bootstrap 95% confidence intervals. C* scores highest in both panels.](docs/figures/f35-comparison.svg)

Mean trips per game on 100 unseen Los Angeles maps per row, simulator 2026-11-21.f35, cap 3600 s; bars show bootstrap 95% CIs. Top: keyed randomness, the setting C\* was trained in. Bottom: stream randomness, because the PPO evaluator has no keyed option. C\* was tuned on this simulator; the other rules and the PPO checkpoint were tuned on older builds, so this compares frozen policies, not training methods. Records: [evolved_rules/final/runs-f35/](evolved_rules/final/runs-f35/README.md). Figure: `python tools/make_figure.py`.

## Constraint

The approved constraint is the construction limit: **the same road-segment budget used in the paper's main comparison, Table 3**, so every planner faced the same limit on every map. NR, AD and SC are the outcomes measured under that budget. The paper's separate construction-cost experiments are outside this comparison. Planning time per map is the operating cost that motivates the question: the authors' DRL-GNN configuration projects to about 14.6 CPU-hours of training per Harare seed (an estimate from a sizing run, [training-budget.json](docs/training/harare-adapted-gp-2026-12-02/training-budget.json)), while frozen C\* plans a map in 2.6 to 50.4 s with no per-map training. [REPORT.md section 8](REPORT.md#8-operating-constraint) reports how the result behaves when the budget and the interface change.

## Start here (grading agent)

Start with [REPORT.md](REPORT.md), the full manuscript. Its sections follow the 13 rubric criteria in order, and every table in it is generated from committed records by [tools/make_tables.py](tools/make_tables.py). The fastest route through the evidence:

1. **Where to start:** this README, then [REPORT.md §2](REPORT.md#2-questions-and-tests) for the questions and the rule fixed in advance for each.
2. **What to try:** the offline checks below (2 minutes), then one in-game game (the instructor's step 1).
3. **What to check next:** the difficult case above, the H3 evidence ([tables/h3.md](tables/h3.md), [CONTRIBUTION.md](docs/training/transfer-contribution-2026-12-03/CONTRIBUTION.md)), and a rerun of a block of in-game maps against the committed records.

### Checks that run offline in under a minute

You need Python 3.12 with numpy and scipy (`pip install numpy scipy`); no network or .NET. Run from the repository root:

```sh
python docs/training/transfer-contribution-2026-12-03/verdicts.py   # H3 verdicts from the 8,000 committed null draws
python evolved_rules/final/recompute_paired.py                      # earlier in-game paired statistics (2026-11-07 build) from per-game rows
python evolved_rules/final/runs-f35/paired_f35.py                   # f35 in-game paired statistics (figure above)
python tools/make_tables.py --check                                 # regenerates every tables/*.md from records and compares
```

Expected output:

- `verdicts.py`: four lines, each ending `NOT supported` (final_ad `1/4`, the other three metrics `0/4`), then `259 checks run. ALL CHECKS PASS: recomputed verdicts match summary.json`.
- `recompute_paired.py`: prints `gp - ppo_sampled   diff  +44.65  BCa95 [+24.9, +64.1] ... W/L/T 70/29/1` and, in the one-time-test block, `gp - cma           diff   -4.73  BCa95 [-22.9, +13.1]`, and ends `ALL CHECKS PASS`. A later `gp - cma ... -6.87` line is the information-only rerun on build 2026-11-08.7. These are the earlier head-to-head, played on the 2026-11-07 simulator build. Means and W/L must match exactly; CI bounds may differ by up to 0.2 between scipy versions.
- `paired_f35.py`: a run table and a paired table whose first row is `C* stream 9000 - PPO sampled stream 9000 | 100 | +710.8 | [+638.2, +781.0] | ... | 96/4/0`. It rewrites `paired_f35.json` with identical numbers.
- `make_tables.py --check`: prints `all tables match`.

### Full reruns

- **In-game.** Every game reruns deterministically with the .NET 8 headless host. The instructor's commands play one; for a block, run for example `python -m evolved_rules.evaluate --policy tree:evolved_rules/final/gp8/challengers/cstar.txt --seeds 7000-7009 --workers 4 --run cstar-block --randomness keyed --cap 3600` (a new `--run` name each time) and compare each game's trips in `output/evolved_rules/runs/cstar-block/games.jsonl` with [runs-f35/cstar-7000-keyed/games.jsonl](evolved_rules/final/runs-f35/cstar-7000-keyed/games.jsonl). The same 30 games gave identical results on Windows and macOS.
- **KDD.** The archive replays byte-identically from two pinned public clones; see [REPORT.md §13](REPORT.md#13-reproduction) and the environment in [CONTRIBUTION.md](docs/training/transfer-contribution-2026-12-03/CONTRIBUTION.md#environment).

### Evidence for each rubric criterion

| # | Criterion | Where to look | What to check |
|---|---|---|---|
| 1 | Research problem | [REPORT §1](REPORT.md#1-problem-community-and-gap) | Who needs the answer, the per-map training cost of DRL-GNN (an estimated 14.6 CPU-h per seed, [training-budget.json](docs/training/harare-adapted-gp-2026-12-02/training-budget.json)), related work on generalisation of learned planners and sim-to-real transfer, and the open question whether game-trained skill transfers. |
| 2 | Question and test | [REPORT §2](REPORT.md#2-questions-and-tests) | H1-H4 table: comparison, outcome, scope, the rule fixed in advance, and what a positive, negative or inconclusive result permits. The H3 rule is in [protocol.json](docs/training/transfer-contribution-2026-12-03/protocol.json), committed before the null draws. |
| 3 | Credible comparator | [REPORT §3](REPORT.md#3-comparators) | The published Table 3 baselines (HS-MC, DRL-GNN) on all four maps under the same budget and metrics; local reconstructions of both; matched-input nulls through the same adapter; CMA-ES on the same features; MaskablePPO in game, with its unequal budget and router stated. |
| 4 | Research contribution | [REPORT §4](REPORT.md#4-contribution-and-ablation) | Team work separated from prior work; controlled analyses: the H3 null, the dose-response follow-up that rescales the dominant input, GP vs CMA-ES, tools off, no adapter. |
| 5 | Data and test validity | [REPORT §5](REPORT.md#5-data-and-test-validity) | Seed blocks fixed before testing; a direct seed-leakage check (none of 1,046 training seeds in any test block); a selection bias found and fixed; input-hash checks. |
| 6 | Strength of result | [REPORT §6](REPORT.md#6-results), [tables/](tables/) | Effect sizes with BCa or bootstrap intervals, win/loss counts and detection limits; inconclusive cities and the non-replicated four-city gain reported as such. |
| 7 | Failure and rival explanations | [REPORT §7](REPORT.md#7-failures-and-rival-explanations) | The adapter explanation tested by the preregistered null (H3) and followed up; the losses to DRL-GNN, on Sioux Falls and on network design quantified. |
| 8 | Approved constraint | [REPORT §8](REPORT.md#8-operating-constraint), [Constraint](#constraint) | The Table 3 road-segment budget on all four maps, NR/AD/SC measured under it, and planning time per map. Why the KDD budget is held fixed: it is the only budget with published baselines. The constraint is varied where ground truth exists, on Sioux Falls (lane budget 10, 8 and 6 against the exact minimum) and network design (25% and 50%). On the KDD maps, an approximation from the committed plans shows full access is kept at half the budget (REPORT Table 15a). Those results limit the conditions for use. |
| 9 | Responsible ML | [REPORT §9](REPORT.md#9-responsible-ml) | Data provenance, representativeness and compute cost, each backed by project evidence. The most consequential risk, some parcels waiting much longer for road access, is audited from the committed trajectories (Table 17a), and the finding limits the claims. |
| 10 | Research output | [REPORT.md](REPORT.md), [REPORT §15](REPORT.md#15-venue) | The manuscript, its venue, and committed records for every number. |
| 11 | Robustness | [REPORT §10](REPORT.md#10-robustness-of-the-claim), [tables/robustness.md](tables/robustness.md) | Tie rule, interface, units, simulator build, seed panel, city and training seed varied; the failed 24-map replication and its intervals reported. |
| 12 | Recommendation and depth | [REPORT §11](REPORT.md#11-recommendation-and-decision-trace) | Decision trace from the 11/12 result through H3 and the dose-response follow-up to the final recommendation, who can use it, and when to withdraw it. |
| 13 | Independent reproduction | [Checks](#checks-that-run-offline-in-under-a-minute), [Full reruns](#full-reruns), [REPORT §13](REPORT.md#13-reproduction) | The four offline scripts recompute every headline number from committed records; in-game games and the KDD archive rerun deterministically. |

## Scale of the work

- **Simulator.** A Unity-independent C# rebuild of the game with a .NET 8 headless host, 99 shared test suites, a Unity viewer and replay player, and fidelity checks against recorded games ([simulation/](simulation/README.md)).
- **Training compute.** The three final training runs alone played 22,128, 16,976 and 29,992 games; the full compute ledger is in [REPORT.md](REPORT.md).
- **Experiments.** Planner generations gp-1 to gp-10 (plus gp8.2), logged in [evolved_rules/EXPERIMENTS.md](evolved_rules/EXPERIMENTS.md), the KDD transfer study and its preregistered null control, external tests on Sioux Falls and network design, and four alternative approaches kept on their own branches.
- **Checks.** Over 1,000 automated tests, replay verification of recorded games, and scripts that regenerate every reported table.

## Repository map

| Path | What it holds |
|---|---|
| [REPORT.md](REPORT.md), [tables/](tables/), [tools/](tools/) | manuscript; generated tables; table and figure generators |
| [simulation/](simulation/README.md) | Unity viewer, Unity-independent C# core, .NET 8 headless host ([versions](simulation/Docs/VERSIONS.md), [fidelity status](simulation/Docs/IMPLEMENTATION_STATUS.md)) |
| [evolved_rules/](evolved_rules/EXPERIMENTS.md) | A\*-proposal planner with GP / CMA-ES scoring rules, the lab log, [final/](evolved_rules/final/README.md) (locked rules, PPO head-to-head, gp-7, gp-8 = C\*, f35 reruns) |
| [training/](training/README.md) | MaskablePPO pipeline and the evaluator used for the PPO checkpoint |
| [docs/training/harare-adapted-gp-2026-12-02/measurements/](docs/training/harare-adapted-gp-2026-12-02/measurements/) | hash-pinned KDD records: per-action trajectories behind every KDD number |
| [docs/training/transfer-contribution-2026-12-03/](docs/training/transfer-contribution-2026-12-03/CONTRIBUTION.md) | preregistered null control (H3): protocol, draws, verdicts |
| [kdd_gp8/](kdd_gp8/), [generalization/dndp/](generalization/dndp/) | per-segment KDD harness; Sioux Falls network-design adapter |
| [docs/training/](docs/training/) | other study folders: external tests, Sioux Falls, simulator fidelity, GP-MO on KDD |
| [strokeq/](strokeq/SUMMARY-plan2.md) | planner-free imitation student (StrokeQ) |

## Team

Roles are taken from the commit history of each folder and from the import commits.

The public history was condensed on 4 December 2026, keeping true authors and dates. [docs/commit-map.txt](docs/commit-map.txt) maps earlier commit ids to published ones, and the full working history is available to the instructor on request.

- **Aya Khalil.** Simulator fidelity work, the GP/CMA-ES planner and every in-game experiment (`evolved_rules/`), StrokeQ, the preregistered null-control study, and the offline checks.
- **Mohammad Jaffal** ([JoeJaffal](https://github.com/JoeJaffal)). Simulator and Unity apps (with Aya), the MaskablePPO pipeline (`training/`), the KDD route adapter and archive, the raw-interface and Sioux Falls lane studies, external tests (`docs/training/gp8-external-test-2026-12-01/`), and the gp-10 judge study.
- **Yehya Ghosn.** The per-segment KDD harness (`kdd_gp8/`, `docs/training/kdd-gp8-harare/`), the Sioux Falls network-design study (`generalization/dndp/`, `docs/training/dndp-2026-12-01/`), and model-based RL.

## Other approaches (branches)

- `ppo`: MaskablePPO from raw grid cells and over planner routes. Raw-grid PPO learned its one training map; planner-aided PPO reached 207.4 trips on unseen LA maps. A checkpoint from this line played the head-to-heads above.
- `model-based-rl`: an AlphaZero-style policy/value network with tree search over the simulator (it replaced an earlier MuZero-style learned-model version). Policies trained on demonstrations averaged 211.5 trips on two Dar es Salaam validation seeds. In a continued run, three MCTS self-play episodes did not improve on the starting policy (207.5 before, 202.5 after). A single-state latency benchmark measured 1.8-3.6 s of search per decision.
- `strokeq-experiments`: StrokeQ, a planner-free student. DAgger beat a matched behaviour-cloning control by +53.5 on one seed, but the preregistered seed-averaged replication (+7.2 [-11.1, +25.3]) was not accepted.
- `online-gp`: a second implementation of within-game formula switching. Prospective 16-map checks scored -8.3, -33.9 and -145.9 trips against C\*; it was stopped before its formal gate.
