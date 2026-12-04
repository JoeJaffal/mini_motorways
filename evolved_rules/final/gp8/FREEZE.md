# gp-8 / cma-8 freeze (plan §5), 2026-11-25, before any validation or test game of C\*

cma-8 ended with status **budget** at 20:37:15 ("stop time 2026-11-25T21:00:00+02:00 reached") after 100
generations (0-99), ledger 29,992 games. It stopped before 21:00 because a 101st generation could not finish in
time. About 4 h of run time was lost to the M4 reboot on 2026-11-23 (plan §6).

**C\* = cma-8's final in-bounds mean** (after the tell of gen 99), by rule. There is one challenger, so validation
does not pick anything.

**Frozen commit: `29b78daf` (tag `cma8-launch`, gp8-v1)**, worktree `../mm-cma8` (clean), its own simulator build
(`2026-11-21.f35-keyed`; every call passes `--randomness keyed`). cma-8, the tracker
and both baseline halves were played by this commit (the laptop half's `config.commit` is 29b78daf; the M1 half's
is checked when its branch is fetched).

| Policy | File | Canonical text hash | Origin |
|---|---|---|---|
| C\* | `challengers/cstar.txt` | `ca8dbf764e44edab` | `final_mean.txt` after gen 99; equals gen 99's `final_mean_hash` |
| C\* tools off | `challengers/cstar_tools_off.txt` | `5d63e883708f4e6b` | C\*'s x decoded with lights and roundabouts off |

Checks:
- `final_mean.txt` hash = gen 99 `final_mean_hash`; decoding `final_mean.json` x under the run's space gives the
  same text; x is in bounds.
- Tools off is the same construction as gate G1: the same x under a space with `lights=False, roundabouts=False`
  (flags line `lights=0 roundabouts=0`, no place tree). Applied to x0 it gives gp7_final.txt (B7) exactly. The
  upgrade tree (including the light and roundabout offer weights) is unchanged; only placement is removed.
- Pipeline: the mean after 95 generations (`d86c9a60e64c6055`, tracker `g095.txt`) played through `evaluate` from
  this worktree on its gen-95 trend-monitor map (LA 675, keyed, cap 3600) gives 1243 trips, the same as the
  training record.

Run records copied to `runs/cma-8/`: config.json, final_mean.json, generations.jsonl, status.json.

Plays (plan §5), all `evaluate` from `../mm-cma8`, keyed, cap 3600, no `--verify` (as the baselines), 50-seed runs
named `c8-<city>-<label>-<start>`:
- C\* on validation 9500-9549 and test 9600-9799, all four cities (1,000 games).
- C\* tools off on validation 9500-9549, all four cities (200 games).
The test numbers are looked at once, after the analysis script is committed and both baseline halves are fetched
and checked.

## Appendix: evaluation rule (gp-8 plan section 5, lifted verbatim 2026-12-04)

Source: `evolved_rules/plans/2026-11-21-gp8-plan.md`, section 5 "Evaluation (fixed now, before any training
game)". First committed in c401cb4c (2026-11-21 15:32 +02:00), before cma-8 started (2026-11-21 20:48); the
section's text did not change in any later commit of that file (last: dee151f2).

> - Seed blocks, per city (all four cities): validation 9500-9549 (200 maps), test 9600-9799 (800 maps).
>   Smoke and calibration use 9000-9019 and 9900-9999, never validation or test.
> - Pre-played on f35-keyed before freeze: B7 and L on validation and test (2,000 games), split across machines.
> - Freeze at stop: C\* = cma-8's final in-bounds mean. There is one challenger, so validation does not pick.
> - **Headline:** C\* - B7 on the 800 test maps pooled, one-sided paired t, alpha 0.05, looked at once.
> - **Secondaries** (Holm): C\* - B7 per city on test (4, two-sided); tools ablation, C\* - (C\* with lights and
>   roundabouts off) on validation (two-sided). One training arm (decided 2026-11-21): the ablation answers "do the
>   tools help this policy", not "did training with tools help".
> - Reported with each: mean, median, best, worst; lights and roundabouts per game; mean car wait; rejected actions.

Disclosure from the same plan's log (2026-11-22): one baseline machine's completion report included B7 and L trip
means on the LosAngeles and Beijing test maps before the headline. Baseline means are not a selection input (C\* is
fixed by rule at the stop), so nothing depended on them.

## Appendix: scope, London (lifted 2026-12-04)

The four training cities are Los Angeles, Beijing, Tokyo and Dar es Salaam (all four, none held out). London was
left out before launch because its smoke game failed. From the gp-8 draft log (commit 108f79c5, 2026-11-21 00:05),
city smoke with gp-7 final (B7) on simulator f35 stream, verified: "Beijing 577 trips, Tokyo 931, Dar es Salaam
1081: they run. **London fails**: 6 trips and 38 rejected actions, game over at 184 s. Most likely its trains and
stations, which the planner has never handled." London was never re-tested, so no gp-8 result covers it. The
test maps are unseen scenario seeds on the four training cities, not unseen cities.
