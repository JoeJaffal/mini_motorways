# gp-10 Stage 0 and judge study: scripts, formulas and game records

This folder backs the gp-10 results of 2026-11-30 summarised in [`../../EXPERIMENTS.md`](../../EXPERIMENTS.md)
(entry "2026-11-30: gp-10 Stage 0 results and the night pilot"): the Stage 0 measurements, the preregistered
mid-game swap (null on 200 fresh maps), the edit screen, the ceiling edits, the end-of-game mechanism, and the
trained and nonlinear judges (no judge beats chance on realistic edits). The trigger gate and the late-game pilot
that followed are in [`../../g10/PILOT.md`](../../g10/PILOT.md). The night's full decision log is in the repository
history (`evolved_rules/analysis/gp10/README.md` at commit `8f68b8f3`).

Start formula f0 = C\* (`../../final/gp8/challengers/cstar.txt`), simulator `2026-11-21.f35-keyed`. Every seed is
from the training range (Stage 0: 1-32; validation of the night pilot: 300-349; M1 fresh maps: 350-362), so no
test or held-out validation seed was used.

## Contents

| Path | What it is |
|---|---|
| `data/stage0/` | Stage 0 runs (128 maps = seeds 1-32 x 4 cities) on the M4 (`gp10-m4-in/`) and on the 32-thread Linux machine (`gp10-teammate-in/`); per run `games.jsonl` and `meta.json`, plus `check_*.txt` integrity checks |
| `data/stage0-report.json` | the Stage 0 report (S0.1-S0.7 measurements) |
| `data/night/` | the laptop's night runs on validation seeds 300-349: pool and series, the swap and static arms, edit twins (`val-upg3-*`, `val-negprio`, `val-negupg`), the random mutants (`val-mut0`-`val-mut9`, `mutants/`) |
| `data/m4/` | the M4's runs: edit screen (`screen-*`), reference pools, the cma-1 start-formula check (`cma1/`), mutants 0-9 on its Stage 0 maps, twin archives (`twins/*.tar.gz`) |
| `data/m1/` | the M1's fresh maps 350-362: pool, series, mutants 1 and 5-9 |
| `data/pilot/` | game records of the late-game pilot (`g10/PILOT.md`): the laptop hold-out (`lap/`), the M4 and rig pools and training logs |
| `formulas/` | edited formulas used as edits: `donor_negprio.txt` (C\*'s priority tree negated), `donor_negupg.txt` (upgrade tree negated), `cstar_gp3prio.txt` |
| `scripts/` | analysis scripts (Python): detection (`detect.py`, `detect_state.py`), mechanism split (`split.py`), screen statistics, trained and nonlinear judges, mutant generation and selection |
| `selection.json` | output of `scripts/select_mutants.py` for the judge redo: the selection rule (act rate and divergence minute on 380 screened maps), the chosen edits and their train/test split by seed |

Home-folder paths in `meta.json` files are redacted to `<home>/`. Twin snapshots and step files are not included;
the game records are enough to recompute every number.

## Running the scripts

The scripts were run on the laptop from the folder above the worktree, with the working-folder names on the left.
To rerun one, recreate that layout (or symlink these folders):

- `gp10-night/<dir>/games.jsonl` = `data/night/<dir>/games.jsonl`; `gp10-night/*.py` = `scripts/`;
  `gp10-night/*.txt` (edited formulas) = `formulas/`; `gp10-night/mutants/` = `data/night/mutants/`.
- `gp10-m4-in/...` and `gp10-teammate-in/...` = `data/stage0/gp10-m4-in/...` and `data/stage0/gp10-teammate-in/...`;
  `gp10-s0-report-v2.json` = `data/stage0-report.json`.
- `../s0-out/...` (the M4's own output folder) = `data/m4/`.
- `gp10-m1-in/...` = `data/m1/...`.

Most scripts need only the game environment's Python (`evolved_rules/requirements.txt`). `nonlinear_judge.py` and
`refmodel_trees.py` also need scikit-learn (1.9.1 was used, in a separate environment).
