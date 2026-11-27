# PANEL3 pre-registration (R76-P)

The seed-averaged DAgger − control test on the fresh PANEL3 block (66000-66999). The block below is copied verbatim from
the StrokeQ decision log, where it was committed on 2026-11-26 at 00:17 (UTC+2, original commit `e2212794`), before any
PANEL3 game was played. Its outcome (P1 +7.2 [−11.1, +25.3], not accepted) is recorded in `strokeq/EXPERIMENTS.md`,
section "R76-P results".

- R76-P (2026-11-26 00:17 EET; **the pre-registration of R76 (3), committed before any game on PANEL3**). The seed-averaged C2 on PANEL3 66000-66999.
  (1) **Arms.** Eight waves, `explore collect --panel`, ε 0, on all 1,000 PANEL3 seeds, played from a checkout at 93b1121. Its play path differs from be12590 only in explore's seed check (850c925), so R42c still covers the laptop CPU.

      | wave | model | sha256 |
      |---|---|---|
      | panel3-R2 | p2-r2 | 2c845c6e… |
      | panel3-C2 | p2-c2 | 44c2454f… |
      | panel3-R2s1 | p2-r2-s1 | e7d51f34… |
      | panel3-C2s1 | p2-c2-s1 | 86d82d27… |
      | panel3-R2s2 | p2-r2-s2 | from N26B |
      | panel3-C2s2 | p2-c2-s2 | from N26B |
      | panel3-R2s3 | p2-r2-s3 | from N26B |
      | panel3-C2s3 | p2-c2-s3 | from N26B |

      The N26B models are recorded by sha256 in a facts sub-ruling as each lands, before its wave starts.
  (2) **n = 1,000 maps per arm** (the whole block). Derivation: on PANEL2, the per-map SD of a single seed's R − C is 388 (seed 0) and 394 (seed 1), their correlation is 0.12, and the SD of the two-seed per-map mean is 292.5. At n 1,000 the SE of a two-seed average is about 9.2. A true +25 then has about 77% power and +36 about 97% (two-sided 95%).
  (3) **Primary claim P1 (the only accept/reject claim).** The seed-averaged DAgger − control on seeds 2 and 3, which no one has scored. The estimand is the mean over maps of ½[(R2s2 − C2s2) + (R2s3 − C2s3)], with the training seeds fixed and the maps resampled.
      - Method: `python -m strokeq.seedavg --pair games/panel3-R2s2 games/panel3-C2s2 --pair games/panel3-R2s3 games/panel3-C2s3 --out runs/panel3-P1.json` at 93b1121. `strokeq/seedavg.py` has sha256 d9ff3828…; its test reproduces the PANEL2 R2 − C2 compare exactly. BCa, 10,000 resamples, seed 0, level 0.95.
      - **P1 is accepted when the CI lies wholly above 0.** Otherwise it is not accepted, and the mean and CI are reported either way.
      - This claim is about these two training seeds on fixed data (R70 (2)), not about the DAgger chain, and not about every training seed.
  (4) **Secondary, descriptive, never accept/reject.**
      - S1 is the four-seed average (seeds 0-3, same tool, four pairs). Seeds 0 and 1 were already scored on PANEL2 (+55.7 and +16.2), and that is stated beside it.
      - S2 is the between-seed spread: the four per-seed means, their SD, and the Student-t 95% interval over the four (`seed_spread` in S1's file). This is the seed-level view of the effect, which the map bootstrap does not cover.
      - S3 is each seed's own R − C (`per_pair`), each with mean / median / best and n.
  (5) **Fallback.** If the seed-3 pair is not fully played by Sun 2026-11-29 06:00, P1 becomes seed 2 alone (R2s2 − C2s2), and S1 uses the seeds that are complete. That choice is made from the clock and never from any score.
  (6) **No early look.** No compare, mean or summary of any panel3 wave is read until every P1 arm is complete. The waits check game counts, exit codes and configs only. Failed games: `--intersect` on maps that are ok in every arm, with the dropped count stated. A wave with more than 1% failed games is reported and is not replayed.
  (7) **Machines.** The M1 plays panel3-R2, -C2, -R2s1 and -C2s1 first, since those models exist. The s2 and s3 waves go to the M1 and the laptop CPU (exported with its manifest written last), and to M4 free cores only if cma-8 leaves some. Nothing is played on any other block.
