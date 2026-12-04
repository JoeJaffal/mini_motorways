# Can frozen GP8 choose lanes in Sioux Falls?

**The full C* planner has no native lane-widening action.** It ranks grid routes between houses and shops. Building those candidates and deciding when to hold requires game state absent from the Sioux Falls task. Its direct score is therefore undefined. As a diagnostic, we executed its frozen priority and hold expressions with a shared native game fixture and three explicit Sioux Falls proxies. The resulting rule spent all ten lanes and finished **5.254% above the exact local minimum**, versus **0.386%** for widening the most congested road. The congestion rule won all four held-outs as well. [Policy identity, native decision trace and input audit](FEATURES.md)

## Adapted Sioux Falls experiment

The unchanged network scored **74,802.25 vehicle-hours**. The paper's allocation **[3,0,4,3,0]** scored **57,994.06**, saving **16,808.19 vehicle-hours**. Yin et al. reported **1,907 hours** saved in their stochastic multimodal VISUM experiment. The local evaluator uses the paper's Table A1 demand, a deterministic car-only equilibrium, TNTP road capacities and an assumed increment of 2,000 capacity units in each direction per lane. The published plan was reserved for evaluator validation. Its local gap is 0.739%. We did not reproduce the authors' BO-B&B optimizer or time it locally. [Evaluator checks](validation.json) · [Published experiment](https://doi.org/10.3934/era.2022203)

The allocations follow Table 2 in this order — **6↔8, 9↔10, 13↔24, 10↔16, 7↔8**. Cost and savings are vehicle-hours per assignment period. Gap is 100 × (cost/minimum − 1). Seconds are local elapsed wall time, and evaluations are cold standalone traffic assignments, including intermediate observations and final scoring.

| Case | Method | Lanes | Cost | Savings | Gap | Seconds | Evaluations |
|---|---|---|---:|---:|---:|---:|---:|
| Base, 10 | Exact | 2,1,3,4,0 | 57,568.49 | 17,233.76 | 0.000% | 0.690 | 1,753 |
| Base, 10 | C* diagnostic | 0,2,4,4,0 | 60,593.19 | 14,209.07 | 5.254% | 0.120 | 1 |
| Base, 10 | Congestion | 3,1,2,4,0 | 57,790.71 | 17,011.54 | 0.386% | 0.046 | 11 |
| Budget 6 | Exact | 2,0,2,2,0 | 61,001.55 | 13,800.71 | 0.000% | 0.212 | 432 |
| Budget 6 | C* diagnostic | 0,0,4,2,0 | 63,614.18 | 11,188.07 | 4.283% | 0.015 | 1 |
| Budget 6 | Congestion | 3,0,1,2,0 | 61,121.76 | 13,680.49 | 0.197% | 0.032 | 7 |
| Budget 8 | Exact | 2,1,2,3,0 | 59,209.72 | 15,592.53 | 0.000% | 0.432 | 1,007 |
| Budget 8 | C* diagnostic | 0,0,4,4,0 | 61,880.60 | 12,921.65 | 4.511% | 0.016 | 1 |
| Budget 8 | Congestion | 3,0,2,3,0 | 59,415.87 | 15,386.38 | 0.348% | 0.042 | 9 |
| Demand 41, 10 | Exact | 2,1,3,4,0 | 60,083.43 | 18,916.27 | 0.000% | 0.728 | 1,753 |
| Demand 41, 10 | C* diagnostic | 0,2,4,4,0 | 63,535.51 | 15,464.18 | 5.745% | 0.013 | 1 |
| Demand 41, 10 | Congestion | 3,1,2,4,0 | 60,207.75 | 18,791.95 | 0.207% | 0.055 | 11 |
| Demand 73, 8 | Exact | 2,0,3,3,0 | 57,817.96 | 15,185.83 | 0.000% | 0.447 | 1,007 |
| Demand 73, 8 | C* diagnostic | 0,0,4,4,0 | 60,194.61 | 12,809.18 | 4.111% | 0.014 | 1 |
| Demand 73, 8 | Congestion | 3,0,2,3,0 | 58,194.45 | 14,809.34 | 0.651% | 0.033 | 9 |

On the four prespecified variations, the diagnostic's **median gap was 4.397% and its worst was 5.745%**. Congestion's median was **0.278%** and its worst **0.651%**. Both hit the exact minimum **0/4** times. The diagnostic recorded **0 wins, 0 ties and 4 losses** against congestion (0/0/5 including the base). Exhaustive search found a unique minimum in every case. These results describe budget and OD changes on the same 24-node network. [Raw per-case results](cases.json) · [Held-out specification frozen before evaluation](protocol.json)

## What drove the choices?

At the first base decision, the five priority scores were **0.09515, 0.10389, 0.11264, 0.11264, 0.10389**. The hold threshold was **−1.20965**. Projects 3 and 4 tied, so project 3 won by Table 2 order. It reached its four-lane cap before the rule switched to project 4. At step 9, projects 2 and 5 tied at **0.02577** and project 2 won. The full sequence was **3,3,3,3,4,4,4,4,2,2**. The only input that differed across eligible roads was free-flow segment time. Remaining budget shifted scores and hold together across roads. The fixture supplied all shop and grid state. Demand could change the evaluated cost but could not change this ranking. Hold allowed the full budget on every tested case. [All priority scores, thresholds, actions and congestion traces](traces.json)

Each exhaustive scan includes feasible underspends. The base had **1,753 feasible allocations** out of 3,125. We measured each scan independently with 12 local processes. The smaller unchanged-demand budgets overlap the base. The archived cache contains **4,513 distinct demand/allocation scores** across 5,952 case rows. After enumeration, replaying either policy used **zero additional assignments** and reproduced every action and score. Cold congestion requires one assignment before each lane and one for the final plan. The diagnostic needs only its final assignment. Computing savings separately from scratch needs the unchanged-network score too, which congestion and exhaustive already evaluate. Timings exclude common evaluator initialization and include policy setup; the first diagnostic also paid first-use imports and compilation. [Complete score and congestion cache](allocations.csv)

A 12-plan benchmark took 0.049 s before the full scan. The unchanged and published plans repeated exactly. The independent TNTP reference-flow control agreed within 0.00014 vehicle-hours. All 4,513 costs repeated byte-for-byte in the raw cache after fixing a JSON serialization error. Tightening the assignment relative gap from 10⁻¹⁰ to 10⁻¹² changed any cost by at most **0.000421 vehicle-hours**. The closest runner-up across cases was **11.342 vehicle-hours** away, well beyond the preregistered **0.1 vehicle-hour** tie tolerance. The remaining uncertainty is the choice of transport model and adapter. [Numerical audit](audit.json) · [Benchmark](benchmark.json)

[Run commands, input provenance and model assumptions](REPRODUCE.md) · [Archive checksums](manifest.json)
