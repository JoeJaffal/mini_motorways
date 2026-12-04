# Does a game-trained road policy transfer to real road planning? A preregistered test

**Evidence report · 3 December 2026.** The archive it tests is `../harare-adapted-gp-2026-12-02/` (ARCHIVE below); its trajectories are in [`measurements/`](../harare-adapted-gp-2026-12-02/measurements/).

## Result in brief

C\* is a road-building policy evolved in the game Mini Motorways. Given complete candidate routes by an adapter, it plans roads on four real informal-settlement maps from Zheng et al. (KDD 2023). It connects every parcel and beats the paper's heuristic (HS-MC) on final travel distance on all four maps.

A **preregistered null control** asked whether game training is responsible: the same adapter ranks routes with random weightings of the same seven route features. The answer is **no, on every metric**.
- **Final distance.** C\* beats ≥ 99.4% of random Gaussian weightings on every map. But it beats only 90–97% of its own weights shuffled across features, short of the preregistered bar on 3 of 4 maps.
- **What C\*'s advantage reduces to.** C\* ranks well because one coefficient falls on the input where the adapter writes "projected distance gain". How much that coefficient matters depends on the units the adapter's authors chose for that input. Shrinking the input ×0.1 or ×0.01 sends C\* most of the way back to the random median.
- **Access and cost.** C\* is ordinary on these metrics (61st–92nd percentile).

The adapter alone is not enough either: only 1–4% of random weightings beat HS-MC.

**Contribution:**
1. A null-controlled protocol for testing game-to-real policy transfer.
2. A negative result: apparent transfer that reduces to an adapter design choice.
3. Reproduction on three machines.

## Claims and status

The tests behind C3 and C4 were preregistered in [`protocol.json`](protocol.json) (commit 3489320) before any null, tie-break or dose-response run. Statuses were updated on 2026-12-03 after those runs.

| # | Claim | Evidence | Status |
|---|---|---|---|
| C1 | A frozen game-trained policy (C\*), given complete routes by an adapter, connects every parcel and beats local HS-MC on final distance on 4 of 4 maps, including all 3 maps held out from development. This survives the reversed tie rule. | ARCHIVE/measurements (`cstar-*-0.json`, `hs-*.json`); `measurements/tie-last-cstar-*.json`; [`tables/kdd.md`](../../../tables/kdd.md) | Shown |
| C2 | Revised. The adapter's one-step lookahead on the objective is necessary but not sufficient. Only 1.3–4.4% of random Gaussian weightings of its features beat local HS-MC on final distance (10.7–16% of permuted ones). How routes are ranked still matters. | `measurements/summary.json` (`beats_hsmc_final_ad`) | Shown |
| C3 | Game training adds signal beyond the adapter. | Preregistered null control, `measurements/summary.json` | **Not supported** on any metric (see below) |
| C4 | Revised. C\*'s access results (first access 10, 13, 29 and 32 builds; unserved area 51, 83, 445 and 702 on Harare, Cape Town A, Cape Town B and Mumbai) are unchanged under the reversed tie rule. They are **not** attributable to game training: on access metrics C\* sits at the 61st–92nd percentile of random weightings. | ARCHIVE/measurements (`cstar-*-0.json`); `measurements/tie-last-cstar-*.json`; `summary.json` | Shown (descriptive only) |
| C5 | The results reproduce on other machines. The archive regenerates its 20 deterministic C\*, cheapest-legal-segment and HS-MC runs identically on three machines: an x86 laptop under WSL, an Apple M1 and an Apple M4. One machine's check is committed as `measurements/regen-timing.json`. The other two checks, and the byte-for-byte cross-check of 18 null draws recomputed on a different machine, were observed during the runs and have no committed result file. | `measurements/regen-timing.json`; [Environment](#environment) | Shown (one committed record; two further machines observed) |

## The null control (preregistered)

Two nulls, each with 1,000 draws on each of 4 maps:
- **Gaussian:** random directions on standardized features.
- **Permutation:** C\*'s standardized effective weights, shuffled across the features.

The rule: C3 holds for a metric if C\* reaches the 95th percentile or higher under both nulls on at least 3 of 4 maps.

| Final distance (lower is better) | Harare | Cape Town A | Cape Town B | Mumbai |
|---|---:|---:|---:|---:|
| C\* | 0.532 | 1.032 | 1.490 | 1.576 |
| Gaussian null median [5–95%] | 0.898 [0.633, 1.078] | 1.758 [1.156, 2.079] | 2.752 [1.681, 3.327] | 2.614 [1.696, 3.716] |
| C\* percentile, Gaussian ; permutation | 1.000 ; 0.968 | 0.994 ; 0.900 | 0.998 ; 0.944 | 0.997 ; 0.935 |
| Null draws beating local HS-MC, Gaussian ; permutation | 4.4% ; 16.0% | 1.5% ; 13.6% | 1.3% ; 10.7% | 1.7% ; 12.3% |

