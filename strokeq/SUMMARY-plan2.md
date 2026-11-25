# StrokeQ Plan 2: summary (2026-11-22; exploratory follow-ups added 2026-11-26)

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

- **DAgger works here, but the size of the gain depends on the training seed.** FINAL's verdict is unchanged: C2 is accepted
  (+53.5 [+13.5, +91.8]), and DEV gave +57. Both are one training seed. The exploratory follow-ups (below) retrained the
  same pair with a second seed on clean maps:
  - On PANEL2, seed 0 gives +55.7 [+31.2, +80.0] and seed 1 gives +16.2 [−8.4, +41.1]. Read FINAL's +53.5 as a single-seed
    estimate, not as the effect of DAgger in general.
  - The direction and the mechanism hold in every pair: far fewer early gridlocks (on FINAL, 19 against 45 games ended
    before 600 s; on PANEL2, 32 against 125 for seed 0 and 46 against 113 for seed 1).
  - A pre-registered seed-averaged test on two further seeds (R76-P, PANEL3) is running.
- **The student is still well short of the teacher.** It scores about 26% fewer trips. At 1,200 s, 47% of student games are
  still running, against 76% for the teacher; at 600 s, 95% against 100%.
- **The RL pilot was negative at its scale.** The Q fine-tune stayed numerically stable but steered play the wrong way.
  This is evidence against spending on stage C now. It is not evidence that RL cannot work: the pilot was about 1/30 of the
  planned stage-C scale.

## Exploratory follow-ups after FINAL (never FINAL claims; EXPERIMENTS "After FINAL")

DAgger − control on maps no compared model trained on (mean / median / best of each arm in EXPERIMENTS), n 1,000 per arm:

| contrast | result |
|---|---|
| PANEL2, round 2, seed 0 (p2-r2 − p2-c2) | +55.7 [+31.2, +80.0] |
| PANEL2, round 2, seed 1 (p2-r2-s1 − p2-c2-s1) | +16.2 [−8.4, +41.1] |
| PANEL2, round 3, seed 0 (p2-r3 − p2-c3) | +23.2 [−0.3, +46.6] |
| TRAIN panel, pilot ablation λ_TD 1 − BC continuation | −7.8 [−33.2, +16.9] |
| TRAIN panel, control chain p2-c2 − t13-main | +22.1 [−2.2, +47.3] |

![Survival curves](figures/fig-survival.svg)

![DAgger − control contrasts](figures/fig-forest.svg)

## Next spend decision

No rented compute this term: the pilot's NO-GO row rules it out, and a re-pilot would need a new pre-registration and
budget. The cheap next steps are on owned machines and are exploratory only (FINAL is used up):
- a training-seed replicate of the DAgger vs control pair (done, Mon 23: on the TRAIN panel, which is in-sample for DAgger, seed 1
  gives +11.8 [−11.7, +35.8] against seed 0's +35.8 [+10.5, +60.9]. The early-collapse advantage replicates, but the size of the
  gain moves a lot with the training seed, so the DEV and FINAL figures are single-seed estimates; see EXPERIMENTS, item 2).
  On the clean PANEL2 maps (R74) seed 1 gives +16.2 [−8.4, +41.1] against seed 0's +55.7 [+31.2, +80.0];
- the pilot ablations (done, Mon 23: cutting λ_TD to 1 brings the pilot level with plain BC continuation; dropping the explore data
  does not help. No variant beats its init; see EXPERIMENTS, item 3);
- a third DAgger round on new TRAIN maps (done, Tue 24, on the clean PANEL2 maps: round 2's R2 − C2 +55.7 replicates FINAL's
  size, but round 3 gives R3 − C3 only +23.2 [−0.3, +46.6]. The gain does not keep growing, and the drop is within one
  training seed's spread; see EXPERIMENTS, item 4).
- Item 1 (t13-main on the TRAIN panel): the control chain's gain over t13-main is +22.1 [−2.2, +47.3].
