# Branch `online-gp`: within-game formula switching (second implementation)

This branch is the final main plus one commit. The commit adds a second, independent implementation of within-game formula switching, which we call the "trigger GP". Aya Khalil and Mohammad "Joe" Jaffal built and ran it from 30 November to 1 December 2026. Main's `evolved_rules/g10` holds the first implementation (gp-10); it is left unchanged here.

## What it is

The policy starts each game with C*. On a fixed grid of minutes (0, 3, 5, ..., 21) it reads 16 global state features. The first time a learned condition holds, it permanently replaces one C* tree with one of eight fixed donor trees (`evolved_rules/online_gp/donors/`). Rules are scored offline: a table holds the final trips of each (map, minute, donor) continuation, and DEAP GP searches conditions over it (`search.py`). Every candidate is compared, map by map, against C*, against a timed switch (same donor at a fixed minute) and against a static switch, with the controls fitted on the same maps. A rule that never fires scores zero against C*.

## Contents

- `evolved_rules/online_gp/`: trigger rules, table builder, search, live check, validation and the checkpoint runner. See its README for the full protocol.
- `evolved_rules/tests/test_online_gp.py`: unit tests and host tests.
- `simulation/Headless/WorldCheckpoint.cs`, and `Program.cs`, which adds the `checkpoint` and `restoreCheckpoint` host commands. These copy the world in memory so that donor continuations can share one replay to the switch point.
- `evolved_rules/ops/s0twin.py`: main's file plus an optional `restored=` argument to `_twin`, used by `checkpoints.py`. It is otherwise unchanged.
- `docs/training/gp10-priority-readout-2026-11-30/`: the readout scripts and results. The prospective checks are in `results/rolling/`.
- `docs/training/gp10-runpod-2026-12-01/`: the checkpoint figure and its plot script.
- `docs/training/gp10-more-training-2026-12-01/`: a retrospective study of learning-set size on cached outcomes.
- `docs/training/gp10-online-smoke-2026-11-30/`: the one-map implementation check.

## How to run (from the repository root)

```bash
dotnet build simulation/Headless -c Release          # host with the checkpoint commands
export PYTHONHASHSEED=0
python -m pytest -q evolved_rules/tests/test_online_gp.py -m 'not host'
TAG=smoke SEEDS=400 CITIES=Tokyo W=4 bash evolved_rules/online_gp/run_table.sh   # one-map table
python docs/training/gp10-runpod-2026-12-01/plot_checkpoints.py             # redraws the figure
```

The full search, selection and validation commands are in `evolved_rules/online_gp/README.md`. They need many CPU-hours. The readout scripts expect machine-local pools under `../s0-out/`, which are not in the repository; `history_probe.py` also needs an external archive of M4 screening games (`../m4-games.zip`). The records were produced on the source branch with the same f35 simulator. Main's later changes to the shared code leave the simulated games unchanged. They add a keyed-randomness field to replays, end-of-game metric fields in `evolved_rules/agent.py` (with a new cache code version), and optional logging and variant tags in `s0twin.py`.

## Key result

There were three prospective checks. Each fitted a fresh GP candidate and then measured it on 16 maps it had not seen: four seeds in each of Los Angeles, Beijing, Tokyo and Dar es Salaam. The values are mean paired trips per map, candidate minus comparison.

| Check (seeds) | vs C* | vs timed | vs static | Fired | Record |
|---|---:|---:|---:|---:|---|
| 1 (412-415) | -8.25 | +7.8125 | +20.6875 | 11/16 | `docs/training/gp10-priority-readout-2026-11-30/results/rolling/full412.json` |
| 2 (416-419) | -33.875 | +38.1875 | -204.75 | 14/16 | `.../results/rolling/full416.json` |
| 3 (420-423) | -145.9375 | 0 | 0 | 16/16 | `.../results/rolling/full420.json` |

The checkpoint figure prints check 1 as -8.2, and main's README gives -8.3; both are roundings of -8.25. In check 3 the condition (`shops < 5`, `full420-frozen.json`) already held at minute 0 on every map. That made the candidate identical to its timed and static controls, so it was in effect an immediate unconditional donor swap.

Under the spending rule in `checkpoints_review.py`, the run paused when two consecutive checks both averaged at or below zero against C* and the one-sided 95% upper estimate was below zero. Checks 2 and 3 averaged -89.90625 together, with an upper estimate of -28.79 (`results/rolling/review-pause.json`). An earlier reduced-grid rule averaged -55.4375 against C* on seeds 408-411 (`results/rolling/probe408.json`). In the retrospective study, fits on 44 learning maps with inner selection still averaged -10.26 trips against C* (`docs/training/gp10-more-training-2026-12-01/summary.json`, `with_selection` → `44`).

## Why it is not the final method

No candidate beat C* on prospective maps, and the losses grew with each refit. The run was stopped on 1 December 2026, before the pre-registered selection on seeds 438-449 and the 200-map validation on seeds 450-499. No formal gate was reached, so these numbers are exploratory, from 16 maps per check. They show only that this approach did not find a switching rule better than C*.
