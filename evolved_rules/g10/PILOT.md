# gp-10 pilot: a priority tree trained for the late game (exploratory)

Written 2026-12-02 ~21:00, before any pilot game. This is **exploratory evidence, not a pre-registered claim**. It
does not change the trigger plan, its gate (failed, `frozen/gate.json`) or R4/R5.

## Background: the trigger plan's gate and its frozen record (added 2026-12-04)

The pilot follows the gp-10 trigger plan (switch to a donor tree at a fixed game minute, chosen offline). That plan's
R1 tables (twins of C\*'s games with each donor tree switched in at each minute) were merged at a fixed cutoff and
put through a gate before any validation game. The plan's gate asks whether the best time-only cell (an
unconditional switch to one donor tree at one grid minute) beats C\* by more than **+20 trips** on the search maps.
Because the best of ~88 cell means can pass that bar by noise alone, amendment A2 (2026-12-01, before the cutoff;
`gate.py`) fixed the decision rule: R4 (validation twins) runs unless the best time-only mean is below the median of
that maximum under a by-map sign-flip null. The +20 bar and the null's 95th percentile are reported next to it.

The folder `frozen/` holds that record, written once at the cutoff (2026-12-02) and never changed afterwards:
`search.json` (the R3 search output: the top 5 trigger rules on search seeds 400-437, selected on 438-449) and its
sha256 in `search.sha256`, `gate.json`, `tables.txt` (sha256 of the merged R1 table and of each machine's input
table with its R2 live-check receipt) and `r3_log.txt`. The merged table has 200 maps, 16,944 cells, 0 excluded.

Gate result (`frozen/gate.json`, 152 maps x 88 cells, 10,000 sign flips, seed 0):

| Quantity | Value |
|---|---|
| Best time-only cell | gp-3's priority tree from minute 19: **+12.96** trips vs C\* |
| Bar | +20: **not passed** |
| Null maximum (best cell under sign flips) | median 38.70, 95th percentile 80.34; p = 0.95 |
| Hindsight bound (best cell per map, chosen after the fact) | 374.16 vs null median 443.84 (95th percentile 479.91); p = 0.9988 |
| Decision | best cell (+12.96) below the null median (38.70): `run_r4: false`, R4 skipped by the rule; nothing was re-selected |

So no trigger rule showed a gain larger than chance selection produces. The pilot below asks a narrower,
exploratory question and does not reopen the gate.

## Question

The trigger rule swapped in trees evolved for whole games (gp-3, cma-7, ...). Can a priority tree tuned **only for
play from minute 15 on** beat C\*'s own tree there? Can it beat gp-3's borrowed priority tree switched at the
same minute?

## Design

- **Candidate.** C\*'s priority line, with every `mul(w, feature)` weight scaled by `exp(z[group])`. There are four
  groups (`pilot.GROUPS`): route (14 terms), shop (9), doorstep (4) and global (16). z = 0 is C\* exactly.
  Bounds are z in [-1.1, 1.1], so each group is scaled by 1/3 to 3. The global terms act because a route is built
  only while the best priority clears the hold threshold.
- **Score.** A candidate is the twin from the base game's minute-15 snapshot, with the candidate as the priority
  tree from then on. Its score is the mean over maps of (twin trips - C\* trips). Every candidate plays the same
  maps.
- **Training maps.** Seeds 400-449 x 4 cities (the R1 search and selection maps), on games still running at
  minute 15 (~190). Their per-map SD at minute 15 is ~200 trips (R1 table, five priority entries: SD 135-255,
  means -8 to +14). So SE per candidate is ~15 trips, and the best of 8 pure-noise candidates scores about +20 by
  luck.
- **Search.** CMA-ES (`cma` 4.5), popsize 8, sigma0 0.5 (a 4-map smoke at 0.35 changed only ~38% of games), start z = 0, seed 1. Budget: as many generations as fit
  by Thu ~09:00 (expected ~5). Each generation logs the best and the population average, CMA's mean, sigma, and
  the share of twins whose action trace differs from C\*'s.
- **Hold-out.** Fresh seeds 80000-80074 x 4 cities (proposed; must pass the seed-unused check below and be agreed
  within the team). A C\* pool with a minute-15 snapshot. Two arms from minute 15:
  - **trained:** CMA's final **mean** (not the best sample, which carries the winner's curse);
  - **gp3:** gp-3's priority tree.

## Reading rule (fixed now)

- **Primary.** trained vs C\*, paired one-sided t on the hold-out maps, alpha 0.05.
- **Secondary.** trained vs gp3 (paired); gp3 vs C\*.
- With ~280 hold-out maps still running at minute 15 and per-map SD ~200, SE is ~12. The smallest effect this can
  detect reliably (80% power) is ~+30 trips.
- A pass means **exploratory evidence** that a tree trained for the moment helps, and that "trained beats
  borrowed". To be reported as such and replicated before any claim.
- A null means **"this budget found no late-game specialist"**. It does not mean specialists cannot work.
- Training-map scores are never reported as the effect; they are selected.

