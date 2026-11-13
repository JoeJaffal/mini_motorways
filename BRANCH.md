# Tried approach: AlphaZero-style policy/value network with tree search (`mbrl/`)

Author: Yehya Ghosn. Code and notes are in `mbrl/`, last changed 13 November 2026.

## What it is

A learned agent that edits the road network itself. A convolutional encoder reads
the simulator observation (42 grid channels, 19 scalars). A candidate-scoring
policy head ranks proposed actions (road strokes, driveways, motorways, upgrades,
wait), and a value head estimates the return. Single-agent PUCT tree search
expands candidates by running the headless simulator itself (snapshot or
reset-and-replay branching). Training mixes demonstrations from a goal heuristic
with MCTS self-play. An earlier version searched inside a learned MuZero-style
latent dynamics model. That version is described in `mbrl/TRAINING_REPORT.md`,
and its code is not included. Architecture and loop: `mbrl/ONBOARDING.md`,
`mbrl/README.md`. Hand-set rules and inputs: `mbrl/limitations/`.

## How to run (from the repository root)

    pip install -r mbrl/requirements.txt      # numpy, torch
    python mbrl/smoke.py                      # synthetic checks, no simulator needed

`smoke.py` passes on main plus this branch. The training, evaluation and search
scripts (`train.py`, `evaluate.py`, `benchmark_search.py`, `check_*.py`) talk to
an extended `TrafficHost.dll`. That host adds `tripsDispatched`/`congestionSeconds`
counters, `forkFuture` and snapshot commands, and it was built on an earlier
simulator. The host binary and the run outputs (`output/mbrl/...`, checkpoints,
traces) were never committed. Main's `simulation/Headless` host does not provide
those commands, so `TrafficEnv.reset` stops with an "Incompatible simulator host"
error. The full commands are in `mbrl/ONBOARDING.md` ("Running in this workspace").
The Unity live viewer also needs `ModelLiveViewer.cs`, which was never committed;
`--viewer browser` (`mbrl/viewer.html`) is the self-contained viewer.

## Key results (local development runs, earlier simulator)

All game results are on two Dar es Salaam validation seeds (200000, 200001).

| Result | Number | Recorded in |
| --- | --- | --- |
| Policies trained on demonstrations, normalized MSE and Huber value loss | both 211.5 mean trips (286 and 137) | `mbrl/ONBOARDING.md` (results table), `mbrl/RECOVERY_EXPERIMENT.md` |
| `controlled-v3`, initial policy, before self-play | 207.5 (278 and 137) | `mbrl/ONBOARDING.md` |
| `controlled-v3`, after three MCTS self-play episodes | 202.5 (268 and 137) | `mbrl/ONBOARDING.md` |
| One MCTS validation game, `controlled-v2` initial model | 288 trips (seed 200000) | `mbrl/ONBOARDING.md` |
| Goal heuristic controls (current proposal generator) | 100.5 without guards, 80 with guards | `mbrl/RECOVERY_EXPERIMENT.md` |
| Original 10-episode learner | 56 after demonstrations, 33.5 at episode 5, 20 at episode 10 (heuristic 58) | `mbrl/RECOVERY_EXPERIMENT.md` |
| Search latency, one Los Angeles state, 32 rollouts, depth 4 | median 3.625 s (1 worker), 2.399 s (2), 1.765 s (4) per decision | `mbrl/README.md` ("Parallel search on CPU cores") |

The `controlled-v3` run stopped on validation patience and kept its initial
(episode-zero) model. The self-play episodes did not improve on it.

## Why it was not the final method

- MCTS self-play did not beat the demonstration-trained starting policy
  (202.5 vs 207.5), and the 300-second search-budget sweep showed no clear gain
  from more rollouts (`mbrl/ONBOARDING.md`).
- The evidence is two validation seeds on one city. The held-out test
  (`final-test.json`) was never run.
- Search costs seconds per decision (1.8 to 3.6 s for one state), and it depends
  on a custom host build that was never merged into the main simulator.
- The runs used an earlier simulator version, so the scores cannot be compared
  with the final study's numbers on main.