**Verdicts:** final distance passes on 1 of 4 maps; first access, unserved area and cost on 0 of 4. No null draw failed to connect every parcel.

`python docs/training/transfer-contribution-2026-12-03/verdicts.py` recomputes these percentiles and verdicts offline from the committed draws and asserts that they equal `measurements/summary.json`.

## C3 verdicts (preregistered rule: percentile ≥ 0.95 under both nulls on at least 3 of 4 maps)

The percentiles below are listed Harare / Cape Town A / Cape Town B / Mumbai, as Gaussian ; permutation.

- **final_ad: not supported** (passes on 1 of 4 maps: Harare). On final_ad, C\*'s game-trained weights are not distinguishable from random weightings of the same route features (percentiles: 1.000, 0.994, 0.998, 0.997 ; 0.968, 0.900, 0.944, 0.935). On this metric, the transfer result is attributable to the adapter, not to game training.
- **first_access: not supported** (0 of 4). On first_access, C\*'s game-trained weights are not distinguishable from random weightings of the same route features (percentiles: 0.666, 0.858, 0.920, 0.800 ; 0.662, 0.879, 0.874, 0.828). On this metric, the transfer result is attributable to the adapter, not to game training.
- **unserved_area: not supported** (0 of 4). On unserved_area, C\*'s game-trained weights are not distinguishable from random weightings of the same route features (percentiles: 0.640, 0.765, 0.896, 0.855 ; 0.612, 0.788, 0.859, 0.839). On this metric, the transfer result is attributable to the adapter, not to game training.
- **cost: not supported** (0 of 4). On cost, C\*'s game-trained weights are not distinguishable from random weightings of the same route features (percentiles: 0.832, 0.792, 0.699, 0.731 ; 0.916, 0.860, 0.756, 0.813). On this metric, the transfer result is attributable to the adapter, not to game training.

**Note on the fixed wording for final_ad.** The wording was fixed before the runs and is kept unchanged. It sits uneasily with the data: C\* beats at least 99.4% of Gaussian weightings on every map, and only 1–4% of Gaussian weightings beat HS-MC, so the adapter alone does not produce the result. What fails is the permutation null: C\*'s weights, shuffled across features, often do as well. The descriptive and exploratory results below explain why.

## Why: what C\*'s ranking reduces to

These analyses are exploratory, run after the verdicts. They are in [`measurements/exploratory.json`](measurements/exploratory.json).

- **C\* is a linear scorer here.** Under the adapter it scores routes as an exact linear function of the seven features (largest deviation 9×10⁻¹⁶ over 49,019 candidate routes). Its largest standardized weight by far (0.198) is on `shop_unassigned`. In the game that input measures unassigned shop demand; the adapter writes the projected distance gain into it, as gain × parcels / median edge length.
- **Which permutations do as well.** 138 of the 1,000 permutation draws put the largest weight on that input. Among them, C\* is ordinary on final distance (percentiles 0.775 / 0.283 / 0.594 / 0.529 for Harare / Cape Town A / Cape Town B / Mumbai); among the other 862 it beats 99.9–100%.
- **Rescaling that input.** Scaling C\*'s coefficient on it by 0.1 and by 0.01 moves final distance toward the null median, while access is unchanged:

  | Map | C\* | ×0.1 | ×0.01 |
  |---|---:|---:|---:|
  | Harare | 0.532 | 0.576 | 0.779 |
  | Cape Town A | 1.032 | 1.488 | 1.668 |
  | Cape Town B | 1.490 | 2.492 | 2.601 |
  | Mumbai | 1.576 | 1.670 | 1.924 |

  Game training supplied the sign of this coefficient; its effective size depends on the adapter's unit choice.
- **Related policies.** B7 and cma-7 share C\*'s tree structure and weight the same input similarly (standardized weights 0.159 and 0.199; C\* 0.198). They carry larger penalties on `pair_connected` (−0.143 and −0.384; C\* −0.045) and finish worse on every map. gp-3 scores all routes identically under the adapter (all effective weights are 0), so its run is a tie-rule baseline only, not evidence about game strength.

## Robustness and reproducibility

