# Evolved Rules: experiment log

Newest entry at the bottom. Each entry covers what was tried, the results and the verdict. Scores are mean trips on Los Angeles (OriginalReference), with a 3600 s cap.

**Design notes cited below.** `PLAN.md` and the files under `plans/` were the design and planning notes for each run. They were removed from the main branch on 2026-12-04 and stay in the repository history (`git log --all -- evolved_rules/plans/<file>` finds each one; `PLAN.md` was last changed at `bfd19fdb`). The frozen values they fixed are in `final/` (`final/README.md`, `final/gp7/PREREGISTRATION.md`, `final/gp7/FREEZE.md`, `final/gp8/FREEZE.md`, `g10/PILOT.md`).

**Best and average.** Every evolution table gives both:
- **Best:** a rule set's average trips over the 50 validation maps (1500–1549). This is the score of the top validated rule sets.
- **Average:** the average trips of every rule set in that generation, on that generation's round-1 training maps. The maps change every generation, so this number swings with how hard they are.

## Baselines

| Rule | Validation 1500–1549 (n = 50) | Dev 2000–2019 (n = 20) |
|---|---|---|
| Do nothing | – | 0 |
| Hand rule (Phase 1) | 153.1 (median 133, 56–423) | 152.1 |
| Separated preference | 187.5 (median 177, 73–369) | 251.4 |

## 2026-10-30: Phase 1, skeleton and hand rule (252c01b)

The hand rule scores 152.1 on 2000–2019 (the bar was 140). All 21/21 replays verify. Details are in `PLAN.md` section 7 (repository history).

## 2026-11-02: gp-1, first GP run (10892d5, resumed on 38f0071)

**Setup:**
- Population of 64 individuals, each with 3 trees (Priority, Hold, Upgrade).
- Racing: every individual plays 4 seeds and the top 16 play 8 more.
- One individual is validated on 1500–1549 per generation.
- Stop rule: 20 generations without a gain of at least 2%.

| Gen | Best validated (50 maps) | Best so far | No-gain count | Average, all 64 rule sets (4 training maps) |
|---|---|---|---|---|
| 0 | 222.0 (new) | 222.0 | 0 | 93.9 |
| 1 | 222.0 (same) | 222.0 | 1 | 190.3 |
| 2 | 222.0 (smaller twin) | 222.0 | 2 | 219.4 |
| 3 | 222.0 (same) | 222.0 | 3 | 304.9 |
| 4 | 221.5 | 222.0 | 4 | 199.4 |
| 5 | 212.1 | 222.0 | 5 | 256.4 |

**Best:** 222.0 trips on validation, which is +34.5 over the separated preference and +68.9 over the hand rule. About 3 trips per road tile.

**Status:** paused after generation 5, at the generation-6 checkpoint. The laptop hard-reset twice while the lid was closed under full load (08:39 and 10:04).