## Commands (rig or any machine; run from a worktree at the pilot tag, PYTHONHASHSEED=0, f35 DLL)

```bash
# 1. C* pool on the training seeds with a minute-15 snapshot (same games as every other machine)
"$PY" -m evolved_rules.ops.s01 play --policy "f0=evolved_rules/final/gp8/challengers/cstar.txt" \
  --cities LosAngeles,Tokyo,DarEsSalaam,Beijing --seeds 400-449 --snap-minutes 15 --randomness keyed \
  --cap 3600 --order forward --workers W --out ../s0-out/pilot-<TAG>/pool-train --resume
# 2. CMA-ES (resumable: re-run the same command)
"$PY" -m evolved_rules.g10.pilot train --pool ../s0-out/pilot-<TAG>/pool-train --out ../s0-out/pilot-<TAG>/train \
  --seeds 400-449 --workers W --hours 11
# 3. Hold-out pool, then the two arms
"$PY" -m evolved_rules.ops.s01 play --policy "f0=evolved_rules/final/gp8/challengers/cstar.txt" \
  --cities LosAngeles,Tokyo,DarEsSalaam,Beijing --seeds 80000-80074 --snap-minutes 15 --randomness keyed \
  --cap 3600 --order forward --workers W --out ../s0-out/pilot-<TAG>/pool-holdout --resume
"$PY" -m evolved_rules.g10.pilot holdout --pool ../s0-out/pilot-<TAG>/pool-holdout --train ../s0-out/pilot-<TAG>/train \
  --out ../s0-out/pilot-<TAG>/holdout --workers W
```

All steps run on ONE machine (the rig, a 32-thread Linux machine). Twins restore that machine's own snapshots, and the observation-digest
chain is platform-specific. Step 3's pool may run before step 2 finishes, on the same machine. The hold-out arms
need step 2's `final.json`. The machine's Python needs `cma` 4.5 (`pip install cma==4.5.0`). Before step 3, run
the seed-unused check (section "Seed-unused check" below) on that machine for 80000-80074; it must print nothing.

## Seed-unused check

Before the first game on a hold-out range, each machine searches its own game records for any game on those seeds.
The check must print nothing. For the range 80000-80074 the pattern was (adapt the seed regex to the range):

```bash
grep -rlE '"seed": ?800[0-6][0-9][,}]|"seed": ?8007[0-4][,}]' ../s0-out ../output ../*/output 2>/dev/null | head
```

## Machine change (2026-12-02 ~23:45, before any pilot game)

The rig is unavailable for now, so every step runs on the **M4** (the Apple M4 Mac mini, W=10) instead. The one-machine rule
is unchanged. The M4 was picked from the measured per-game wall times of the R4 validation pools (V1/V5/V7). The
M4 plays about 0.68x the rig's game rate, and the laptop about 0.26x.

- TAG `m4`: outputs under `../s0-out/pilot-m4/`, results pushed to gp10-pilot `analysis/gp10/data/pilot/m4/`.
- **Budget.** The stop is by generation count (`--gens 4 --hours 99`), not by hours. `--hours` is checked only
  between generations and restarts on every resume. Four generations is one fewer than the rig's expected ~5. At
  about 3 h a generation on the M4, step 2 ends ~Thu 14:00, and the hold-out arms ~Thu 15:30. Order: step 1, then
  step 3's pool, then step 2, then the hold-out arms.
- The seed-unused check for 80000-80074 is run on the M4 itself before step 3.
- The reading rule is unchanged.

## Second hold-out on the laptop (2026-12-03 00:04, before any of its games)

We added a replication hold-out on the idle laptop. PILOT.md asks that a pass be replicated before any
claim, and this runs that replication in parallel with the primary.

- **Seeds.** Fresh seeds 80075-80149 x 4 cities. The laptop's seed-unused check (this range) printed nothing
  before any game.
- **Machine.** The Windows laptop (W=10), from its own C\* pool with a minute-15 snapshot. The same two arms:
  - trained: the M4's final CMA **mean**, read from the M4's pushed `train/final.json`;
  - gp3.
  The gp3 arm plays tonight, and its score is not read until the trained arm is done. The trained arm plays after
  the M4 pushes `final.json` (~Thu 14:00). Run from a clean worktree at the tag
  g10-pilot-run.
- **Reading.** The primary result stays the M4's hold-out (80000-80074) under the rule above. This set is
  reported separately as the **replication**, with the same tests: trained vs C\* one-sided, then trained vs gp3 and
  gp3 vs C\*. A pass counts as replicated only if both sets pass the primary test. Pooled numbers may be shown as
  descriptive, but are not the test.
- Results go to gp10-pilot `analysis/gp10/data/pilot/lap/`.

## Stop after 3 generations (2026-12-03 10:35, after generation 1 was seen)

We moved the stop from 4 generations to **3**, for time. The M4 plays a generation in about 5.4 h, not the
planned 3 h, so 4 generations would put the hold-out results at about Fri 00:30, the night before the deadline.
With 3, training ends around Thu 17:00, and both hold-outs finish around Thu 19:00.

