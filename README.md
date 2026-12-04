# Game-trained road planning on real settlement maps: a null-controlled transfer test

EECE 490 research project by Aya Khalil, Mohammad Jaffal and Yehya Ghosn.

**Who has the problem.** Teams that lay out access roads in informal settlements need a draft plan for every new neighbourhood. On the KDD 2023 settlement road-planning benchmark (Zheng et al.), the strongest learned planner (DRL-GNN) is trained separately on each map. At the authors' configuration, one Harare seed projects to about 14.6 single-process CPU-hours ([training-budget.json](docs/training/harare-adapted-gp-2026-12-02/training-budget.json)). Researchers want to know whether a skill learned once, in a game, can stand in for that per-map training.

**What this repository lets you do.** Run C\*, a road-building rule trained only in our rebuilt Mini Motorways simulator, frozen, on the benchmark's real maps. Each map takes seconds to a minute. A preregistered null control then tells you whether any advantage comes from the game training or from the adapter that translates the map.

**Headline.** Through a route adapter built on Harare, frozen C\* beats the published HS-MC heuristic on **11 of 12** map-metric comparisons. Three of the four maps were held out from adapter development. A **preregistered null control** runs random weightings of the same route features through the same adapter. C\* beats random directions on final distance, but rearrangements of its own weights come close enough that the preregistered rule fails on every metric. **This transfer cannot be credited to game training.** That negative result is the main finding.

## Start here (instructor)

About 15 minutes: watch C\* play one game, then read the paper.

**1. Play one game with C\*.** You need the .NET 8 SDK and Python 3.12. Run from the repository root:

```sh
python -m pip install -r evolved_rules/requirements.txt
dotnet build simulation/Headless -c Release
python -m evolved_rules.evaluate --policy tree:evolved_rules/final/gp8/challengers/cstar.txt --seeds 7000 --run demo --randomness keyed --cap 3600 --verify
```

This plays one Los Angeles map that C\* never saw in training. Wait for `verified 1/1` before continuing to Part 2. The first run also builds the replay checker. The recording is saved in this checkout at `output/evolved_rules/runs/demo/replays/7000.json`. To try another case, choose a new `--run` name and change `--seeds` or `--city`. The supported cities are `LosAngeles`, `Beijing`, `Tokyo` and `DarEsSalaam`. Use your run name and seed in the replay path below.

**2a. Watch the replay in Unity on Windows.** In Unity Hub, open the `simulation/` folder from the same checkout you used in Part 1, using Unity 6000.6.0f1. Select **Traffic Lab > Build Original Windows app**. When the build finishes, run both lines in PowerShell from that checkout’s root folder. The second line checks that the recording exists before opening the player.

```powershell
$replay = '.\output\evolved_rules\runs\demo\replays\7000.json'
& '.\simulation\Builds\Windows\TrafficLabOriginal\TrafficLabOriginal.exe' --replay (Get-Item -LiteralPath $replay -ErrorAction Stop).FullName
```

The right panel says **AI GAME REPLAY**. For the default demo it shows **Seed 7000 / recorded score 1095**, with **0 trips / 0.0s** and **Commands 0 / 1473**. Press **Play** to watch C\* build the road network, click **1x** to change speed, or choose **Show final map / reload best** to jump to the end. [See the opening replay screen](docs/figures/instructor-unity-replay.png).

If the window shows **New run** and construction tools, it opened in manual play. Launch the player with the command above. If PowerShell reports a missing file, find the run folder printed by Part 1 and set `$replay` to the JSON file in its `replays` subfolder.

**2b. Watch the same replay in a browser (no Unity required).** After Part 1 prints `verified 1/1`, use the same terminal and repository folder to run:

```sh
dotnet run --project simulation/Headless -c Release -- --browser-replay output/evolved_rules/runs/demo/replays/7000.json
```

Wait for `Verified 1473 commands, 1095 trips` for the default demo. Open the **7000.html** file at the full path printed in the terminal by double-clicking it. The page works offline. If you used a different seed or run name, pass the JSON path from your own Part 1 run.

On Windows you can open the default demo directly from the same PowerShell window:

```powershell
Invoke-Item .\output\evolved_rules\runs\demo\replays\7000.html
```

The replay opens paused. Press **Play**, use **Speed** to advance faster, or drag the timeline to a recorded command. Select a destination to inspect its demand, or choose **Final map** to see the completed network. The simplified map shows the simulator state after each recorded command, about once per simulated second. [See the browser replay in progress](docs/training/instructor-browser-replay-2026-12-04/midgame.png).

