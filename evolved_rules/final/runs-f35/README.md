# In-game reruns on C\*'s simulator (2026-11-21.f35)

C\* (gp-8, [cstar.txt](../gp8/challengers/cstar.txt)) was trained and tested on simulator 2026-11-21.f35 with keyed randomness ([FREEZE.md](../gp8/FREEZE.md)). The earlier in-game comparisons ran on older builds. These runs put the frozen policies on C\*'s simulator so they can be compared on one build. All games: Los Angeles, cap 3600 s, `PYTHONHASHSEED=0`, 100 maps per row.

`python evolved_rules/final/runs-f35/paired_f35.py` (from the repository root) pairs the runs by map, prints both tables below and writes [paired_f35.json](paired_f35.json). Bootstrap 95% CI: 10,000 resamples, seed 12345.

| Run | Folder(s) | Mean | Median |
| --- | --- | ---: | ---: |
| C\*, keyed, maps 7000-7099 | `cstar-7000-keyed` | 1406.7 | 1386.0 |
| CMA-ES rule (cma-1), keyed, 7000-7099 | `cma-7000-keyed` | 1012.2 | 1020.5 |
| GP rule (gp-3), keyed, 7000-7099 | `gp3-7000-keyed-a`, `-b` (50 + 50 maps) | 900.9 | 937.0 |
| Separated baseline, keyed, 7000-7099 | `separated-7000-keyed` | 892.5 | 917.0 |
| Hand-coded game baseline, keyed, 7000-7099 | `hand-7000-keyed` | 554.4 | 546.0 |
| C\*, keyed, 9000-9099 | `cstar-9000-keyed` | 1306.6 | 1281.5 |
| GP rule (gp-3), keyed, 9000-9099 | `gp3final-9000-keyed` | 914.2 | 928.5 |
| C\*, stream, 9000-9099 | `cstar-9000-stream-a`, `-b` (30 + 70 maps) | 1268.0 | 1269.0 |
| MaskablePPO, sampled, stream, 9000-9099 | [ppo-9000-stream/](ppo-9000-stream/README.md) | 557.2 | 534.0 |
| MaskablePPO, deterministic, stream, 9000-9099 | [ppo-9000-stream/](ppo-9000-stream/README.md) | 536.3 | 523.5 |

| Comparison (same maps) | Mean difference | Bootstrap 95% CI | Better / worse / tied maps |
| --- | ---: | --- | --- |
| C\* - PPO sampled (stream) | +710.8 | [+638.2, +781.0] | 96 / 4 / 0 |
| C\* - PPO deterministic (stream) | +731.7 | [+667.5, +795.0] | 99 / 1 / 0 |
| C\* - gp-3 (keyed, 9000-9099) | +392.4 | [+323.4, +464.3] | 85 / 15 / 0 |
| C\* - gp-3 (keyed, 7000-7099) | +505.8 | [+420.3, +589.9] | 89 / 11 / 0 |
| C\* - CMA-ES (keyed) | +394.5 | [+319.3, +470.0] | 87 / 13 / 0 |
| C\* - separated baseline (keyed) | +514.1 | [+436.5, +591.0] | 91 / 9 / 0 |
| C\* - hand-coded game baseline (keyed) | +852.2 | [+778.8, +923.0] | 98 / 2 / 0 |
| CMA-ES - gp-3 (keyed, 7000-7099) | +111.3 | [+46.8, +175.1] | 59 / 41 / 0 |

Paired t and Wilcoxon p-values are below 1e-13 for every C\* row; for CMA-ES - gp-3 they are 0.00099 and 0.004 (all in paired_f35.json).

**How to read these rows.**
- C\* was tuned on this simulator; gp-3, CMA-ES and the PPO checkpoint were tuned on older builds (before the simulator repairs of November 8-9). The rows measure each frozen policy on C\*'s simulator, not the merit of the training methods. On the 2026-11-07 build, the earlier head-to-head found GP and CMA-ES tied (-4.7 [-22.9, +13.1]); replays on later builds changed the ranking (see REPORT section 10).
- The PPO evaluator (`training/evaluate_checkpoint.py`) has no keyed option, so the PPO comparison uses stream randomness for both sides. On the same 30 maps (9000-9029), C\* scores 117.0 trips less in stream mode than in keyed mode.
- No map here was a C\* training map: none of the 1,046 cma-8 training seeds ([generations.jsonl](../gp8/runs/cma-8/generations.jsonl)) falls in 7000-7099 or 9000-9099. LA 9000-9019 were used only as gp-8 smoke maps.
- Determinism: games 9000-9029 (stream) were played on a Windows laptop and on a Mac mini and gave identical results on all 30 maps.

**How they were played.** Each folder holds the policy text, `games.jsonl` (one row per game) and `summary.json` (configuration, package versions, commit). Command, with the folder's policy, seeds and randomness:

    python -m evolved_rules.evaluate --policy tree:evolved_rules/final/gp8/challengers/cstar.txt \
      --seeds 7000-7099 --workers 4 --run cstar-7000-keyed --cap 3600 --randomness keyed

The other policies: `--policy hand`, `--policy separated`, or `--policy tree:<file>` with the policy text in the folder. The `commit` field in `summary.json` names the commit the games were played from, as recorded at the time; [docs/commit-map.txt](../../../docs/commit-map.txt) gives its published id. Its game code is identical to the current one; only the replay reader has since learned the randomness field. The CMA-ES run was played on another machine from an unpublished commit with the same simulation and evaluation code. The runs were played without `--verify`, like the gp-8 freeze baselines, because at the time replays did not record the randomness mode. Recordings now carry it (`randomness` in `evolved_rules/session.py`, read by `simulation/Assets/Simulation/AiReplay.cs`), so a keyed game can be replayed and verified with `--verify`.