Disclosure: the change was made after generation 1's training-map line was seen (best +13.1, population average
+1.2, the same on the rig and the M4). The reason is time only. The hold-out arms, the trained z (CMA's final mean)
and the reading rule are unchanged. The M4 resumes its training with `--gens 3` (es.pkl and the twin cache
resume).

## Stop by deadline on the rig; the M4 stopped (2026-12-03 12:27)

We decided, in place of the 3-generation stop above:

- **Training run.** The rig's run is the only training run. It started 12-02 night from the same tag and seed, and
  its generation 1 is identical to the M4's (a4d96b3). The M4's run was stopped by our decision, after its
  generation 2; it is not a fallback.
- **Stop rule.** No new generation starts after **Thu 18:00 Beirut**. The generation running at 18:00 finishes,
  then final.json is written with CMA's mean after that generation. Expected about 8-9 generations at the rig's
  ~1.2 h per generation. The rig restarts `pilot train` with `--gens 30 --hours H`, where H = hours from that
  launch to 18:00 Beirut (the loop checks the time only before starting a generation).
- **Hold-out.** On the rig: its own C\* pool on 80000-80074, then the trained arm (final CMA mean) and gp3. This is
  the primary result, read under the rule above. The laptop's second hold-out (80075-80149) plays its trained arm
  from the rig's final.json and stays the replication.
- **Disclosure.** This is the second change to the stop rule, and both came after training-map lines were seen
  (generations 1-2: best +13.1/+14.3, population average +1.2/+3.2). The reason is to use the rig's speed up to a
  fixed deadline. The hold-out maps are untouched by training.

## Final: the rig's generation 4 (2026-12-03 16:33)

- **Stop.** The rig's training ended after generation 4 at 16:23, from its own launch settings (`--gens 4
  --hours 10`). The 18:00 rule above never reached it. We stopped the rig's generations there and accepted
  generation 4 as final. The trained arm is CMA's mean after generation 4: z = [-0.048, 0.342, 0.114, -0.009]
  (route, shop, doorstep, global), rig final.json sha256 3df481ee…bc4a6 (gp10-pilot 0a85840). The stop did not
  depend on the hold-out, which no one had seen.
- **Training log (selected training-map scores, not the effect).** Best and population average per generation:
  +13.1/+1.2, +12.9/+1.1, +13.8/+6.4, +13.0/+6.7. Sigma fell from 0.44 to 0.30.
- **Correction to the notes above.** The rig and the M4 runs were identical only through generation 1: the same 8
  candidates, and the same score on every map. From generation 2 on, CMA-ES drew different candidates on the two
  machines, though the games themselves replay identically. So the M4's generations 1-2 (8afd01b) are a separate,
  stopped run, not a copy of the rig's.
- **Hold-out.** On the rig, 80000-80074: the primary result. On the laptop, 80075-80149: the replication, which
  plays this final.json (the laptop checked it against the rig's last log line before playing). The reading rule
  is unchanged.

## The rig's hold-out is dropped; the laptop's set is the only hold-out (2026-12-03 19:02)

We dropped the rig's hold-out (80000-80074) completely. Its pool reached 62 of 300 games (checkpoint
7ab1727), and no hold-out arm result was produced or seen. This was decided before the laptop's result was read
(the laptop's trained arm was at 257 of 275).

- **The laptop's set (80075-80149) is read under the primary rule:** trained vs C\*, paired one-sided t,
  alpha 0.05; then trained vs gp3 and gp3 vs C\*.
- **No replication exists now.** Whatever its outcome, the pilot is reported as one exploratory hold-out. A pass
  would be "exploratory evidence, not replicated".
- **Integrity.** Twin rows that errored, after the script's retry, are excluded and reported. Two HostError rows
  (step timeouts while the laptop was overloaded) appeared at 137-138 of 275 in the trained arm.

## Result (2026-12-03 19:07): null

This is the laptop's hold-out, 80075-80149 × 4 cities, with 275 maps still running at minute 15. Both arms: 0
errors after the script's retry, 0 missing. The trained z is the rig's generation-4 CMA mean
[-0.048, 0.342, 0.114, -0.009] (final.json sha256 3df481ee…). Data: `analysis/gp10/data/pilot/lap/`.

| Comparison | Mean trips | SE | One-sided p |
|---|---|---|---|
| trained − C\* (primary) | −5.3 | 5.6 | 0.83 |
| gp3 − C\* | −7.2 | 12.9 | 0.71 |
| trained − gp3 | +1.8 | 13.4 | 0.45 |

**Reading (rule above):** the primary test fails. This budget found no late-game specialist: CMA's tuned group
weights do not beat C\*'s own priority tree from minute 15 on fresh maps, and the trained tree is not
distinguishable from gp-3's borrowed one. The training-map scores (+13 best, +6.7 population average at
generation 4) did not carry over. A single exploratory hold-out, no replication.