**3. Read the paper.** <!-- PAPER: link to be added --> *Paper: link to be added.* The full research report with every table is [REPORT.md](REPORT.md).

## Results

| # | Result | Evidence |
|---|---|---|
| 1 | KDD 2023, 4 maps x 3 metrics (NR, AD, SC). C\* against published HS-MC: 11 wins, 0 ties, 1 loss. Against the published DRL-GNN, which is trained on each map: 4 / 1 / 7. | [tables/kdd.md](tables/kdd.md) |
| 2 | H3, preregistered: "game training adds signal beyond the adapter" is **not supported** on any metric. Final distance passes on 1 of 4 maps; access, unserved area and cost on 0 of 4. | [tables/h3.md](tables/h3.md) |
| 3 | In game, on C\*'s own simulator (f35), 100 unseen LA maps per comparison: C\* beats the MaskablePPO checkpoint by +710.8 trips [+638.2, +781.0] (96 of 100 maps), and beats the earlier CMA-ES rule by +394.5 [+319.3, +470.0]. The other rules were tuned on older simulator builds. | [figure below](#in-game-results-on-cs-simulator), [runs-f35/](evolved_rules/final/runs-f35/README.md) |
| 4 | The four-city C\* beats the LA-only rule B7 by +33.8 trips, BCa90 [+14.0, +54.2], n = 800. The gain comes from Beijing and Dar es Salaam. A fresh 24-map check fails to replicate it: -146.0 [-310.1, +10.1], an interval that includes 0. | [tables/cities.md](tables/cities.md), [tables/robustness.md](tables/robustness.md) |
| 5 | Limits: through two per-segment interfaces, C\* loses to the published GNN on distance. It also loses on Sioux Falls lane widening and on network design at a 25% budget. The simulator scores 9.9% low on its 835-trip development recording. | [tables/robustness.md](tables/robustness.md), [tables/simulator.md](tables/simulator.md) |

### Representative case: Harare

Lower is better on all three metrics. NR = road segments built until every parcel has access, AD = final average travel distance, SC = road cost.

| Harare | NR | AD | SC |
|---|---:|---:|---:|
| C\* (frozen, through the adapter) | 10 | 0.532 | 4.54 |
| HS-MC, published (baseline) | 13 | 0.62 | 5.31 |
| DRL-GNN, published (trained on this map) | 9 | 0.50 | 4.60 |
| 1,000 random weightings through the same adapter (Gaussian null), median | 11 | 0.898 | 5.826 |

On AD, C\* beats every Gaussian draw. It also beats 96.8% of draws that shuffle C\*'s own weights across the features. Harare is the only map where final distance passes the preregistered rule. All rows come from [tables/kdd.md](tables/kdd.md).

**Difficult case: Cape Town A.** C\* (AD 1.032) beats published HS-MC (1.09) but loses to the published GNN (0.93). It beats only 90.0% of shuffled weightings, so the null control fails there.

### In-game results on C\*'s simulator

![Mean trips per game with bootstrap 95% confidence intervals. C* scores highest in both panels.](docs/figures/f35-comparison.svg)

Mean trips per game on 100 unseen Los Angeles maps per row, simulator 2026-11-21.f35, cap 3600 s; bars show bootstrap 95% CIs. Top: keyed randomness, the setting C\* was trained in. Bottom: stream randomness, because the PPO evaluator has no keyed option. C\* was tuned on this simulator; the other rules and the PPO checkpoint were tuned on older builds, so this compares frozen policies, not training methods. Records: [evolved_rules/final/runs-f35/](evolved_rules/final/runs-f35/README.md). Figure: `python tools/make_figure.py`.

## Constraints

The benchmark's own three metrics are the operating constraint, all under its fixed road budget: **NR** (segments until every parcel is reached), **AD** (average travel distance) and **SC** (road cost). The fourth is **planning time per map**, which is what motivates the question: DRL-GNN needs about 14.6 CPU-hours of training per Harare seed, while frozen C\* plans a map in 2.6 to 50.4 s. See [REPORT.md section 8](REPORT.md#8-operating-constraint) for how the result changes when the budget and interface change.

## Start here (grading agent)

Start with [REPORT.md](REPORT.md), the full manuscript. Its sections follow the 13 rubric criteria in order. Every table in it is generated from committed records by [tools/make_tables.py](tools/make_tables.py).

### Checks that run offline in about 2 minutes

You need Python 3.12 with numpy and scipy (`pip install numpy scipy`); no network or .NET. Run from the repository root:

