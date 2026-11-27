# Branch `strokeq-experiments`: StrokeQ, a planner-free stroke-map student

This branch is the final `main` plus one commit with the StrokeQ experiment records and run tooling that `main` does
not keep. The StrokeQ code itself (`strokeq/*.py`, its tests, `strokeq/SUMMARY-plan2.md`, the FINAL pre-registration
`strokeq/prereg/final-panel.json`) is already on `main` and is not changed here.

**Who:** Aya Khalil (lab log entries 2026-11-15 to 2026-11-27).

## What it is

A neural network ("the student") plays the game directly from a stroke map, with no road planner. It learns by
copying the CMA-ES rule cma-1 ("the teacher"). Two training chains with the same compute were compared: DAgger (the
student plays and the teacher labels the student's own situations) against plain behaviour cloning on more teacher
games. A short Q-learning fine-tune was piloted on top. Score = trips completed before gridlock (cap 3,600 s).

## What this commit adds

| path | content |
|---|---|
| `strokeq/EXPERIMENTS.md` | the full lab log: every gate, panel, failure and cost, with mean / median / best and n |
| `strokeq/prereg/panel3-r76p.md` | the PANEL3 seed-averaged pre-registration, verbatim, as committed before any PANEL3 game |
| `strokeq/night-queue.ps1`, `strokeq/stop-night.ps1` | Windows overnight training queue and its morning stop |
| `strokeq/mac-watch.sh` | Mac-side watcher that verifies and imports trained models by sha256 |
| `strokeq/colab_run.sh` | resumable behaviour-cloning run on Google Colab |
| `strokeq/tests/test_launcher.py`, `strokeq/tests/test_mac_watch.py` | tests of the scripts above |

## How to run (from the repo root)

Tests of the added scripts (on Windows: 7 passed, the macOS-only test skipped):

    python -m pytest strokeq/tests/test_launcher.py    # Windows PowerShell only; skips elsewhere
    python -m pytest strokeq/tests/test_mac_watch.py   # needs bash and shasum (macOS); skips elsewhere

The P1 commands, one of the eight PANEL3 waves shown (the others change only `--model` and `--wave`); they need the
trained models under `output/strokeq/models/`, which are not in the repo:

    python -m strokeq.explore collect --panel --model output/strokeq/models/p2-r2-s2/model.pt --wave panel3-R2s2 --seeds 66000-66999 --workers 6
    python -m strokeq.seedavg --pair output/strokeq/games/panel3-R2s2 output/strokeq/games/panel3-C2s2 \
        --pair output/strokeq/games/panel3-R2s3 output/strokeq/games/panel3-C2s3 --out output/strokeq/runs/panel3-P1.json

Model weights, game files and run JSONs were not committed (size); the training recipes are in the lab log. Every
game was played on simulator `2026-11-10.f34` with the teacher code frozen at tag `gp6-final`. On `main` the
simulator and the teacher code have moved on, so the recorded numbers are not expected to reproduce bit for bit.

## Key results (all in `strokeq/EXPERIMENTS.md`; brackets are 95% paired CIs on the mean trip difference)

- FINAL, 400 fresh maps, one training seed, DAgger p2-r2 647.0 vs control p2-c2 593.5: **+53.5 [+13.5, +91.8]**, accepted.
- FINAL, student p2-r2 vs teacher cma-1 870.4: **−223.4 [−261.0, −186.9]**, not accepted. Both in section "FINAL (Task 19 ...)".
- RL pilot (Q fine-tune vs BC continuation, 1,000 TRAIN maps): **−42.6 [−68.0, −17.8]**, NO-GO. Section "Plan 3 pilot".
- Pre-registered seed-averaged replication (P1, training seeds 2 and 3, 1,000 fresh PANEL3 maps): **+7.2 [−11.1, +25.3]**,
  not accepted. Per-seed margins for seeds 0-3: +30.5, +44.2, −10.4, +24.8 (seed-level t-interval [−14.7, +59.2]).
  Section "R76-P results"; protocol in `strokeq/prereg/panel3-r76p.md`.

## Why it was not the final method

The best student stayed about 223 trips below the rule it copied, the RL fine-tune made play worse, and the
single-seed DAgger gain did not hold up in the pre-registered seed-averaged test. DAgger reliably cut early
gridlocks (on FINAL, 19 against 45 games ended before 600 s) but did not reliably raise the score. The study on
`main` therefore uses the evolved rule directly.

Commit ids and ruling labels (R9, R76-P, ...) in the lab log refer to records outside this repository.