- **Tie rule.** All of C\*'s top-score ties happen after full access. Reversing the tie rule leaves every access result unchanged and moves C\*'s final distance by up to 4% (0.545, 0.994, 1.510, 1.595). The Cape Town B "win" over the published GNN becomes a tie: 1.5101 vs 1.51.
- **Three machines.** The archive regenerates its 20 deterministic C\*, cheapest-legal-segment and HS-MC runs identically on a WSL laptop (x86), an M1 and an M4 (Apple silicon). Its own audits pass, and its RESULTS table and figure rebuild byte-identically (see [Environment](#environment)). Only the regeneration record of one machine is committed (`measurements/regen-timing.json`).
- **Cross-machine draws.** The null was computed on all three machines. 18 draws recomputed on a different machine were byte-identical.
- **Independent replay.** A separately written evaluator replays the archived builds and the 230 C\* tie-break builds, and reproduces every distance, cost and first-access value.

## Protocol-neutral changes during the runs

These changes did not alter any draw or metric definition.

- `run_null.py` gained a `--layouts` flag (commit c963294).
- The draws were sharded across the three machines (the laptop, the M1 and the M4), after each machine passed the regeneration check. The per-machine shards are aggregated into `measurements/null/*.jsonl` (1,000 lines per null and map).
- A duplicate laptop process ran permutation draws 850–999 concurrently with the intended one. Every file was validated afterwards: it parses, matches its name, used the full budget, and no temporary files were left.

## Environment

The archive was rerun independently of the machine that built it. Pins for the x86 machine:

- **Machine:** Intel Core i7-13620H (10 cores, 16 threads), WSL 2, Ubuntu 24.04.3 LTS, 7 GB RAM given to WSL.
- **Python:** system Python 3.12.3. The venv was created with `--without-pip`, and pip was bootstrapped from `https://bootstrap.pypa.io/get-pip.py`, because `python3.12-venv` was not installed and no sudo was available.
- **Packages:** the archive's pinned versions, except that torch comes from the CPU wheel index (`https://download.pytorch.org/whl/cpu`) instead of cu126:

  `torch==2.9.1+cpu numpy==2.5.5 scipy==1.18.1 pandas==3.1.2 networkx==2.8.8 pyshp==3.1.11 matplotlib==3.11.2 deap==1.4.4 PyYAML==6.0.4 geopandas==1.2.0 tensorboard==2.21.0 setproctitle==1.3.8 absl-py==2.5.1 pytest==9.2.0`

- **Sources:**
  - `tsinghua-fib-lab/road-planning-for-slums` @ `a3d86fbb201545415ddc1e09ea997b20089effd1`
  - `brelsford/topology` @ `2232a3da3cfa7bbe3f4e5eb48049baac6e67f662`
  - this repository

Environment variables (`$WORK` is any working folder holding the venv, the two clones and this repository):

```bash
source "$WORK/venv/bin/activate"
export PYTHONPATH="$WORK/repo" OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MPLBACKEND=Agg
export PYTHONHASHSEED=0 PYTHONDONTWRITEBYTECODE=1
export ZHENG_ROOT="$WORK/harare-zheng-benchmark"
export TOPOLOGY_ROOT="$WORK/harare-topology"
export HARARE_OUTPUT="$WORK/out"
export archive="$WORK/repo/docs/training/harare-adapted-gp-2026-12-02"
```

**Cold archive validation (2026-12-03).** These are the archive's own validation commands (no model fitting):

```bash
cd "$archive"
for L in Epworth_Demo CapeTown1 CapeTown2 india; do python audit.py "$L" --source "$archive/measurements"; done
python summarize.py "$archive/measurements" "$HARARE_OUTPUT/from-archive.md" && cmp RESULTS.md "$HARARE_OUTPUT/from-archive.md"
python map_figure.py "$archive/measurements" "$HARARE_OUTPUT/from-archive.png" && cmp harare-plans.png "$HARARE_OUTPUT/from-archive.png"
```

**Result:** all four audits passed, taking 9 s, 10 s, 42 s and 87 s. The regenerated `RESULTS.md` and `harare-plans.png` are byte-identical to the archived files.

Then, from this folder, `python regen.py --workers 8` regenerates the 20 archived deterministic runs and checks them field by field, and `python analyze.py` rebuilds `measurements/summary.json` from `measurements/null/*.jsonl`.

## Limitations

- **Maps.** There are four, all from one benchmark, and archived results on all of them were seen before the preregistration.
- **Determinism.** The planners are deterministic, so each method's result is one plan per map.
- **Local GNN.** The local DRL-GNN had under 1% of the authors' training budget, so we compare with the published numbers instead.
- **What the null asks.** It tests the scorer only, with the route generator held fixed. It cannot say whether a differently designed adapter would let game training matter.
