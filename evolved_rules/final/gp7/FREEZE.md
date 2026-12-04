# gp-7 / cma-7 challenger freeze (plan 2.2), 2026-11-19 00:12 (commit 4982e73), before any validation game (first one started 00:13)

Both runs ended with status **budget** ("stop time 2026-11-19T01:22 reached"): cma-7 at 00:06:43 after 74
generations (0-73), gp-7 at 00:07:43 after 54 (0-53). Each stopped early because no further generation could finish
before T_stop.

**Frozen commit: `6b80889` (tag `cma7-launch`, gp7-v1)**, worktree `../mm-gp7-final` (detached, clean), host DLL of
the main clone (simulator 2026-11-10.f34, `simulation/` unchanged since b96d98d). The plan does not name the commit.
Why this one:
- x0\* and cma-7 were played by this code.
- gp-7's final text has no slot trailer, because no tree was ever inserted, so it is a pure v1 text.
- The fork gate showed v2 = v1 on empty slots (byte-identical draws, texts and games). gp-7's post-fork
  generations reproduce cma-7's to the digit.

Pipeline check: x0\* played through `evaluate` in this worktree on training seed 138 gives 1157 trips, the same as
its recorded gen-0 trend-monitor game. Cap 3600 s, the same as L's pre-play and the runs.

| Challenger | File | Canonical text hash | Origin |
|---|---|---|---|
| x0\* | `challengers/x0star.txt` | `7bf3469481eb3fb9` | screen (pre-registration) |
| cma-7 final | `challengers/cma7_final.txt` | `8b38684b600cb458` | in-bounds mean after gen 73 |
| gp-7 final | `challengers/gp7_final.txt` | `e8b8b4cad3d5b71c` | in-bounds mean after gen 53 |

gp-7 final's hash equals cma-7's gen-53 `final_mean_hash`, so gp-7 final is literally cma-7's mean at gen 53.

The rule is `stats7.decide_headline`, unchanged since 4453544. The pick is `ops/pick7.py`: validation 1550-1749 for
the three challengers vs L's pre-played games. The test (C\* on 6100-6999, up to 900, never below 400) is one look.
The queue is `output/evolved_rules/ops/valtest.sh` under the watchdog, and no chunk starts after 07:38.

## Appendix: frozen setup (lifted 2026-12-04 from the gp-7 run-setup notes, sections 4, 6 and 7, at commit bbfda8f8)

These values were fixed and committed before cma-7 launched, except the outcomes in the last table, which were
recorded as each gate or step finished. The decision rule itself is in `PREREGISTRATION.md`.

### Gates before launch (setup notes, section 4)

- **Worker sweep.** L played on LA 5200-5299 (close-out maps, already played) from a `gp6-final` worktree at
  W = 10, 9, 8 and 4 workers, the same 100 seeds each. Throughput = 100 / wall hours. Rule: the fastest W whose peak
  RAM stays below 80%; R0 = games/h at that W.
- **D1, determinism against the old machine.** L on 5100-5159 from `gp6-final`, compared per seed (trips, seconds,
  commands) with the committed close-out games in `evolved_rules/closeout/gp6/c6-cma1-3tree/`. Pass = identical. A
  fail would have been recorded, and numbers would never be compared across machines. `config.commit` must equal
  the gp6-final hash.
- **D2, repeatability.** 5100-5109 replayed; must equal D1 on those seeds, otherwise stop (caching and pairing
  invalid).
- **L pre-play, in this order, by the `gp6-final` code** (`ops/battery7.py`: chunks of 100 seeds, restartable,
  never prints scores): L on the screen maps 3300-(3299+n_s); L on test 6100-6999; L on validation
  1550-(1549+n_val); hand on test 6100-6999. Each chunk's `config.commit` is checked against the gp6-final hash.
  Scores were not read until used.

### Budget table (setup notes, section 6, committed before launch)

