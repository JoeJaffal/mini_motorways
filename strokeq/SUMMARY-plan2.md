# StrokeQ Plan 2: summary (2026-11-22; exploratory follow-ups added 2026-11-26; PANEL3 seed-averaged test 2026-11-27)

StrokeQ trains a neural network ("the student") to play the traffic game by copying a strong hand-built rule policy
(cma-1, "the teacher"). The score is the number of trips completed before the city gridlocks (game cap 3,600 s).
Every result below is on maps the compared students never trained on. The exception, noted below, is p2-r2 on the TRAIN
panel. "n" is the number of games, each on a different map.

## What was tested

1. **DAgger vs plain copying (stage B).**
   - **DAgger arm:** the student plays, the teacher labels what it would have done in the student's own situations, and the
     student retrains on those labels (two rounds: p2-r1, then p2-r2).
   - **Control arm:** the same training budget spent on more ordinary copying (p2-c1, then p2-c2).
2. **A small reinforcement-learning pilot (stage C).** Does a short Q-learning fine-tune improve on copying, enough to justify
   renting larger machines?
3. **FINAL.** One pre-registered look at 400 fresh maps (61000-61399), with the models, claims and analysis fixed before any game.

## Results (mean / median / best, n)

| stage | comparison | result | verdict |
|---|---|---|---|
| G2 gate (DEV, n 200) | p2-r2 626.5 / 597.0 / 1294 vs p2-c2 569.6 / 543.5 / 1415 | +56.9 [+3.9, +111.7] | pass |
| RL pilot (TRAIN maps, n 1,000) | Q fine-tune 530.9 / 541.0 / 1518 vs BC continuation 573.5 / 583.5 / 1719 | −42.6 [−68.0, −17.8] | NO-GO: RL made play worse |
| FINAL, C2 (n 400) | p2-r2 647.0 / 634.5 / 1558 vs p2-c2 593.5 / 601.5 / 1609 | **+53.5 [+13.5, +91.8]** | **accepted** |
| FINAL, C1 (n 400) | p2-r2 647.0 / 634.5 / 1558 vs cma-1 870.4 / 871.0 / 1697 | **−223.4 [−261.0, −186.9]** | **not accepted, no match** |

Brackets are 95% paired confidence intervals on the mean difference. Every rejected-command rate was 0.

## What it means

- **DAgger reliably prevents early gridlocks, but its gain in trips is small and not reliable across training seeds.**
  FINAL's verdict is unchanged: C2 is accepted (+53.5 [+13.5, +91.8]), and DEV gave +57. Both are one training seed.
  - **The pre-registered seed-averaged test on two fresh training seeds and 1,000 fresh maps (R76-P P1, PANEL3) was not
    accepted: +7.2 [−11.1, +25.3].** Over four seeds on the same maps the per-seed margins are +30.5, +44.2, −10.4 and +24.8
    (mean +22.3; the seed-level 95% interval [−14.7, +59.2] includes 0). Seeds 0 and 1 had already been scored on PANEL2.
  - The exploratory follow-ups (below) also retrained the same pair with a second seed on clean maps:
  - On PANEL2, seed 0 gives +55.7 [+31.2, +80.0] and seed 1 gives +16.2 [−8.4, +41.1]. Read FINAL's +53.5 as a single-seed
    estimate, not as the effect of DAgger in general.
  - The mechanism holds in every pair and every seed: far fewer early gridlocks (on FINAL, 19 against 45 games ended
    before 600 s; on PANEL2, 32 against 125 for seed 0 and 46 against 113 for seed 1; on PANEL3, 52-59 against 116-129 in
    all four seeds). The trip margin does not follow it, because it is decided late: on PANEL3 seed 2 the control survives
    better past 1,200 s, and the seeds-2+3 median favours the control.
  - Per-seed margins also move by about ±25 between 1,000-map panels (seeds 0 and 1 swap order from PANEL2 to PANEL3), so
    part of the apparent seed dependence is map-panel noise.