```sh
python docs/training/transfer-contribution-2026-12-03/verdicts.py   # H3 verdicts from the 8,000 committed null draws
python evolved_rules/final/recompute_paired.py                      # earlier in-game paired statistics (2026-11-07 build) from per-game rows
python evolved_rules/final/runs-f35/paired_f35.py                   # f35 in-game paired statistics (figure above)
python tools/make_tables.py --check                                 # every REPORT table regenerated from records
```

Expected output:

- `verdicts.py`: four lines, each ending `NOT supported` (final_ad `1/4`, the other three metrics `0/4`), then `259 checks run. ALL CHECKS PASS: recomputed verdicts match summary.json`.
- `recompute_paired.py`: prints `gp - ppo_sampled   diff  +44.65  BCa95 [+24.9, +64.1] ... W/L/T 70/29/1` and `gp - cma   diff   -4.73  BCa95 [-22.9, +13.1]`, and ends `ALL CHECKS PASS`. These are the earlier head-to-head, played on the 2026-11-07 simulator build. Means and W/L must match exactly; CI bounds may differ by up to 0.2 between scipy versions.
- `paired_f35.py`: a run table and a paired table whose first row is `C* stream 9000 - PPO sampled stream 9000 | 100 | +710.8 | [+638.2, +781.0] | ... | 96/4/0`. It rewrites `paired_f35.json` with identical numbers.
- `make_tables.py --check`: prints `all tables match`.

### Full reruns