**Findings:**
- **Selection is mostly luck.** One rule's trips vary by SD ≈ 91 from seed to seed, so a 4-seed mean is only good to about ±45 and a 12-seed mean to about ±26. Among the top 16, the rank correlation between the 4-seed and 8-seed scores was between −0.67 and 0.34.
- **The top of the population collapsed.** In generations 2–3, all of the top 16 played identical games.
- **Some inputs are dead.** `pending_refunds` is always 0 because nothing is ever removed. The best rule's Upgrade tree reads it, so it always takes offer 0.
- **Why games end** (`autopsy.py`, best rule on 1500–1549; it reproduces the run's 222.0 exactly):
  - Causes: car shortage 34, slow arrival 11, gridlock 4 (at least 80% of the colour's driving cars nearly stopped), unreachable cars 1.
  - At failure, the failing colour had about 10 houses, all reaching the shop, and about 20 cars. Of those cars, 20 were busy and 0.5 at home.
  - Half of the colour's driving cars, and 41% of all driving cars, were nearly stopped. Parked cars are excluded from these shares.
  - About 44 road tiles were still unused.
  - So the limit is congestion, not tiles or connectivity. The planner has no move that spends tiles to relieve traffic: no bypasses or parallel roads, and it never places traffic lights or roundabouts.

**Verdict:** the run has not converged in any useful sense. The search needs fixing before it runs further.

**Next:** gp-2, which fixes the search (below). After that, add moves that relieve congestion.

## 2026-11-02: gp-2, fixed search

**Changes from gp-1:**
- **Racing:** every individual plays 8 seeds, and the top 16 play 24 more (32 in total).
- **Validation:** the racing top 3 are validated each generation.
- **Behavioural de-duplication:** individuals with identical games count once. Each duplicate frees a slot, and up to 8 per generation go to fresh random immigrants. There are no exact copies.
- **Stop rule:** a gain must also pass a one-sided paired t-test against the anchor on the 50 validation seeds, at α = 0.005. Without this, luck would reset the counter in most generations.
- **Inputs:** `pending_refunds` and `type_5` are dropped. Older texts that read them still load, with each read as the constant 0.0, its only value.

**Notes from the review:**
- **The stop rule is strict.** For two unrelated rules, the paired SD is about 100, so a gain needs about 38 trips to count. For close relatives (SD about 19) it needs about 7. Gains measured from the anchor still accumulate.
- **The final model is the best of many noisy validation means.** Report it on held-out seeds: 2000–2019 for development, 7000–7099 for the final test.

**Smoke test** (`gp2-smoke`: population 12, 4+4 seeds, 10 validation seeds): it ran on real games. Generation 0 had 9 behaviours among 12 texts and 3 immigrants. In generation 1, candidates at +10.6 and +11.2 trips were correctly not counted (t 0.73 and 0.61, critical value 3.25).

**Results:** the full run `gp-2` (7baf6ba) started 2026-11-02 12:46 and was **paused on 2026-11-03 at 08:50 after 16 generations (0–15), not converged**. It was paused to run gp-3. Its checkpoint is at generation 16 (format 2); resume it with `--resume` using the code of commit 7baf6ba.

| Gen | Best validated, top 3 (50 maps) | Best so far | Best paired t (needs 2.68) | No-gain count | Average, all 64 rule sets (8 training maps) | Behaviours / 64 | Time |
|---|---|---|---|---|---|---|---|
| 0 | 174.9, 191.4, 196.8 | 196.8 | – | 0 | 101.3 | 46 | 14 min |
| 1 | 206.6, 206.5, 197.7 | 206.6 | 0.93 | 1 | 170.7 | 44 | 23 min |
| 2 | 219.0, 203.5, 194.5 | 219.0 | 1.35 | 2 | 165.8 | 41 | 18 min |
| 3 | 197.3, 187.9, 197.7 | 219.0 | 0.46 | 3 | 174.5 | 47 | 32 min |
| 4 | 208.1, 218.5, 192.5 | 219.0 | 1.30 | 4 | 188.9 | 52 | 30 min |
| 5 | 206.4, 224.3, 226.5 | 226.5 | 1.80 | 5 | 184.6 | 46 | 20 min |
| 6 | 202.8, 224.3, 203.1 | 226.5 | 1.68 | 6 | 201.6 | 51 | 19 min |
| 7 | 225.6, 236.7, 211.9 | **236.7** | 2.44 | 7 | 176.0 | 50 | 115 min (about 80 of it asleep) |
| 8 | 236.7 (cached), 207.3, 211.1 | 236.7 | 2.44 | 8 | 172.2 | 54 | 95 min (about 74 of it asleep) |
| 9 | 236.7 (cached), 192.9, 193.0 | 236.7 | 2.44 | 9 | 178.1 | 49 | 46 min |
| 10 | 204.6, 195.6, 218.5 | 236.7 | 1.30 | 10 | 176.6 | 51 | 49 min |
| 11 | 221.0, **242.8**, 233.4 | **242.8** | **2.79** (counted) | 0 | 168.5 | 50 | 52 min |
| 12 | 230.9, 233.5, 204.6 (cached) | 242.8 | −0.62 | 1 | 179.6 | 53 | 53 min |
| 13 | 239.5, 221.5, 213.4 | 242.8 | −0.24 | 2 | 185.8 | 50 | 70 min |
| 14 | 228.0, **245.1**, 214.7 | **245.1** | 0.18 | 3 | 169.5 | 54 | 58 min |
| 15 | 235.4, 206.9, 225.9 | 245.1 | −0.59 | 4 | 174.8 | 51 | 495 min (about 7 h asleep, unplugged) |

**At the pause:**
- The final model is 245.1 trips on validation (generation 14, 62 nodes). It is the best of 43 noisy validation means, so its true level is probably a little lower; held-out seeds will tell.
- The anchor is 242.8 (generation 11), and the no-gain count was 4 of 20.
- That is +57.6 over the separated preference and +92.0 over the hand rule on 1500–1549.
- It has not been tested on held-out seeds yet (2000–2019 dev, 7000–7099 test).

## 2026-11-03: gp-3 hand tests, traffic moves (road only)

Plan: `plans/2026-11-03-gp3-traffic.md`. There are no traffic lights, roundabouts or motorways (team decision).

**Diagnosis** (gp-2's best rule, 20 lost games on 1500–1519, `autopsy.py`):
- About 70% of stuck cars wait at junctions and about 27% at a shop's single car-park gate.
- About 6 of the failing colour's 11 stuck cars are within 3 tiles of the failing shop.
- About 40% of road cells are junctions, and the failing shop's doorstep has 3.5 links on average.

**New moves:**
- **Clean routes** avoid junction links near doorsteps.
- **Removal** of a tile that feeds a crowded doorstep, offered only when every connection is kept.
- **Traffic inputs.**

Each move is opt-in, and older rules play exactly as before.

**Hand rules on 1500–1519 (n = 20):**

| Rule | Trips | Notes |
|---|---|---|
| gp-2 best | 213.4 | identical to gp-2's own record of these games |
| gp-2 best + clean routes offered | 210.0 | its priority tree does not know `is_clean` |
| separated + coverage (old moves) | 167.7 | 42 tiles left at the end |
| CleanHand (always a clean route first) | 139.4 | Doorstep links fell from 3.5 to 2.2, junctions near the failing shop roughly halved, and stuck cars near shops fell from 4.3 to 1.1. But it used about 20 tiles more and ran out of tiles in 3 games. Better on 6 of 20 seeds, sometimes by a lot (e.g. 249 vs 166, 161 vs 92). |
| separated + coverage + removal (`seprm`) | 161.9 | About 0.6 removals per game. Equal on 12 seeds, better on 3, worse on 5. |

**Verdict:** neither move helps as a fixed rule. Clean routes help on some maps and hurt on others, and which maps those are is exactly what evolution can learn from the traffic inputs. Next: gp-3, an evolution run with 4-tree individuals, seeded with gp-2's best rule.

**Observations:**
- **The best validated score rose steadily.** It went from 196.8 to 236.7 in 7 generations, above gp-1's 222 and 49 above the separated preference.
- **No gain has passed the paired test yet.** The anchor is still generation 0's 196.8. The closest was generation 7's +40 trips, at t 2.44 against the 2.68 needed.
- **The population keeps improving.** The round-1 average rose from 101 to about 180–200.
- **Plateau forming (generations 8–10).** The generation-7 record holder (236.7) topped the racing in generations 8 and 9, and no new candidate came close to it. The round-1 average has stayed at about 172–200 since generation 4. This fits the gp-1 autopsy: with the current moves, congestion caps the score.
- **Generations are slower now, about 45–50 min.** Better rules survive longer, and long games cost more to simulate.
- **The plateau was not convergence.** Generation 11 found 242.8 trips: +46.1 over the anchor, paired t 2.79 against the 2.68 needed. This is the run's first counted improvement. The anchor moved to 242.8 and the no-gain count went back to 0, so at least 20 more generations are needed before the run can converge. The best rule built 3.17 trips per road tile, the most efficient so far.
- **The sleep fix works.** The lid was closed twice (15:23–16:43 and 17:18–18:32). Both times the run logged `suspend detected` and kept going: no game was killed and nothing crashed.


## 2026-11-03: gp-3, traffic moves under evolution (cd43b45)

**Setup:** as gp-2, plus 4-tree individuals (remove tree, clean routes, removals, traffic inputs).

**Seeds:** the hand rule, the separated rule, the clean rule, gp-2's best (245.1), and from gp-3.2 a never-clean copy of gp-2's best.

**gp-3.1 (attempt 1, stopped after generation 0):**

| | Best validated (50 maps) | Average, all 64 rule sets (8 training maps) |
|---|---|---|
| Generation 0 | 228.1 (the gp-2 seed) | 83.1 |

- With clean routes offered, gp-2's best scored 228.1 against its own 245.1 on the same 50 maps. It was better on 16, worse on 24 and equal on 10. Its trees do not know `is_clean`, so they sometimes pick a clean route by chance.
- That handicaps gp-3 from the start, so gp-3.1 was stopped and kept as `evolve/gp-3.1`.

**gp-3.2** (attempt 2, folder `evolve/gp-3.2`, started 2026-11-03 10:21):
- **The added seed** is a never-clean copy of gp-2's best. Its priority tree is the same function written without the root `neg` and the double `neg`s (both exact in IEEE arithmetic), minus 1000 × is_clean. All trees stay within depth 6.
- **It plays gp-2's games exactly.** On seeds 1500, 1503, 1511, 1525, 1531 and 1540 it matched every recorded (trips, seconds), including a 606-trip game.
- So gp-3.2 starts from gp-2's real level, and any gain over it comes from the traffic moves.

**Expectations (2026-11-03, before results):**
- gp-2's gains slowed from about +6 per generation (generations 0–7) to about +1 (generations 7–14), and its average stayed at about 170–185 from generation 4 on. More gp-2 generations would add only a few trips.
- gp-3.2 can do more only if evolution learns when to take a clean route. In the hand tests clean routes won on about 1 map in 3, sometimes by 60–80 trips, and lost on the rest.
- Guess: gp-3.2 ends between gp-2's level and 20–40 trips above it, with the first gains around generations 5–15 if they come.

**What to watch:**
- a counted improvement, meaning a paired t above the critical value against the anchor;
- the average of all 64 rule sets rising above gp-2's 170–185;
- the best trees reading `is_clean`, the traffic inputs, or a remove tree that is not constant.

If nothing counts by about generation 15, the moves themselves are not enough. The next change would then be something other than more generations: more seeds per evaluation (less noise), or new move types.

| Gen | Best validated, top 3 (50 maps) | Best so far | Best paired t | No-gain count | Average, all 64 rule sets (8 training maps) | Behaviours / 64 | Time |
|---|---|---|---|---|---|---|---|
| 0 | 228.1, 245.1, 191.5 | 245.1 | – | 0 | 91.8 | 48 | 51 min |
| 1 | 230.9, 228.1, 245.1 | 245.1 | −1.28 | 1 | 180.1 | 46 | 14 min (resumed after a battery stop; 655 games cached) |
| 2 | 244.2, 244.8, 245.0 | 245.1 | −0.01 | 2 | 201.7 | 52 | 74 min |
| 3 | 228.1, 244.2, 243.3 | 245.1 | −0.25 | 3 | 181.7 | 46 | 53 min |
| 4 | 231.1, 226.2, 227.1 | 245.1 | −1.25 | 4 | 180.1 | 47 | 62 min |
| 5 | 229.2, 228.7, 237.7 | 245.1 | −0.45 | 5 | 206.5 | 45 | 10 min (resumed after the pause; most games cached) |
| 6 | 227.4, 220.2, 229.2 | 245.1 | −1.03 | 6 | 172.8 | 44 | 57 min |
| 7 | 221.1, 220.2, 218.6 | 245.1 | −1.49 | 7 | 197.7 | 44 | 64 min |

**Paused** on 2026-11-03 at 16:10, during generation 5, and resumed at 20:14. The run folder and logs were renamed from `gp-3` to `gp-3.2` at that pause; the run does not record its folder name.

**Stopped** on 2026-11-03 at 22:31, during generation 8 (no-gain count 7/20), and replaced by gp-3.3. The checkpoint is at generation 8; `--run gp-3.2 --resume` continues it with the gp-3.3 code (the hall of fame is off for it, so it plays exactly as before).

**Why it was stopped: the search drifted.**
- Validated scores fell from about 244 (generation 2) to about 220 (generation 7). The best stayed 245.1 only because the run keeps its validated best.
- gp-2's rule left the elites after generation 1. In generation 2 it scored 289 on that generation's 8 first-round maps, missed the racing top 16, and so never played the other 24 maps. It was not in the elites again.
- Its replacements take clean routes freely and swing from map to map. The best of 16 on 32 maps scored 250–303 there but validated 218–237. Picking the top of noisy scores rewarded luck, not skill.
- Expected outcome if left running: stop as converged around generation 21 at 245.1, adding nothing over gp-2.

## 2026-11-03: gp-3.3, a hall of fame against selection noise

**Changes** (plans/2026-11-03-gp33-hall-of-fame.md, `--hof 8 --reference gp2-best-noclean.txt`):
- **Scores relative to a reference.** gp-2's rule (its never-clean copy) plays every generation's 32 training maps. A rule's score on a map is its trips minus the reference's trips there, so scores from different generations can be pooled.
- **Hall of fame (8 rules).** Members are re-tested on every generation's 32 maps and keep all their per-map differences. They are ranked by mean difference minus one standard error, so a rule that swings needs a bigger lead.
- **Fair entry and exit.**
  - A newcomer from the racing top is scored on the 24 maps it was not picked on.
  - Rules that play identical games count once, the member first.
  - A rule that leaves the hall keeps its record for if it comes back.
- **Probation.** Elites and validation take members that have already been re-tested at least once. The validation maps still never feed selection.
- **Seeds.** gp-2's rule and gp-3.2's five best validated variants (245.0, 244.8, 244.2, 243.3, 237.7). Choosing them by validation is a mild use of the validation maps; final scores come from held-out maps.
- Everything else as gp-3.2: 4-tree rules, 64 rule sets, 8 + 24 training maps, the same stop rule on 1500–1549.

**What to watch:** whether gp-2's rule stays in the hall and among the elites; whether validated scores stop drifting down; a counted improvement over 245.1.

**Results** (`evolve/gp-3.3`, started 2026-11-03 23:07). "Hall top" is the hall's best rule: its mean lead over gp-2's rule on the training maps it has played, and the lower bound the hall ranks by.

| Gen | Best validated, top 3 (50 maps) | Best so far | No-gain count | Average, all 64 rule sets (8 training maps) | Hall top: lead / bound (maps) | gp-2's rule: hall place, elite | Time |
|---|---|---|---|---|---|---|---|
| 0 | 237.7, 244.8, 245.1 | 245.1 | 0 | 88.2 | +51.0 / +29.1 (32), the 237.7 seed | 4th, yes | 47 min |
| 1 | 245.1, 244.8, 237.7 (all re-used) | 245.1 | 1 | 188.2 | gp-2's rule itself, 0 / 0 (63); the 237.7 seed fell to +14.7 / −2.0 (63) | 1st, yes | 65 min |
| 2 | 245.1, 244.2, 244.8 | 245.1 | 2 | 165.8 | gp-2's rule itself, 0 / 0 (92); best newcomers +10 / −8 (24–48, on probation) | 1st, yes | 55 min |
| 3 | 231.2, 245.1 (only 2 re-tested members) | 245.1 | 3 | 178.6 | newcomer +29.5 / +14.3 (24), on probation; 7 rules above gp-2's rule. The one re-tested climber, +21.0 / +7.8 (54), validated 231.2 | 8th, yes | 40 min |
| 4 | 245.1, 231.2, 232.1 | 245.1 | 4 | 176.5 | gp-2's rule itself, 0 / 0 (146). The generation-3 challengers fell to +0 to +8 when re-tested; the top four left the hall | 1st, yes | 45 min |
| 5 | 231.6, 231.2, 245.1 | 245.1 | 5 | 195.3 | newcomer +29.5 / +9.3 (24), on probation. Two re-tested members are now ahead of gp-2's rule: +13.3 / +1.6 (103 maps, 25 nodes) and +7.9 / +1.9 (79); both validated about 231 | 5th, yes | 48 min |
| 6 | 235.4, 240.5, 243.0 | 245.1 | 6 | 165.2 | small rules (24–35 nodes) fill the hall. Re-tested ones lead by +30 / +14 to +17 (56 maps); the 25-node one by +15.4 / +5.9 (132) | out, no | 48 min (slower: a check shared the CPU) |
| 7 | 240.5, 235.4, 228.3 | 245.1 | 7 | 200.9 | small rules hold: +30.2 / +18.1 (85 maps); 7 of 8 re-tested, all leading by +16 to +30 | out, no | 42 min |
| 8 | 240.5, 235.4, 236.1 | 245.1 | 8 | 217.8 | +25.4 / +14.6 (113 maps); all 8 lead by +13 to +25 (84–186 maps) | out, no | 44 min |
| 9 | 240.5, 235.4, 236.1 (all re-used) | 245.1 | 9 | 174.1 | newcomer +43.0 / +18.8 (24), on probation; re-tested leaders +21 / +11 (140 maps) | out, no | 35 min |
| 10 | 230.2, 240.5, 238.0 | 245.1 | 10 | 196.3 | generation 9's newcomer held: +38.1 / +24.4 (56 maps), yet 230.2 on 1500–1549; +25 / +16 (169–171 maps) behind it | out, no | 43 min |
| 11 | 230.2, 240.5, 238.0 (all re-used) | 245.1 | 11 | 185.7 | +39.5 / +28.3 (88 maps); +24 / +16 (196–200 maps) behind it | out, no | 36 min |

**Check on 100 never-used maps (3000–3099, after generation 5).** Every challenger that led gp-2's rule on training maps scored about 13 trips below it on 1500–1549. So gp-2's rule and the three leading hall members played 100 maps that no run had used:

| Rule | 1500–1549 (validation) | 3000–3099 (fresh) | vs gp-2's rule on fresh maps | Training lead in the hall |
|---|---|---|---|---|
| gp-2's rule (62 nodes) | 245.1 | 240.2 | – | – |
| `f9390485` (25 nodes) | 231.2 | **254.6** | **+14.4** (t 1.39; better on 52, worse on 42) | +15.4 (132 maps) |
| `48ee52f2` (70 nodes) | 231.2 | 251.7 | +11.5 (t 1.12) | +7.8 (80) |
| `12c41676` (61 nodes) | 231.6 | 238.7 | −1.6 (t −0.43) | +7.9 (79) |

- **The fresh maps agree with the training maps, not with validation.** The 25-node rule is about +14 to +15 ahead of gp-2's rule on both (232 maps together), but 14 behind on 1500–1549.
- **gp-2's rule is flattered by 1500–1549.** It was chosen as the best of about 43 rule sets on exactly those 50 maps, and it scores 5 trips lower on fresh ones. The stop rule measures every gp-3 challenger against that inflated 245.1.
- **The evidence for +14 is moderate,** not certain: about t 2 when training and fresh maps are pooled. With per-map swings of about ±100 trips, 50 maps can only confirm gains of about 38 trips for rules this different.

**Paused** on 2026-11-04 at 08:30, during generation 12 (no-gain count 11/20), by the team's decision. The checkpoint is at generation 12; `--run gp-3.3 --resume` continues it.

**Where it stands at the pause:**
- **The best rule found is not gp-2's.** The hall's leader (`1737ea1b`, 28 nodes) leads gp-2's rule by **+39.5 trips over 88 training maps** (lower bound +28.3), and two others by about +24 over about 200 maps each. On 1500–1549 they score 230–240, the bias shown by the check above.
- **The stop rule cannot see this progress.** It still anchors to gp-2's 245.1 on 1500–1549, so left alone the run would stop as converged at generation 20 with gp-2's rule as its final model.
- **Proposed next step (not yet approved):** resume with the validation switched to 200 never-used maps (4000–4199) at sig_alpha 0.01. The `--revalidate` option is committed on branch `revalidate-prep` (97859ba), not merged.

**Outcome of the pause:** gp-3.3 was not resumed, and the `--revalidate` option was not used. Instead the final rule was picked once on 200 unused maps (entry below).

## 2026-11-06 to 2026-11-07: final rules, test set and PPO head-to-head

Summary and every table: `final/README.md`.

- **Final GP rule** `209634e8` (24 nodes, from gp-3.3's hall), chosen on 4000–4199: 257.2, against 238.5 for gp-2's rule. **Final CMA-ES weights** `fa7648c7` (run `cma-1`, converged after 30 generations, best 231.8 on validation, average of its 16 candidates 238.5 in generation 29), chosen the same way: 249.2.
- **Test, 7000–7099, run once, 400/400 replays verified:** GP 245.9, CMA-ES 250.6, separated 216.3, hand 170.8. GP − hand +75.1 (+54.8, +95.5); GP − separated +29.6 (+9.9, +49.5); GP − CMA-ES −4.7 (−22.9, +13.1), a tie. The success criterion is met for the hand rule only.
- **PPO head-to-head, 9000–9099:** GP 245.3, PPO sampled 200.7, PPO deterministic 193.4. GP − PPO deterministic +51.9 (+31.7, +73.3); GP − PPO sampled +44.6 (+24.9, +64.1).
- **Autopsy, 3000–3019:** mean 255.8. Car shortage 13, slow arrival 5, unreachable cars 2; 22.8 tiles left; a third of the failing colour's cars stuck; the remove tree never fires.
- **Not done:** run-to-run variance and other cities. Each method was run once.

## 2026-11-07: gp-4 step 1, lights and roundabouts (hand tests)

Plan: `plans/2026-11-07-gp4-lights-roundabouts.md`. Code at `fd6bb56` (branch `gp4`). The planner can now place traffic lights and roundabouts. Nothing is evolved here, so the tables give means and medians, not best and average. The step-2 decision (evolve with these moves or not) is the team's.

**Setup:**
- **Maps:** LA 3100–3199 (100 dev maps), 3600 s cap, every replay recorded and verified: **900/900**.
- **Run:** `evaluate --policy <spec> --seeds 3100-3199 --verify`, one policy after the other, `--workers 6`. A first try at 10 workers crashed in its first run (`separated`) with `Failed to create CoreCLR, HRESULT 0x800705AA` (the host could not start; the machine had about 1 GB of free memory). Its partial folder is kept as `h4-separated.crashed1`. The rerun at 6 workers finished all 9 runs and both autopsies with no crash and no 4-worker retry. Games are deterministic per (policy, seed), so the worker count changes only the time.
- **Package upgrade rule:** take an offer for an enabled tool (traffic lights or roundabout) before anything else, and otherwise the offer with the most roads (the hand rule's upgrade). With no tool enabled it is just "most roads".
- **Placement rule (all policies that place):** a spot scores the number of cars stopped within 2 tiles of it. One tool is placed per decision, only when the best score is above 0 and the tool is in stock. Lights go on live junctions (link degree 3 or more). A roundabout that would merge networks serving different colours is skipped. Every decision looks for a spot. A placing policy also makes a decision when a tool is in stock and some car has waited 3 s, at most once per 5 s. Placed tools are never removed.

| Policy | What it is |
|---|---|
| `separated` | The Phase 1 separated preference. Baseline for the three hand rules. |
| `light`, `round`, `lightround` | Separated routes, hold and remove, plus the package upgrade rule, plus placement of lights, roundabouts, or both. |
| `tree:F` (`gp`) | The final GP rule (`209634e8`, `final/gp3_final.txt`), unchanged, with its own evolved upgrade tree. |
| `gppkg:F` | The GP rule's priority, hold and remove trees; its upgrade tree replaced by the package rule; no placement. Baseline for the three GP variants. |
| `gplight:F`, `gpround:F`, `gplightround:F` | `gppkg` plus placement of lights, roundabouts, or both. |

**Results** (100 maps each). Placements are counted from the accepted `build` actions with tool TrafficLight or Roundabout in each game's recording. This equals the count of those commands in `games.jsonl`, so no placement was rejected (2,284 placed in all; the only rejected commands in 900 games were 11 `draw`s). "Mean car wait" is, per game, the mean over all vehicles and all command steps of the host's per-car stopped time (cars that are moving count as 0), from `games.jsonl`; the table averages it over games.

| Policy | Mean | Median | Lights / game | Roundabouts / game | Games with a placement | Game length (s) | Mean car wait (s) | Verified |
|---|---|---|---|---|---|---|---|---|
| `separated` | 209.5 | 191.0 | 0 | 0 | 0 | 713 | 0.59 | 100/100 |
| `light` | 213.4 | 199.0 | 4.09 | 0 | 93 | 720 | 1.39 | 100/100 |
| `round` | 207.7 | 204.5 | 0 | 2.06 | 95 | 711 | 1.86 | 100/100 |
| `lightround` | 201.7 | 197.0 | 3.24 | 1.69 | 100 | 703 | 2.08 | 100/100 |
| `gp` | 250.3 | 253.0 | 0 | 0 | 0 | 778 | 0.65 | 100/100 |
| `gppkg` | 250.0 | 254.0 | 0 | 0 | 0 | 779 | 0.72 | 100/100 |
| `gplight` | 254.0 | 256.5 | 4.42 | 0 | 89 | 784 | 0.92 | 100/100 |
| `gpround` | 221.8 | 209.5 | 0 | 1.93 | 93 | 731 | 1.61 | 100/100 |
| `gplightround` | 237.2 | 233.0 | 3.56 | 1.85 | 100 | 759 | 1.81 | 100/100 |

**Paired comparisons** (per-map difference, A − B, 100 maps paired by scenario seed; descriptive, these are dev maps). Bootstrap CI: `scipy.stats.bootstrap` (BCa, 10,000 resamples, `random_state` 0), the same call that reproduces `final/test_7000-7099.json`. Wilcoxon is two-sided.

| A − B | Mean diff | 95% bootstrap CI | paired-t CI | Wilcoxon p | better / worse / equal |
|---|---|---|---|---|---|
| `light` − `separated` | +3.9 | [−14.0, +20.9] | [−13.8, +21.6] | 0.22 | 55 / 35 / 10 |
| `round` − `separated` | −1.9 | [−21.1, +17.3] | [−21.6, +17.9] | 0.79 | 45 / 47 / 8 |
| `lightround` − `separated` | −7.8 | [−29.3, +12.8] | [−29.0, +13.3] | 0.74 | 52 / 47 / 1 |
| `gplight` − `gppkg` | +4.0 | [−13.0, +21.4] | [−13.5, +21.5] | 0.53 | 45 / 40 / 15 |
| `gpround` − `gppkg` | −28.2 | [−48.3, −8.4] | [−48.3, −8.2] | 0.009 | 36 / 54 / 10 |
| `gplightround` − `gppkg` | −12.8 | [−33.0, +7.1] | [−33.2, +7.5] | 0.29 | 45 / 54 / 1 |
| `gppkg` − `gp` (the package rule alone) | −0.3 | [−10.0, +8.3] | [−9.5, +9.0] | 0.73 | 29 / 32 / 39 |

- **Spread.** The SD of the per-map differences is 88–107 trips for the placement comparisons (46.6 for `gppkg` − `gp`), so each 100-map interval is about ±17–21 wide. Differences of +4 are not resolved either way.
- **Lights.** +3.9 on the hand rule and +4.0 on the GP rule. `gplight` has the highest mean, 254.0, against 250.3 for `gp` (+3.7; not one of the planned comparisons, so no interval).
- **Roundabouts.** −1.9 on the hand rule and −28.2 on the GP rule, the one interval that excludes 0. Median difference −5.5 (worse on 54 maps, better on 36). `gpround` games are shorter: 731 s against 779 s for `gppkg`. For `round` against `separated` the lengths are 711 s and 713 s.
- **Both tools.** −7.8 on the hand rule and −12.8 on the GP rule.
- **Car wait.** Paired difference in each game's mean car wait, same bootstrap. Roundabouts raise it: `round` − `separated` +1.28 s [+0.90, +1.74] (0.59 to 1.86 s) and `gpround` − `gppkg` +0.89 s [+0.45, +1.46] (0.72 to 1.61 s). So do both tools: `lightround` − `separated` +1.50 s [+1.10, +2.01] and `gplightround` − `gppkg` +1.09 s [+0.62, +1.66]. Lights alone: `light` − `separated` +0.80 s [+0.49, +1.24], and `gplight` − `gppkg` +0.21 s [−0.04, +0.49], which includes 0.
- **Package rule alone.** Swapping the GP rule's upgrade tree for "most roads" changes the mean by −0.3. The two rules score the same trips on 39 of 100 maps (correlation of per-map trips 0.88), and play games identical in trips, seconds, commands and action counts on 33.
- **Placements are not rare.** Every both-tool game placed something (100/100). The both-tool rules place 4.9 and 5.4 tools per game (3.24 + 1.69 and 3.56 + 1.85).

**Autopsy** (`lightround` and `gplightround` on LA 3100–3119, 20 games each, `autopsy.py`; outputs `autopsy/an-h4-lightround` and `autopsy/an-h4-gplightround`). Each row's trips equal the evaluation run's on all 20 maps. Lights and roundabouts at the end are `lights_end` and `roundabouts_end` from the final state: 68 and 33 for `lightround`, 56 and 35 for `gplightround`, equal to the numbers placed, so none was removed.

| | `lightround` | `gplightround` |
|---|---|---|
| Mean trips (20 maps) | 217.9 | 223.1 |
| Games lost / reached the cap | 20 / 0 | 20 / 0 |
| Cause: car shortage | 8 | 9 |
| Cause: slow arrival | 6 | 4 |
| Cause: gridlock | 5 | 5 |
| Cause: unreachable cars | 0 | 2 |
| Cause: not connected | 1 | 0 |
| Road tiles left at the end (mean) | 52.1 | 43.5 |
| Lights / roundabouts at the end (mean) | 3.40 / 1.65 | 2.80 / 1.75 |
| Failing colour: cars (busy, home) | 20.9 (19.8, 1.1) | 23.4 (22.6, 0.8) |
| Failing colour: stuck share of driving cars | 0.51 | 0.59 |
| All colours: stuck share | 0.42 | 0.43 |
| Failing colour: stuck cars (within 3 tiles of the shop, heading to it) | 9.8 (7.0, 7.3) | 13.5 (9.0, 8.8) |

Queue heads of the failing colour's stuck cars (the cars not just queued behind another), summed over the 20 games: 183 for `lightround`, 263 for `gplightround`. A car stopped at a red light counts as stuck here.

| Held by | `lightround` | `gplightround` |
|---|---|---|
| Junction priority (approaching or crossing vehicle) | 82 (45%) | 144 (55%) |
| Traffic light | 37 (20%) | 36 (14%) |
| Roundabout (entry yield, or yield to circulating traffic) | 30 (16%) | 39 (15%) |
| Shop car-park gate | 33 (18%) | 43 (16%) |
| No obstacle reported (`none`) | 1 (<1%) | 1 (<1%) |

- **What differs from the earlier autopsy.** The earlier autopsy of the GP final (maps 3000–3019, not these) had car shortage 13, slow arrival 5, unreachable cars 2, no gridlock, 22.8 tiles left and about a third of the failing colour's cars stuck. Here, with both tools: gridlock in 5 of 20 games for each policy, 43.5–52.1 tiles left, and a stuck share of 0.51–0.59.
- **Tiles left.** The lost games ended with 52.1 (`lightround`) and 43.5 (`gplightround`) road tiles unused on average. The failing colour has nearly all its cars out (busy 19.8 of 20.9 and 22.6 of 23.4).
- **Stuck cars sit at junctions and shops.** Junction priority holds 45–55% of the queue heads and the shop's car-park gate 16–18%. Traffic lights and roundabouts hold 37% (`lightround`) and 29% (`gplightround`) of them.
- **Not compared.** No autopsy of `separated` or `gppkg` on 3100–3119 was run, so the autopsy does not say what the tools changed in the causes of loss.

**Verdict:** On LA 3100–3199 (100 maps, 900/900 replays verified, no placement rejected) traffic lights moved the mean by +3.9 [−14.0, +20.9] on the separated rule and +4.0 [−13.0, +21.4] on the GP rule's package version; both intervals include 0. Roundabouts moved it by −1.9 [−21.1, +17.3] and −28.2 [−48.3, −8.4] (worse on 54 maps, better on 36, Wilcoxon p 0.009). Both tools moved it by −7.8 [−29.3, +12.8] and −12.8 [−33.0, +7.1]. The package rule alone moved the GP rule by −0.3 [−10.0, +8.3]. Each placing-versus-base difference bundles three changes: the placements, the package choice, and the extra decisions from the placement trigger (a placing rule with stock also decides every 5 s while any car has waited 3 s). This test does not separate them. Means: `separated` 209.5, `light` 213.4, `round` 207.7, `lightround` 201.7; `gp` 250.3, `gppkg` 250.0, `gplight` 254.0, `gpround` 221.8, `gplightround` 237.2. Both-tool rules place about 5 tools per game and raise the mean car wait to 1.8–2.1 s from 0.6–0.7 s. All 40 autopsied both-tool games were lost (none reached the cap): car shortage 17, slow arrival 10, gridlock 10, unreachable cars 2, not connected 1. A 100-map test resolves about ±17–21 trips here, and each rule played each map once. The step-2 decision is the team's.

Files (git-ignored, under `output/evolved_rules/`): runs `runs/h4-*`, autopsies `autopsy/an-h4-*`, comparison script and tables `analysis/h4_compare.py`, `h4_compare.json`, `h4_compare.md`, run log `analysis/h4_runs.log`.

## 2026-11-07: gp-4 evolution (step 2), setup and generation 0

Plan: `plans/2026-11-07-gp4-step2-plan.md`. Code at `f6eea4e` (branch `gp4`), `CODE_VERSION` `gp4-v2`, config recorded clean.

**Setup:** The gp-3.3 loop with a fifth tree, `place`, over the 15 `pl_*` placement inputs plus the global inputs. A 5-tree text places both tools when its place tree is not a constant ≤ 0, and it can learn to use one tool through `pl_is_light` / `pl_is_roundabout`.
- **Loop:** 64 rule sets, racing on 8 + 24 maps, a hall of fame of 8, probation, and the paired-t stop rule (gain ≥ max(3 trips, 2%), alpha 0.005, min 30 generations, patience 20).
- **Reference:** `final/gp3_final.txt`, with place −1.0.
- **Seeds:** gp-2's rule (`seeds/gp4/gp2.txt`, its never-clean copy) and the step-1 hand rules written as trees: `light`, `lightround`, `gplight` and `gplightround`. With the hand, separated and clean rules, generation 0 has 8 fixed texts and 56 random ones.
- **Code changes since step 1:** only driving cars count as near a spot, and only driving cars' waits fire the placement trigger, because the host never resets a parked car's wait.
- **Run settings:** 8 workers (the team's choice) and `--max-hours 120`. That is raised from 72, because convergence needs at least 50 generations.
- **Checks before launch:** a 2-generation smoke run (`gp4-smoke`) placed tools in 18 of 56 games, and a run resumed after generation 1 gave identical records (`gp4-smoke-r`).

Command:
```
PYTHONHASHSEED=0 .venv/Scripts/python.exe -m evolved_rules.evolve --run gp-4 --workers 8 --max-hours 120 \
  --remove-tree --place-tree --hof 8 --reference evolved_rules/final/gp3_final.txt \
  --seed-text evolved_rules/seeds/gp4/gp2.txt --seed-text evolved_rules/seeds/gp4/light.txt \
  --seed-text evolved_rules/seeds/gp4/lightround.txt --seed-text evolved_rules/seeds/gp4/gplight.txt \
  --seed-text evolved_rules/seeds/gp4/gplightround.txt
```

**Generation 0** (1,102 games, 27.8 min):

| | Best on validation (1500–1549) | Average, all 64 rule sets (8 round-1 maps) |
|---|---|---|
| Generation 0 | 259.7 (`gplight` seed, `9c5940ad`) | 98.9 (median 119.8; the 56 random rule sets pull it down) |

Validated this generation (lights / roundabouts sent per game):

| Rule | Validation mean | Lights | Roundabouts |
|---|---|---|---|
| `gplight` seed | 259.7 | 4.76 | 0 |
| `gplightround` seed | 243.2 | 3.84 | 1.78 |
| Reference (gp3_final, place −1) | 238.0 | 0 | 0 |

- On the 32 training maps the reference averaged 240.1.
- The +21.7 of `gplight` over the reference is the best of three validated means, so it is biased upwards. On 3100–3199 the same rule was +4.0 [−13.0, +21.4] over its package-only version. The stop rule's paired test, and the final test on fresh maps, decide whether this holds.

## 2026-11-08: gp-4 evolution paused at generation 21 (simulator bug)

**Status: paused, not converged.** The run was stopped on 2026-11-08 at 12:20 because a bug was found in the simulator. Fixing it is happening on another branch. Every number below comes from the **old simulator** (the host built from `gp4`'s `simulation/`, last changed at `5360118`). Treat them as provisional until they are re-run on the fixed one. Next steps: `plans/2026-11-08-after-simulator-fix.md`.

**Where it stopped:**
- Generations 0–21 are complete: 22,993 games in 12.6 h of wall time.
- Generation 22 was killed half way, and its games are lost.
- The checkpoint at `output/evolved_rules/evolve/gp-4/checkpoint.pkl` is from the end of generation 21. The run's `status.json` still says `running`, because the process was killed rather than stopped.
- **Do not `--resume` this run on a fixed simulator.** The game cache is keyed on (`CODE_VERSION`, text, seed, cap) and not on the simulator build. A resume would reuse games played on the old simulator, and so would the incumbent, the hall of fame and the validation scores.

**Every generation.** Best = the incumbent's validation mean (1500–1549, n = 50). Average = the mean of all 64 rule sets on that generation's 8 round-1 maps.

| Gen | Best on validation | Average, all 64 | Round-1 best | Newly validated (validation mean) | Minutes |
|---|---|---|---|---|---|
| 0 | 259.7 | 98.9 | 239.5 | `9c5940ad` 259.7, `19c396bd` 238.0, `b6100b46` 243.2 | 28 |
| 1 | 259.7 | 179.1 | 290.8 | – | 25 |
| 2 | 259.7 | 173.8 | 287.2 | `a30d7ab8` 232.1 | 31 |
| 3 | 259.7 | 190.8 | 284.6 | `9e46a6d8` 239.1 | 35 |
| 4 | 259.7 | 203.8 | 315.1 | – | 36 |
| 5 | 259.7 | 230.2 | 306.1 | – | 42 |
| 6 | 259.7 | 208.3 | 311.1 | `97326c56` 237.0 | 37 |
| 7 | 259.7 | 219.1 | 289.2 | `ed2428a0` 225.1, `4a1ed298` 235.0 | 41 |
| 8 | 259.7 | 211.1 | 336.0 | `1862fb95` 234.2 | 34 |
| 9 | 259.7 | 204.9 | 287.4 | – | 33 |
| 10 | 259.7 | 218.2 | 311.1 | `d8303498` 255.4 | 39 |
| 11 | 259.7 | 187.3 | 253.1 | `6db8c43d` 225.9 | 35 |
| 12 | 259.7 | 175.5 | 264.1 | – | 31 |
| 13 | 259.7 | 219.0 | 309.0 | – | 35 |
| 14 | 259.7 | 189.6 | 283.8 | `fed61277` 244.3 | 34 |
| 15 | 259.7 | 185.4 | 274.6 | – | 36 |
| 16 | 259.7 | 219.0 | 307.4 | – | 37 |
| 17 | 259.7 | 177.0 | 291.0 | `fc995843` 232.4 | 34 |
| 18 | 259.7 | 193.0 | 346.1 | – | 32 |
| 19 | 259.7 | 191.7 | 302.4 | – | 32 |
| 20 | 259.7 | 204.4 | 340.2 | – | 36 |
| 21 | 259.7 | 208.4 | 336.5 | – | 34 |

The incumbent never changed. It is the `gplight` seed `9c5940ad`: gp3_final's routes and hold, the lights package upgrade, and place `if_gt(pl_is_light, 0.5, pl_stopped_near, -1.0)`. After generation 21 there had been 21 generations without improvement, so the stop rule would have ended the run at generation 30 (about 16:30 on 2026-11-08).

**Every validated rule** (lights and roundabouts are commands sent per game, averaged over the 50 validation maps):

| Rule | Gen | Validation | Lights | Roundabouts | Place tree |
|---|---|---|---|---|---|
| `9c5940ad` (`gplight` seed, incumbent) | 0 | 259.7 | 4.76 | 0 | `if_gt(pl_is_light, 0.5, pl_stopped_near, -1.0)` |
| `d8303498` | 10 | 255.4 | 4.52 | 0 | `if_gt(pl_is_light, 0.5, 0.5, -1.0)` |
| `fed61277` | 14 | 244.3 | 3.48 | 0.58 | `if_gt(pl_is_light, 0.5, pl_stopped_near, 0.72)` |
| `b6100b46` (`gplightround` seed) | 0 | 243.2 | 3.84 | 1.78 | `if_gt(mul(pl_joins_separated, pl_is_roundabout), 0.5, -1.0, pl_stopped_near)` |
| `9e46a6d8` | 3 | 239.1 | 0 | 0 | `-1.0` |
| `19c396bd` (reference, gp3_final) | 0 | 238.0 | 0 | 0 | `-1.0` |
| `97326c56` | 6 | 237.0 | 4.36 | 0 | `if_gt(pl_is_light, 0.5, pl_stopped_near, -1.0)` |
| `4a1ed298` | 7 | 235.0 | 4.04 | 0 | `if_gt(pl_is_light, 0.5, pl_is_light, -1.0)` |
| `1862fb95` | 8 | 234.2 | 4.20 | 0 | `if_gt(pl_is_light, 0.5, pl_is_light, -1.0)` |
| `fc995843` | 17 | 232.4 | 0 | 0 | `if_gt(pl_is_light, pl_is_light, …)` (never places) |
| `a30d7ab8` | 2 | 232.1 | 4.04 | 0 | `if_gt(pl_is_light, 0.5, pl_stopped_near, -1.0)` |
| `6db8c43d` | 11 | 225.9 | 4.18 | 0 | `if_gt(pl_is_light, 0.5, pl_stopped_near, -1.0)` |
| `ed2428a0` | 7 | 225.1 | 3.68 | 0 | `if_gt(pl_is_light, 0.5, pl_cars_near, -1.0)` |

**Hall of fame after generation 21** (per-map difference from the reference on training maps; lcb = mean − SE):

| Rule | Maps | Mean diff | lcb |
|---|---|---|---|
| `9c5940ad` (incumbent) | 508 | +7.1 | +3.6 |
| `a30d7ab8` | 486 | +5.0 | −0.5 |
| `02fe0b60` | 290 | +1.2 | −2.9 |
| 4 more evolved rules | 84–167 | −15.9 to −1.4 | all < 0 |

**Provisional reading (old simulator):**
- **Lights help a little.** The incumbent is +7.1 (lcb +3.6) over the same rule without placement across 508 training maps, and +21.8 on validation (t 2.36 against 2.68 needed at alpha 0.005, so not significant).
- **Roundabouts do not help.** Only two validated rules placed any. Both were below the incumbent.
- **Evolution did not improve on the hand-written placement rule.**
  - The population churned without climbing. From generation 3 on, the average stayed between 175 and 230 with no trend.
  - Every evolved rule that led on the racing maps lost on validation, the same pattern as gp-3.3.

## 2026-11-09: gp-4 closed, superseded by gp-5 on simulator 2026-11-08.6

gp-4 stays stopped at generation 21 (entry above) and is **not** resumed. Its run folder's `status.json` now says `stopped`.
- **What replaces it:** gp-5, a fresh run with the same setup on the repaired simulator. That is `mohammad` at `1bbf736`, `simulatorVersion` `2026-11-08.6`, documented in [simulation/Docs/IMPLEMENTATION_STATUS.md](../simulation/Docs/IMPLEMENTATION_STATUS.md#simulator-repairs-of-8-9-november-2026-commits-and-invalidated-results).
- **Results now valid for the old simulator only:** gp-4's 22 generations, incumbent, hall of fame and validation scores, and every earlier result in this log.
  - All of them were played on the engine `gp4` carried, which matches `64a1ee5` (28 October).
  - The new simulator changes car speed, construction prices, demand timing, parking, junction arbitration and traffic lights.
- **Not run for gp-4:** its CMA-ES control, final selection, test and PPO head-to-head (the gp-4 design's steps 3–4).

**A first look at the new simulator** (the simulator team's measurements and our 30 `sim2-*` games; GP final rule, LA 3100–3109, deterministic, replays not verified):

| Simulator | gp3_final with lights (`gplight:`) | gp3_final without lights (`tree:`) | Separated |
|---|---|---|---|
| Old (64a1ee5, the `h4-*` runs) | 309.2 | 293.3 | 257.4 |
| 2026-11-08.4 | 408.4 | 513.2 | 449.5 |
| 2026-11-08.5 | 510.5 | 513.2 | – |
| 2026-11-08.6 | 529.7 | 535.5 | – |

The 105-trip loss with lights on `.4` came from stuck traffic lights, which `.5` fixes. On `.6` the hand light rule still loses on 6 of 10 maps. In gp-5 the evolved place and upgrade trees decide light use.

## 2026-11-09: Round A, the existing rules on simulator 2026-11-08.7

**Setup:** code at `00522c2` on `gp4`, with `main` 9be6d06 merged. `CODE_VERSION` `gp5-v1`, cache keyed on `simulatorVersion`.
- 1,563 games, every replay verified (1,563/1,563), run by `output/evolved_rules/analysis/round-a.sh` in 2 h 43 min on 8 workers.
- Each run repeats an old one with the same policy and maps, with `-s2` added to its name.
- The PPO head-to-head was skipped, because PPO needs retraining first. Tables come from `output/evolved_rules/analysis/round-a-compare.py`.

| Rule | Maps | Old simulator | Simulator .7 (median) | New − old [95% CI] | Lights/game |
|---|---|---|---|---|---|
| Do nothing | 1000, 2000–2019 | 0.0 | 0.6 (0) | +0.6 | 0 |
| Hand | 1000, 2000–2019 | 149.1 | 351.1 (347) | +202.0 [+146.9, +272.4] | 0 |
| Separated | 1000, 2000–2019 | 241.0 | 485.0 (499) | +243.9 [+169.2, +311.1] | 0 |
| Hand | validation | 153.1 | 388.1 (384) | +235.0 [+195.6, +274.2] | 0 |
| Separated | validation | 187.5 | 457.8 (465) | +270.3 [+234.2, +305.1] | 0 |
| GP final (gp3_final) | validation | 238.0 | 488.0 (481) | – | 0 |
| gp-4 incumbent (`gplight` seed) | validation | 259.7 | 510.2 (508) | – | 5.48 |
| GP final | test 7000–7099 | 245.9 | 470.8 (490) | +224.9 [+194.6, +252.7] | 0 |
| CMA-ES final | test | 250.6 | 477.7 (478) | +227.1 [+199.9, +251.0] | 0 |
| Separated | test | 216.3 | 474.9 (486) | +258.6 [+231.3, +284.8] | 0 |
| Hand | test | 170.8 | 364.8 (368) | +194.1 [+171.2, +217.7] | 0 |
| separated | 3100–3199 | 209.5 | 459.2 (460) | +249.7 [+222.8, +276.8] | 0 |
| light | 3100–3199 | 213.4 | 480.3 (478) | +266.9 [+237.1, +294.1] | 5.06 |
| round | 3100–3199 | 207.7 | 406.9 (418) | +199.2 [+171.3, +228.0] | 0 |
| lightround | 3100–3199 | 201.7 | 424.2 (430) | +222.5 [+191.2, +253.5] | 3.70 |
| gp (tree) | 3100–3199 | 250.3 | 483.3 (491) | +233.0 [+201.9, +261.7] | 0 |
| gppkg | 3100–3199 | 250.0 | 493.0 (490) | +242.9 [+214.7, +268.6] | 0 |
| gplight | 3100–3199 | 254.0 | 513.5 (528) | +259.5 [+231.8, +286.5] | 5.20 |
| gpround | 3100–3199 | 221.8 | 450.4 (452) | +228.7 [+201.5, +255.2] | 0 |
| gplightround | 3100–3199 | 237.2 | 465.5 (475) | +228.3 [+195.4, +258.6] | 4.00 |

Every rule gains about 200–270 trips. The hand-written rules gain the most: separated gains 250–270, the GP and CMA-ES finals about 225.

**Gaps between rules (paired by map):**

| Gap | Old simulator | Simulator .7 |
|---|---|---|
| GP final − separated, test | +29.6 [+9.9, +49.5] | **−4.1 [−29.4, +19.9]** |
| GP final − hand, test | +75.1 [+54.8, +95.5] | +106.0 [+81.2, +130.6] |
| GP final − CMA-ES final, test | −4.7 [−22.9, +13.1] | −6.9 [−31.6, +15.7] |
| Separated − hand, test | +45.5 [+24.0, +67.3] | +110.0 [+87.3, +131.4] |
| gp − separated, 3100–3199 | +40.7 [+18.5, +66.3] | +24.0 [+0.3, +48.3] |
| gplight − gppkg (lights), 3100–3199 | +4.0 [−13.0, +21.4] | +20.6 [−1.1, +43.2] |
| gpround − gppkg (roundabouts), 3100–3199 | −28.2 [−48.3, −8.4] | −42.5 [−68.7, −20.7] |
| light − separated, 3100–3199 | +3.9 [−14.0, +20.9] | +21.1 [+4.2, +36.6] |
| gp-4 incumbent − GP final, validation | +21.8 (unpaired) | +22.2 [−17.1, +55.8] |

**Decision gate (criteria set before the results):**
1. The ranking GP final > separated > hand holds on the test maps, with paired intervals above zero. **Fails.** Separated still beats hand, by more than before. But the GP final no longer beats separated on the test maps (−4.1), though it still does on 3100–3199 (+24.0, lower bound +0.3).
2. Lights do not hurt on 3100–3199. **Passes:** lights now help, +20.6 with GP and +21.1 with the separated rule. Roundabouts still hurt (−42.5).

**Reading:** the old simulator's evolved advantage over the simple separated rule mostly does not carry over. The GP final and CMA-ES final were evolved and chosen on the old simulator, so re-evolving on the new one is the remedy, and gp-5 is that re-evolution. Per the plan, the team decides before a run of a day or more.

## 2026-11-09: gp-5 paused at generation 4 (simulator .7)

gp-5 is gp-4's setup on simulator .7 (`gp5-v1`). It completed generations 0–3 and was paused on 2026-11-09 at 15:30, during generation 4. It is not resumed: it is superseded by gp-6 on simulator f34 (below).

| Gen | Best on validation (1500–1549) | Average, all 64 (8 round-1 maps) | Round-1 best |
|---|---|---|---|
| 0 | 510.2 (`gplight` seed `9c5940ad`) | 261.0 | 510.9 |
| 1 | 510.2 | 341.4 | 561.1 |
| 2 | 510.2 | 383.8 | 558.5 |
| 3 | 510.2 | 400.2 | 548.0 |

The incumbent never changed, so gp-5's best rule is gp-4's. The racing best of generation 3 (`01e8a18f`) was never validated.

## 2026-11-12: every version on simulator f34 (upstream main ac39b8e)

**Setup:** simulator `2026-11-10.f34`, a clean `git archive upstream/main simulation` build. The gp4 code (`gp5-v1` agent) was played through `EVOLVED_RULES_HOST_DLL`, on LA 7000–7099, with 100 games per rule.
- 900/900 replays pass `--verify-replay` on the same f34 build. The pinned verifier was still .7, so `--verify` was off and the replays were verified afterwards.
- Files: `output/evolved_rules/analysis/f34-eval/` (`run.py`, `compare.py`, `results.md`, `verify.txt`); runs in `runs/f34-*`.
- These are fixed rules, not populations, so there is no average column.

| Rule | Old sim, test | Sim .7, test | **f34, test** [95% CI] | f34 median | Rejected draws/game |
|---|---|---|---|---|---|
| gp-1 best `36fc30a3` | – | – | **710.6** [662.6, 759.8] | 705 | 3.8 |
| gp-2 best `7dea530b` (= gp-3.1 best) | – | – | **811.3** [738.9, 881.6] | 860 | 6.4 |
| gp-3.3 best `4f9e0cba` (identical games to gp-2) | – | – | **811.3** | 860 | 6.4 |
| gp-3 final `209634e8` | 245.9 | 470.8 | **831.9** [760.4, 904.2] | 824 | 7.8 |
| gp-4 best `9c5940ad` (= gp-5 best) | – | – | **840.6** [760.1, 920.1] | 878 | 8.7 |
| gp-5 gen-3 racing best `01e8a18f` | – | – | **659.8** [604.3, 725.0] | 640 | 7.4 |
| CMA-ES final `fa7648c7` | 250.6 | 477.7 | **981.3** [909.5, 1047.9] | 1016 | 5.1 |
| Separated | 216.3 | 474.9 | **733.3** [669.9, 793.3] | 764 | 3.8 |
| Hand | 170.8 | 364.8 | **524.0** [489.4, 560.5] | 498 | 3.7 |

**Paired gaps on f34:**
- gp-4 − separated +107.3 [+7.8, +206.0]
- gp-3 final − separated +98.5 [−0.5, +196.7]
- CMA-ES − separated +248.0 [+154.5, +339.0]
- CMA-ES − gp-3 final +149.5 [+54.1, +235.9]
- gp-4 − gp-3 final +8.7 [−95.4, +109.0]
- separated − hand +209.3 [+134.9, +276.9]

**Reading:**
- Scores roughly double again (gp-3 final: 246 → 471 → 832).
- The GP rules lead separated again, by about +80 to +107.
- The old-simulator CMA-ES weights are the best rule on f34, by about 150 trips.

**Rejected draws:** every rule loses 4–9 draws per game on f34 (0 on .7). The messages are "Bridge requires an available bridge" and "No road tiles remaining for this connection". The planner still used the old cost rules:
- f34 charges road stock per new link between two non-building cells (`MaterialInventory.RoadConnectionCost`), not per new tile;
- a step from land onto unbuilt water always starts a crossing (`bridgeFrom`), even next to an existing bridge;
- a water tile holds at most two roads (`WaterLinkViolation`).

## 2026-11-12: gp-6 and cma-6 on simulator f34

**Planner fix** (`e6afd3e`, branch `gp6` off `gp4`, simulator copied from upstream main in `ecbd266`; `CODE_VERSION` `gp6-v1`):
- the A* and the executor count paid links, crossings and water degree as f34 does;
- `tiles_needed` is now the road stock a route spends.

On LA 7000–7011 the gp-4 rule goes from 811.6 to 965.2 trips with 0 rejected draws (before: up to 30 per game). Its two collapsed games, 119 and 212 trips, become 844 and 1048.

`bebdca4` fixes the host-version pattern, which rejected `2026-11-10.f34` and made the engine refuse every game.

**Budget (team decision, 2026-11-12):**
- Both runs go to at least 30 generations. If not converged, they continue under the stop rule (patience 20, gain ≥ max(3 trips, 2%), paired t at α 0.005), with a 72 h backstop.
- We chose moderate settings over gp-5's, because an f34 game takes about 3× longer (about 450 games per hour on 12 workers).

| | gp-6 (GP) | cma-6 (CMA-ES) |
|---|---|---|
| Rule sets per generation | 32 | 16 |
| Maps | 8 each; top 8 play 8 more | 8 each |
| Validation | top 2 on 1500–1549 | best on 1500–1549 |
| Trees | priority, hold, upgrade, remove, place | linear priority, hold, upgrade (81 weights) |
| Start | hand, separated, clean + `seeds/gp6/`: gp-4 best, gp-3 final, CMA-ES final, gp-2; 4 immigrants; hall of fame 4 | `--x0 cma1` (cma-1's final weights) |
| Reference (hall of fame) | CMA-ES final | – |
| Workers | 8 | 4 |

**Commands:**

```
python -m evolved_rules.evolve --run gp-6 --workers 8 --pop 32 --first-seeds 8 --more-seeds 8 --racing-top 8 \
  --validate-top 2 --immigrants 4 --hof 4 --max-hours 72 --remove-tree --place-tree \
  --reference evolved_rules/seeds/gp6/cma1_final.txt --seed-text evolved_rules/seeds/gp6/gp4_best.txt \
  --seed-text evolved_rules/seeds/gp6/gp3_final.txt --seed-text evolved_rules/seeds/gp6/cma1_final.txt \
  --seed-text evolved_rules/seeds/gp6/gp2.txt
python -m evolved_rules.tune_cmaes --run cma-6 --workers 4 --x0 cma1 --max-hours 72
```

**Restarts:** an interrupted run whose status is not `converged`, `budget` or `stopped` was restarted with `--resume` from its last checkpoint.

Launched 2026-11-12 at 23:06.

**Outcome: budget, not converged.** On 2026-11-13 at 21:47 we cut both runs to 15 generations. Both were restarted with `--resume --max-gens 15`. gp-6 ended at 02:36 on 2026-11-14 and cma-6 at 06:35, both with status `budget`.
- **Why the cut.** Per-map scores are very noisy: the paired SD between unrelated rules on one map is about 370 trips, so a 50-map validation mean is only good to about ±50. At α 0.005 a challenger needs a gain of about 135 trips to count. No challenger came close, so the 30 + 20 stop rule could only have ended both runs at generation 30, with nothing more learned.
- **Neither run counted an improvement.** gp-6's best stayed its generation-0 rule. cma-6's best rose from 992.4 to 1037.0, but neither rise passed the paired test.

**gp-6.** Best = the incumbent's validation mean (1500–1549, n = 50). Average = all 32 rule sets on that generation's 8 round-1 maps. Hours = wall time of the generation; generations 7 and 11 count only the part after a restart.

| Gen | Best (validation) | Average, all 32 (8 round-1 maps) | New rules validated | Hours |
|---|---|---|---|---|
| 0 | 1027.7 | 491.4 | `1d6a7017` 1027.7, `397c280c` 848.6 | 1.13 |
| 1 | 1027.7 | 623.0 | – | 0.98 |
| 2 | 1027.7 | 666.5 | – | 1.08 |
| 3 | 1027.7 | 851.5 | – | 1.35 |
| 4 | 1027.7 | 772.0 | – | 1.11 |
| 5 | 1027.7 | 823.4 | `5c561e75` 933.9, `1755afcc` 995.9 | 3.72 |
| 6 | 1027.7 | 664.9 | `7fa4b2ec` 1019.5 | 1.66 |
| 7 | 1027.7 | 838.3 | – | 0.11 |
| 8 | 1027.7 | 764.0 | – | 1.26 |
| 9 | 1027.7 | 813.6 | `94e270cf` 1016.6 | 2.42 |
| 10 | 1027.7 | 792.8 | – | 2.33 |
| 11 | 1027.7 | 762.6 | – | 0.51 |
| 12 | 1027.7 | 788.9 | – | 1.25 |
| 13 | 1027.7 | 810.8 | – | 1.36 |
| 14 | 1027.7 | 841.7 | `9aeafc1f` 999.5 | 1.69 |

**cma-6.** Best = the incumbent's validation mean (1500–1549, n = 50). Average = all 16 weight sets on that generation's 8 maps.

| Gen | Best (validation) | Average, all 16 (8 maps) | Validated (the generation's best sample) | Hours |
|---|---|---|---|---|
| 0 | 992.4 | 906.0 | `620329e4` 992.4 | 1.49 |
| 1 | 992.4 | 900.1 | `5fb4c417` 956.3 | 1.79 |
| 2 | 992.4 | 977.5 | `fe3dc026` 986.6 | 1.80 |
| 3 | 1010.2 | 958.8 | `9b66d6f2` 1010.2 | 1.75 |
| 4 | 1010.2 | 1054.5 | `6bb7b206` 979.6 | 1.41 |
| 5 | 1037.0 | 841.0 | `3d999a2c` 1037.0 | 1.77 |
| 6 | 1037.0 | 989.5 | `de8a5821` 918.5 | 0.65 |
| 7 | 1037.0 | 983.4 | `b0ca0624` 970.6 | 1.91 |
| 8 | 1037.0 | 973.2 | `cf9d8bf2` 975.7 | 2.01 |
| 9 | 1037.0 | 963.1 | `5e563f5b` 1032.0 | 2.44 |
| 10 | 1037.0 | 910.9 | `d3cea828` 981.9 | 2.10 |
| 11 | 1037.0 | 1030.6 | `2e43fb71` 1032.6 | 2.22 |
| 12 | 1037.0 | 957.7 | `e1038cb6` 966.8 | 1.43 |
| 13 | 1037.0 | 1048.3 | `d79fd706` 1008.7 | 1.45 |
| 14 | 1037.0 | 1105.3 | `0f52f930` 989.9 | 1.59 |

**What to keep in mind when reading these:**
- **gp-6's incumbent is the cma-1 seed.** `1d6a7017` is cma-1's weights with "remove: −1.0" and "place: −1.0" added, and it led all 15 generations.
- **The seed could not evolve.** Its priority tree has height 7, above `MAX_DEPTH` 6 (gp.py:205), so any mutation of that tree reverts to the parent (gp.py:480-482).
- **The two runs did not play equal amounts.** gp-6 played 4,644 games (plus 1,050 cache hits) against cma-6's 2,503.
- **Clean routes differ between the 3-tree and 5-tree forms of cma-1.** Clean routes are on for 4- and 5-tree texts and off for 3-tree texts (gp.py:442). So gp-6's incumbent (5-tree) played with clean routes on, while cma-6 (3-tree) played with them off.
- **cma-6's 1037.0 is the best of 15 noisy validation means.** Those 15 average 989.2 (SD 31.7), so the true level of its best is probably closer to 1000 than to 1037.
- **The training and validation scores of gp-6's top rules disagree.** Its hall-of-fame members led the reference by +60 to +78 per map on 45–75 shared training maps, but trailed it by 8 to 94 on validation. That is consistent with the noise above plus the winner's curse.

**Interruptions (2026-11-13):**
- A sleep period (06:13–08:13) paused both runs.
- On battery power, hosts missed the 30 s reply limit, and one game took over 900 s. The runs were restarted 13 times from their checkpoints, and no finished game was lost.
- Two fixes followed. `472be5d` sets the host reply timeout to 120 s and `d6bc1ab` sets the per-game awake deadline to 3600 s. Both change only how long the engine waits, not what a game does.

**Close-out (2026-11-14):** 7 policies on LA 5100–5299 (200 maps never played), gp6-v1 code, 1,400 games, 12 workers. Runner: `closeout/gp6/run.py`. Games and summaries are committed under `evolved_rules/closeout/gp6/`, and `analyze.py` there reproduces the table.

| Arm | Rule | Games | Mean trips | Median | SD | Mean s/game | vs cma-1 3-tree |
|---|---|---|---|---|---|---|---|
| cma-1 3-tree | `fa7648c7` | 200 | 1021.2 | 1015.5 | 285.6 | 1431 | - |
| cma-1 5-tree (gp-6 incumbent) | `1d6a7017` | 200 | 1021.2 | 1015.5 | 285.6 | 1431 | +0.0 (identical games) |
| cma-6 final mean | `39954974` | 200 | 1013.0 | 996.0 | 264.4 | 1427 | -8.2 (paired SE 19.2, t -0.43) |
| cma-6 best sample | `3d999a2c` | 200 | 996.0 | 988.5 | 273.5 | 1415 | -25.3 (paired SE 18.9, t -1.34) |
| gp-6 tree | `7fa4b2ec` | 200 | 956.6 | 989.5 | 282.0 | 1384 | -64.7 (paired SE 27.6, t -2.34) |
| separated (built-in) | - | 200 | 865.2 | 890.5 | 266.9 | 1326 | -156.1 (paired SE 25.8, t -6.04) |
| hand (built-in) | - | 200 | 545.4 | 521.0 | 184.5 | 1095 | -475.8 (paired SE 24.6, t -19.36) |

Average over the 5 learned arms: 1001.6 trips (best 1021.2).

Corrected for 6 comparisons (Holm, paired t on 200 maps): only separated (−156.1) and hand (−475.8) differ significantly from cma-1 3-tree. cma-6 mean −8.2 (Holm p 1.0, BCa 95% CI [−45, 29]), cma-6 best −25.3 (Holm p 0.55, [−63, 10]), gp-6 `7fa4b2ec` −64.7 (raw p 0.020, Holm p 0.08, [−120, −12]).

**What this says:**
- **cma-1 is still the best rule.** The 3-tree and 5-tree forms play identical games here, so clean routes never changed a decision on these maps.
- **Neither gp-6 nor cma-6 beat their seed.** cma-6's final mean (−8.2) and best sample (−25.3) are within noise of cma-1 (not significant after correction), but below it. cma-6's 1037.0 on validation was the winner's curse, as expected.
- **gp-6's own best tree, `7fa4b2ec`, is probably worse** (−64.7, t −2.34, raw p 0.020). After the Holm correction p = 0.08, so it is not significant at 0.05, though its bootstrap interval [−120, −12] excludes 0.
- **Previous-version best (L) = cma-1 3-tree, 1021.2.** gp-7/cma-7 must beat this (plan `plans/2026-11-14-gp7-cma7-plan.md` §2).
## 2026-11-14: gp-7 / cma-7 setup on the Mac mini (plan `plans/2026-11-14-gp7-cma7-plan.md`)

**Decisions (2026-11-14):** the runs happen on a Mac mini (Apple M4, 10 cores, 16 GB, macOS 15.6), not on the
Windows laptop; launch as soon as everything is ready instead of waiting for Nov 16; automatic macOS updates off.

**Setup** (recorded in `final/gp7/FREEZE.md`, appendix): .NET SDK 8.0.427 / runtime 8.0.33 (the old machine's),
Python 3.12.11, pinned packages; the five history checks pass; host `2026-11-10.f34`; tests 801 passed, 23 skipped
(none for a missing DLL, verifier or remote). Per-seed game comparison for the determinism gates:
`ops/compare_games.py`.

**Worker sweep** (L on 5200-5299 from `../mm-gp6-final`, 100 games per run, nothing else running):

| Workers | Wall s | Games/h | Min free RAM |
|---|---|---|---|
| 10 | 754 | **477.4** | 60% |
| 9 | 911 | 395.1 | 64% |
| 8 | 881 | 408.6 | 64% |
| 4 (performance cores) | 1344 | 267.8 | 65% |

W = 10, R0 = 477.4 games/h (old machine: 207-292 on 12 workers). Ladder rung: cma-7 + gp-7 fork. Budget table
(`final/gp7/FREEZE.md`, appendix): n_s 300, n_val 200, n_test 900, (λ, m) = (24, 12), T_stop 2026-11-19 01:22.

**Determinism.** D1: L on 5100-5159 on the Mac is identical to the old Windows x64 machine's close-out games on all
60 seeds (trips, seconds, commands); the sweep's 100 games on 5200-5299 were identical too. So arm64 macOS and
x64 Windows play the same games, and numbers from both machines are comparable.

**gp7-v1 code (C4-min).** `CODE_VERSION` gp7-v1. gp.py: `flags:` / `planner:` trailers, v7 priority terms
(is_evo, pair_connected, tiles_saved) and PRIORITY7_SET; texts without trailers canonicalise byte-identically.
candidates.py: EvoCost step cost (legacy order, legacy floors), evo candidates, target-head pair routes, no-op
guards. planner7.py: cell maps, target head, detour BFS. agent.py: the v7 route loop and decision records.
linear.py (84 coordinates), evolve7.py (sep-CMA), stats7.py (decide_headline), ops/identity7.py, calibrate7.py,
screen7.py, scales7.py. Identity gate (1) (L by gp7 code reproduces the gp6-final close-out games, 20 maps): pass.

**Calibration round 1** (Gentle, b_t −0.5, is_evo weight 0, seeds 5300-5307, 1,252 decisions, 0 rejected draws):
pair opens in 11.2% of decisions, an evo route is built in 3.1% (the plan's 3-5% band already), θ (75th percentile
of worst_overcrowded over decisions) = 0 s. Solve for 10% pair opens: b_t = −0.538.

**Calibration rounds 2-3** (seeds 5308-5323): b_t −0.54, then −0.5667; pair opens 14.1% / 9.8%, evo built 3.2% /
2.96%; pooled over the three rounds 9.6% / 3.1%. Final: b_t −0.5667, is_evo weight 0, θ = 0 s, Bypass c = 0.266.
Smoke (λ 6, m 6, forced cuts, cap 300 s, killed twice and resumed): 3 generations identical, mean and
σ equal. Identity gate (4) with unit scales: 20/20 identical.

**Screen** (plan section 5; n_s = 300 maps 3300-3599, decision logging on, frozen worktree `4453544`; L pre-played
on the same maps from `../mm-gp6-final`). Paired difference vs L in trips per game (point − L):

| Point | n | Paired diff vs L | SE | z | Pair opens | Evo built | Meets rate minimums | Rejected draws |
|---|---|---|---|---|---|---|---|---|
| Gentle | 300 | +102.3 | 22.0 | +4.64 | 5.6% | 2.8% | no (evo < 3%) | 0 |
| Fast | 300 | (x0\*: selection-biased, not quoted) | | | 5.2% | 7.1% | yes | 1 |
| Bypass | 300 | −31.1 | 30.7 | −1.01 | 88.9% | 10.9% | yes | 0 |
| Jam-avoid | 300 | +103.5 | 22.2 | +4.65 | 5.7% | 2.8% | no (evo < 3%) | 0 |
| Lights (planner off) | 300 | −9.2 | 14.3 | −0.65 | 0 | 0 | n/a | 0 |

There is no population here (fixed points), so no average column. The rates on 300 maps are lower than calibration's
24 games suggested (pair opens 5-6% vs 9.6%). Gentle and Jam-avoid built evo routes in 2.8% of decisions, missing
the pre-registered 3% minimum, so only Fast and Bypass were eligible.

**x0\* rule as pre-registered:** Fast (largest difference among the eligible points, and ≥ 0), as screened; lights
off (Lights' difference < 0). x0\* text hash `7bf3469481eb3fb9`, identical to the Fast policy the screen played; the
v1 decoder in a clean worktree reproduces it exactly. Validation re-measures x0\*, and its screen number is not a
result. Scales: 84, from 233,029 logged decisions (calibration + screen); θ = 0 s; space hash `fc79267c218669ba`.

**Bug gate: 1 rejected draw in 1,500 screen games** (Fast, seed 3332, 1 of 1,651 commands; L: 0 in 400). Replayed
exactly (1,394 trips, 1 rejection):
- A pair route planned at t = 522 had a house spawn on one of its cells at t = 524, between two of its draw
  commands.
- The next segment started from the new house, and the simulator refused to turn that house's driveway.
- The same cells were connected by the next decision.
- This is a race in the shared multi-command executor, which L uses as well, so it is not a C4-min defect. It cost
  one wasted step and no tiles.
- No code change: a fix would change L's executor and invalidate the screen. Full note: `final/gp7/launch/bug-check.md`.

**Launch.**
- Pre-registration and launch files committed as `6b80889`, tag `cma7-launch`.
- Identity gate (4) with the frozen space on gp7-v1: 20/20 identical, 0 rejected draws. It ran in a clean worktree,
  because the main clone carries the uncommitted gp7-v2 fork code.
- cma-7 started 2026-11-14 23:10 from the frozen worktree `../mm-cma7`: W 10, λ 24, m 12, σ0 0.3, seed 1,
  generation 0 logged, stop-at 2026-11-19 01:22. Config commit 6b80889, clean tree.
- The L / hand pre-play queue (paused 19:07-23:13 for the screen) resumed beside it.

### cma-7 gates (2026-11-15)

**Pre-plays done** 2026-11-15 04:51 (all 23 chunks: L screen, L test 6100-6999, L val 1550-1749, hand test
6100-6999). Since then cma-7 has had the whole machine.

**Generations 0-10** (λ 24, m 12, 300 games per generation, about 55-60 min each on 10 workers; training maps
1-999, fresh each generation, so generations are not comparable with each other or with test numbers):

| Gen | Population average | Population best | Trend-monitor mean | σ | Cut |
|---|---|---|---|---|---|
| 0 | 970.5 | 1108.3 | 976.9 | 0.272 | 0 |
| 1 | 1035.6 | 1292.0 | 1234.6 | 0.255 | 0 |
| 2 | 1035.3 | 1267.3 | 1136.3 | 0.244 | 0 |
| 3 | 962.2 | 1244.7 | 1279.2 | 0.235 | 0 |
| 4 | 1013.7 | 1276.3 | 1279.0 | 0.230 | 1 |
| 5 | 1076.3 | 1322.8 | 1261.7 | 0.224 | 0 |
| 6 | 1079.0 | 1322.7 | 1086.2 | 0.220 | 0 |
| 7 | 1111.8 | 1336.8 | 1219.8 | 0.217 | 0 |
| 8 | 1245.9 | 1462.6 | 1295.7 | 0.216 | 0 |
| 9 | 1119.3 | 1342.8 | 1184.7 | 0.215 | 0 |
| 10 | 1170.6 | 1352.8 | 1054.9 | 0.215 | 0 |

Gen 0 σ check: no candidates cut, and every sample built evo routes on at least 2% of decisions, so σ0 was not halved.

**Trend guard, gen 10: pass.**
- Rolling 3-generation trend-monitor mean (gens 8-10): 1178.4.
- Bound: gen 0-2 mean 1115.9 − 2 · SD 354.1 / √36 = 997.9.
- Checked again at every generation from now on.

**Generations 11-15:**

| Gen | Population average | Population best | Trend-monitor mean | σ | Cut |
|---|---|---|---|---|---|
| 11 | 1165.5 | 1387.1 | 1261.3 | 0.213 | 0 |
| 12 | 1175.1 | 1429.9 | 1349.8 | 0.212 | 0 |
| 13 | 1137.8 | 1330.7 | 1204.9 | 0.213 | 0 |
| 14 | 1181.3 | 1415.2 | 1136.2 | 0.212 | 0 |
| 15 | 1110.3 | 1359.1 | 1371.9 | 0.211 | 1 |

Trend guard at gens 11-15: pass each time (rolling means 1167.0, 1222.0, 1272.0, 1230.3, 1237.7; bound 997.9).

**Cut-lines CL1 (Nov 16 02:00), CL1b (06:00), CL2a (12:00), CL2 (18:00): all met before launch.**
- The target head and the cost-head identity passed (gates (1), (3), (4)).
- The smoke passed.
- The trunk launched 2026-11-14 23:10.
- No F1, no F2.

**T_stop re-estimate (plan Block F), 2026-11-15 after gen 15:**
- R = 309.4 games/h, measured on gens 6-15 with cma-7 alone on 10 workers.
- G_post = 2 · 200 + 900 = 1,300 games; G_post / R = 4.2 h.
- T_stop = T_freeze − 4.2 h − 2 h = 2026-11-19 01:48. That is later than the pre-registered 01:22, so T_stop stays at
  01:22 (it may only move earlier). No stop_at.txt.

**Gen 16:** population average 1209.3, best 1444.4, trend-monitor mean 1214.8, σ 0.213, cut 1; trend guard pass (rolling 1241.0 ≥ 997.9).

**gp-7 fork, 2026-11-15 17:26 (gate: pass).**
- Code gp7-v2 (`0000650`, tag `gp7-fork`): slot trees, gate primitive, epochs (screen + race on probe maps
  10000-49999), `--fork-from`. Full suite 866 passed, 23 skipped.
- Fork gate on the real trunk snapshot at generation 17, copied right after the generation's checkpoint:
  - the 24 ask() draws, the 12 map seeds and the mean text are byte-identical between the trunk code (v1) and
    the arm's start through `evolve7.fork()` (v2);
  - 8 trunk games replayed by v2 without a cache are identical on trips, seconds and commands, with 0 rejected draws.
  - Records: `final/gp7/fork/draws.json`, `final/gp7/fork/games8.json`.
- From gen 17, both arms run concurrently on 5 workers each:
  - cma-7 resumed from its own checkpoint in `../mm-cma7` (gp7-v1, 6b80889);
  - gp-7 runs in `../mm-gp7arm` (gp7-v2), stop-at 2026-11-19 01:22.
  - Both keep the trunk's ledger (5,076 games at the fork).

**gp-7 epoch dry run, 2026-11-15 18:45 (before the first real epoch at the end of the arm's gen 21).**
- Why: every earlier check ran with empty slots.
- Setup: the arm's code (gp7-v2), its live state (read only), its real gen-17 trend-monitor records (12 games,
  2,133 decisions), run from a scratch folder.
- Proposals and screen:
  - 60 proposals; 2 survived the zero-game screen, both target-slot trees: `sub(octile, shop_demand)` (w0 0.107) and
    `add(neg(min(shop_overcrowded, octile)), neg(mul(octile, detour_ratio)))` (w0 0.073).
  - Their scales come from the real spreads (0.867, 0.581).
  - The inserted spaces round-trip through the checkpoint JSON, and the `tslot=` trailers parse.
- One real game per text (mean and each proposal at ±w0) on training seed 964, not a probe seed:
  - all 5 games completed, with 0 rejected draws;
  - the mean's game is identical to the arm's own cached game on that seed (2,167 trips, 1,965.85 s).
- Record: `final/gp7/fork/epoch_dry.json`. The probe counter was not touched.
- Decision records take about 300 KB per generation (about 12 MB to T_stop).

**Gen 17, first generation after the fork: per-arm trend guard, 2026-11-15 19:32.**

| Arm | Gen | Pop avg | Pop best | TM mean | σ | Cut | Charged | Played | Minutes | Rolling 3 TM | Guard (≥ 997.9) |
|---|---|---|---|---|---|---|---|---|---|---|---|
| cma-7 | 17 | 1218.0 | 1453.8 | 1373.6 | 0.213 | 0 | 300 | 261 (+39 cache) | 75 | 1320.1 | pass |
| gp-7 | 17 | 1218.0 | 1453.8 | 1373.6 | 0.213 | 0 | 300 | 312 | 126 | 1320.1 | pass |

- The two arms are identical on gen 17, as expected: gp-7's slots are empty until its first epoch (end of gen 21),
  and the final mean hash matches (2e8cec27b803841f).
- cma-7 reused 39 games cached by the trunk's interrupted gen 17. gp-7 starts with no cache and also replays the
  12 trend-monitor games with decision logging for the slot screen (12 uncharged games per generation, by design).
- Ledger 5,376 in each arm.

**Gens 18-20 after the fork: per-arm trend guards, 2026-11-15 23:00.**

| Arm | Gen | Pop avg | Pop best | TM mean | σ | Cut | Charged | Played | Minutes | Rolling 3 TM | Guard (≥ 997.9) |
|---|---|---|---|---|---|---|---|---|---|---|---|
| cma-7 | 18 | 1213.7 | 1358.9 | 1429.8 | 0.213 | 0 | 300 | 300 | 86 | 1339.4 | pass |
| cma-7 | 19 | 1074.5 | 1207.1 | 1100.3 | 0.215 | 0 | 300 | 300 | 71 | 1301.2 | pass |
| cma-7 | 20 | 1140.0 | 1295.6 | 1224.2 | 0.218 | 1 | 292 | 292 | 71 | 1251.4 | pass |
| gp-7 | 18 | 1213.7 | 1358.9 | 1429.8 | 0.213 | 0 | 300 | 312 | 124 | 1339.4 | pass |

- gp-7 gen 18 is again identical to cma-7 gen 18 (empty slots; final mean hash 460104c3db4c3bb3).
- Throughput differs between the arms on the same 5 workers each: cma-7 takes 71-86 min per generation,
  gp-7 about 125 min. The 12 logged trend-monitor replays do not explain the gap alone. No code change is made
  mid-run. Ledgers at 23:00: cma-7 6,268, gp-7 5,676 (10.4% apart). Per plan §2.4 both ledgers are reported next
  to the final comparison, the gap is flagged if it stays above 10%, and the curves against charged games give
  the equal-games view.

**gp-7 first epoch (end of the arm's gen 21), 2026-11-16 03:27: nothing inserted.**
- Screen on 10,126 trend-monitor decisions (gens 17-21), empty slots [0, 1, 2, 3]: 60 proposals, 2 kept, both
  target-slot (3) trees: `sub(octile, shop_demand)` (w0 0.106) and a longer `min(sub(gate(octile, 0.25), ...), ...)`
  tree (w0 0.029).
- Race on probe maps 10000-10023 (24 maps, the mean policy vs each tree at ±w0), insertion only if p < 0.1:

| Candidate | Diff vs mean (trips) | p | Inserted |
|---|---|---|---|
| tree 0, +w0 | +62.7 | 0.150 | no |
| tree 0, −w0 | +23.7 | 0.251 | no |
| tree 1, +w0 | −17.9 | 0.703 | no |
| tree 1, −w0 | +45.2 | 0.188 | no |

- Charged 120 games (ledger 6,688). Probe counter now 10024. Next epoch at the end of the arm's gen 26.
- Per-arm trend guards since the last entry (all pass, threshold 997.9):

| Arm | Gen | Pop avg | Pop best | TM mean | σ | Cut | Minutes | Rolling 3 TM | Ledger |
|---|---|---|---|---|---|---|---|---|---|
| cma-7 | 21 | 1132.9 | 1270.8 | 1159.8 | 0.223 | 0 | 71 | 1161.4 | 6,568 |
| cma-7 | 22 | 1195.1 | 1348.8 | 1269.5 | 0.224 | 0 | 83 | 1217.8 | 6,868 |
| cma-7 | 23 | 1241.8 | 1419.0 | 1329.4 | 0.226 | 0 | 83 | 1252.9 | 7,168 |
| gp-7 | 19 | 1074.5 | 1207.1 | 1100.3 | 0.215 | 0 | 103 | 1301.2 | 5,976 |
| gp-7 | 20 | 1140.0 | 1295.6 | 1224.2 | 0.218 | 1 | 104 | 1251.4 | 6,268 |
| gp-7 | 21 | 1132.9 | 1270.8 | 1159.8 | 0.223 | 0 | 101 | 1161.4 | 6,568 (+120 epoch) |

- gp-7 gens 19-21 are identical to cma-7's (slots still empty). The arms stay identical until an insertion.

**gp-7 second epoch (end of the arm's gen 26), 2026-11-16 13:44: nothing inserted.**
- Screen on 10,506 trend-monitor decisions (gens 22-26), empty slots [0, 1, 2, 3]: 60 proposals, 2 kept, both
  target-slot (3) trees: `max(0.107, octile)` (w0 0.042) and
  `min(add(pair_connected, shop_demand), max(octile, shop_overcrowded))` (w0 0.132).
- Race on probe maps 10024-10047, insertion only if p < 0.1:

| Candidate | Diff vs mean (trips) | p | Inserted |
|---|---|---|---|
| tree 0, +w0 | +5.6 | 0.436 | no |
| tree 0, −w0 | +23.6 | 0.379 | no |
| tree 1, +w0 | +24.5 | 0.361 | no |
| tree 1, −w0 | −35.0 | 0.671 | no |

- Charged 120 games (ledger 8,300). Probe counter now 10048. Next epoch at the end of the arm's gen 31.
- Per-arm trend guards since the last entry (all pass, threshold 997.9). gp-7 gens 24-26 are identical to cma-7's
  (slots still empty), so only the minutes and ledger differ:

| Arm | Gen | Pop avg | Pop best | TM mean | σ | Cut | Minutes | Rolling 3 TM | Ledger |
|---|---|---|---|---|---|---|---|---|---|
| cma-7 | 24 | 1156.6 | 1340.3 | 1437.9 | 0.227 | 0 | 81 | 1345.6 | 7,468 |
| cma-7 | 25 | 1102.0 | 1391.9 | 1034.2 | 0.230 | 1 | 72 | 1267.2 | 7,760 |
| cma-7 | 26 | 1175.2 | 1303.4 | 1174.0 | 0.232 | 0 | 80 | 1215.4 | 8,060 |
| cma-7 | 27 | 1133.6 | 1362.0 | 1246.9 | 0.236 | 0 | 79 | 1151.7 | 8,360 |
| cma-7 | 28 | 1058.8 | 1433.8 | 1238.8 | 0.238 | 0 | 71 | 1219.9 | 8,660 |
| cma-7 | 29 | 1078.4 | 1296.6 | 1216.8 | 0.242 | 1 | 68 | 1234.2 | 8,952 |
| cma-7 | 30 | 1136.9 | 1338.3 | 1249.1 | 0.246 | 0 | 78 | 1234.9 | 9,252 |
| cma-7 | 31 | 1265.1 | 1515.4 | 1364.7 | 0.252 | 0 | 86 | 1276.9 | 9,552 |
| gp-7 | 24 | 1156.6 | 1340.3 | 1437.9 | 0.227 | 0 | 120 | 1345.6 | 7,588 |
| gp-7 | 25 | 1102.0 | 1391.9 | 1034.2 | 0.230 | 1 | 102 | 1267.2 | 7,880 |
| gp-7 | 26 | 1175.2 | 1303.4 | 1174.0 | 0.232 | 0 | 115 | 1215.4 | 8,180 (+120 epoch) |

**Diagnostics (zero games, read-only), 2026-11-16 20:30: why gp-7 equals cma-7 and why the scores plateau.**
Nothing in the running arms was changed. Scripts ran from a scratch folder against the arms' records and caches.
- **Selection signal (cma-7, gens 0-35).** The split-half rank correlation of candidates (6 maps vs the other 6,
  same generation) averages 0.18. The SD of candidates' 12-map means is about 110, against about 93 of map noise,
  so the true candidate spread is about 60 and a 12-map ranking has a reliability near 0.3. The trend-monitor mean
  has not moved since about gen 10, and σ is rising (0.21 to 0.26). Read: a weak-signal plateau, not convergence.
- **The screen only ever races the target slot.** Epoch 2 re-run offline (deterministic, same 2 kept): 26 of the 60
  proposals pass (target 8, priority 7, hold 6, cost 5), but the key `w0 × spread` puts all target trees first and
  cost is ranked last by construction, so with KEEP = 2 priority, hold and cost never race.
- **The raced trees are one idea.** Regressed within decision on the target head's terms, the 4 raced trees have
  R² 0.08-0.27 (not redundant with the head). Adding `octile` raises R² to 1.0, 0.46, 0.98 and 0.88: three of four
  are essentially "add pair distance". Both signs of the same tree gained (+62.7/+23.7, +5.6/+23.6), which fits a
  near-zero effect. The target head does have leverage: pair routes are 36% of built routes (9.9% of decisions).
- **The race cannot detect realistic gains.** On the probe maps, the paired SD of candidate minus mean is 160-380
  trips, close to the map SD (about 300): a small weight change gives a nearly independent game, so pairing helps
  little. SE on 24 maps is 33-78; detecting +30 at one-sided p < 0.1 with 80% power needs about 350 maps.
- **The speed gap is not code.** Empty slots run the same code as v1 on unlogged games (the v2 diff only adds work
  when a slot is filled or logging is on), and Python CPU per game is equal (0.22-0.23 min). gp-7's simulator hosts
  use about 38% more CPU time per game (1.52 vs 1.10 min) for identical games. Likely cause: core placement on the
  M4 (4 performance and 6 efficiency cores, load about 11). Unverified. The screen itself takes 91 s per epoch.

**gp-7 third epoch (end of the arm's gen 31), 2026-11-16 23:42: nothing inserted.**
- 10,560 records, empty slots [0, 1, 2, 3], 60 proposals. The 2 kept are again target-slot trees built on `octile`:
  `add(pair_connected, add(pair_connected, octile))` (w0 0.031) and `pdiv(shop_demand, add(pair_connected, octile))`
  (w0 0.440).
- Race on probe maps 10048-10071: tree 0 +15.4 (p 0.412) and −84.4 (p 0.961); tree 1 −16.2 (p 0.601) and +20.3
  (p 0.313). Charged 120 games (ledger 9,912). Probe counter now 10072. Next epoch at the end of gen 36.
- Per-arm trend guards since the last entry (all pass, threshold 997.9):

| Arm | Gen | Pop avg | Pop best | TM mean | σ | Cut | Minutes | Rolling 3 TM | Ledger |
|---|---|---|---|---|---|---|---|---|---|
| cma-7 | 32 | 1194.6 | 1479.4 | 1268.2 | 0.256 | 0 | 88 | 1294.0 | 9,852 |
| cma-7 | 33 | 1271.8 | 1432.0 | 1320.2 | 0.259 | 0 | 92 | 1317.7 | 10,152 |
| cma-7 | 34 | 1180.8 | 1364.7 | 1352.3 | 0.262 | 0 | 82 | 1313.6 | 10,452 |
| cma-7 | 35 | 1169.8 | 1450.3 | 1109.4 | 0.264 | 0 | 81 | 1260.7 | 10,752 |
| cma-7 | 36 | 1232.9 | 1372.2 | 1361.8 | 0.269 | 0 | 83 | 1274.5 | 11,052 |
| cma-7 | 37 | 1238.1 | 1393.1 | 1202.6 | 0.273 | 0 | 81 | 1224.6 | 11,352 |
| cma-7 | 38 | 1235.1 | 1493.0 | 1320.1 | 0.274 | 1 | 84 | 1294.8 | 11,644 |
| gp-7 | 27 | 1133.6 | 1362.0 | 1246.9 | 0.236 | 0 | 112 | 1151.7 | 8,600 |
| gp-7 | 28 | 1058.8 | 1433.8 | 1238.8 | 0.238 | 0 | 104 | 1219.9 | 8,900 |
| gp-7 | 29 | 1078.4 | 1296.6 | 1216.8 | 0.242 | 1 | 97 | 1234.2 | 9,192 |
| gp-7 | 30 | 1136.9 | 1338.3 | 1249.1 | 0.246 | 0 | 114 | 1234.9 | 9,492 |
| gp-7 | 31 | 1265.1 | 1515.4 | 1364.7 | 0.252 | 0 | 124 | 1276.9 | 9,792 (+120 epoch) |

**gp-7 fourth epoch (end of the arm's gen 36), 2026-11-17 10:49: nothing inserted.**
- 10,522 records, empty slots [0, 1, 2, 3], 60 proposals. The 2 kept are target-slot trees built on `octile` for the
  fourth epoch running: `if_gt(0.4, pair_connected, 2.0, octile)` (w0 0.043) and
  `sub(sub(octile, detour_ratio), neg(detour_ratio))` (w0 0.061).
- Race on probe maps 10072-10095: tree 0 +64.9 (p 0.148) and +22.5 (p 0.388); tree 1 −18.1 (p 0.620) and −54.4
  (p 0.807). Charged 120 games (ledger 11,532). Probe counter now 10096. Next epoch at the end of gen 41.
- Per-arm trend guards since the last entry (all pass, threshold 997.9):

| Arm | Gen | Pop avg | Pop best | TM mean | σ | Cut | Minutes | Rolling 3 TM | Ledger |
|---|---|---|---|---|---|---|---|---|---|
| cma-7 | 39 | 1120.4 | 1418.7 | 1284.1 | 0.274 | 0 | 78 | 1268.9 | 11,944 |
| cma-7 | 40 | 1166.7 | 1382.9 | 1209.2 | 0.276 | 0 | 79 | 1271.1 | 12,244 |
| cma-7 | 41 | 1252.6 | 1433.9 | 1295.2 | 0.281 | 0 | 89 | 1262.9 | 12,544 |
| cma-7 | 42 | 1283.3 | 1432.4 | 1388.2 | 0.284 | 1 | 88 | 1297.6 | 12,836 |
| cma-7 | 43 | 1286.5 | 1471.3 | 1114.3 | 0.288 | 0 | 89 | 1265.9 | 13,136 |
| cma-7 | 44 | 1205.1 | 1415.2 | 1306.1 | 0.290 | 0 | 84 | 1269.5 | 13,436 |
| cma-7 | 45 | 1245.4 | 1451.9 | 1341.2 | 0.291 | 0 | 89 | 1253.9 | 13,736 |
| cma-7 | 46 | 1163.4 | 1378.4 | 1210.2 | 0.289 | 0 | 81 | 1285.9 | 14,036 |
| gp-7 | 32 | 1194.6 | 1479.4 | 1268.2 | 0.256 | 0 | 128 | 1294.0 | 10,212 |
| gp-7 | 33 | 1271.8 | 1432.0 | 1320.2 | 0.259 | 0 | 133 | 1317.7 | 10,512 |
| gp-7 | 34 | 1180.8 | 1364.7 | 1352.3 | 0.262 | 0 | 120 | 1313.6 | 10,812 |
| gp-7 | 35 | 1169.8 | 1450.3 | 1109.4 | 0.264 | 0 | 116 | 1260.7 | 11,112 |
| gp-7 | 36 | 1232.9 | 1372.2 | 1361.8 | 0.269 | 0 | 121 | 1274.5 | 11,412 (+120 epoch) |

**gp-7 fifth epoch (end of the arm's gen 41), 2026-11-17 21:41: nothing inserted.**
- 10,714 records, empty slots [0, 1, 2, 3], 60 proposals. The 2 kept are target-slot trees again, this time on
  `detour_ratio` rather than `octile`: `mul(min(sub(shop_overcrowded, shop_overcrowded), mul(-0.45, detour_ratio)),
  neg(neg(pair_connected)))` (w0 0.210; `sub(x, x)` is 0, so this is about `-0.45·detour_ratio·pair_connected`) and
  `mul(detour_ratio, max(shop_demand, 0.085))` (w0 1.097).
- Race on probe maps 10096-10119: tree 0 −9.9 (p 0.564) and −25.7 (p 0.612); tree 1 −43.5 (p 0.688) and +10.7
  (p 0.438). Charged 120 games (ledger 13,144). Probe counter now 10120. Next epoch at the end of gen 46.
- gp-7 still has every slot empty, so its generations reproduce cma-7's exactly (gp-7 37-41 = cma-7 37-41).
- Per-generation CSV of every training game: `evolved_rules/ops/games_csv7.py` → `output/evolved_rules/games/games7.csv`
  (self-check against generations.jsonl passes).
- Per-arm trend guards since the last entry (all pass, threshold 997.9):

| Arm | Gen | Pop avg | Pop best | TM mean | σ | Cut | Minutes | Rolling 3 TM | Ledger |
|---|---|---|---|---|---|---|---|---|---|
| cma-7 | 47 | 1289.9 | 1556.2 | 1482.4 | 0.286 | 0 | 95 | 1344.6 | 14,336 |
| cma-7 | 48 | 1184.1 | 1335.2 | 1264.6 | 0.281 | 0 | 83 | 1319.1 | 14,636 |
| cma-7 | 49 | 1213.1 | 1366.4 | 1349.6 | 0.280 | 0 | 82 | 1365.5 | 14,936 |
| cma-7 | 50 | 1269.6 | 1476.2 | 1122.1 | 0.281 | 0 | 91 | 1245.4 | 15,236 |
| cma-7 | 51 | 1222.3 | 1444.0 | 1348.5 | 0.280 | 0 | 82 | 1273.4 | 15,536 |
| cma-7 | 52 | 1311.3 | 1547.8 | 1282.7 | 0.283 | 0 | 93 | 1251.1 | 15,836 |
| cma-7 | 53 | 1264.7 | 1422.8 | 1192.7 | 0.288 | 0 | 88 | 1274.6 | 16,136 |
| cma-7 | 54 | 1184.7 | 1372.0 | 1143.2 | 0.293 | 1 | 84 | 1206.2 | 16,428 |
| gp-7 | 37 | 1238.1 | 1393.1 | 1202.6 | 0.273 | 0 | 118 | 1224.6 | 11,832 |
| gp-7 | 38 | 1235.1 | 1493.0 | 1320.1 | 0.274 | 1 | 119 | 1294.8 | 12,124 |
| gp-7 | 39 | 1120.4 | 1418.7 | 1284.1 | 0.274 | 0 | 118 | 1268.9 | 12,424 |
| gp-7 | 40 | 1166.7 | 1382.9 | 1209.2 | 0.276 | 0 | 116 | 1271.1 | 12,724 |
| gp-7 | 41 | 1252.6 | 1433.9 | 1295.2 | 0.281 | 0 | 130 | 1262.9 | 13,024 (+120 epoch) |

**gp-7 sixth epoch (end of the arm's gen 46), 2026-11-18 08:46: nothing inserted.**
- 10,942 records, empty slots [0, 1, 2, 3], 60 proposals. The 2 kept are target-slot trees on `octile` again:
  `sub(shop_overcrowded, octile)` (w0 4.7e-8) and `pdiv(octile, shop_demand)` (w0 0.0027).
- Race on probe maps 10120-10143: tree 0 0.0 (p 1.0) and 0.0 (p 1.0); tree 1 −32.0 (p 0.664) and +27.4
  (p 0.312). Charged 120 games (ledger 14,756). Probe counter now 10144. Next (last before T_stop) epoch at the end
  of gen 51.
- **Wasted race:** tree 0's two arms played games identical to the baseline (difference exactly 0). Its w0 of
  4.7e-8 passed the screen (10% of logged decisions change at that weight, most likely by breaking exact ties), but a
  weight that small has no effect in play, very likely because policy texts carry 4 decimals and it rounds to 0. So
  48 of the 120 race games could not have found anything. Not fixed in the running arm (frozen); noted for after
  Nov 19 (screen should require w0 to survive text rounding).
- Per-arm trend guards since the last entry (all pass, threshold 997.9):

| Arm | Gen | Pop avg | Pop best | TM mean | σ | Cut | Minutes | Rolling 3 TM | Ledger |
|---|---|---|---|---|---|---|---|---|---|
| cma-7 | 55 | 1242.3 | 1430.6 | 1358.0 | 0.295 | 0 | 81 | 1231.3 | 16,728 |
| cma-7 | 56 | 1311.1 | 1631.2 | 1302.2 | 0.296 | 0 | 94 | 1267.8 | 17,028 |
| cma-7 | 57 | 1188.3 | 1346.0 | 1142.2 | 0.300 | 0 | 78 | 1267.5 | 17,328 |
| cma-7 | 58 | 1274.2 | 1447.2 | 1249.8 | 0.303 | 0 | 81 | 1231.4 | 17,628 |
| cma-7 | 59 | 1156.4 | 1309.0 | 1151.0 | 0.304 | 0 | 81 | 1181.0 | 17,928 |
| cma-7 | 60 | 1213.1 | 1590.9 | 1409.2 | 0.306 | 0 | 85 | 1270.0 | 18,228 |
| cma-7 | 61 | 1210.8 | 1421.2 | 1256.3 | 0.307 | 0 | 79 | 1272.2 | 18,528 |
| cma-7 | 62 | 1147.1 | 1346.6 | 1195.9 | 0.306 | 0 | 78 | 1287.1 | 18,828 |
| gp-7 | 42 | 1283.3 | 1432.4 | 1388.2 | 0.284 | 1 | 128 | 1297.6 | 13,436 |
| gp-7 | 43 | 1286.5 | 1471.3 | 1114.3 | 0.288 | 0 | 131 | 1265.9 | 13,736 |
| gp-7 | 44 | 1205.1 | 1415.2 | 1306.1 | 0.290 | 0 | 122 | 1269.5 | 14,036 |
| gp-7 | 45 | 1245.4 | 1451.9 | 1341.2 | 0.291 | 0 | 129 | 1253.9 | 14,336 |
| gp-7 | 46 | 1163.4 | 1378.4 | 1210.2 | 0.289 | 0 | 115 | 1285.9 | 14,636 (+120 epoch) |

**gp-7 seventh and last epoch (end of the arm's gen 51), 2026-11-18 19:53: nothing inserted.**
- 11,065 records, empty slots [0, 1, 2, 3], 60 proposals. The 2 kept are target-slot trees again:
  `neg(add(octile, -0.55))` (w0 4.66e-8) and `pdiv(min(0.32, shop_demand), mul(detour_ratio, pair_connected))`
  (w0 0.406).
- Race on probe maps 10144-10167: tree 0 0.0 (p 1.0) and 0.0 (p 1.0); tree 1 −151.0 (p 0.958) and −29.6 (p 0.633).
  Charged 120 games (gp-7 ledger 16,376). Probe counter now 10168. No further epoch fits before T_stop.
- **Second no-op race.** w0 = 4.66e-8 is exactly W_MAX / 2^30 = 50 / 2^30, the floor of `_w0`'s 30-step bisection:
  the tree changes at least 10% of logged decisions at any weight above zero (it only breaks exact ties). Such a
  weight rounds to 0 in the 4-decimal text, so the race games equal the baseline. As in epoch 6, 48 of 120 race
  games could not find anything. Running arm left frozen.
- gp-7 over all 7 epochs: 420 proposals, 14 raced trees (28 arms), 0 inserted, 840 games charged. Every slot
  stayed empty, so gp-7's final mean equals what cma-7's would be at the same generation.
- Per-arm trend guards since the last entry (all pass, threshold 997.9):

| Arm | Gen | Pop avg | Pop best | TM mean | σ | Cut | Minutes | Rolling 3 TM | Ledger |
|---|---|---|---|---|---|---|---|---|---|
| cma-7 | 63 | 1236.6 | 1501.4 | 1223.8 | 0.306 | 0 | 88 | 1225.3 | 19,128 |
| cma-7 | 64 | 1198.7 | 1351.1 | 1224.4 | 0.304 | 0 | 81 | 1214.7 | 19,428 |
| cma-7 | 65 | 1205.7 | 1389.5 | 1227.7 | 0.300 | 0 | 90 | 1225.3 | 19,728 |
| cma-7 | 66 | 1242.0 | 1374.3 | 1265.2 | 0.300 | 0 | 79 | 1239.1 | 20,028 |
| cma-7 | 67 | 1234.0 | 1353.3 | 1251.5 | 0.296 | 0 | 85 | 1248.1 | 20,328 |
| cma-7 | 68 | 1255.7 | 1434.2 | 1370.7 | 0.296 | 0 | 85 | 1295.8 | 20,628 |
| cma-7 | 69 | 1219.8 | 1432.6 | 1305.3 | 0.295 | 0 | 92 | 1309.2 | 20,928 |
| cma-7 | 70 | 1169.1 | 1379.0 | 1160.6 | 0.295 | 0 | 80 | 1278.9 | 21,228 |
| gp-7 | 47 | 1289.9 | 1556.2 | 1482.4 | 0.286 | 0 | 137 | 1344.6 | 15,056 |
| gp-7 | 48 | 1184.1 | 1335.2 | 1264.6 | 0.281 | 0 | 123 | 1319.1 | 15,356 |
| gp-7 | 49 | 1213.1 | 1366.4 | 1349.6 | 0.280 | 0 | 118 | 1365.5 | 15,656 |
| gp-7 | 50 | 1269.6 | 1476.2 | 1122.1 | 0.281 | 0 | 132 | 1245.4 | 15,956 |
| gp-7 | 51 | 1222.3 | 1444.0 | 1348.5 | 0.280 | 0 | 119 | 1273.4 | 16,256 (+120 epoch) |

**T_stop: both runs ended `budget`, 2026-11-19 00:06-00:07 (stop_at 01:22; no further generation could finish).**
- cma-7: 74 generations (0-73), ledger 22,128 games. gp-7: 54 generations (0-53), ledger 16,976 games, including
  the 17 shared trunk generations and 840 race games. **The ledgers differ by 23% (more than 10%, plan 2.4):** gp-7
  had about 38% more CPU per game on the same 5 workers, so it played fewer generations in the same time.
- Final in-bounds means: cma-7 `8b38684b600cb458` (after gen 73), gp-7 `e8b8b4cad3d5b71c` (after gen 53). gp-7 never
  inserted a tree, so its final mean is cma-7's own gen-53 mean.
- Frozen for validation and test: commit 6b80889 (`cma7-launch`), see `final/gp7/FREEZE.md`.
- Last trend guards (all pass, threshold 997.9):

| Arm | Gen | Pop avg | Pop best | TM mean | σ | Cut | Minutes | Rolling 3 TM | Ledger |
|---|---|---|---|---|---|---|---|---|---|
| cma-7 | 71 | 1202.5 | 1374.0 | 1174.4 | 0.297 | 0 | 81 | 1213.4 | 21,528 |
| cma-7 | 72 | 1305.6 | 1508.4 | 1353.8 | 0.299 | 0 | 89 | 1229.6 | 21,828 |
| cma-7 | 73 | 1292.0 | 1477.0 | 1289.9 | 0.299 | 0 | 90 | 1272.7 | 22,128 |
| gp-7 | 52 | 1311.3 | 1547.8 | 1282.7 | 0.283 | 0 | 131 | 1251.1 | 16,676 |
| gp-7 | 53 | 1264.7 | 1422.8 | 1192.7 | 0.288 | 0 | 123 | 1274.6 | 16,976 |

**Validation pick (plan 2.2), 2026-11-19 01:55: C\* = gp-7 final (`e8b8b4cad3d5b71c`).**
- 200 validation maps 1550-1749, each challenger paired with L's pre-played games. Paired mean difference vs L:
  x0\* +147.5, cma-7 final +329.2, gp-7 final +352.8. This is the selection only; validation is not the result.
- gp-7 final is cma-7's own gen-53 mean, so the pick is between two points of one search path. Gen 53 beat gen 73
  by 23.6 on these maps (the plan 2.4 secondary, not yet tested).
- The test (C\* on 6100-6999, one look, one-sided paired t at 0.05) started at 01:55 automatically.

**Test (plan 2.3), 2026-11-19 01:55-05:07, looked at once: headline = gp-7 final (`e8b8b4cad3d5b71c`), adopted over L.**
- C\* played all 900 test maps 6100-6999 (9 chunks of 100, 0 failed), so n = 900. Paired with L's pre-played games
  on the same maps; decided by `stats7.decide_headline`, unchanged since 4453544. Record: `final/gp7/headline7.json`.
- **Paired mean difference vs L: +256.5 trips** (SD 438.0, SE 14.6), one-sided t = 17.57, p = 6.4e-60.
  BCa 90% [232.2, 280.5] (one-sided 95% lower bound 232.2); Wilcoxon one-sided p = 4.3e-58. gp-7 final beat L on
  682 of 900 maps (1 tie).

| Policy (test 6100-6999, n = 900) | Mean (average) | Median | Best | Worst | SD |
|---|---|---|---|---|---|
| gp-7 final (headline) | 1243.2 | 1245.5 | 2503 | 151 | 352.5 |
| L = cma-1 3-tree | 986.7 | 995.5 | 1967 | - | - |
| hand | 569.6 | - | - | - | - |

- L's 1021.2 was its mean on the 200-map L-selection screen (plan 1). On these 900 test maps L averages 986.7, so
  the paired +256.5 is the comparison to quote (+26.0% over L on the same maps).
- **Secondaries (plan 2.4, Holm over 2):**
  - Headline vs hand on test: +673.6 (BCa 90% [652.5, 694.9]), Holm-adjusted p = 5.6e-276.
  - gp-7 final vs cma-7 final on validation, two-sided: +23.7 (SD 450.5, BCa 95% [-38.1, 85.9]), p = 0.458
    (Holm 0.458); gp-7 ahead on 109 of 200 maps. **No detectable difference.** gp-7 final is cma-7's own gen-53
    mean (gp-7 inserted no tree), so this compares two points of one search path, not two methods. The ledgers
    differ by 23% (16,976 vs 22,128 charged games), more than the 10% the plan flags.
- Both training runs ended `budget`, not converged.

**Write-up and final records, 2026-11-19: [`final/gp7/README.md`](final/gp7/README.md).**
- `final/gp7/` now holds the per-map test and validation games, both runs' generations/config/status/final means,
  gp-7's epoch records and the headline script's output. `final/gp7/runs/*/generations.jsonl` has one line for
  every generation of both runs, with the population average next to the best (the per-generation table first
  written from them is in the repository history at `1a479f24`). They also give gp-7 gens 22-23, which had no
  rows above. Their values are identical to cma-7's.
- Check: gp-7 gens 0-53 match cma-7 row by row (maps, trend-monitor hash, population average and best).
- Test descriptive: gp-7 final builds 257.7 road tiles per game against L's 169.1, at 4.76 vs 5.78 trips per tile.
  Its gain comes from building and using more road.

## 2026-11-21 to 2026-11-25: gp-8 / cma-8, four cities on simulator f35-keyed

Plan values, freeze and evaluation rule: `final/gp8/FREEZE.md`; every number: `final/gp8/headline8.json`
(`ops/headline8.py` over the C\* run folders and `gp8/baselines/`). cma-8 = cma-7's method on Los Angeles, Beijing,
Tokyo and Dar es Salaam, started from B7 (gp-7 final), 100 generations (ledger 29,992), ended `budget`. C\* = its
final in-bounds mean. London was left out because its smoke game failed (6 trips).

- **Headline (one look, 800 test maps 9600-9799 x 4 cities):** C\* − B7 **+33.8** (SE 12.2), one-sided p 0.0029,
  BCa 90% [14.0, 54.2]. C\* 1092.3 vs B7 1058.5.
- **Per city (Holm over 5):** Beijing +97.7 (Holm p 0.004), Dar es Salaam +68.7 (0.014), Los Angeles −22.5 (0.96),
  Tokyo −8.6 (0.96). The gain comes from Beijing and Dar es Salaam; on LA and Tokyo B7 is numerically ahead and the
  result is inconclusive.
- **Tools ablation (validation):** C\* − (C\* with lights and roundabouts off) +0.005 trips; C\* places 0 lights and
  0.0025 roundabouts per game, so the tools are unused.
- A later external check on 24 fresh maps reversed the ordering (−146.0, CI [−310.1, +10.1]); see
  `docs/training/gp8-external-test-2026-12-01/`.

## 2026-11-30: gp-10 Stage 0 results and the night pilot

Scripts and game records: `analysis/gp10/` (the night's full decision log, `analysis/gp10/README.md`, is in the
repository history at `514e7e8a`). Start formula f0 = C*
(gp-8's final formula), simulator `2026-11-21.f35-keyed`. All seeds from the training range (Stage 0: 1-32;
validation of the pilot: 300-349); no test or validation-B seeds.

- **Stage 0 (lean, 128 maps, 1,096 twins, 0 check failures).** Laptop (Windows x86), M4 (macOS arm64) and the
  32-worker machine (Linux x86) play identical games. Replay costs ~7% of live play. A one-decision nudge moves final
  trips by SD ~230-250. S0.6(ii) and S0.7 fail, so by the plan's rules the in-game judge K is dropped.
- **Night pilot (pre-registered).** The one promising mid-game swap (C*'s priority tree <- gp-3's, +45 on the Stage 0
  maps) gave -14.2 (SE 17.8) on 200 fresh maps. 10 donor-tree swaps at minute 5 reduce to 6 distinct acting swaps;
  none is positive (upgrade <- gp-3: -219; replicated at -194 on fresh maps, -94 from minute 10).
- **Mechanism.** Twin games make the same trips minute by minute; 92-98% of an edit's final effect is in which game
  ends first.
- **Judges.** Oracle and trained judges (ridge, boosted trees, random forest, MLP, k-NN) explain <= 3% of which games
  an edit hurts even when they see the unchanged twin, <= 0.4% without it. Boosted-tree reference model: partial rho
  0.57 (bar 0.7). Late switching (minute 15) does not help: same chaos, smaller effects.
- **Recommendation (for review):** a measurement paper on in-episode credit; defer judge-off schedule evolution.
- **Afternoon follow-ups (same record, D11-D18).** Trained and nonlinear judges (ridge, boosted trees, random forest,
  MLP, k-NN) explain <= 3% even with the twin; boosted-tree reference model partial rho 0.57 (bar 0.7). cma-1 as start
  formula: same chaos relative to score (SD/mean 0.20 vs 0.23), judge at 0% within 10 min; cma-1 scores 882 vs C*'s
  1062 on the same maps (its 1021 was on f34). Late switching (minute 15) lowers signal-to-noise. Random GP mutations
  of C* (10 mutants, 100-152 maps each, laptop + M4 + M1, which plays identical games too): 8 of 10 change no or almost
  no decision; the two that act lean slightly negative (-36 SE 28, -28 SE 17). On 241 acting mutant games a deployable
  judge ranks hurt games at chance (AUC ~0.53). Next step proposed: the judge-free trigger switch
  (`plans/2026-11-30-gp10-trigger-growth-rule-plan.md`, repository history at `6ec54e29`); its gate and the
  late-game pilot are in the next entry.

## 2026-12-02 to 2026-12-03: gp-10 trigger gate and late-game pilot

Full record: [`g10/PILOT.md`](g10/PILOT.md); frozen gate output in `g10/frozen/`. Simulator `2026-11-21.f35`.

- **Trigger gate (frozen 2026-12-02, before any validation game).** R1 tables of twins switching C\*'s trees to a
  donor tree at fixed minutes, 4 cities, search seeds 400-437 (152 maps, 88 cells), selection seeds 438-449. Best
  time-only cell: gp-3's priority tree from minute 19, **+12.96** trips vs C\* (bar +20). Sign-flip null of the best
  cell: median 38.70, 95th percentile 80.34 (p 0.95); hindsight bound 374.16 vs null median 443.84 (p 0.9988). The
  best cell is below the null median, so by amendment A2 R4 was skipped (`run_r4: false`).
- **Late-game pilot (exploratory, one hold-out, not replicated).** CMA-ES scaled four weight groups of C\*'s priority
  tree for play from minute 15, trained on seeds 400-449 (4 generations). Hold-out 80075-80149 x 4 cities, 275 maps
  still running at minute 15: trained − C\* **−5.3 (SE 5.6), one-sided p 0.83**; gp-3's tree − C\* −7.2 (SE 12.9);
  trained − gp-3 +1.8 (SE 13.4). Training-map scores (best +13, population average +6.7) did not carry over. Two
  stop-rule changes came after training-map lines were seen, and a second hold-out was dropped before any result
  was read; both are disclosed in `g10/PILOT.md`.