- **The student is still well short of the teacher.** It scores about 26% fewer trips. At 1,200 s, 47% of student games are
  still running, against 76% for the teacher; at 600 s, 95% against 100%.
- **The RL pilot was negative at its scale.** The Q fine-tune stayed numerically stable but steered play the wrong way.
  This is evidence against spending on stage C now. It is not evidence that RL cannot work: the pilot was about 1/30 of the
  planned stage-C scale.

## Exploratory follow-ups after FINAL (never FINAL claims)

DAgger − control on maps no compared model trained on (per-arm mean / median / best for PANEL3 in the appendix), n 1,000 per arm:

| contrast | result |
|---|---|
| PANEL2, round 2, seed 0 (p2-r2 − p2-c2) | +55.7 [+31.2, +80.0] |
| PANEL2, round 2, seed 1 (p2-r2-s1 − p2-c2-s1) | +16.2 [−8.4, +41.1] |
| PANEL2, round 3, seed 0 (p2-r3 − p2-c3) | +23.2 [−0.3, +46.6] |
| **PANEL3 P1 (pre-registered), round 2, seeds 2+3 averaged** | **+7.2 [−11.1, +25.3], not accepted** |
| PANEL3, round 2, seeds 0-3 averaged (S1) | +22.3 [+8.7, +35.4] (seed-level t-interval [−14.7, +59.2]) |
| PANEL3, round 2, per seed 0 / 1 / 2 / 3 (S3) | +30.5 / +44.2 / −10.4 / +24.8 |
| TRAIN panel, pilot ablation λ_TD 1 − BC continuation | −7.8 [−33.2, +16.9] |
| TRAIN panel, control chain p2-c2 − t13-main | +22.1 [−2.2, +47.3] |

![Survival curves](figures/fig-survival.svg)

![DAgger − control contrasts](figures/fig-forest.svg)

## Next spend decision

No rented compute this term: the pilot's NO-GO row rules it out, and a re-pilot would need a new pre-registration and
budget. The cheap next steps are on owned machines and are exploratory only (FINAL is used up):
- a training-seed replicate of the DAgger vs control pair (done, Mon 23: on the TRAIN panel, which is in-sample for DAgger, seed 1
  gives +11.8 [−11.7, +35.8] against seed 0's +35.8 [+10.5, +60.9]. The early-collapse advantage replicates, but the size of the
  gain moves a lot with the training seed, so the DEV and FINAL figures are single-seed estimates; lab log item 2).
  On the clean PANEL2 maps (R74) seed 1 gives +16.2 [−8.4, +41.1] against seed 0's +55.7 [+31.2, +80.0];
- the pilot ablations (done, Mon 23: cutting λ_TD to 1 brings the pilot level with plain BC continuation; dropping the explore data
  does not help. No variant beats its init; lab log item 3);
