# Inputs, assignment and reproduction

## What the paper specifies

Yin et al. (2022), equation (1), minimizes total link travel time weighted by assigned flow. Section 4.6 constructs random initial designs, runs private and public transport assignments at approximate equilibrium, observes costs, fits a Gaussian process and optimizes the acquisition function subject to the integer budget using branch-and-bound. Section 3 describes averaging stochastic assignments over seeds. The relative change of 10⁻⁶ in section 4.6 is an outer optimization stopping criterion. Figure 1 shows the auto network, bus links, a rail network and the five potential projects. Section 5 specifies autos, buses, rail and combined modes, actuated signals, and fixed transit operating plans across designs. The appendix supplies trip demand. We checked executable lookup and local files for VISUM executables and version models, and reviewed the publisher and author listings for a model or code release. We found no runnable matching VISUM installation, saved model, calibration, mode-choice settings, lane-to-capacity table, signal timings, service schedules or replication seeds. The exact per-design simulation settings remain unknown. The cited repository summary `docs/training/road-planning-scores-2026-12-02/Sioux Falls.md` was absent from the machine and reachable local Git history. The earlier December 1 benchmark on the mohammad branch concerns a different set of ten-project problems. [Primary paper, §§3, 4.6, 5, Fig. 1, Tables 2–3 and A1](https://doi.org/10.3934/era.2022203)

The project variable in Table 2 names both directed arcs. Section 5 charges one budget unit per increment and limits each variable to 0–4. Our implementation increases both arcs simultaneously and debits one unit in total. The paper does not quantify the resulting directional capacity increment. TNTP provides directed base capacities and free-flow times. Every paired project happens to have equal values in its two directions. [TNTP network](https://github.com/bstabler/TransportationNetworks/blob/d1639b4ef218c17928ba573e806ddf8ba5e7ae6d/SiouxFalls/SiouxFalls_net.tntp)

| Project | Paired arcs | Base capacity per direction | Free-flow seconds |
|---:|---|---:|---:|
| 1 | 6 ↔ 8 | 4,898.587646 | 72 |
| 2 | 9 ↔ 10 | 13,915.78842 | 108 |
| 3 | 13 ↔ 24 | 5,091.256152 | 144 |
| 4 | 10 ↔ 16 | 4,854.917717 | 144 |
| 5 | 7 ↔ 8 | 7,841.81131 | 108 |

## Adapted Sioux Falls experiment

- **Demand.** All 528 positive OD cells from Table A1 were extracted from all four appendix pages and sorted by origin and destination. Omitted pairs have zero demand. The 360,600 trips sum to the TNTP total, but 12 directed values differ. The TNTP matrix transposed exactly matches Table A1. The paper's orientation is used for every comparison. One vehicle per trip and a single assignment period are assumptions. Seeded held-outs change positive OD volumes only. [Appendix data](inputs/table_a1.csv) · [Independent TNTP trip table](https://github.com/bstabler/TransportationNetworks/blob/d1639b4ef218c17928ba573e806ddf8ba5e7ae6d/SiouxFalls/SiouxFalls_trips.tntp)
- **Capacity and time.** For each paired project, replace each directional capacity with its TNTP capacity plus 2,000 times the lane count. The common 2,000 vehicles/assignment-period increment is a round engineering assumption fixed before running, with no fit to published savings. Base lane counts are unknown and unnecessary for this additive model. The TNTP file uses historical flow units that the maintainers describe as approximately hourly. All 24 zones allow through traffic. The 76 directed links retain their free times, BPR coefficient 0.15 and exponent 4. One TNTP time unit is 0.01 hours. [TNTP provenance and units](https://github.com/bstabler/TransportationNetworks/blob/d1639b4ef218c17928ba573e806ddf8ba5e7ae6d/SiouxFalls/README.md)
- **Assignment and objective.** All trips take cars. Each arc time in hours is 0.01 × free time × (1 + 0.15 × (flow/capacity)⁴). The lower-level solver assigns fixed OD volumes to minimum-current-time paths (Wardrop user equilibrium). The upper-level cost is the sum over arcs of flow × time, in vehicle-hours per demand period. Mode choice, transit service, signals and stochastic waits have no representation here. A deterministic path-based solver starts cold, generates shortest paths and shifts flow between paths for the same OD to reduce the Beckmann potential. It stops at relative gap (total cost minus OD-weighted shortest cost) / total cost ≤ 10⁻¹⁰. Each assignment checks nonnegative flow and node balance to 10⁻⁶ vehicles. [Solver](assignment.cpp) · [Runner](experiment.py)
- **Comparison rules.** Enumerate the 3,125 five-tuples in lexicographic order and include all with sum ≤ budget, including unspent budgets. Credit any cost within 0.1 vehicle-hours of the minimum. Congestion uses the larger of the two current directional volume/capacity ratios, even if only one direction is heavily loaded. It reassigns after each increment, skips capped projects and takes the first project in Table 2 order on an exact score tie. The C* diagnostic uses the native priority/hold code and the three fixed proxies in the feature audit. Both policies see only the pre-action observations their rules request. The published allocation is referenced only by the two-plan validation. [Prespecified protocol](protocol.json) · [Feature audit](FEATURES.md)
- **Held-outs.** Two unchanged-demand cases have budgets 6 and 8. Two cases independently multiply each positive directed OD by Uniform(0.75, 1.25) in row-major order, using Python Random seeds 41 and 73 at budgets 10 and 8. No rounding or total renormalization. The protocol was committed at 28dcdae before scoring. Paired comparisons use the same generated demand. All cases share one topology, set of projects, and capacity convention.
- **BO-B&B.** The paper provides the optimization framework and pseudocode. We did not locate an authenticated author implementation linked to the paper or an executable implementation with matching settings in this environment. Table 3's three-run mean of 119.132 s to find the authors' optimum is a historical measurement. Re-scoring their saved allocation locally entails one local assignment and does not run the optimizer. [Published Table 3](https://www.aimspress.com/aimspress-data/era/2022/11/PDF/era-30-11-203.pdf)

## Run it

From this experiment branch and a shell with Python 3.12 and g++ available, the following commands use only local CPU. Dependencies used here were NumPy 2.5.4, DEAP 1.4.4 and pytest 9.2.0 (the native observation helper imports pytest). With these already available, skip the environment installation. No simulator executable is needed for the adapted run.

```bash
python3 -m venv /tmp/mm-sioux-venv
. /tmp/mm-sioux-venv/bin/activate
python -m pip install numpy==2.5.4 deap==1.4.4 pytest==9.2.0
cd docs/training/sioux-falls-frozen-gp-2026-12-02
export PYTHONPATH="$(git rev-parse --show-toplevel)"
export SIOUX_SOLVER=/tmp/mm-sioux-assign.so
export OPENBLAS_NUM_THREADS=1
g++ -O3 -std=c++17 -Wall -Wextra -shared -fPIC assignment.cpp -o "$SIOUX_SOLVER"
python experiment.py benchmark
python experiment.py validate
python experiment.py run --workers 12
python verify.py
```

The runner writes the new CSV and JSON under `output/sioux-falls-frozen-gp/` in the worktree. An alternate directory can be selected with `SIOUX_OUTPUT`. Times vary by host and process warm-up. From this archive folder, `python ../../../training/archive_documentation.py --destination . --verify` checks the historical report, scripts, inputs and scores against the manifest. To repeat the optional primary-source extraction check, use Poppler's pdftotext and the original PDF and TNTP trips file. Pinned network and reference-flow bytes are already present in inputs/.

```bash
curl -fsSL https://www.aimspress.com/aimspress-data/era/2022/11/PDF/era-30-11-203.pdf -o /tmp/sioux-paper-2022.pdf
curl -fsSL https://raw.githubusercontent.com/bstabler/TransportationNetworks/d1639b4ef218c17928ba573e806ddf8ba5e7ae6d/SiouxFalls/SiouxFalls_trips.tntp -o /tmp/sioux-compare-trips.tntp
python check_sources.py /tmp/sioux-paper-2022.pdf /tmp/sioux-compare-trips.tntp
```

Table A1 data credit Ruyang Yin, Jiping Xing, Pengli Mo, Nan Zheng and Zhiyuan Liu (2022), CC BY 4.0. The archived CSV reorders entries without modifying the values. TNTP network and reference flow files come from Transportation Networks for Research at d1639b4e. The downloaded article, comparison trip file, compiled library, Python environment and intermediate page rendering are local-only. [Article and license](https://doi.org/10.3934/era.2022203) · [Network and flow-file source](https://github.com/bstabler/TransportationNetworks/tree/d1639b4ef218c17928ba573e806ddf8ba5e7ae6d/SiouxFalls)