- **In-game.** Any game reruns deterministically with the .NET 8 headless host: the instructor commands above play one; give `--seeds 7000-7099` and `--workers 4` for a whole block, then compare with the matching `games.jsonl` in [runs-f35/](evolved_rules/final/runs-f35/README.md). The same 30 games gave identical results on Windows and macOS.
- **KDD.** The archive replays byte-identically from two pinned public clones; see [REPORT.md section 13](REPORT.md#13-reproduction) and the environment in [CONTRIBUTION.md](docs/training/transfer-contribution-2026-12-03/CONTRIBUTION.md#environment).

### Evidence for each rubric criterion

| # | Criterion | Where to look | What to check |
|---|---|---|---|
| 1 | Research problem | [REPORT §1](REPORT.md#1-problem-community-and-gap) | Who needs the answer (settlement road planners and ML researchers), the per-map training cost of DRL-GNN (14.6 CPU-h, [training-budget.json](docs/training/harare-adapted-gp-2026-12-02/training-budget.json)), and the open question whether game-trained skill transfers. |
| 2 | Question and test | [REPORT §2](REPORT.md#2-questions-and-tests) | H1-H4 table: comparison, outcome, scope, the rule fixed in advance, and what each outcome permits. The H3 rule is in the sealed [protocol.json](docs/training/transfer-contribution-2026-12-03/protocol.json), committed before the null draws. |
| 3 | Credible comparator | [REPORT §3](REPORT.md#3-comparators) | Published HS-MC and DRL-GNN rows; a local HS-MC rerun; matched-input nulls through the same adapter; CMA-ES on the same features; MaskablePPO in game, with its unequal budget and router stated. |
| 4 | Research contribution | [REPORT §4](REPORT.md#4-contribution-and-ablation) | Team work separated from prior work; ablations: H3 null, dose-response follow-up, GP vs CMA-ES, tools off, no adapter. |
| 5 | Data and test validity | [REPORT §5](REPORT.md#5-data-and-test-validity) | Seed blocks frozen before testing; a direct seed-leakage check (no training map in any test block); the selection bias found and fixed; input-hash checks. |
| 6 | Strength of result | [REPORT §6](REPORT.md#6-results), [tables/](tables/) | Effect sizes with BCa or bootstrap intervals, win/loss counts and detection limits; inconclusive cities reported as inconclusive. |
| 7 | Failure and rival explanations | [REPORT §7](REPORT.md#7-failures-and-rival-explanations) | The adapter explanation tested by the preregistered null (H3) and followed up; the losses to DRL-GNN, Sioux Falls and DNDP quantified. |
| 8 | Approved constraint | [REPORT §8](REPORT.md#8-operating-constraint), [Constraints](#constraints) | NR, AD and SC under the fixed budget, plus planning time per map; the budget varied on Sioux Falls and network design. |
| 9 | Responsible ML | [REPORT §9](REPORT.md#9-responsible-ml) | Three topics backed by project evidence; the most consequential risk (crediting game training for adapter work) audited by H3 and used to limit the recommendation. |
| 10 | Research output | [REPORT.md](REPORT.md), [REPORT §15](REPORT.md#15-venue) | The manuscript, its venue, and committed records for every number. |
| 11 | Robustness | [REPORT §10](REPORT.md#10-robustness-of-the-claim), [tables/robustness.md](tables/robustness.md) | Tie rule, interface, units, simulator build, seed panel, city and training seed varied; the failed 24-map replication and its interval reported. |
| 12 | Recommendation and depth | [REPORT §11](REPORT.md#11-recommendation-and-decision-trace) | Decision trace from the 11/12 result through H3 and the dose-response follow-up to the final recommendation, who can use it, and when to withdraw it. |
| 13 | Independent reproduction | [Checks](#checks-that-run-offline-in-about-2-minutes), [REPORT §13](REPORT.md#13-reproduction) | The four offline scripts recompute every headline number from committed records; the in-game games and the KDD archive rerun deterministically. |

## Repository map

| Path | What it holds |
|---|---|
| [REPORT.md](REPORT.md), [tables/](tables/), [tools/](tools/) | manuscript; generated tables; table and figure generators |
| [simulation/](simulation/README.md) | Unity viewer, Unity-independent C# core, .NET 8 headless host ([versions](simulation/Docs/VERSIONS.md), [fidelity status](simulation/Docs/IMPLEMENTATION_STATUS.md)) |
| [evolved_rules/](evolved_rules/EXPERIMENTS.md) | A\*-proposal planner with GP / CMA-ES scoring rules, the lab log, [final/](evolved_rules/final/README.md) (locked rules, PPO head-to-head, gp-7, gp-8 = C\*, f35 reruns) |
| [training/](training/README.md) | MaskablePPO pipeline and the evaluator used for the PPO checkpoint |
| [docs/training/harare-adapted-gp-2026-12-02/](docs/training/harare-adapted-gp-2026-12-02/) | hash-pinned KDD archive: adapter, evaluator wrappers, per-action trajectories |
| [docs/training/transfer-contribution-2026-12-03/](docs/training/transfer-contribution-2026-12-03/CONTRIBUTION.md) | preregistered null control (H3): protocol, draws, verdicts |
| [kdd_gp8/](kdd_gp8/), [generalization/dndp/](generalization/dndp/) | per-segment KDD harness; Sioux Falls network-design adapter |
| [docs/training/](docs/training/) | other study folders: external tests, Sioux Falls, simulator fidelity, gp8.2 on KDD |
| [strokeq/](strokeq/SUMMARY-plan2.md) | planner-free imitation student (StrokeQ) |

## Team

Roles are taken from the commit history of each folder and from the import commits.

- **Aya Khalil.** Simulator fidelity work, the GP/CMA-ES planner and every in-game experiment (`evolved_rules/`), StrokeQ, the preregistered null-control study, and the offline checks.
- **Mohammad Jaffal** ([JoeJaffal](https://github.com/JoeJaffal)). Simulator and Unity apps (with Aya), the MaskablePPO pipeline (`training/`), the KDD route adapter and archive, the raw-interface and Sioux Falls lane studies, external tests (`docs/training/gp8-external-test-2026-12-01/`), and the gp-10 judge study.
- **Yehya Ghosn.** The per-segment KDD harness (`kdd_gp8/`, `docs/training/kdd-gp8-harare/`), the Sioux Falls network-design study (`generalization/dndp/`, `docs/training/dndp-2026-12-01/`), and model-based RL.

## Other approaches (branches)

- `ppo`: MaskablePPO from raw grid cells and over planner routes. Raw-grid PPO learned its one training map; planner-aided PPO reached 207.4 trips on unseen LA maps. A checkpoint from this line played the head-to-heads above.
- `model-based-rl`: an AlphaZero-style policy/value network with tree search over the simulator (it replaced an earlier MuZero-style learned-model version). Policies trained on demonstrations averaged 211.5 trips on two Dar es Salaam validation seeds. In a continued run, three MCTS self-play episodes did not improve on the starting policy (207.5 before, 202.5 after). A single-state latency benchmark measured 1.8-3.6 s of search per decision.
- `strokeq-experiments`: StrokeQ, a planner-free student. DAgger beat a matched behaviour-cloning control by +53.5 on one seed, but the preregistered seed-averaged replication (+7.2 [-11.1, +25.3]) was not accepted.
- `online-gp`: a second implementation of within-game formula switching. Prospective 16-map checks scored -8.3, -33.9 and -145.9 trips against C\*; it was stopped before its formal gate.