- a third DAgger round on new TRAIN maps (done, Tue 24, on the clean PANEL2 maps: round 2's R2 − C2 +55.7 replicates FINAL's
  size, but round 3 gives R3 − C3 only +23.2 [−0.3, +46.6]. The gain does not keep growing, and the drop is within one
  training seed's spread; lab log item 4).
- Item 1 (t13-main on the TRAIN panel): the control chain's gain over t13-main is +22.1 [−2.2, +47.3].
- R75 (Thu 26-Fri 27): A, the gap diagnosis, is MIXED (late S/T 1.49), so C (a longer or larger student) is not indicated. B, two more
  training seeds with a pre-registered seed-averaged test on PANEL3: P1 +7.2 [−11.1, +25.3], not accepted (appendix; lab log "R76-P
  results"). C was not run (decision R78-W), so R75 is closed.

## Provenance

- The full lab log (`strokeq/EXPERIMENTS.md`, cited above as "lab log") and the plans and rulings (R1-R41 for Plan 1,
  R42 onward for Plan 2, incl. R76-P) are in this repository's history and on branch `strokeq-experiments`: lab log at `05089466`, merged tip
  `08b11f59`. They are not kept on main.
- FINAL's pre-registration is kept byte-identical at [prereg/final-panel.json](prereg/final-panel.json)
  (sha256 afffe1a9…; first committed as `strokeq/plans/final-panel.json` at `dd18d619`, before any FINAL game).
- R76-P (the PANEL3 seed-averaged pre-registration) was committed at `e2212794`, before any PANEL3 game.
- Simulator for every StrokeQ game: `2026-11-10.f34`. Teacher: cma-1 (`evolved_rules/seeds/gp7/cma1_3tree.txt`).
- **Reproduce from commit `08b11f59` (in main's history), not from the current main.** At that commit `simulation/`, `evolved_rules/*.py` and
  the teacher's policy file are byte-identical to tag `gp6-final` (`b7c8613e`). On main the simulator and the teacher code
  have moved on, so the guard `strokeq/tests/test_guards.py::test_teacher_code_is_gp6_final` is opt-in there
  (`STROKEQ_FROZEN_GUARD=1`) and the numbers above are not expected to reproduce bit for bit from main.

## Appendix: detailed tables (lifted from the lab log)

### FINAL (61000-61399, cap 3,600 s, n 400 per arm, no dropped seeds)

Claims in fixed sequence at α 0.05: C2 first, then C1; TOST margin ±50 for C1's "matches".

| arm | games | mean | median | best | paired diff (95% BCa) | wins | collapses < 600 s | rejected / commands |
|---|---|---|---|---|---|---|---|---|
| p2-c2 (partner) | 400 | 593.5 | 601.5 | 1609 | — | — | 45 (11.2%) | 0 / 43,743 |
| p2-r2 (headline) | 400 | 647.0 | 634.5 | 1558 | vs p2-c2 **+53.5 [+13.5, +91.8]** (SE 20.0) | 222/400 | 19 (4.75%) | 0 / 54,178 |
| cma-1 (teacher) | 400 | 870.4 | 871.0 | 1697 | p2-r2 − cma-1 **−223.4 [−261.0, −186.9]** (SE 18.9) | 117/400 (p2-r2) | 0 (0%) | 0 / 533,008 |

C1's 90% interval [−255.2, −192.4] is far outside ±50, so the student neither beats nor matches the teacher.

| arm | alive 300 s | 600 s | 900 s | 1200 s | 1500 s |
|---|---|---|---|---|---|
| p2-c2 | 0.998 | 0.887 | 0.757 | 0.44 | 0.035 |
| p2-r2 | 1.00 | 0.953 | 0.815 | 0.47 | 0.062 |
| cma-1 | 1.00 | 1.00 | 0.968 | 0.757 | 0.195 |

The TRAIN power panel (58700-59699, n 1,000, +35.8 [+10.5, +60.9]) is in-sample for p2-r2: those maps are in dagger-r2's
fresh block, so it is descriptive only.

### PANEL3 (66000-66999), pre-registered seed-averaged test R76-P

Pre-registration (committed before any PANEL3 game): estimand = mean over maps of ½[(R2s2 − C2s2) + (R2s3 − C2s3)],
training seeds fixed, maps resampled; BCa 95%, 10,000 resamples, seed 0; P1 accepted only if the CI lies wholly above 0.
Planned power: about 77% at a true +25 and 97% at +36 (SE of a two-seed average about 9.2 at n 1,000). Every wave
1,000/1,000 games ok, ε 0; p2-c2-s2 was resumed once from its step-64,000 checkpoint after an unclean reboot.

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

S2 (between-seed spread over the four seeds): SD 23.2, Student-t 95% interval [−14.7, +59.2]. "Not accepted" is not "no
effect": the CI does not exclude +25.

### Costs

GPU (laptop RTX 3050): control chain 2 × about 2.7 h; DAgger chain about 2.9 h + 3.2 h; pilot P 3.68 h and C 1.56 h.
FINAL wall: 59 min (headline) and 48 min (partner) with 6 workers; 1 h 26 min (cma-1) with 6 workers.
