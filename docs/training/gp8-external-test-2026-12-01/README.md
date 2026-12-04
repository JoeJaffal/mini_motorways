# GP8 on external road-planning benchmarks

1 December 2026. The user requested measured placement against the [benchmark catalogue](../road-planning-benchmarks-2026-12-01/README.md). We evaluated the frozen C* text on the existing GP runtime at `2c4b007` and archived the results on `mohammad` at base revision `62f5095`. There was no fitting, parameter sweep or policy promotion. A full GP8 run uses its route generator, executor and upgrade choices. The external tasks below expose different actions, so each external result identifies exactly which frozen GP8 decisions were portable.

## Full GP8 in our simulator

On 24 new city/map pairs the full GP8 policy averaged **975.79 trips** and GP7 baseline B7 averaged **1,121.79**. GP8 placed second of two, winning 9 and losing 15. The paired mean was −146.0 trips. A descriptive 95% percentile bootstrap interval, resampling the six common seed IDs across all four cities in 20,000 draws, was −310.1 to +10.1. Six seed blocks give limited precision. The city-level mean differences were Beijing −292.2, Tokyo −183.7, Los Angeles −79.3 and Dar es Salaam −28.8. All 48 games reached termination. [Per-game results](local.jsonl) · [Verified summary](summary.json)

The original frozen 800-map GP8 test at revision `486f468` found the opposite ordering, 1,092.34 versus 1,058.54 trips, +33.81 with a one-sided paired p-value of 0.00294. These are different map panels and runtime revisions. This new comparison fails to replicate the direction on its six seed IDs. It provides insufficient evidence to overturn the larger test or guarantee an advantage on future maps. [Historical test extract](historical_local.json)

The chosen seeds were 61201–61206 in each of the four GP8 cities. Both policies used keyed randomness, identical starting conditions, their original complete policy texts, and the same runtime to termination. The 86,400-simulated-second cap was a watchdog. The initial batch exited with signal 15 before writing its aggregate. The same inputs were rerun, persisting each finished game. Only rows from the completed retry enter the result. B7 text SHA-256 was be5764d8bc2844002671e5931902565ba67df982cca0d579460c79bce46ddf54. [Runner](local_eval.py)

## External Mini Motorways synthetic test

The external S18-H suite has four held-out game-seed families, each with three spawn scenarios and three environment seeds, for 36 episodes. We ran the authors' 600-decision evaluator. The sort key below is mean completed deliveries per episode. Rank covers these eight entries and this split only. Median and horizon survival tell a different story from the mean.

| Rank | Entrant | Mean deliveries | Median deliveries | Score origin |
| ---: | --- | ---: | ---: | --- |
| 1 | B+, destination-aware | 156.58 | 175.5 | Rerun |
| 2 | B, resource-aware | 154.81 | 168.5 | Rerun |
| 3 | GP8 route priority and build threshold in B+'s executor | 151.03 | 176.5 | New |
| 4 | A, greedy | 148.03 | 163.0 | Rerun |
| 5 | Scripted reference | 145.53 | 162.5 | Authors' rows |
| 6 | S8C frozen stochastic policy | 25.53 | 8.5 | Authors' rows |
| 7= | Uniform legal random | 0 | 0 | Authors' rows |
| 7= | Wait | 0 | 0 | Authors' rows |

