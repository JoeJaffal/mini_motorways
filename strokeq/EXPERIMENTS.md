# StrokeQ experiments

Every score table shows mean, median and best side by side, plus the number of games (n).

## Task 6: teacher-data smoke waves (2026-11-15, version sq1-v1, simulator 2026-11-10.f34)

Teacher: `tree:evolved_rules/seeds/gp7/cma1_3tree.txt` (cma-1 3-tree), normal teacher, LA smoke seeds 60530-60553,
12 workers on this laptop, cap 3600 s, `--verify` on. Two waves on the same 24 seeds:

- `smoke`: gated (ruling R9, the default);
- `smoke-nogate`: `--no-gate`, the plain teacher (its games are exactly `evolved_rules.agent.play_game`'s).

```
python -m strokeq.generate --wave smoke --seeds 60530-60553 --kind clean --policy tree:evolved_rules/seeds/gp7/cma1_3tree.txt --workers 12 --verify
python -m strokeq.generate --wave smoke-nogate --seeds 60530-60553 --kind clean --policy tree:evolved_rules/seeds/gp7/cma1_3tree.txt --workers 12 --verify --no-gate
```

All 48 games completed (0 failed), all 48 recordings passed `evolved_rules.verify.verify_recording`, and all 48
ended by game over (none reached the cap).

| wave | n | mean trips | median | best | worst | games/h | wall | mean bytes/game | max bytes | decisions/game (A / B) | stored frames/game |
|---|---|---|---|---|---|---|---|---|---|---|---|
| smoke (gated) | 24 | 842.5 | 824.0 | 1495 | 274 | 155 | 9.3 min | 288,406 | 478,973 | 346 / 313 | 373 |
| smoke-nogate | 24 | 831.1 | 888.5 | 1718 | 273 | 182 | 7.9 min | 402,824 | 724,501 | 507 / 479 | 526 |

games/h includes the replay verification. The gated wave is slower per game because it computes `may_change` and
`legal_mask` for each teacher command.

**Disk:** 0.29 MB per gated game × 8,000 = 2.3 GB, well under the 15 GB budget, so the grids are not
delta-encoded.

**Paired difference, gated − ungated (same seeds), n = 24:** mean +11.5 trips, median +0.5, SD 270.4, SE 55.2,
95% CI [−102.8, +125.7] (t, 23 df). The gate does not change the teacher's score detectably on 24 maps. The
spread is large because skipping a no-op draw saves one game-second, so the two games of a seed diverge after the
first skip.

**Gate counters per gated game** (the ungated wave does not count them):

| counter | mean | median | min | max |
|---|---|---|---|---|
| skipped_noops | 232.8 | 243.0 | 89 | 355 |
| forced_offers | 0.5 | 0.0 | 0 | 2 |
| reversed_draws | 37.5 | 36.5 | 14 | 57 |
| mask_violations | 0.0 | 0.0 | 0 | 0 |

Per seed (trips gated / ungated, gated counters):

| seed | gated | ungated | diff | skipped_noops | forced_offers | reversed_draws | mask_violations |
|---|---|---|---|---|---|---|---|
| 60530 | 1131 | 895 | +236 | 253 | 1 | 36 | 0 |
| 60531 | 769 | 764 | +5 | 217 | 0 | 38 | 0 |
| 60532 | 1153 | 1718 | -565 | 295 | 0 | 51 | 0 |
| 60533 | 487 | 487 | +0 | 168 | 0 | 29 | 0 |
| 60534 | 748 | 658 | +90 | 253 | 0 | 37 | 0 |
| 60535 | 1095 | 1114 | -19 | 221 | 0 | 52 | 0 |
| 60536 | 1396 | 1194 | +202 | 277 | 1 | 42 | 0 |
| 60537 | 937 | 1213 | -276 | 291 | 0 | 56 | 0 |
| 60538 | 873 | 882 | -9 | 246 | 0 | 46 | 0 |
| 60539 | 274 | 273 | +1 | 89 | 0 | 35 | 0 |
| 60540 | 542 | 684 | -142 | 149 | 0 | 14 | 0 |
| 60541 | 561 | 608 | -47 | 226 | 2 | 30 | 0 |
| 60542 | 1040 | 423 | +617 | 322 | 1 | 43 | 0 |
| 60543 | 567 | 560 | +7 | 125 | 0 | 33 | 0 |
| 60544 | 534 | 486 | +48 | 214 | 1 | 39 | 0 |
| 60545 | 679 | 299 | +380 | 240 | 0 | 34 | 0 |
| 60546 | 996 | 1038 | -42 | 307 | 1 | 57 | 0 |
| 60547 | 840 | 1149 | -309 | 254 | 2 | 25 | 0 |
| 60548 | 808 | 1104 | -296 | 181 | 1 | 42 | 0 |
| 60549 | 876 | 992 | -116 | 157 | 0 | 33 | 0 |
| 60550 | 436 | 405 | +31 | 138 | 0 | 17 | 0 |
| 60551 | 1495 | 972 | +523 | 335 | 1 | 35 | 0 |
| 60552 | 740 | 1046 | -306 | 355 | 1 | 29 | 0 |
| 60553 | 1244 | 982 | +262 | 274 | 0 | 48 | 0 |

**reversed_draws (a gate rule added in Task 6, not in R9's text; ratified by ruling R10):** R9 expected 0
mask violations, but the first gated runs had 46-49 per game. Every one was a network-changing draw masked only by
draw_mask's reverse-duplicate rule: the teacher drew the backward copy of a stroke whose forward copy is legal. The
gate now sends the forward copy (the same cells) instead. On seeds 60525 and 60523, two hosts in lockstep, one sent
the teacher's stroke and one its reverse, gave identical observations at every step after all 95 such draws. With
this rule, mask_violations is 0 in all 24 games.

**Fix round 1 (scope of reversed_draws):** the gate first reversed any masked draw whose reverse was legal. The
strict rules and the stock are direction-dependent (a bridge needs a road cell before it on the stroke,
WaterLinkViolation reads the start cell, bridge crossings are counted onto water from land), so a draw illegal in its
own direction could be swapped for one with a different effect. Now only `strokeq.mask.reverse_duplicates` draws are
reversed: legal before reduction (strict rules and stock in their own direction), drawn backward, no house end,
reverse legal. Every other masked draw is sent unchanged and counted in mask_violations. The gated wave was re-run on
the fixed code as `smoke-r1`:

```
python -m strokeq.generate --wave smoke-r1 --seeds 60530-60553 --kind clean --policy tree:evolved_rules/seeds/gp7/cma1_3tree.txt --workers 12 --verify
```

| wave | n | mean trips | median | best | games/h | wall | mean bytes/game |
|---|---|---|---|---|---|---|---|
| smoke-r1 (gated, fixed gate) | 24 | 842.5 | 824.0 | 1495 | 157 | 9.2 min | 288,407 |

All 24 ok, all replay-verified. Each game equals its `smoke` game: the same recorded actions, every stored array
equal, and the same trips and counters (skipped_noops 232.8, forced_offers 0.5, reversed_draws 37.5,
mask_violations 0 per game). Only the recording's simulatorCommit field differs. So none of the teacher's reversed
draws in the smoke data was illegal in its own direction. The `smoke` numbers above, measured before the final
`_index`/`_mask` refactor, are therefore also the numbers of the committed code. In a separate check on seeds 60523,
60525 and 60530 (131 reversed draws), no reversed draw had different road or bridge costs in its two directions, and
none started or ended on unbuilt water.

## Task 7: Markov-teacher check (2026-11-15, version sq1-v1, simulator 2026-11-10.f34)

Seeds 50000-50199 (training block), both teachers gated (R9/R10), cma-1 3-tree, 12 workers, waves run one after the
other (normal-check 03:09-03:48, markov-check 03:48-04:33). 0 failed games in either wave.

| Teacher | Games | Mean trips | Median | Best | Wall s/game (mean / median) |
|---|---|---|---|---|---|
| normal (gated) | 200 | 865.4 | 873.5 | 2360 | 133.7 / 113.6 |
| markov (gated) | 200 | 673.7 | 646.0 | 1553 | 156.9 / 133.2 |

- Paired difference, markov minus normal: **-191.6 trips** (95% CI -241.9 to -141.4, SE 25.6; median -189.5; markov
  ahead on 59 of 200 maps).
- Wall time: markov/normal = 1.17 on total wall time (per-game ratio mean 1.68, median 1.22). Both waves shared the
  machine with Tasks 9-10, so the ratio is rough; it is well under the 3x bar either way.
- 200 maps cannot resolve a ±30 difference (paired SE about 26-28), but this difference is about 7 SE below -30.

**Decision (rule from Plan 1 Task 7):** the paired difference is below -30, so use **normal** (gated) for all clean
and eps demos, and **markov only for labels** (teacher_label as the dry-run labeller, e.g. for DAgger in Plan 2).
Re-deciding at every primitive step loses about 190 trips: committing to a whole route within one decision is worth
a lot, which is what the burst set (G0b) and the previous-action planes have to let the student recover.

The check waves are sq1-v1 game files. sq1-v2/v3 changed the file format and the frame columns, so they are kept
only as evidence; wave 1 re-records 50000-50199 at the current version.

## Task 11: BC trainer GPU smoke (2026-11-15, version sq1-v3, RTX 3050 6 GB laptop)

Ruling R12: this is a throughput and memory check only. G0 (held-out games, overfit and the 6-h run) comes after
wave 1 is finished.

Data: the first 40 finished wave-1 clean files (seeds 50000-50039, 12,225 setting-B decisions). The list was fixed
while the wave-1 generator (12 workers) was still running, so the machine was loaded throughout. StrokeNet
(width 32, 4 levels, 2.2 M parameters), batch 64, AMP, 4 DataLoader workers with 1 torch thread each:

```
python -m strokeq.train_bc --games <the 40 files> --setting B --flood 1 --out output/strokeq/models/smoke-t11 --steps 300 --batch 64 --workers 4 --log-every 25 --ckpt-every 100
```

| measure | value |
|---|---|
| training steps/s (steps 26-300, 11 windows of 25) | mean 4.47, min 3.90, max 4.95 |
| samples/s | 286 |
| share of wall time waiting for data | 0.62 |
| peak GPU memory (torch max_memory_allocated) | 0.79 GB |
| loss (bc + 0.25 hazard), steps 1-25 → 276-300 | 8.46 → 3.15 (bc 8.17 → 3.00) |
| skipped illegal targets | 0 |
| G0 eval throughput (g0_report, 4 workers, 8 unseen files, 2,116 decisions) | 152 decisions/s |

The trainer is limited by its data workers, not the GPU: at 62% data wait the GPU alone could run about 12 steps/s.
Each sample costs about 20 ms of worker CPU, mostly `legal_mask` (16 ms); the encoder takes 2.3 ms and
`equivalent_set` 2.3 ms. With wave 1 finished and the generator stopped, more workers (`--workers 8` to `12`)
should raise throughput roughly in proportion until the GPU limit. At 4.5 steps/s a 6-h run is about 97k steps
(6.2 M samples), about 12 passes over wave-1 clean (about 500k decisions).

The first attempt of this run crashed at step 1 with a CUDA "Memory allocation failure" / "unknown error"
while about 3 GB of RAM was free. The same command ran cleanly when retried a few minutes later, as did a
10-step run without workers. The 6-h G0 run should be launched with `--resume`-able checkpoints (the default
`--ckpt-every 1000`) so a crash like this costs at most 1000 steps.

## Task 12: G0b tools dry run (2026-11-15, version sq1-v3)

Ruling R12: this checks that `strokeq.foresee` runs end to end and times it. It is not gate G0b, which runs on the
G0 model and the held-out block 59900-59999 once wave 1 is finished.

Model: the Task 11 GPU smoke model (`output/strokeq/models/smoke-t11`, 300 steps on 50000-50039). Baseline fit on
20 wave-1 clean files (50000-50019, 48,865 rows). Stand-in held-out set: 8 wave-1 clean files the model never saw
(50040-50047, 2,348 setting-B decisions, 18,803 rows), 2,000 game-level resamples, CUDA, with the 12-worker wave-1
generator running:

```
python -m strokeq.foresee --model output/strokeq/models/smoke-t11/model.pt --train <50000-50019 files> --heldout <50040-50047 files> --out <dry.json>
```

| stage | seconds |
|---|---|
| baseline rows (20 files) | 0.7 |
| baseline fit (2 horizons, LBFGS) | 0.8 |
| held-out rows and model scores (8 files) | 4.4 |
| bootstrap (2 horizons, 21 bins each) | 1.5 |

Scaled to the real run (about 2,500 wave-1 files and 100 held-out files, about 2,440 rows per game), G0b should
take about 3 minutes. Peak memory is dominated by the training rows (about 6 M rows, under 1 GB).

What the dry run already shows about the gate's baseline, from only 3-7 games per bin: in the 1000-1400 s bins the
baseline's AUC was 0.985-1.000 for "overflow within 120 s" and 0.974-1.000 for "within 300 s". Its largest weight is
on the shop's demand / capacity. If the baseline stays this close to 1 on 100 held-out games, a ΔAUC of 0.03 is
out of reach by construction, whatever the hazard head learns. The smoke model's own AUCs (0.26-0.73 in those bins)
mean nothing after 300 steps.

## R18 eps smoke: perturb_scheme per-decision-v1 (2026-11-15, version sq1-v3, simulator 2026-11-10.f34)

Written before the smoke ran. Scheme: ε = 0.15 rolled once per teacher decision (each command step and the first
step of each intended wait run), random move by the 50/20/30 split (road draw / any draw / single wait). On a teacher
wait the wait share sends the teacher's own WAIT_1 (no other single-step wait exists at the primitive level), so it
counts as a fired roll (`perturb_fired`, `perturb_parts["wait"]`) but not as a perturbation (`perturbed_steps`);
this is the literal reading of the 50/20/30 split. "Perturbations per
game" below means `perturbed_steps`; `perturb_draws` counts the random draws among them.

Bar (R18, pre-registered): frames with zero road stock < 10% AND mean trips >= 0.85 x 842.5 = 716
(the Task 6 gated clean smoke on the same 24 seeds). The zero-stock number judged is the **mean over games of the
share of stored decision frames (union of A and B decision boundaries) whose road stock (`inv0`) is 0**, the measure
used for w1-clean. The step-weighted share (each stored frame weighted by the primitive steps until
the next stored frame) is reported beside it; if the two fall on opposite sides of 10% the result is reported as not
a clean pass and left for a separate decision. Clean reference (Task 6 `smoke`, n = 24): 0.03% of decision frames, 0.04%
of steps, mean road stock 46.7 tiles, 120.7 draws sent per game.

```
OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 python -m strokeq.generate --wave smoke-eps-v1 --seeds 60530-60553 --kind eps --eps 0.15 --policy tree:evolved_rules/seeds/gp7/cma1_3tree.txt --teacher normal --workers 4
```

Result (24 of 24 games ok, 0 failed, exit 0; 8.4 min on 4 workers next to the 8-worker w1-clean run, 171 games/h,
0.25 MB/game; folder `output/strokeq/games/smoke-eps-v1`, policy sha256 4e946a5d...7c38):

| wave (seeds 60530-60553) | n | mean | median | best | min | zero-stock decision frames | zero-stock steps | mean road stock |
|---|---|---|---|---|---|---|---|---|
| clean gated (Task 6 `smoke`) | 24 | 842.5 | 824.0 | 1495 | 274 | 0.03% | 0.04% | 46.7 |
| eps 0.15, per-decision-v1 | 24 | 659.8 | 672.0 | 1055 | 4 | 4.37% | 4.65% | 23.5 |

Paired eps - clean, per seed: mean -182.7 trips (95% t-CI -328.1 to -37.4), median -164.5; eps/clean ratio of means
0.78. 4 of 24 eps games have >= 10% zero-stock decision frames (60532 20%, 60545 16%, 60533 13%, 60547 10%); the
median game has 2.4%.

Per game (mean; median, min-max): ε rolled on 175.9 decisions; fired 25.8; perturbations (`perturbed_steps`) 23.7
(26, 2-34); random draws among them (`perturb_draws`) 16.6 (17.5, 1-27). Fired rolls by part: road draw 12.0, any
draw 4.7, wait 8.2, upgrade 1.0 (an offer pending), none 0. Draws sent per game 120.9 (teacher-intended draws 122.1),
against 120.7 in the clean smoke. mask_violations 0. Every game ended by overflow (terminated 24/24).

**R18 bar: FAIL.** Zero-stock frames 4.4% < 10% (both measures pass, no game-level split), but mean trips 659.8 <
716. Per R18, w1-eps is dropped from wave 1 and G0 runs on w1-clean only. The scheme was not tuned to the bar.

Notes:
- The stock drain is fixed: about 17 random draws per game instead of about 150-175, and the zero-stock share fell
  from 77% (the single per-step game measured on 60531) to 4.4%. The trip loss is not explained by stock: games lose
  most where an early random draw costs the opening (60531: the very first decision, the teacher's 1-cell link, was
  replaced by a 13-cell random draw at t = 0; with the starting stock spent the teacher waited 80 s and the first
  shop overflowed at 141 s, 4 trips against 769 clean; 60530 -875, 60538 -535 with zero-stock 0%).
- With n = 24 and a per-seed SD of about 344 trips the paired CI is wide (±145), but its upper end (-37) is still
  below 0, and the bar is on the mean as written.

## Task 11: gate G0 (2026-11-16, version sq1-v3, simulator 2026-11-10.f34)

Training data: **w1-clean only**, 1,600 games (seeds 50000-51599, gated normal cma-1 3-tree), 507,251 setting-B
decisions. R19 allows w1-clean + w1-eps and keeps the weak waves out; w1-eps was dropped when the R18 eps smoke
failed (section above; ruling R24), so no eps game is in the set. Held-out: the `heldout` wave, 100
games on seeds 59900-59999 recorded with the same teacher, 32,087 setting-B decisions; no held-out seed is in the
training set. Both runs at HEAD 87401e9, clean tree, from the overnight chain `output/strokeq/logs/g0-chain.ps1`:

```
python -m strokeq.train_bc --games output/strokeq/games/w1-clean --setting B --flood 1 --out output/strokeq/models/g0a-overfit --steps 3000 --batch 64 --overfit 2000 --workers 12 --log-every 100 --ckpt-every 1000
python -m strokeq.train_bc --games output/strokeq/games/w1-clean --setting B --flood 1 --out output/strokeq/models/g0-main --steps 146000 --batch 64 --workers 12 --log-every 200 --ckpt-every 1000 --eval-heldout heldout
```

| measure (G0 main) | value |
|---|---|
| model | StrokeNet width 32, 4 levels, 70 input planes, 30 globals |
| steps × batch | 146,000 × 64 = 9.3 M samples, about 18 passes over the 507,251 decisions |
| DataLoader workers | 12 (the R23 probe's pick; its w12 mean was polluted by a forced sleep, see below) |
| training steps/s (730 windows of 200 steps) | mean 6.46, median 6.54 |
| share of wall time waiting for data | mean 0.433, median 0.434 (last 10 windows 0.23-0.43) |
| peak GPU memory | 0.79 GB |
| loss (bc + 0.25 hazard), steps 1-200 → 145,801-146,000 | 4.84 → 0.51 (bc 4.66 → 0.50, hazard 0.72 → 0.033) |
| skipped targets (illegal / perturbed / other / eps wait) | 0 / 0 / 0 / 0 |
| non-finite steps (skipped by the AMP scaler) | 59 of 146,000 (3 in the first window, then about 1 per 2,000-4,000 steps) |
| wall time | 18:20 → 00:48 (6 h 28 min, including the held-out evaluation) |

Try 1 of G0 main died 46 s after launch (18:21:14, exit -1073740791 = 0xC0000409) with a cuDNN
CUDNN_STATUS_EXECUTION_FAILED error in backward, about 7 minutes after the last of four forced sleeps. The chain
retried it (at 18:23, per the run notes); no checkpoint existed yet, so try 2 started again from step 0 (config.json
`resumes`: one entry, step 0) and ran to the end with exit 0. The sleeps (17:58-18:15, during the worker probe and
G0a, and 00:46-00:48, during the held-out evaluation) were forced by AsusOptimization.exe calling SetSuspendState,
which the keep-awake helper cannot block; no process died and the evaluation finished unaffected.

**G0 (a), overfit** (2,000 decisions of w1-clean, 3,000 steps, row `g0_overfit` in
`output/strokeq/models/g0a-overfit/metrics.jsonl`; measured on the same 2,000 decisions):

| metric | n | value | bar |
|---|---|---|---|
| top1 | 2,000 | 0.9995 | ≥ 0.95 pass |
| top5_nonwait | 837 | 1.0000 | |
| top5_nonwait_noupgrade | 779 | 1.0000 | |
| upgrade_acc | 58 | 1.0000 | |
| wait_acc | 1,163 | 0.9991 | |
| illegal_argmax (masked) | 2,000 | 0.0000 | |
| illegal_argmax_raw | 2,000 | 0.0805 | |

**G0 (b), held-out** (seeds 59900-59999, row `g0_heldout` in `output/strokeq/models/g0-main/metrics.jsonl`, also
`g0.json`):

| metric | n (decisions) | value | bar |
|---|---|---|---|
| top1 | 32,087 | 0.5985 | |
| top5_nonwait | 13,210 | 0.9345 | |
| **top5_nonwait_noupgrade** (R19's bar) | 12,315 | **0.9298** | ≥ 0.70 pass |
| upgrade_acc | 895 | 1.0000 | ≥ 0.90 pass |
| wait_acc | 18,877 | 0.4786 | none; see the wait-label caveat below |
| illegal_argmax (masked) | 32,087 | 0.0000 | 0 by construction (the mask is applied before the argmax) |
| illegal_argmax_raw | 32,087 | 0.1067 | reported per R19 |

A top-5 hit means any of the five best actions is in the decision's equivalent ∪ burst set.

Wait-label caveat (R19): a wait decision whose chunk was cut short by an interrupt has a singleton target (exactly
that WAIT_k), so a model that waits for a slightly different length is scored wrong. wait_acc 0.4786 is therefore
partly limited by the labels and has no bar; it is not a gate metric.

Without masking, 10.7% of held-out argmaxes would be illegal actions (8.1% on the overfit set): the network leaves
some mass on masked actions and relies on the mask at play time.

**G0: PASS** (G0a top1 0.9995 ≥ 0.95; held-out top5_nonwait_noupgrade 0.9298 ≥ 0.70 and upgrade_acc 1.0000 ≥ 0.90).
Task 13 may start.

## Task 12: gate G0b (2026-11-16, version sq1-v3)

Model: the G0 main model (`output/strokeq/models/g0-main/model.pt`, 146,000 steps on w1-clean). Baseline: logistic
regression (torch, L2 1e-3) on time, the shop's overcrowded_for, the max overcrowded_for over all shops and the
shop's demand / capacity, fit on all 1,600 w1-clean files (4,166,600 rows; observed rows / positives: 3,438,292 /
65,114 at 120 s, 2,626,339 / 139,074 at 300 s). Held-out: the 100 `heldout` games (59900-59999, 32,087 setting-B
decisions, 264,157 rows, 0 off grid). 2,000 game-level bootstrap resamples, seed 0. Run at the end of the G0 chain
(00:48-00:51; train rows 71.4 s, fit 3.2 s, held-out scores 55.8 s, bootstrap 29.2 s). Raw output:
`output/strokeq/models/g0-main/g0b.json` and `output/strokeq/logs/g0b.log`.

```
python -m strokeq.foresee --model output/strokeq/models/g0-main/model.pt --heldout heldout --train output/strokeq/games/w1-clean --out output/strokeq/models/g0-main/g0b.json
```

AUCs are rounded to 4 decimals from g0b.json (the log prints 3, at which 1600-1700 would read 0.950). "games (with
positives)" counts held-out games with rows in the bin and, in brackets, those with at least one positive row. The
gate bins are 1000-1400 s. Bins without an AUC are left out: at 120 s, 0-600 s (no positive row) and 1700-1800 s
(all 49 rows positive); at 300 s, 0-400 s (no positive row) and 1500-1800 s (all rows positive).

**Overflow within 120 s:**

| bin (s) | rows | positives | games (with positives) | model AUC | baseline AUC | ΔAUC | 95% CI |
|---|---|---|---|---|---|---|---|
| 600-700 | 19,399 | 50 | 100 (3) | 0.8155 | 0.9949 | -0.1795 | [-0.3868, -0.1028] |
| 700-800 | 22,014 | 70 | 100 (3) | 0.9818 | 0.9983 | -0.0165 | [-0.0341, +0.0004] |
| 800-900 | 25,327 | 27 | 97 (2) | 0.9999 | 0.9945 | +0.0053 | [+0.0004, +0.0137] |
| 900-1000 | 22,524 | 186 | 97 (14) | 0.8900 | 0.9814 | -0.0914 | [-0.2128, -0.0039] |
| **1000-1100** | 23,369 | 459 | 95 (22) | 0.9595 | 0.9864 | -0.0270 | [-0.0572, -0.0017] |
| **1100-1200** | 20,733 | 542 | 84 (26) | 0.9275 | 0.9766 | -0.0492 | [-0.0966, -0.0123] |
| **1200-1300** | 16,661 | 726 | 76 (42) | 0.8679 | 0.9494 | -0.0815 | [-0.1293, -0.0370] |
| **1300-1400** | 10,347 | 856 | 60 (42) | 0.9255 | 0.9842 | -0.0587 | [-0.1210, -0.0155] |
| 1400-1500 | 5,065 | 683 | 37 (28) | 0.9518 | 0.9822 | -0.0304 | [-0.0636, -0.0076] |
| 1500-1600 | 2,048 | 291 | 23 (21) | 0.9694 | 0.9863 | -0.0169 | [-0.0348, -0.0024] |
| 1600-1700 | 531 | 172 | 10 (10) | 0.9353 | 0.9504 | -0.0151 | [-0.0382, -0.0109] |

**Overflow within 300 s:**

| bin (s) | rows | positives | games (with positives) | model AUC | baseline AUC | ΔAUC | 95% CI |
|---|---|---|---|---|---|---|---|
| 400-500 | 10,036 | 2 | 100 (2) | 0.7898 | 0.9045 | -0.1148 | [-0.1961, -0.0464] |
| 500-600 | 12,917 | 26 | 99 (2) | 0.7091 | 0.8815 | -0.1725 | [-0.3297, -0.0128] |
| 600-700 | 18,851 | 112 | 100 (5) | 0.8022 | 0.8670 | -0.0648 | [-0.1990, +0.1786] |
| 700-800 | 21,195 | 146 | 100 (12) | 0.8916 | 0.9530 | -0.0614 | [-0.1888, +0.0006] |
| 800-900 | 22,083 | 394 | 97 (19) | 0.6954 | 0.7801 | -0.0847 | [-0.1815, +0.0187] |
| 900-1000 | 18,004 | 707 | 97 (34) | 0.7974 | 0.8648 | -0.0673 | [-0.1531, +0.0114] |
| **1000-1100** | 15,504 | 1,218 | 95 (49) | 0.8167 | 0.8609 | -0.0442 | [-0.1179, +0.0336] |
| **1100-1200** | 10,427 | 1,398 | 81 (55) | 0.7240 | 0.8605 | -0.1365 | [-0.2174, -0.0650] |
| **1200-1300** | 5,823 | 1,584 | 75 (63) | 0.7554 | 0.8734 | -0.1180 | [-0.2013, -0.0365] |
| **1300-1400** | 3,404 | 1,434 | 60 (57) | 0.8540 | 0.8833 | -0.0292 | [-0.1210, +0.0641] |
| 1400-1500 | 1,302 | 981 | 37 (37) | 0.8156 | 0.9107 | -0.0951 | [-0.1562, -0.0054] |

The hazard head's ΔAUC is negative in every bin of both horizons except one: 120 s, 800-900 s, +0.0053 [+0.0004,
+0.0137], which rests on 27 positive rows from 2 games and is far below 0.03. Resamples left without a positive or a
negative row are dropped, which happens in bins where few games hold one of the classes (valid resamples: 1,889 of 2,000 in 600-700 and 700-800 s and 1,751 in 800-900 s at
120 s, 1,292 in 1600-1700 s at 120 s; 1,713, 1,765, 1,982 and 1,903 in 400-700 s and 1400-1500 s at 300 s). No model AUC is below 0.6
(lowest 0.6954, 300 s, 800-900 s).

**Reading the gate (R14, R20; the plan's rule kept in Task 12 Step 5).**

120 s. Baseline AUC in the gate bins: 0.9864, 0.9766, 0.9494, 0.9842. Per R20 any gate bin with baseline AUC
≥ 0.97 triggers the R14 fallback; 1000-1100, 1100-1200 and 1300-1400 s do (1200-1300 s does not), so 120 s is judged
on every 100-s bin with baseline AUC ≤ 0.95 and ≥ 10 positive games. Using the exact baselines, the only such bin is
**1200-1300 s** (0.9494, 42 positive games). 1600-1700 s has 10 positive games but a baseline of 0.9504 > 0.95, so
it is not eligible; every other bin's baseline is above 0.95. In 1200-1300 s: ΔAUC -0.0815, CI [-0.1293, -0.0370].
That is not a pass (ΔAUC < 0.03), and read literally it is not R14's fail either: the model AUC 0.8679 is ≥ 0.6 and
the CI excludes 0 (it lies wholly below 0). As written, R14 gives "in between" at 120 s.

300 s. Baseline AUC in the gate bins: 0.8609, 0.8605, 0.8734, 0.8833, all below 0.97, so there is no fallback and
the plan's rule applies as written. Pass would need ΔAUC ≥ 0.03 with the CI excluding 0 in the 1000-1400 s bins;
ΔAUC is negative in all four. The CI includes 0 in 1000-1100 s ([-0.1179, +0.0336]) and 1300-1400 s ([-0.1210,
+0.0641]) and lies wholly below 0 in 1100-1200 s and 1200-1300 s. The fail clause ("ΔAUC CI includes 0") is met:
**300 s fails as written**, with or without R30.

The verdict was checked by three independent readings (literal, intent, data). All three found no leakage or bug
and all three reached overall FAIL; the literal reading had 120 s in between and 300 s fail. Ruling R30
(made after these numbers were seen, and labelled as such) settles the 120-s wording: a ΔAUC CI
lying wholly below 0 counts under the fail clause as "no demonstrated gain over the baseline".

**G0b: FAIL** (300 s fails as written; 120 s fails via R30 on the one eligible bin, 1200-1300 s).

Consequences (Task 12 Step 5 fail branch; R30):
- No learned Φ from the hazard head. Plan 3 uses the fixed shaping only.
- Plan 3's γ default is about 0.99/s, not 0.998/s ("shorten γ to about 0.99/s").
- Lower the odds before renting: the long-horizon thesis is dropped as the working assumption, so the earlier
  odds estimates should be read as optimistic for the long-horizon parts of the design before the A100
  box is rented. No new probabilities are set here.
- G0b does not gate Task 13, which needs only G0 (passed); the pre-Task-13 hardening list
  still applies.
- Any re-test of a better-regularised hazard head needs a new ruling; it is never a silent re-run.

**What this does and does not show.** The 4-feature baseline alone reaches AUC 0.95-0.99 at 120 s and 0.86-0.88 at
300 s in the gate bins, so whether a shop overflows within 2-5 minutes is largely foreseeable from timer and demand
features that any agent sees. The gate did not ask whether overflow is foreseeable; it asked whether this hazard
head adds to that baseline, and it does not. It does not show that no network could learn a useful long-horizon
signal. Caveats on this head: it is a 1x1 convolution on the full-resolution decoder features it shares with the
draw head, and its loss has weight 0.25 next to the BC loss; the logged training "hazard" loss (the hazard map plus
the game-over and trips terms) was still falling slowly as the cosine schedule ran out (mean per log window
0.0394 over steps 90k-120k, 0.0333 over 120k-135k, 0.0321 over 135k-146k), so the head may be overfitting the
training games; no held-out hazard loss was logged; and the early bins rest on 2-5 positive games each. Any re-test needs a new ruling.

## Task 8: wave data on the laptop for Task 13 (2026-11-16, simulator 2026-11-10.f34)

Built from each game file's meta (not progress.jsonl). Teacher: gated cma-1 3-tree for the clean waves and held-out;
the weak waves use the hand and separated policies. w2-clean was recorded on the M1 Mac mini at 87401e9 after a
portability check (held-out seeds re-recorded there are byte-identical) and moved over the LAN as tar + sha256, with
every file checked against a per-file sha256 manifest. Wave 1 and wave 2 games are interchangeable: re-recording wave-1
seeds at 87401e9 gives identical arrays, and the only difference in the stored replay JSON is its `simulatorCommit`
stamp (the git commit at recording time).

| wave | seeds | games | mean | median | best | failed | GB on disk | file version |
|---|---|---|---|---|---|---|---|---|
| w1-clean | 50000-51599 | 1600 | 857.1 | 853 | 2360 | 0 | 0.46 | sq1-v3 |
| heldout | 59900-59999 | 100 | 874.9 | 868 | 1767 | 0 | 0.03 | sq1-v3 |
| w1-weak-hand | 52200-52349 | 150 | 435.9 | 406.5 | 966 | 0 | 0.02 | sq1-v3 |
| w1-weak-separated | 52350-52499 | 150 | 743.2 | 722 | 1690 | 0 | 0.04 | sq1-v3 |
| w2-clean | 52500-56499 | 4000 | 859.1 | 854 | 2351 | 0 | 1.16 | sq1-v3 |

w1-eps was dropped (R18/R24). The Mac goes on to record 56500-57499 (R29) and 51600-52199 (R31); per R40 those
1,600 games arrive after Task 13's data freeze and are kept for Plan 2.

## R21: equivalent_set lockstep check against the host (2026-11-16)

R21 requires that every member j of a BC target set equivalent_set(frame, i) has the same effect on the real host as
the teacher's draw i, from the same state (R21a, pre-registered: at least 300 sampled draws with sets of 2 or more,
plus every draw near water, bridges or roundabouts in the sampled games; pass = 0 mismatches in links, tiles and
driveway turns, and every j accepted as a network change). `strokeq/check_equivalent.py` replays each game on the host
to the decision and applies i and every j.

| run | labels | pairs checked | mismatches | outcome |
|---|---|---|---|---|
| 1 (stopped at 213 pairs) | sq1-v3 | 213 | 4 (one draw) | fail: crossing diagonals |
| 2 | sq1-v4 after R35/R36 | 4800 | 1 (one draw) | fail: native-join cell after a driveway turn |
| 3 (final) | sq1-v4 after R37 | 4801 | **0** | **pass** |

Run 3: 886 draws (691 near water or a bridge) over 31 TRAIN games, plus three named probes (the decisions that failed
earlier), all equal; 0 replay divergences, 0 host errors.

The label fixes, all in `strokeq/labels.py` only (labels are computed when a game file is loaded, so no recorded data
changed; STROKEQ_VERSION is sq1-v4 and sq1-v3 game files stay loadable, R35):
- R35: the host accepts a new diagonal that crosses an existing diagonal on land (Connect, OriginalReference); the
  walker refused every crossing and so dropped a link the host builds and pays for. About 1.3-1.5% of teacher draws
  had target sets that were too wide. The teacher's own draws never contain a crossing step.
- R36: Connect's water rule and DrawRoad's bridge gate after a stroke's first change (direction- and state-dependent;
  the old walk could make sets too wide or too narrow).