| Item | Value |
|---|---|
| Machine | Mac mini, Apple M4 (10 cores: 4 performance + 6 efficiency), 16 GB, macOS 15.6, arm64. The setup notes were written for a Windows x64 machine; the runs moved to this one before any game. |
| UTC offset | UTC+02:00; all times local |
| W and sweep | **W = 10.** W=10: 754 s, 477.4 games/h (min free RAM 60%); W=9: 911 s, 395.1; W=8: 881 s, 408.6; W=4: 1344 s, 267.8. Peak RAM use <= 40%. |
| R0 | 477.4 games/h; planning rate for new code R = 0.85 R0 / 1.25 = 324.6 games/h |
| Ladder rung | R0 > 250: cma-7 trunk + gp-7 fork |
| n_s | 300 (5 x 300 / R = 4.6 h <= 7 h) |
| n_val | 200 (R >= 150) |
| n_test (target) | 900 (k = 3 challengers: G_post = 3 x 200 + 900 = 1,500 games, G_post / R = 4.6 h <= 14 h) |
| (lambda, m) | (24, 12): about 277 games per generation for cma-7 and about 301 for gp-7, both >= 25 generations at the latest allowed launch |
| T_stop (initial) | 2026-11-19 01:22 = T_freeze - G_post / R - 2 h; may only move earlier |
| T_freeze | 2026-11-19 08:00 |

Derived: the L pre-play queue is n_s + n_val + 900 + 900 hand = 2,300 games (about 4.8 h at R0); the screen is
5 points x 300 = 1,500 games (about 4.6 h at R). No 100-seed chunk of new code starts after 07:38 on Nov 19.

### Outcomes, as recorded at each step (setup notes, section 7)

| Step | Outcome |
|---|---|
| Setup tests on the run machine | 801 passed, 23 skipped; no skip names a missing DLL, verifier or remote (16 = no f34 fingerprints, 1 = slow tests, 5 = Windows-only paths, 1 = a file not in the carry-over) |
| Worker sweep, D1, D2 | W = 10, R0 = 477.4. **D1 pass:** identical to the old machine's close-out games on all 60 seeds (trips, seconds, commands), `config.commit` = gp6-final; the sweep's own 100 games on 5200-5299 were also identical. **D2 pass:** identical on all 10 seeds |
| Identity gates (1), (3), edge-cost unit, text round trip | pass (4453544): (1) and (3) 20/20 identical on 5100-5119, 0 rejected draws; `tests/test_gp7.py` 38 pass |
| x0 calibration | pair-open 9.8%, evo-built 3.0% (3 rounds x 8 games on 5300-5323; pooled 9.6% / 3.1%); theta = 0 s, Bypass c = 0.266 |
| Screen | n_s = 300; x0\* = **Fast** (as screened, lights off); eligible route points Fast and Bypass; scales from 233,029 logged decisions; space hash `fc79267c218669ba`, x0\* text hash `7bf3469481eb3fb9`. Bug gate: 1 rejected draw in 1,500 screen games (Fast, seed 3332): a house spawned on a route between two of its draw commands (shared executor, also L's); no code change (`launch/bug-check.md`) |
| linear.py identity (4), evolve7, stats7, smoke | pass; (4) 20/20 identical with the frozen space on a clean worktree of `fa7010c` (gp7-v1), 0 rejected draws; smoke killed twice and resumed, 3 generations identical |
| Pre-registration | commit `6b80889`, tag `cma7-launch` |
| cma-7 launch | 2026-11-14 23:10, W 10, lambda 24, m 12, sigma0 0.3, seed 1, `--log-gen0`, stop-at 2026-11-19 01:22; config commit 6b80889, dirty false, gp7-v1 |
| gp-7 fork | at generation 17 (2026-11-15 17:26), code gp7-v2 `0000650`; full suite 866 passed, 23 skipped. Fork gate on the trunk snapshot: the 24 ask() draws, the 12 seeds and the mean text byte-identical between v1 and v2, and 8 trunk games replayed by v2 identical (trips, seconds, commands), 0 rejected draws (`fork/`). After the fork the trunk resumed on 5 workers and gp-7 ran on 5 |
| Stop | status `budget`: cma-7 74 generations (0-73), gp-7 54 (0-53), at 00:06 and 00:07 on Nov 19; ledgers 22,128 and 16,976 (23% apart) |
| Freeze | 00:12, commit 4982e73 (this file, top section) |
| Validation | 00:13-01:55, 3 x 200 games, 0 failed chunks; C\* = gp-7 final `e8b8b4cad3d5b71c` (paired mean diff vs L: x0\* +147.5, cma-7 final +329.2, gp-7 final +352.8; `pick7.json`, whose "reason" field is the no-test placeholder of `decide_headline`) |
| Test | played once, n = 900, 01:55-05:07, 0 failed chunks: **+256.5 vs L** (one-sided paired t p = 6.4e-60, BCa 90% [232.2, 280.5]; mean 1243.2 vs 986.7 on the same maps) (`headline7.json`) |
| Secondaries | vs hand +673.6; gp-7 vs cma-7 on validation +23.7, two-sided p 0.458, Holm over 2 |