The adapter delivered 5,437 versus B+'s 5,637, won 18 paired episodes, tied four, and lost 14. Both survived to decision 600 on 28/36. On family 563352 the adapter averaged 110.9 versus B+'s 148.8. On 539595 it averaged 187.2 versus 165.7. The four related families limit generalization. B and A reproduced all 72 published episode delivery counts and episode lengths. The synthetic world produces deliveries from connected houses stochastically and contains no simulated moving vehicles. Native S36 runs a different game and horizon. [Upstream evaluation](https://github.com/EminnM/mini-motorways-agent/blob/44103c702947eec9d38f70984bcd2f9f7f25aa99/research/hierarchical_planner/code/run_baselines.py) · [Environment](https://github.com/EminnM/mini-motorways-agent/blob/44103c702947eec9d38f70984bcd2f9f7f25aa99/python/synthetic_rl/s13_env.py) · [Episode records](external.json) · [Published controls](published_controls.json)

Engineering choices were to use the same B+ candidate generator and executor, score affordable legal connections by C* priority minus C* hold, and leave unsupported features at zero. Reused edges proxy shared road cells. The visible destination component supplies demand. Removals are disabled for the adapter. Upgrades, road placement and vehicle telemetry have no faithful counterparts here. Consequently this comparison tests the transferred build decision, including its feature mapping. It cannot attribute the score difference solely to the evolved coefficients. [Adapter](external_eval.py)

## Construction and traffic assignments

| Task | Measured outcome | Interpretation |
| --- | --- | --- |
| PACE 2018, all 200 Track 1 instances | GP8-priority construction reached 18 published optima, nearest-terminal greedy reached 17. Mean per-instance excess cost over optimum was 4.57% and 4.61% respectively. Head-to-head cost favored GP8 on 8 instances, tied on 179 and favored greedy on 13. | Close to the simple heuristic in mean cost. This is a feasible-tree comparison. Official exact-track placement requires exact solutions under competition rules. [PACE inputs and optimum values](https://github.com/PACE-challenge/SteinerTree-PACE-2018-instances) · [All 200 costs](steiner.json) |
| SteinLib B and C, all 38 instances | GP8 and greedy each hit 8 optima. Mean excess cost above optimum was 2.57% for GP8 and 3.05% for greedy. GP8 won 12, tied 24 and lost 2. | The same route scorer gained more here than on PACE. [B optima](https://steinlib.zib.de/showset.php?B) · [C optima](https://steinlib.zib.de/showset.php?C) · [Costs](steinlib.json) |
| Online Steiner road network, graph 0 | Across 10 deterministic arrival sequences of 2,000 terminals, GP8's total construction cost equalled the authors' no-prediction greedy rule on every sequence. All 19,990 connections had identical incremental costs. | No cost advantage with these road units and features. Benchmarked against the online baseline without future-terminal predictions. [Original generator and cost rule](https://github.com/Chenyang-1995/Online-Steiner-Tree) · [Results](online.json) |
| Road Planning for Slums, four shipped graphs | Both methods connected all parcels. GP8 vs cheapest-first segments were 14/14 (CapeTown1), 34/35 (CapeTown2), 10/11 (Epworth Demo), 39/45 (India). GP8's total road length was lower on CapeTown2 and India, higher on the other two. | GP8 used fewer segments on three layouts and tied on one, but fewer segments need not mean cheaper construction. The published GNN used fewer segments to reach full access on all four. Final travel-distance and cost comparisons are below. [Inputs and metric definitions](https://github.com/tsinghua-fib-lab/road-planning-for-slums) · [Costs and actions](parcels.json) |
| Sioux Falls DNDP, ten 10-project instances, 50% budget, base demand | Mean total system travel time in the paper's scaled units was 6,016.45 for GP8, 6,039.27 for cheapest-first and 7,480.23 for the existing network. GP8 averaged 9.50% above the paper's nonlinear traffic assignment result for its selected designs (mean of ten percentage gaps). Two GP8 scores rounded to the paper's value at one decimal. | Beats cheapest-first on one design and ties on nine by travel time (four-decimal tolerance). About 19.6% less travel time than the existing network. The paper's reference is a best-design evaluation, without a general nonlinear optimality certificate. [Inputs and Table B.1 supplement](https://github.com/davidrey123/DNDP/tree/160ca7dfe35df5abed139a3394a085be7a21d49d/Paper) · [Projects, budgets and flow checks](traffic.json) |

**Published settlement benchmark comparison.** For all four maps, the cheapest-first rerun reproduced the authors’ masked Greedy-C access count, final average distance and final cost at published precision. The graph-policy method from the paper (DRL-GNN) reached full access sooner and produced shorter final journeys on every map. The transferred GP8 rule spent less on construction on every map. Coverage, distance and cost have different units and there is no agreed single ranking across all three. [Authors’ full results table](https://github.com/tsinghua-fib-lab/road-planning-for-slums/blob/a3d86fbb201545415ddc1e09ea997b20089effd1/assets/overall_results.png)

| Layout | Segments to access, GP8 / GNN | Final average distance, GP8 / GNN | Final construction cost, GP8 / GNN |
| --- | ---: | ---: | ---: |
| Harare | 10 / 9 | 0.88 / 0.50 | 4.32 / 4.60 |
| Cape Town A | 14 / 13 | 1.68 / 0.93 | 7.60 / 8.24 |
| Cape Town B | 34 / 31 | 2.04 / 1.51 | 14.52 / 15.62 |
| Mumbai | 39 / 29 | 2.40 / 1.51 | 20.56 / 22.82 |

**How the projections work.** Each adapter calls the frozen priority function with GP8's own feature scaling. PACE uses the cost and hop count of a cheapest path from the built tree to each remaining terminal. Both entrants start at the lowest-numbered terminal, use the same shortest paths and add a whole path at a time. All outputs were checked for connectivity, tree edge count and cost against the published lower bound. Online Steiner reveals one new terminal at a time. Candidate attachments are shortest metric links to previously revealed terminals, charging the authors' metric-link cost. The adapter uses cost and hops, breaking shortest-path ties by fewer hops. Sequences use the authors' uniform-without-replacement generator and our fixed seeds 0–9. [PACE runner](steiner_eval.py) · [Online runner](online_eval.py)

For parcel access, each candidate is one legal segment under the authors' mask. Features are edge cost, one hop, existing road endpoints, and endpoints that become three-way junctions. Record the first full-access step and continue through the published 50% construction-budget stopping rule. For Sioux Falls, eligible projects are the original directed links. GP8 sees project cost and length. As in greedy, remaining budget filters the available projects until none fits. For scoring only, the independent solver minimizes the Beckmann potential with the released OD demand and BPR delay functions. We checked flow conservation and a shortest-path relative equilibrium gap below 0.0001 on every design. Observed maximum absolute relative gap was below 0.00000008. Omitted game features are zero. Direct mapping of project costs into tile-cost units is an engineering assumption, and the relative scaling of cost and length affects rankings. These are route-scoring diagnostics. [Parcel runner](parcel_eval.py) · [Traffic runner](traffic_eval.py)

## Coverage limits

The native S36 comparator requires the installed commercial game and plugin. The standard Steam libraries, home directory and mounted volume search did not locate the executable or matching app manifest. Official human challenges likewise lack an executable local entry point. We tested the public synthetic suite from the same team. MOSS RoadPlanning's official archive endpoint returned HTTP 404 with NoSuchBucket, and we found no verified mirror of the benchmark inputs. CityFlow, RESCO and LibSignal ask for signal phases. GP8 places infrastructure and cannot select phases. Flow, Flatland, MAPF, Robot Runners and vehicle-routing tasks require direct vehicle control or dispatch. The transit suites require transit-line or station decisions. Those entries have no measured GP8 placement. Further SteinLib classes and the spatial-network search paper were outside the tested graph panels. [Native entry requirements](https://github.com/EminnM/mini-motorways-agent) · [MOSS data issue](https://github.com/tsinghua-fib-lab/moss-benchmark/issues/2)

## Reproduction

Use the GP runtime checkout as the working directory with Python 3.12 and its evolved-rules dependencies, the Release TrafficHost build for the local test, and the external repositories at the revisions below. Run the archived Python scripts by absolute path. The environment variables designate the matching checkout roots. Independent dependency targets were used locally to avoid changing the repository environment. The parcel runner needs NumPy, SciPy, NetworkX 2.8.8, matplotlib, pandas and pyshp. The DNDP scorer uses CVXPY with Clarabel. The synthetic environment uses Gymnasium 1.2.2.

| Script | External source revision | Environment |
| --- | --- | --- |
| external_eval.py | EminnM/mini-motorways-agent 44103c702947eec9d38f70984bcd2f9f7f25aa99 | S18_ROOT |
| steiner_eval.py | PACE-challenge/SteinerTree-PACE-2018-instances 4df73cea9c311faea7d03e6d6bffa8733c34a1aa | PACE_ROOT |
| steinlib_eval.py | SteinLib B and C archives and published optimum tables | STEINLIB_ROOT |
| online_eval.py | Chenyang-1995/Online-Steiner-Tree 779324a4c5bb9f51f94a26a7f7779fdfa90b0425 | ONLINE_ROOT |
| parcel_eval.py | tsinghua-fib-lab/road-planning-for-slums a3d86fbb201545415ddc1e09ea997b20089effd1 | PARCEL_ROOT |
| traffic_eval.py | davidrey123/DNDP 160ca7dfe35df5abed139a3394a085be7a21d49d | DNDP_ROOT |
| local_eval.py | Local runtime 2c4b007562cf6abd108f58161bfda9167fe59ad6 | EVOLVED_RULES_RANDOMNESS=keyed |

```bash
export PYTHONPATH=. PYTHONHASHSEED=0 OPENBLAS_NUM_THREADS=1 RAYON_NUM_THREADS=1
python "$REPORT/external_eval.py"
python "$REPORT/steiner_eval.py"
python "$REPORT/steinlib_eval.py"
python "$REPORT/online_eval.py"
python "$REPORT/parcel_eval.py"
python "$REPORT/traffic_eval.py"
EVOLVED_RULES_RANDOMNESS=keyed python "$REPORT/local_eval.py"
python "$REPORT/summarize.py"
```

For SteinLib, save the official B.tgz and C.tgz downloads with their respective showset pages named B.html and C.html under STEINLIB_ROOT. Their archive SHA-256 values were a8854fadb55071ab76be51261914a5768300401938ddf2b67823b6f44432d0ea and 0486d949ca037ff72f3207de1a5a681baa9001a104822b492867236ede96e6ec. [SteinLib downloads](https://steinlib.zib.de/download.php)

Here REPORT is this archive's directory. The C* text SHA-256 was 7140f960fe396c30cd50a620deb98fade61f09bc82e3053bc02f4c1dbb5c6b10. The TrafficHost DLL SHA-256 was b13b5acfa317411e97667442202ce530b380595150fe45461968c8b01ac0e37c. No game assets, external serialized graphs, model weights, compiled solvers or game binaries are included.