- R37: a house's driveway turn mid-stroke changes which cells are native-join cells (NativeJoinAt is recomputed),
  which decides whether a later cell gets a tile; 202 setting-B sets in w1-clean shrink.

The legality mask (`strokeq/mask.py`, an exact port of the host's own DrawMayChange) is unchanged: it shares the
crossing gap but only hides some legal strokes, never allows one the host rejects. An ungated replay of 24 TRAIN
seeds (7,755 teacher draws) found 0 draws that the recording gate would wrongly have skipped.

Scope: no wave-1 frame holds a roundabout, so the pass covers plain roads and water/bridge contexts. Data with
roundabouts must be checked before training on it. A known residual: the walker leaves out links the host's Build
adds from a new tile to adjacent entrances; they follow from the tiles, and 0 of 4,801 pairs differed because of them.

**G0 re-scored on the final labels** (`strokeq.eval_bc`, the same g0-main model, held-out 59900-59999, n=32087
decisions): every label-independent number is unchanged (upgrade 1.000, wait 0.479, illegal argmax before masking
0.107); top-1 0.5985 → 0.5986 and top-5 on non-wait non-upgrade decisions 0.9298 → 0.9298 (12,315; +1 decision).
**G0 still passes.** g0-main is not retrained (it trained on the slightly wider sq1-v3 sets).

## Task 12b: sidecar mask cache (2026-11-16)

R23/R26a: training waited on mask computation about 40% of the time at 12 data workers. `strokeq/maskcache.py`
stores each game's draw-block masks (deduplicated, XOR-delta coded against the previous unique block, compressed),
keyed by the game file's sha256, its version stamp and the line-ending-normalised mask.py hash; train_bc refuses a
missing or stale cache. Measured on 20 files before building: 94.8 KB per game (plain packing would have been 1.28 MB,
9.7 GB projected, over the 8 GB budget). All 6,000 Task 13 games: about 0.61 GB. Every built frame matches legal_mask
in setting B (every 10th in A), plus a random 3,000-frame and 2,000-frame verify.

| 300 steps, 12 workers, w1-clean, idle laptop | steps/s (steady) | data wait |
|---|---|---|
| without cache | 7.63 / 7.88 (two runs) | 0.34 / 0.32 |
| with cache | **11.95** | 0.006 |

The training losses are identical with and without the cache.

## Task 13: the copy model, three arms (2026-11-16/17, version sq1-v4, simulator 2026-11-10.f34)

Data, frozen by R40 for all arms: w1-clean 1600 + w2-clean 4000 (52500-56499) = 5,600 clean teacher games, plus
w1-weak-hand 150 and w1-weak-separated 150 at bc_weight 0 (hazard labels only, R32): 5,900 games, 1,856,657
decisions. The Mac's extra and fill games (56500-57499, 51600-52199; 1,600 games, 0 failed) arrived after the freeze
and are kept for Plan 2. Each arm: 300,000 steps, batch 64 (about 10 passes), --mask-cache, R35-R37 labels, launched by
`strokeq/train.ps1` (resume on crash), held-out evaluation on 59900-59999 at the end.

Laptop interruptions on the main arm (all resumed from the last 2,000-step checkpoint, no lost data): two Windows
commit-memory crashes (pinned host memory; 12 -> 10 -> 8 data workers), one power-loss reboot on battery, several
ASUS forced sleeps (the ASUSOptimization service was then disabled), and battery/low-wattage-charger
throttling (GPU at 210 MHz). The noflood and settingA arms ran at 8 workers, about 11 steps/s when on full power.

Held-out (59900-59999) copying fidelity:

| arm | decisions | top-1 | top-5 non-wait (n=13,210) | top-5 non-wait non-upgrade (n=12,315) | upgrade (n=895) | wait | illegal argmax before mask |
|---|---|---|---|---|---|---|---|
| G0 model (w1-clean only, 146k steps) | 32,087 | 0.5986 | 0.9346 | 0.9298 | 1.000 | 0.479 (n=18,877) | 0.1067 |
| **main** (setting B, flood on) | 32,087 | **0.6559** | 0.9575 | **0.9544** | 0.999 | 0.540 (n=18,877) | 0.0940 |
| noflood (setting B, flood off) | 32,087 | 0.6539 | 0.9595 | 0.9566 | 1.000 | 0.542 (n=18,877) | 0.1147 |
| settingA (wait menu capped at 10) | 35,648 | 0.6805 | 0.9585 | 0.9555 | 1.000 | 0.599 (n=22,438) | 0.0877 |

Setting A's top-1 and wait accuracy are not comparable with B's: its smaller wait menu splits long waits into more,
easier decisions. On the non-wait measures the three arms copy the teacher about equally well; the differences show up
in play (Task 14).

## Task 14: gate G1, first planner-free score (2026-11-17, DEV 60000-60199)

Greedy student play (`strokeq.play`, CPU inference, cap 3600 s) on the 200 DEV seeds, against the paired teacher
reference `sq-dev-cma1` (real ungated cma-1, `evolved_rules.evaluate`, gp6-final code, same seeds and cap). The main
and noflood panels and sq-dev-cma1 were played on the M1 Mac mini after identity checks: the Mac reproduced the laptop
exactly on SMOKE seeds 60500-60503 for both the teacher (trips and replay JSON) and the student (same model file,
trips and replays identical on ARM and x86). The settingA panel was played on the laptop. Nothing was selected or
tuned on DEV; one final checkpoint per arm.

| arm | games | mean | median | best | paired diff vs cma-1 (95% BCa CI) | beats cma-1 | collapses < 600 s | rejected | no-op draws |
|---|---|---|---|---|---|---|---|---|---|
| cma-1 (teacher) | 200 | 835.4 | 836.5 | 1489 | — | — | 0 | 0 | — |
| **main** | 200 | **556.8** | **554.0** | **1445** | -278.6 [-332.8, -224.9] | 51/200 | 24 (12%) | 0 / 21,170 | 19 / 19,766 |
| noflood | 200 | 479.8 | 465.0 | 1308 | -355.6 [-407.3, -304.3] | 38/200 | 40 (20%) | 0 / 19,112 | 10 / 17,828 |
| settingA | 200 | 508.2 | 500.5 | 1379 | -327.2 [-383.4, -268.5] | 41/200 | 41 (20.5%) | 0 / 19,874 | 15 / 18,581 |

Survival (share of games still alive at 300 / 600 / 900 / 1200 / 1500 s):

| arm | 300 | 600 | 900 | 1200 | 1500 |
|---|---|---|---|---|---|
| cma-1 | 1.00 | 1.00 | 0.945 | 0.715 | 0.18 |
| main | 1.00 | 0.88 | 0.715 | 0.375 | 0.045 |
| noflood | 0.99 | 0.80 | 0.64 | 0.255 | 0.025 |
| settingA | 0.97 | 0.795 | 0.60 | 0.355 | 0.045 |

**Gate on the main arm: PASS** (mean 556.8 >= 300, collapses 12% <= 30%, rejected 0% < 5%). Go to Plan 2 (DAgger).
The main arm also clears the research report's "plays above about 450" level. It is still far from the teacher
(-279 trips paired; it beats cma-1 on 51 of 200 maps) and its games end early (38% alive at 1200 s against 72%):
copy-model drift into states the teacher never showed, which is what DAgger addresses.

Ablations (descriptive; paired on the same 200 maps, SE about 28-31):
- **Flood plane:** noflood - main = -77.0 trips, 95% BCa CI [-130.3, -22.6], noflood better on 83/200. The evidence
  favours keeping the flood plane, moderately strongly; its benefit shows in play even though held-out copying
  fidelity is the same. Plan 2 default: flood on.
- **Wait setting:** settingA - main = -48.6 trips, 95% BCa CI [-108.6, +12.9], settingA better on 93/200. Weak
  evidence for setting B (the CI includes 0). Plan 2 default: setting B.

## Plan 2 Checks 1-2: shadow-teacher identity and off-trajectory check (2026-11-18, PA 799e0cd, SMOKE, simulator 2026-11-10.f34)

All runs on the M1 from the pinned checkout `mm-run-799e0cd` (the M4 was busy with gp-7, so B2's M1-only fallback applied). Rulings: R43a, R43a-2, R43c and R43d (the last two made after data, and disclosed here).

**Check 1 (B1), `check1-1`, SMOKE 60530-60553:** 24/24 identical requests, accepted flags and trips in both comparisons (the shadow following its own labels, and arm T at p_dev 0 against `play_teacher_game`). 0 label violations, 0 failed games. Trips: mean 842.5, median 824, best 1495 (n = 24). Labelling took 11.4% of the shadow games' wall time. **PASS.**

**Check 2 (B2), SMOKE 60500-60599 × 4 roll streams, cap 3600, student t13-main in sticky 12-game-second spans:**

| Run | p_dev | reps | Validity | Read |
|---|---|---|---|---|
| run 1 (`check2-1-*`) | 0.07 | 0-3 | INVALID-by-dose: path floor holds_ge5 2.48 < 3 (replans 2.62, T deviations 5.28, balance 1.032) | nothing read; M − T and S − T never computed |
| validity re-run (`check2-1v-*`) | 0.105 (B2: 1.5 × p_dev) | 4-7 | valid: replans 3.96, holds_ge5 3.83, T deviations 7.67, balance 1.028, M − T −115.3 [−153.8, −76.3] | SE 11.54 ≤ 26.8 → no extension; bar read once |

Validity re-run, per arm (400 games each, all ok, 100/100 seeds complete, 0 stalls, 0 leaked threads):

| arm | games | mean | median | best | paired vs T (cluster-BCa 95%, n = 100 seeds) | cluster wins |
|---|---|---|---|---|---|---|
| T (gated cma-1, student spans) | 400 | 841.3 | 864.0 | 1780 | — | — |
| S (shadow labels executed, student spans) | 400 | 855.6 | 864.0 | 1753 | **+14.3 [−7.7, +38.0]** (SE 11.5, ρ_w −0.009) | 54/100 |
| M (Markov labeller, validity arm) | 400 | 725.9 | 710.5 | 1710 | −115.3 [−153.8, −76.3] (SE 20.0, ρ_w 0.087) | 30/100 |

Label violations (gate rule (d), host-illegal teacher continuations after the student builds over a bridge stub; R43a-2): S 2 in 2 games, T 1 in 1 game. Both S cases replayed: the network was unchanged in each (one with host `accepted: false`, one with `accepted: true` but nothing built), so R43c's term holds under R43d. In run 1, S had 4 and T 3, on the same games. Wall time per game, max / p99: S 356 / 250 s, T 420 / 253 s, M 358 / 306 s.

**Check 2 verdict: PASS.** The lower bound −7.7 is above −75. Every other B2 term holds, with R43c/R43d replacing the zero-violation term (after data). The planning power at the realised SE: P(pass | D = 0) = Φ(75/11.54 − 1.96) ≈ 1.00. Two Check 2 runs were made in all (one invalid, one valid, no fix rounds), so the cumulative false-pass rate is about 0.05. Caveats: SMOKE maps are shared with Check 1. T inherits the PerturbingSession feedback (cma-1's `decide` sees each replaced move's accepted flag and the true state).

## Plan 2 Task 0: noise floor h0 (2026-11-19, DEV 60000-60199, simulator 2026-11-10.f34)

t13-main-s1 = t13-main's recipe with `--seed 1` (300k steps, laptop RTX 3050, pinned 5f721a7, one try, about 9.9 steps/s).
DEV panel on the M1 from `mm-run-5f721a7`, 6 workers, 31.5 min.

| model | games | mean | median | best | paired diff vs g1-t13-main (95% BCa) | wins / ties / losses | collapses < 600 s | rejected / commands |
|---|---|---|---|---|---|---|---|---|
| t13-main (g1-t13-main) | 200 | 556.8 | 554.0 | 1445 | — | — | 24 (12%) | 0 / 21,170 |
| t13-main-s1 | 200 | 569.6 | 554.0 | 1367 | +12.8 [−43.4, +68.9] (SE 28.8, n = 200) | 97 / 4 / 99 | 28 (14%) | 0 / 21,322 |

Alive at 300 / 600 / 900 / 1200 / 1500 s: t13-main 1.00 / 0.88 / 0.715 / 0.375 / 0.045; t13-main-s1 0.995 / 0.86 / 0.73 / 0.395 / 0.04.

- d0 = +12.8, CI contains 0, hw0 = 56.1 → **h0 = 56.1** by B4 (R46a). Proxy caveat: h0 is from-scratch retrain noise;
  the G2 fine-tune chains share a start, so h0 is likely conservative.
- HELDOUT g0: top-1 0.6548, top-5 non-wait 0.9595, top-5 non-wait non-upgrade 0.9566 (n 12,315; t13-main reference
  0.9544, inside ± 0.01), upgrade 1.0 (n 895), wait 0.535 (n 18,877), illegal argmax 0.0 (raw 0.104).
- GPU pin run at P2 on the laptop: PASS (dagger samples 58,916, skipped labels 0, censored waits 180; R45b).

## Plan 2 Task 4: M4 SMOKE identity (2026-11-19, 5f721a7, SMOKE 60500-60503)

PASS for teacher (generate, gated cma-1), play (t13-main) and evaluate (cma-1): every content and replay hash equals
the M1's (R42b). M4/M1 wall ratio, 2 workers: teacher 0.43, play 0.75, evaluate 0.63.

## Plan 2 Task 8: R40 games and caches; R39(a) (2026-11-18/19)

R40 games promoted: w2-extra 1,000, w2-fill 600 (sha256 against the manifests); caches built and verified (0 stale,
0 mismatch), staged to the laptop and re-verified there. R39(a): 7,600 base caches rebuilt under sq1-v5: 1,600 byte-equal,
6,000 content-equal (deflate bytes differ), 0 differences (R39a). About 772 MB of caches, 4.4 CPU s per game.

## Plan 2 Task 10: DAgger rounds r1 and r2 (2026-11-20, rollouts at d2d9142, training at 34cbbe9, simulator 2026-11-10.f34)

Rulings R44a (B3: G 1,319/h, x 1,800, f 0.35, sub-ranges), R44b/R44b-1/R44b-2 (r1 started Fri 00:18, one fixed 03:00 cut) and
R44c (r2 started Fri 15:00, 19:00 cut). Both rounds ran a day early, because p2-c1 and p2-c2 were done on N19. Labeller shadow (branch A).
The M1 and the M4 each ran 6 workers. QA (B8): label violations are allowed under R43c(2) and are counted as illegal-label skips.

| round | student | fresh kept (M1 + M4) | x kept (M1 + M4) | failures | label skips / decisions | verified per machine | fresh mean / median / best (n) | x mean / median / best (n) | agreement cmd / wait | deviation | censored wait | point-tool held |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| r1 | t13-main (`--allow-legacy`) | 1,200 (420 + 780) | 1,262 (501 + 761; cut at 03:00) | 0 | 37 / 790,313 | 20 / 20 | 582.5 / 590 / 1679 (1,200) | 595.1 / 595.5 / 1731 (1,262) | 0.182 / 0.999 | 0.285 | 0.0073 | 0 |
| r2 | p2-r1 | 1,200 (420 + 780) | 1,800 (630 + 1,170; complete before the cut) | 0 | 40 / 1,002,388 | 20 / 20 | 639.2 / 637 / 1544 (1,200) | 667.2 / 663.5 / 1731 (1,800) | 0.196 / 0.998 | 0.236 | 0.0165 | 0 |

Plateau monitor (model r−1 on its own fresh maps; descriptive, and the two map sets differ): t13-main 582.5 on the r1 fresh maps,
p2-r1 639.2 on the r2 fresh maps. Staged: `dagger-r1` 03:28 (2,462 games), `dagger-r2` 19:14 (3,000 games). Full mask-cache
re-verify of r1 (100,000 frames per wave) found 0 mismatches. The r1 scripts' verify log line was lost to a `tail -1`; the gate's exit code still held. Fixed for r2.

Training rows (laptop RTX, night queue, closure equal to R45a, plan's literal ARGS):

| model | init | data | steps | wall | steps/s (train rows) | dagger samples / skipped | HELDOUT top-5 nn-nu (n 12,315) | top-5 nn / top1 / wait / upgrade |
|---|---|---|---|---|---|---|---|---|
| p2-c1 | t13-main | base + R40 | 100,000 | N19 | about 11 | 0 / 0 | 0.9587 | |
| p2-c2 | p2-c1 | base + R40 | 100,000 | N19 00:37-03:21 | about 11 | 0 / 0 | 0.9613 | 0.9640 / 0.6637 / 0.5457 / 0.9989 |
| p2-r1 | t13-main | base + R40 + dagger-r1 + r1x | 100,000 | N19 03:37-06:29 (2.86 h) | 11.1 | 1,605,710 (25.1% of 6.4 M) / 76 | 0.9536 | 0.9567 / 0.6452 / 0.5342 / 0.9989 |
| p2-r2 | p2-r1 | + dagger-r2 + r2x | 100,000 | N20 (about 3.2 h) | 9.6 | 2,761,984 (43.2% of 6.4 M) / 119 | 0.9443 | 0.9481 / 0.6237 / 0.5134 / 0.9989 |

p2-r2's 100,000 steps include 48 non-finite (skipped) steps, summed over the train rows (p2-r1 46, p2-c2 47); there was no abort.

HELDOUT contains only clean-teacher states, so a lower value for a DAgger arm shows only that, and G2 is decided on DEV (B5).

## Plan 2 Task 11: gate G2 (2026-11-20, DEV 60000-60199, M1, checkout d2d9142, simulator 2026-11-10.f34)

| arm | games | mean | median | best | vs p2-c2 (paired BCa 95%) | wins | collapses < 600 s | rejected / commands | alive 600 / 900 / 1200 / 1500 s |
|---|---|---|---|---|---|---|---|---|---|
| p2-c2 | 200 | 569.6 | 543.5 | 1415 | — | — | 19 (9.5%) | 0 / 21,478 | 0.905 / 0.71 / 0.39 / 0.025 |
| p2-r2 | 200 | 626.5 | 597.0 | 1294 | **+56.9 [+3.9, +111.7]** (SE 27.5) | 110/200 | 8 (4%) | 0 / 27,647 | 0.96 / 0.835 / 0.43 / 0.05 |
| g1-t13-main (ref) | 200 | 556.8 | 554.0 | 1445 | | | 24 (12%) | 0 / 21,170 | |
| sq-dev-cma1 (teacher) | 200 | 835.4 | 836.5 | 1489 | | | 0 | 0 / 261,150 | |

B5 (R47a): lower bound 3.9 > 0; Delta 56.90 > h0 56.14; rejected 0% < 5%, so **PASS**. Condition (2) holds by only 0.76 trips.
Alongside: p2-r2 − t13-main +69.7 [+14.8, +123.6]; p2-c2 − t13-main +12.8 [−39.0, +64.8]; p2-r2 − cma-1 −208.8 [−258.7, −158.2];
p2-c2 − cma-1 −265.7 [−320.8, −212.5]. HELDOUT top-5 nn-nu: p2-r2 0.9443, p2-c2 0.9613 (the DAgger arm scores lower on teacher states but higher in play).
GPU: about 2.9 h + 3.2 h for the DAgger chain, and 2 × about 2.7 h for the control chain. The DAgger share of samples is 25% (p2-r1) and 43% (p2-r2).

## Plan 3 pilot: stage-C RL pilot, Task 17 (2026-11-21/22, training at d2b67af on the laptop RTX 3050, panels at 83d1108 on the M1 and M4, simulator 2026-11-10.f34)

Rulings R49 (design, B6), R49b-D, R49b, R49b-1, R49c-F (facts) and **R49c (verdict: NO-GO (harmful), B6 row 2)**.
W = p2-c2 (sha256 44c2454f…). P = `train_q --mode q` (phase A 10,000 + phase B 45,000, λ_TD 10.0); C = `train_q --mode bc`
(45,000); C-s1 = C with `--seed 1`. N_B = N_cap = 45,000 (probe: r_A 4.676, r_P 4.338, r_C 10.307 steps/s; ρ_probe 0.0148).

Power panel (TRAIN maps 58700-59699, ε 0; M1 58700-59199, M4 59200-59699):

| arm | games | mean | median | best | collapses < 600 s | rejected / commands | alive 300 / 600 / 900 / 1200 / 1500 s |
|---|---|---|---|---|---|---|---|
| P (pilot-P) | 1,000 | 530.9 | 541.0 | 1518 | 158 | 0 / 103,034 | 0.993 / 0.842 / 0.694 / 0.346 / 0.027 |
| C (pilot-C) | 1,000 | 573.5 | 583.5 | 1719 | 141 | 0 / 105,784 | 0.996 / 0.859 / 0.717 / 0.408 / 0.050 |
| C-s1 (pilot-C-s1) | 1,000 | 599.7 | 609.0 | 1474 | 131 | 0 / 110,465 | 0.997 / 0.869 / 0.750 / 0.446 / 0.055 |
| W (p2-c2) | 1,000 | 602.7 | 610.5 | 1569 | 109 | 0 / 109,529 | 0.999 / 0.891 / 0.749 / 0.454 / 0.050 |

DEV 60000-60199 (M1):

| arm | games | mean | median | best | collapses < 600 s | rejected / commands | alive 600 / 900 / 1200 / 1500 s |
|---|---|---|---|---|---|---|---|
| pilot-dev-P | 200 | 497.5 | 455.5 | 1638 | 43 | 0 / 19,868 | 0.785 / 0.61 / 0.305 / 0.035 |
| pilot-dev-C | 200 | 607.9 | 595.5 | 1418 | 25 | 0 / 22,231 | 0.875 / 0.74 / 0.425 / 0.065 |
| g2-p2-c2 (W, ref) | 200 | 569.6 | 543.5 | 1415 | 19 | 0 / 21,478 | 0.905 / 0.71 / 0.39 / 0.025 |
| g2-p2-r2 (ref) | 200 | 626.5 | 597.0 | 1294 | 8 | 0 / 27,647 | 0.96 / 0.835 / 0.43 / 0.05 |
| sq-dev-cma1 (teacher) | 200 | 835.4 | 836.5 | 1489 | 0 | 0 / 261,150 | 1.0 / 0.945 / 0.715 / 0.18 |

Paired differences (BCa 95%, 10,000 resamples, seed 0; CIs cover map sampling only):

| quantity | role | Δ | 95% CI | SE | wins / ties / losses |
|---|---|---|---|---|---|
| D_pow = P − C (power) | gating | **−42.6** | **[−68.0, −17.8]** | 12.9 | 444 / 7 / 549 |
| PW_pow = P − W (power) | gating | −71.8 | [−97.3, −46.8] | 12.9 | 423 / 7 / 570 |
| C − W (power) | reported | −29.2 | [−54.3, −3.9] | 12.7 | 456 / 6 / 538 |
| C − C-s1 (power; s_C = 26.2) | noise term | −26.2 | [−50.3, −0.7] | 12.7 | 465 / 15 / 520 |
| D_dev = P − C (DEV) | gating | −110.4 | [−165.8, −54.8] | 28.7 | 79 / 4 / 117 |
| W_dev = P − p2-c2 (DEV) | reported | −72.1 | [−128.3, −16.6] | 28.6 | 82 / 2 / 116 |
| P − p2-r2 (DEV) | reported | −129.0 | [−184.0, −76.6] | 27.2 | 69 / 0 / 131 |
| P − sq-dev-cma1 (DEV) | reported | −337.8 | [−396.5, −279.8] | 29.8 | 45 / 0 / 155 |

Q monitors (eval_q on pilot-P; `runs/pilot-evalq-*.json`, `runs/pilot-monitors.json`):

| set | games | role | R_bin min-max (12 counted bins, 200-1400 s) | largest per-bin mean return |
|---|---|---|---|---|
| HELDOUT teacher games | 100 | gating | 0.864-1.007 | 97.35 |
| pilot-panel-P | 1,000 | gating | 0.981-1.082 | 76.76 |
| pilot-x greedy quarter (seed % 4 = 0) | 900 | descriptive (TRAIN) | 0.957-1.050 | 81.40 |

Row 1 checks (phase B, 225 windows of 200 steps; 10% = 22 windows): TD loss 0.1788 → 0.1422 (ratio 0.795); last-10% mean Q(s, a_data)
62.907 vs n-step target 62.905; mean V 63.2 vs limit 292.1; 34 non-finite steps, no abort. TD drive: mean ρ 0.228 (raw 0.0129,
23 points); ΔP 0.118 vs ΔC 0.081 vs W on 2,000 HELDOUT non-wait decisions. TD-loss CV across windows 0.109.

B6 walk: row 1 does not hold; row 2 holds (D_pow upper bound −17.8 < 0). **Verdict NO-GO (harmful): no stage-C spend.** The TD
fine-tune stayed calibrated (R_bin within 14% of 1 everywhere) and moved the greedy policy more than BC did, but the
move lowered play on both the power panel and DEV. Measured paired SD about 409 trips; MDE(80%) 36.2 on the power panel
(80.4 on DEV n 200). At about 1/30 of the report's C-pilot scale this reads "not supported at pilot scale", not "RL fails";
W is the BC control, not the DAgger model. Cost: TD 4.28 vs BC 9.35 steps/s on the laptop (P 3.68 h, C 1.56 h); 0.20 MB/game.
Copy fidelity not measured; P-nox n/a (scenario i). No pilot model is played on FINAL.

## Plan 2 + pilot + FINAL (2026-11-17 to 2026-11-22; FINAL 61000-61399 on Sun 22, simulator 2026-11-10.f34)

Plan 2 asked two questions, each with one pre-registered look at FINAL:
- Does DAgger beat a matched BC control?
- Does the best student match or beat the cma-1 teacher?

The pieces are recorded in the sections above: Task 0 (h0 56.14), Checks 1-2, Tasks 4 and 8, the DAgger rounds (Task 10),
gate G2 (Task 11, PASS) and the Plan 3 pilot (NO-GO, harmful). This section adds the FINAL claims, the descriptive work of R68,
and every failure and interruption since the pilot.
Rulings for this stage: R68, R69, R69-F and R70.

### Chain

| step | result |
|---|---|
| control chain | t13-main → p2-c1 → p2-c2 (base + R40, 100,000 steps each) |
| DAgger chain | t13-main → p2-r1 (+ dagger-r1/r1x) → p2-r2 (+ dagger-r2/r2x) |
| G2 (DEV, n 200) | p2-r2 − p2-c2 **+56.9 [+3.9, +111.7]**; PASS by 0.76 trips over h0 |
| pilot (Plan 3, TRAIN power panel n 1,000 + DEV n 200) | D_pow −42.6 [−68.0, −17.8]; **NO-GO (harmful)** |
| spend decision | under the roadmap's "any other verdict" row: no rented stage-C spend this term; a re-pilot needs a new pre-registration and a stated budget |

### FINAL (Task 19, prereg `strokeq/prereg/final-panel.json`, sha256 afffe1a9…, first committed at dd18d61)

- Branch A, pair depth 2, trigger 6(b) not fired, B7 health checks passed (R69).
- Headline p2-r2 (2c845c6e…), partner p2-c2 (44c2454f…), teacher cma-1 (`cma1_3tree.txt`, 4e946a5d…).
- Seeds 61000-61399, cap 3,600 s, every arm n 400 with no dropped seeds (no `--intersect`).
- Claims in fixed sequence at α 0.05: C2 first, then C1; TOST margin ±50 for C1's "matches".
- Rehearsal (Task 19 Step 2, accepted under R69 (2)): SMOKE 60500-60599, 100/100 for both students and cma-1, every exit 0.
- Play:
  - M1, from mm-strokeq at dd18d61, clean: headline 13:01:46-14:00:36, partner 14:00:36-14:48:09.
  - Laptop, from mm-run-83d1108 (R42c's identity checkout), with the prereg command verbatim: cma-1 13:02:15-14:28:30.
  - Every arm exit 0 with no interruption, so no R50 re-play and no `final-cma1-r2`.
- `compare --final` ran once, at 14:49 (`runs/final-compare.json`).

| arm | games | mean | median | best | paired diff (95% BCa) | wins | collapses < 600 s | rejected / commands |
|---|---|---|---|---|---|---|---|---|
| p2-c2 (partner) | 400 | 593.5 | 601.5 | 1609 | — | — | 45 (11.2%) | 0 / 43,743 |
| p2-r2 (headline) | 400 | 647.0 | 634.5 | 1558 | vs p2-c2 **+53.5 [+13.5, +91.8]** (SE 20.0) | 222/400 | 19 (4.75%) | 0 / 54,178 |
| cma-1 (teacher) | 400 | 870.4 | 871.0 | 1697 | p2-r2 − cma-1 **−223.4 [−261.0, −186.9]** (SE 18.9) | 117/400 (p2-r2) | 0 (0%) | 0 / 533,008 |

| arm | alive 300 s | 600 s | 900 s | 1200 s | 1500 s |
|---|---|---|---|---|---|
| p2-c2 | 0.998 | 0.887 | 0.757 | 0.44 | 0.035 |
| p2-r2 | 1.00 | 0.953 | 0.815 | 0.47 | 0.062 |
| cma-1 | 1.00 | 1.00 | 0.968 | 0.757 | 0.195 |

- **C2 (DAgger − matched control): accepted.** The lower bound is 13.5 > 0. Two rounds of DAgger beat the same compute spent on more BC by
  about 54 trips (9%) on unseen maps. The gain coincides with fewer early collapses (19 against 45 before 600 s); the
  difference was not decomposed.
- **C1 (p2-r2 vs cma-1): not accepted, and no match.** The best student is 223 trips (26%) below the teacher. The 90% interval
  [−255.2, −192.4] is far outside ±50.
- The two clean estimates of the DAgger effect agree: DEV (G2) and FINAL. The TRAIN power panel is not out-of-sample for
  p2-r2. Its 1,000 maps, 58700-59699, are 1,000 of dagger-r2's 1,200 fresh maps (58700-59899, `seeds.DAGGER_FRESH`), so
  p2-r2 trained on teacher labels from the panel's own maps, and p2-c2 did not. The panel was chosen for the pilot, whose
  models (all from p2-c2) never saw dagger-r2.

  | panel | n | p2-r2 − p2-c2 |
  |---|---|---|
  | DEV (G2) | 200 | +56.9 |
  | TRAIN power panel (R68 (a), descriptive; p2-r2 in-sample on these maps) | 1,000 | +35.8 [+10.5, +60.9] |
  | FINAL | 400 | +53.5 |

### R68 descriptive work (Sun 22, before FINAL; never gating)

- (a) TRAIN power panel 58700-59699, n 1,000, ε 0. Played on the M1 (58700-59199) and the laptop (59200-59699); the laptop half was
  checked against a 503-line manifest, 0 not OK.

  | arm | games | mean | median | best | collapses < 600 s | rejected / commands | alive 300 / 600 / 900 / 1200 / 1500 s |
  |---|---|---|---|---|---|---|---|
  | p2-r2 (pilot-panel-R2) | 1,000 | 638.5 | 619.0 | 1851 | 47 | 0 / 136,951 | 1.0 / 0.953 / 0.816 / 0.455 / 0.058 |
  | p2-c2 (pilot-panel-W) | 1,000 | 602.7 | 610.5 | 1569 | 109 | 0 / 109,529 | 0.999 / 0.891 / 0.749 / 0.454 / 0.050 |

  p2-r2 − p2-c2 = +35.8 [+10.5, +60.9] (SE 12.6), 508 / 3 / 489; the median gap is +8.5. **Caveat:** p2-r2 trained on
  dagger-r2, which holds all 1,000 of these maps (see FINAL above), so this is not an out-of-sample comparison for p2-r2.
  This was found after the write-up's first commit, by counting the seed overlap: 1,000 in-panel seeds in dagger-r2, and 0 in
  dagger-r1, dagger-r1x, dagger-r2x and pilot-x. The pilot comparisons on this panel are unaffected.

- (b) Pilot copy fidelity: HELDOUT, 100 games, n 12,315 non-wait non-upgrade decisions.

  | model | top-5 nn-nu | top-1 | wait accuracy |
  |---|---|---|---|
  | pilot-P | 0.9491 | 0.6434 | 0.5300 |
  | pilot-C | 0.9575 | 0.6600 | 0.5428 |
  | p2-c2 (W, ref) | 0.9613 | | |

  The TD fine-tune moved P further from the teacher than BC moved C.

- (c) The early rehearsal, accepted as Task 19 Step 2 (above).

### Failures and interruptions (since the pilot section)

- **eval_bc hang.** `eval_bc` writes its JSON report, then hangs. pilot-P's fidelity run wrote at 09:42 and hung to its 1 h timeout
  (exit 124), costing about 55 min. pilot-C's was killed once its JSON appeared (exit 143). Both JSONs are complete. Cause not traced.
- **robocopy rc 16.** One laptop robocopy on Sun 22 exited rc 16 because the nested destination folder did not exist. It
  succeeded once the folders were created first, and every later export pre-creates them. The cma-1 export itself (rc 1) was clean.
- **Rehearsal script hook order.** The hook that merges the R2 panel was first placed wrong in `rehearsal-sun.sh`. It was moved
  before the run and given a 500-game check. No game was affected.
- **CRLF in cma-1's `policy.txt` (R69-F).** The laptop's `evaluate` wrote the run copy in Windows text mode (3 CR). The policy it read
  is the prereg's 4e946a5d…, and `compare --final` does not read `policy.txt`.
- **TrafficHost DLL bytes differ.** The Mac DLL (e749406c…) and the laptop DLL (4881c558…, 2026-11-14) differ; both report f34.
  R42c showed the laptop's DLL gives bit-identical outputs.
- **R44c timing (R44c-F).** The DAgger round r2 started on the M1 at 15:00:09 on Fri 20 (log birth time; first game file
  15:00:23). That is 10 minutes before R44c's header time of 15:10, not "about 15:20" as R44c says. R44c fixed only the clock
  and the 19:00 cut and read no r2 data, but its "before data" tag does not hold literally.

### Costs

- GPU (laptop RTX 3050): control chain 2 × about 2.7 h; DAgger chain about 2.9 h + 3.2 h; pilot P 3.68 h and C 1.56 h.
- FINAL wall: 59 min (headline) and 48 min (partner) on the M1 with 6 workers; 1 h 26 min (cma-1) on the laptop with 6 workers.

### After FINAL (exploratory, never FINAL-eligible; R69 (4))

Item 2 (R70, the G2 training-seed replicate p2-{r1,c1,r2,c2}-s1) was released to the laptop after every FINAL arm was played. Items 1, 3 and 4 follow, each
with its own ruling first. FINAL 61000-61399 has had its one look; no later claim may use it.

#### Item 1 (R71): t13-main on the TRAIN power panel (Sun 22, M1, play at 83d1108, compares at d2b67af)

`pilot-panel-T13` was played on 58700-59699 (n 1,000) from 14:56 to 17:23. It exited 0 with 1,000 games and a rejected-command
rate of 0. Paired BCa 95% intervals use 10,000 resamples with seed 0 (`runs/desc-T13-W_pow.json`, `runs/desc-R2-T13_pow.json`).

| arm | n | mean | median | best | alive 600 s | alive 1,200 s | collapses before 600 s |
|---|---|---|---|---|---|---|---|
| t13-main (T13) | 1,000 | 580.6 | 580.0 | 1568 | 0.867 | 0.415 | 133 |
| p2-c2 (W) | 1,000 | 602.7 | 610.5 | 1569 | 0.891 | 0.454 | 109 |
| p2-r2 (R2) | 1,000 | 638.5 | 619.0 | 1851 | 0.953 | 0.455 | 47 |

- **W − T13 (clean): +22.1 [−2.2, +47.3]**, SE 12.6. W wins 533, ties 17 and loses 450. The ruling names this contrast
  T13 − W; the compare file stores it as −22.1 [−47.3, +2.2]. The control chain's gain over its parent is small, and its interval
  includes 0. It agrees with G2's DEV value, p2-c2 − t13-main +12.8 [−39.0, +64.8].
- **R2 − T13 (in-sample for p2-r2, R70a): +57.9 [+34.2, +82.9]**, SE 12.5. R2 wins 563, ties 1 and loses 436. Most of the
  difference is in early collapses (47 against 133 before 600 s); at 1,200 s the two are close (0.455 against 0.415).
  This contrast is not a clean test, because p2-r2 trained on teacher labels from these maps.

#### Item 2 (R70): G2 training-seed replicate (laptop N22S training at 34cbbe9, Sun 22 14:49 to Mon 23 02:32; panels on the M1 at 83d1108, Mon 02:57-08:01; compares at d2b67af)

Training: each -s1 model is the seed-0 job's train_args with `--seed 1`, on the same data (R70 (2)). All four exited 0, and their
copies verified on the Mac. The figures below are from the laptop's reports.

| model | dagger samples / skipped | HELDOUT top-5 nn-nu, seed 1 (seed 0) | nonfinite, sum over run |
|---|---|---|---|
| p2-r1-s1 | 1,601,968 / 76 | 0.9488 (0.9536) | 47 |
| p2-c1-s1 | 0 / 0 | 0.9588 (0.9587) | 49 |
| p2-r2-s1 | 2,778,531 / 127 | 0.9438 (0.9443) | 48 |
| p2-c2-s1 | 0 / 0 | 0.9593 (0.9613) | 49 |

TRAIN power panel 58700-59699 (n 1,000 each, ε 0, rejected rate 0). BCa 95% intervals use 10,000 resamples with seed 0
(`runs/desc-{R2s1-C2s1,R2s1-R2,C2s1-W}_pow.json`). The R2 and W rows are from R68.

| arm | n | mean | median | best | alive 600 s | alive 1,200 s | collapses before 600 s |
|---|---|---|---|---|---|---|---|
| p2-r2-s1 (R2s1) | 1,000 | 604.4 | 576.5 | 1480 | 0.960 | 0.397 | 40 |
| p2-c2-s1 (C2s1) | 1,000 | 592.6 | 586.0 | 1619 | 0.885 | 0.431 | 115 |
| p2-r2 (R2) | 1,000 | 638.5 | 619.0 | 1851 | 0.953 | 0.455 | 47 |
| p2-c2 (W) | 1,000 | 602.7 | 610.5 | 1569 | 0.891 | 0.454 | 109 |

| contrast | diff | 95% CI | SE | W / T / L | note |
|---|---|---|---|---|---|
| R2s1 − C2s1 (replicate of R2 − W) | +11.8 | [−11.7, +35.8] | 12.2 | 495 / 3 / 502 | in-sample for the r arm (R70a) |
| R2 − W (seed 0, R68) | +35.8 | [+10.5, +60.9] | | | in-sample for the r arm |
| R2s1 − R2 (r-arm seed spread) | −34.0 | [−57.6, −11.1] | 11.8 | 452 / 3 / 545 | both in-sample |
| C2s1 − W (c-arm seed spread, clean) | −10.1 | [−34.5, +14.6] | 12.6 | 470 / 14 / 516 | clean |

Reading (descriptive; this does not change or qualify any FINAL claim):
- With training seed 1, the DAgger-over-control difference on this panel is about a third of seed 0's (+11.8 against +35.8), and
  its interval includes 0.
- The r arm's training-seed spread alone is −34.0, an interval that excludes 0. So one training seed moves this contrast by about
  as much as the seed-0 effect itself.
- The early-collapse pattern does replicate: 40 against 115 games before 600 s (seed 0: 47 against 109). But R2s1 survives
  less well later (0.397 against 0.431 alive at 1,200 s).
- Caveats:
  - This is one panel, and it is in-sample for the r arm.
  - The -s1 r arm trains on data collected by the seed-0 students (R70 (2)), so it is not a replicate of the DAgger chain.
  - G2 (DEV) and FINAL were each one training seed. This replicate is a reason to read their +57 and +54 as a single-seed
    estimate, which may include a sizeable training-seed component.

#### Item 3 (R72): pilot ablations pilot-P-td1 (λ_TD 1) and pilot-P-nox (labelled pool only) (laptop N22T training, Mon 02:33-09:22; read-outs on the M1, Mon 08:02-17:37)

**Training** (from the laptop's reports): both exited 0, and their copies verified on the Mac.
- pilot-P-td1, at d2b67af with the PP closure: 55,000 steps, nonfinite sum 30, ρ 0.033.
- pilot-P-nox, at 1b1019e with the R72 closure: 55,000 steps, nonfinite sum 38, ρ 0.548, samples_X 0.
- train_q writes no g0.json (as for pilot-P), so the HELDOUT numbers below come from the M1.

**HELDOUT read-outs** (100 teacher games, at d2b67af):

| model | R_bin min-max (12 counted bins) | policy change vs W (n 2,000) | copy fidelity top-5 nn-nu / top1 / wait |
|---|---|---|---|
| pilot-P (R49c) | 0.864-1.007 | 0.118 | 0.9491 / 0.6434 / 0.5300 |
| pilot-P-td1 | 0.948-1.019 | 0.083 | 0.9545 / 0.6576 / 0.5424 |
| pilot-P-nox | 0.962-1.029 | 0.1175 | 0.9479 / 0.6451 / 0.5308 |
| pilot-C (R49c) | | | 0.9575 / 0.6600 / 0.5428 |

**TRAIN power panel 58700-59699** (n 1,000 each, ε 0; clean, since no pilot model trained on a dagger wave). BCa 95% intervals
use 10,000 resamples with seed 0 (`runs/desc-{Ptd1,Pnox}-{P,C,W}_pow.json`).

| arm | n | mean | median | best | alive 600 s | alive 1,200 s | collapses before 600 s |
|---|---|---|---|---|---|---|---|
| pilot-P-td1 | 1,000 | 565.7 | 585.0 | 1374 | 0.862 | 0.390 | 138 |
| pilot-P-nox | 1,000 | 537.8 | 528.0 | 1794 | 0.855 | 0.349 | 145 |
| pilot-P | 1,000 | 530.9 | 541.0 | 1518 | 0.842 | 0.346 | 158 |
| pilot-C | 1,000 | 573.5 | 583.5 | 1719 | 0.859 | 0.408 | 141 |
| p2-c2 (W) | 1,000 | 602.7 | 610.5 | 1569 | 0.891 | 0.454 | 109 |

| contrast | diff | 95% CI | SE | W / T / L |
|---|---|---|---|---|
| Ptd1 − P | +34.8 | [+10.3, +58.5] | 12.2 | 525 / 10 / 465 |
| Ptd1 − C | −7.8 | [−33.2, +16.9] | 12.7 | 480 / 10 / 510 |
| Ptd1 − W | −37.0 | [−60.4, −13.2] | 11.9 | 449 / 11 / 540 |
| Pnox − P | +6.9 | [−17.5, +31.2] | 12.4 | 496 / 11 / 493 |
| Pnox − C | −35.7 | [−62.1, −10.3] | 13.1 | 467 / 9 / 524 |
| Pnox − W | −64.9 | [−89.9, −40.9] | 12.6 | 429 / 10 / 561 |

Reading (descriptive; it does not reopen R49c's NO-GO):
- **TD weight.** Cutting λ_TD from 10 to 1 recovers most of P's loss: td1 sits at BC continuation (C) within noise. It moves the
  policy less (0.083 against 0.118) and copies the teacher more closely. It is still below W, as C is.
- **Exploration data.** Dropping the explored pool (nox) leaves play at P's level. So, at this scale, P's harm comes with the
  heavy TD weight, not with the explore data.
- **Overall.** No variant beats plain BC continuation, and none beats its init W.

Notes:
- pilot-panel-Ptd1 was interrupted at 638/1,000 by the M1 outage (about 09:29-12:38) and resumed at 14:06.
- collect back-filled progress rows for the 3 games being written at the stop (59337, 59338, 59341). Their .npz files load
  and are terminated games. Those rows carry no command count, so the wave's rejected rate prints as None; its rejected count is 0.
- eval_bc was stopped once its JSON was written (exit 143), as for pilot-C.

#### Item 4 (R73): DAgger trend round r3 / c3 on TRAIN2 (dagger-r3 on the M1 Sun 17:44-Mon 02:55; laptop N22U training; PANEL2 on the M1 and the laptop CPU at be12590, Mon; compares at d2b67af)

**Collection**: see R73-F. There were 3,000 fresh games on 62000-64999, all kept. QA was trainable, with 64 label skips.

**Training** (laptop N22U at be12590 with the R73 closure; 100,000 steps, `--seed 0`; both exited 0 and their copies verified on the Mac;
figures from the laptop's reports):

| model | init | dagger samples / skipped | HELDOUT top-5 nn-nu (parent) | nonfinite, sum over run |
|---|---|---|---|---|
| p2-c3 | p2-c2 | 0 / 0 | 0.9621 (0.9613) | 48 |
| p2-r3 | p2-r2 | 3,423,647 / 173 | 0.9399 (0.9443) | 47 |

**PANEL2 65000-65999** (n 1,000 per model, ε 0, rejected rate 0 in every wave; clean for all four models, since PANEL2 is in
`NOT_FOR_TRAINING`). panel2-R2 and panel2-C2 were played on the M1 (17:38-23:02). panel2-C3 and panel2-R3 were played on the laptop CPU
(N22V); their exports were verified on the Mac (1,003 manifest lines each, 0 bad; configs at be12590, git_dirty False) before
import. BCa 95% intervals use 10,000 resamples with seed 0 (`runs/desc-p2-{R3-C3,R2-C2,R3-R2,C3-C2}_panel2.json`).

| arm | n | mean | median | best | alive 600 s | alive 1,200 s | collapses before 600 s |
|---|---|---|---|---|---|---|---|
| p2-r3 (R3) | 1,000 | 619.5 | 610.0 | 1587 | 0.966 | 0.427 | 34 |
| p2-c3 (C3) | 1,000 | 596.3 | 595.5 | 1584 | 0.876 | 0.427 | 124 |
| p2-r2 (R2) | 1,000 | 638.1 | 622.5 | 1863 | 0.968 | 0.464 | 32 |
| p2-c2 (C2) | 1,000 | 582.4 | 581.0 | 1530 | 0.875 | 0.408 | 125 |

| contrast | diff | 95% CI | SE | W / T / L |
|---|---|---|---|---|
| R3 − C3 (round 3) | +23.2 | [−0.3, +46.6] | 11.9 | 509 / 3 / 488 |
| R2 − C2 (round 2) | +55.7 | [+31.2, +80.0] | 12.3 | 548 / 0 / 452 |
| R3 − R2 | −18.6 | [−40.7, +2.8] | 11.0 | 484 / 1 / 515 |
| C3 − C2 | +13.8 | [−9.7, +37.2] | 11.9 | 489 / 29 / 482 |

Reading (descriptive; this does not change or qualify any FINAL claim):
- **Out-of-sample replication of round 2.** On maps that no model trained on, R2 − C2 is +55.7 [+31.2, +80.0]. This is close to
  G2's DEV value and to FINAL's +54. Most of the gap is early collapse: 32 against 125 games end before 600 s.
- **The trend does not continue.** The DAgger margin over its matched control falls from +55.7 in round 2 to +23.2 in round 3 (a
  difference of −32.5, with no interval of its own; R73 did not register one). R3 − C3's interval just reaches 0.
  - Both arms move: the round-3 student falls back (R3 − R2 −18.6, an interval that includes 0, losing mostly late: 0.427
    against 0.464 alive at 1,200 s). The control gains a little (C3 − C2 +13.8, an interval that includes 0).
  - R3 keeps R2's early-collapse advantage (34 against 124 before 600 s). What it loses is late-game survival, which is now level
    with C3's (0.427 each at 1,200 s).
  - R3's copy fidelity on HELDOUT is lower than R2's (0.9399 against 0.9443). The round-2 student did the same against r1.
- Caveats:
  - These are single training seeds; item 2 showed a training-seed spread of about 34 points in the r arm on the TRAIN panel.
    So round 3's drop is inside the size of one seed change. R74's seed-1 PANEL2 panel gives a second look at R2 − C2 here.
  - Round 3 differs from round 2 in data composition (R73 (4)): 3,000 fresh maps with no reuse wave.

Notes:
- The N22V export waiter on the laptop first wrote 1-line (empty) manifests for both waves. The laptop rewrote them by hand at
  about 21:21, before the Mac imported anything. The Mac's import script was then made stricter: a manifest of at least 1,002 lines,
  a 30 s settle, and a verify retry.
- A PowerShell variable clash in the same waiter (`$n` and `$N` are one variable) sent its log lines from 19:16 to a stray file named
  `1000` in the laptop's be12590 checkout root. Neither wave's config was affected (git_dirty False in both). The file was moved and the
  checkout is clean.

#### Item 2 on PANEL2 (R74): seed-1 pair p2-r2-s1 / p2-c2-s1 (panel2-R2s1 on the M1 Mon 23:03-Tue 01:19; panel2-C2s1 on the laptop CPU, N22W, Mon 21:21-23:21; at be12590; compares at d2b67af)

Both waves have 1,000 games, ε 0, rejected rate 0, git be12590 and git_dirty False. Their model sha256s are e7d51f34… and 86d82d27…. The laptop export
verified on the Mac: 1,003 manifest lines, 0 bad. PANEL2 is out-of-sample for both models. BCa 95% intervals use 10,000 resamples with
seed 0 (`runs/desc-p2-{R2s1-C2s1,R2s1-R2,C2s1-C2}_panel2.json`). The R2 and C2 rows are from item 4.

| arm | n | mean | median | best | alive 600 s | alive 1,200 s | collapses before 600 s |
|---|---|---|---|---|---|---|---|
| p2-r2-s1 (R2s1) | 1,000 | 612.4 | 596.0 | 1496 | 0.954 | 0.421 | 46 |
| p2-c2-s1 (C2s1) | 1,000 | 596.2 | 587.5 | 1548 | 0.887 | 0.423 | 113 |
| p2-r2 (R2) | 1,000 | 638.1 | 622.5 | 1863 | 0.968 | 0.464 | 32 |
| p2-c2 (C2) | 1,000 | 582.4 | 581.0 | 1530 | 0.875 | 0.408 | 125 |

| contrast | diff | 95% CI | SE | W / T / L |
|---|---|---|---|---|
| R2s1 − C2s1 (seed 1) | +16.2 | [−8.4, +41.1] | 12.5 | 503 / 2 / 495 |
| R2 − C2 (seed 0, item 4) | +55.7 | [+31.2, +80.0] | 12.3 | 548 / 0 / 452 |
| R2s1 − R2 (r-arm seed spread) | −25.7 | [−48.1, −3.4] | 11.4 | 442 / 4 / 554 |
| C2s1 − C2 (c-arm seed spread) | +13.7 | [−9.2, +38.3] | 12.2 | 497 / 19 / 484 |

Reading (descriptive; this does not change or qualify any FINAL claim):
- **Item 2's result holds on clean maps.** With training seed 1, the DAgger margin over the control is +16.2. That is close to item
  2's TRAIN-panel +11.8 and well below seed 0's +55.7 on the same maps. Its interval includes 0.
- Seed 1 moves both arms toward each other: the r arm falls by 25.7 (an interval that excludes 0) and the c arm rises by 13.7 (an interval
  that includes 0). Across the two seeds the PANEL2 margin averages +36.0, with no interval (two seeds).
- **The early-collapse effect replicates in both seeds** (46 against 113 before 600 s; seed 0: 32 against 125). The seed-0 margin
  also had a late-game part that seed 1 does not have (0.421 against 0.423 alive at 1,200 s).
- So the round-2 DAgger gain is real in direction but its size depends strongly on the training seed. That fits item 4: the round-3
  drop (R3 − C3 +23.2) is no larger than this seed spread.
- Caveat: the -s1 r arm trains on data the seed-0 students collected (R70 (2)), so this is a replicate of the training step, not of
  the DAgger chain.

#### R75 item A (R77/R77a): gap diagnosis, p2-r2 against the teacher (M1, Thu 26 00:12-01:33, at d2b67af; existing files only, no FINAL game read)

Disagreement means p2-r2's masked greedy move lies outside the teacher label's target set (G0 top-1, R77a). Exact mismatch
(argmax ≠ label) is in brackets. Game time is the primitive step. S is p2-r2's own states (dagger-r3, 3,000 games, shadow-teacher
labels, 64 label skips). T is the teacher's states (HELDOUT 59900-59999, 100 games). Files: `runs/gap-diagnosis-{S,T}.json`;
script `output/strokeq/logs/gap_diagnosis.py`.

| game time | S decisions (games) | S disagree | T decisions (games) | T disagree | S / T |
|---|---|---|---|---|---|
| 0-300 s | 184,315 (3,000) | 0.365 (0.396) | 5,746 (100) | 0.255 (0.288) | 1.43 |
| 300-600 s | 201,797 (3,000) | 0.602 (0.630) | 5,750 (100) | 0.347 (0.389) | 1.74 |
| 600-900 s | 255,277 (2,830) | 0.628 (0.660) | 7,816 (100) | 0.380 (0.428) | 1.65 |
| 900-1,200 s | 207,201 (2,389) | 0.667 (0.696) | 7,469 (97) | 0.439 (0.489) | 1.52 |
| ≥ 1,200 s | 88,372 (1,339) | 0.638 (0.663) | 5,306 (76) | 0.447 (0.487) | 1.43 |

**Rule (R77 (2), fixed before computing).** Late means ≥ 900 s and early means < 600 s, with decisions pooled over the bins.
- Late S/T = 0.659 / 0.442 = **1.49**. Per bin it is 1.52 and 1.43; with exact mismatch, 1.40.
- Late T / early T = 0.442 / 0.301 = **1.47**.
- **Fit/capacity gap: no.** It needs late S/T < 1.25, and every reading is ≥ 1.40.
- **Shift gap: no, narrowly.** It needs late S/T ≥ 1.5; pooled it is 1.49.
- **Verdict: mixed.** C is not indicated by A (R75); running it was left as a separate decision.

Reading (descriptive):
- **The divergence starts early, not late.** The student already disagrees with the teacher 1.7 times as often as on the
  teacher's own states by 300-600 s. That gap is largest in mid-game, which is where DAgger's gain (fewer collapses before 600 s) sits.
- **Copying gets harder late even on the teacher's states.** T rises from 0.25 to 0.45 over the game. So part of the gap is
  fit, but it is not the dominant part (S/T stays near 1.5).
- Caveats:
  - The two target sets are built differently (S: the DAgger target set from the shadow label; T: the equivalent set of
    the teacher's move). So S/T is not a pure state-shift ratio; the exact-mismatch ratio (1.40 late) agrees in direction.
  - The late bins condition on survival (S keeps 1,339 of 3,000 games past 1,200 s; T keeps 76 of 100).

#### R76-P results: seed-averaged DAgger − control on the fresh PANEL3 block (66000-66999; M1, Thu 26 01:33-Fri 27 10:29, at 93b1121; seedavg at 93b1121)

**P1 (the only accept/reject claim) is not accepted.** The seed-averaged R2 − C2 on training seeds 2 and 3 is **+7.2 trips, 95% BCa CI
[−11.1, +25.3]** (SE 9.3, n 1,000 maps, 10,000 resamples, seed 0, unit = map). The CI includes 0. The fallback (R76-P (5)) was not
needed: both seed-3 arms finished by Fri 10:29, so P1 is seeds 2+3 as pre-registered.
- This is about these two training seeds on fixed data (R70 (2)), not about the DAgger chain or every training seed.
- "Not accepted" is not "no effect". R76-P (2) gave about 77% power at a true +25, and the CI does not exclude +25.
- File: `runs/panel3-P1.json` (sha256 ab43e8c3…).

Run facts:
- Every one of the 8 waves has 1,000/1,000 games ok on attempt 1, ε 0, 10 verified per wave, git 93b1121 clean.
- `--intersect` was not needed (dropped 0 in every arm).
- Every wave's `model_sha256` equals the hash fixed before it ran:
  - p2-r2 and p2-c2: R76-P (1);
  - p2-r2-s1 and p2-c2-s1: R76-P (1);
  - p2-r2-s2: R76-F5;
  - p2-c2-s2: R76-F7;
  - p2-r2-s3: R76-F10;
  - p2-c2-s3: R76-F11.
- **p2-c2-s2 was resumed once** from its step-64,000 checkpoint after the laptop's unclean reboot (R76-F6); every other s2/s3 model ran
  uninterrupted.
- No panel3 score was read before all P1 arms were complete (R76-P (6)).

| arm | n | mean | median | best | alive 600 s | alive 1,200 s | collapses before 600 s |
|---|---|---|---|---|---|---|---|
| p2-r2 (seed 0) | 1,000 | 634.4 | 619.0 | 1698 | 0.948 | 0.465 | 52 |
| p2-c2 (seed 0) | 1,000 | 603.9 | 607.0 | 1384 | 0.876 | 0.436 | 124 |
| p2-r2-s1 | 1,000 | 627.0 | 618.0 | 1566 | 0.944 | 0.471 | 56 |
| p2-c2-s1 | 1,000 | 582.9 | 585.0 | 1423 | 0.872 | 0.415 | 128 |
| p2-r2-s2 | 1,000 | 595.7 | 578.0 | 1558 | 0.941 | 0.407 | 59 |
| p2-c2-s2 | 1,000 | 606.0 | 614.5 | 1860 | 0.871 | 0.457 | 129 |
| p2-r2-s3 | 1,000 | 627.8 | 607.5 | 1745 | 0.945 | 0.440 | 55 |
| p2-c2-s3 | 1,000 | 603.1 | 603.0 | 1552 | 0.884 | 0.444 | 116 |
| R arms, seeds 2+3 pooled | 2,000 | 611.7 | 596.0 | 1745 | 0.943 | 0.424 | 114 |
| C arms, seeds 2+3 pooled | 2,000 | 604.5 | 608.5 | 1860 | 0.878 | 0.451 | 245 |

| contrast | diff | 95% CI | SE | W / T / L | status |
|---|---|---|---|---|---|
| **P1: seeds 2+3 averaged** | **+7.2** | **[−11.1, +25.3]** | 9.3 | 988 / 3 / 1,009 | **primary, not accepted** |
| S1: seeds 0-3 averaged | +22.3 | [+8.7, +35.4] | 6.8 | 2,027 / 8 / 1,965 | descriptive |
| S3: seed 0 | +30.5 | [+5.8, +54.7] | 12.4 | 532 / 3 / 465 | descriptive |
| S3: seed 1 | +44.2 | [+19.7, +68.3] | 12.3 | 507 / 2 / 491 | descriptive |
| S3: seed 2 | −10.4 | [−35.7, +13.8] | 12.6 | 474 / 1 / 525 | descriptive |
| S3: seed 3 | +24.8 | [−1.2, +50.9] | 12.9 | 514 / 2 / 484 | descriptive |

**S2 (between-seed spread, four seeds):** the per-seed means are +30.5, +44.2, −10.4 and +24.8. Their mean is +22.3, their SD 23.2, and the
Student-t 95% interval over the four is **[−14.7, +59.2]**, which includes 0. (The P1 file's two-seed t-interval is not reported;
with n = 2 it is uninformative.) File: `runs/panel3-S1.json` (sha256 37596b97…).

Reading (descriptive; the only claim is P1 above):
- **On two fresh training seeds and fresh maps, the round-2 DAgger margin is small and not distinguishable from 0.** Seed 2 goes the
  wrong way (−10.4), and seed 3 (+24.8) is near the PANEL2 seed-1 size.
- S1's map-bootstrap CI excludes 0, but that is mostly seeds 0 and 1, which were already scored on PANEL2 (+55.7 and +16.2). The
  bootstrap resamples maps, not training seeds; the seed-level interval (S2) includes 0.
- **The early-collapse effect replicates in all four seeds**: 52-59 collapses before 600 s for R against 116-129 for C, and alive at
  600 s 0.941-0.948 against 0.871-0.884. That part of the DAgger gain looks robust.
- **The trip margin does not follow it.** The mean and median gap is decided late: in seed 2 the control survives better past 1,200 s
  (0.457 against 0.407), and the pooled seeds-2+3 median favours the control (596.0 against 608.5). DAgger stops early collapses but
  does not reliably raise the typical game's score.
- **Per-seed margins move by about ±25 between 1,000-map panels.** Seeds 0 and 1 swap order from PANEL2 (+55.7, +16.2) to PANEL3
  (+30.5, +44.2). So R74's "the gain's size depends strongly on the training seed" is partly map-panel noise; panel-to-panel variation
  at n 1,000 is comparable to the seed spread.
- This is consistent with R77's MIXED gap diagnosis: DAgger fixes the mid-game state shift that causes early collapses, but the late
  game, where both copying and survival get harder, is unchanged.
- C (a longer or larger student) stays off: A did not indicate it (R77), and P1 gives no new reason; whether to run C is a separate decision.
