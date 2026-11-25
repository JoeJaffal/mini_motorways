# Branch `ppo`: MaskablePPO in the game

Tried approach, not the final method. Work by Mohammad "Joe" Jaffal. This branch is the final `main` plus one commit, which adds the folder `ppo/`.

## What it is

MaskablePPO (sb3-contrib) playing the game through the headless simulator, with illegal actions masked out. There were two lines:

1. **Earlier line (October), already recorded on `main`.** PPO on raw grid cells learned its one training map: its best game there was 73 trips (`training/REWARD_SHAPING.md`, on main). PPO choosing over planner routes reached a mean of 207.4 trips (deterministic) on unseen LA maps 4000-4009 at a 3600 s cap (`docs/training/signals-fresh-2026-10-29/README.md`, on main). A checkpoint from this line played the head-to-heads on main (`evolved_rules/final/ppo/validation-best.zip`).
2. **Restart (16-26 November), added by this branch.** This line uses no route planner. A city policy acts only on native legal actions (road draws and Wait; weekly stock is picked by a fixed rule), and short practice lessons (one missing connection, Build or Wait, routes with tight stock) feed into whole-city play on Los Angeles. Not every step was PPO: one construction run used behavior cloning, and some later starting points were calibrated rather than trained (`ppo/docs/training/construction-five-stage-2026-11-20/README.md`, `city-route-repair-2026-11-22/README.md`). The five studies in the table below trained with PPO.

## Layout

- `ppo/training/`: training, evaluation and lesson code for the restart (173 new modules and tests, plus 9 unchanged files from `training/`: 8 helpers they import and `test_environment.py`).
- `ppo/simulation/`: the simulator source this line ran on, a 2026-11-10.f34 build plus practice-lesson modes (`PracticeScenario.cs`, `PracticeLegality.cs`, `LimitedRoutePractice.cs`, ...). It is kept separate so that main's f35 simulator stays unchanged.
- `ppo/docs/training/<study>/`: one folder per study, with its README, RESULTS or INTERPRETATION and the small JSON summaries. Paths inside these documents (`training/...`, `simulation/...`, `output/...`) are relative to `ppo/`.

Model weights, replays, full episode logs and copies of the source made for each run were not committed.

## How to run (from the repository root)

```bash
dotnet build ppo/simulation/Headless/TrafficHost.csproj -c Release
dotnet build ppo/simulation/Headless/TrafficHost.csproj -c Debug     # default host for training/environment.py
dotnet ppo/simulation/Headless/bin/Release/net8.0/TrafficHost.dll --self-test
# expected: PASS: 104 simulation suites ...
dotnet ppo/simulation/Headless/bin/Release/net8.0/TrafficHost.dll --practice-self-test
# expected: PASS: 1116 differential Stage 1 legality actions; no learning
pip install -r ppo/training/requirements.txt   # plus torch
cd ppo/training && python -m unittest test_connection_practice test_practice_replay test_city_task_rollout_buffer  # not re-run for this snapshot
```

Training scripts take `--dll ppo/simulation/Headless/bin/Release/net8.0/TrafficHost.dll`. Most continue from a parent checkpoint under `output/`, and those checkpoints are not in the repository.

## Key results of the restart

These are Los Angeles games capped at 600 s. Unless stated otherwise, scores are means on a 32-game development set that was reused across studies. They cannot be compared with the 3600 s numbers above.

| Study | Result | Record |
|---|---|---|
| Eight-hour city run, 7,008,256 decisions | The checkpoint picked on development games (at 6,234,112 decisions) was then played on 32 reserved cities (sampled play): the mean rose from 32.19 to 95.44, a paired gain of +63.25 [43.31, 82.91], with 26 wins, 3 ties and 3 losses | `ppo/docs/training/city-overnight-results-2026-11-22/reserved-summary.json`, `training-summary.json` |
| Repeated hard board | Successes on the repeated training board went from 5/32 to 24/32 after 65,536 decisions; the city mean was 129.25. After 65,536 more, successes reached 32/32 but the city mean fell to 107.47 | `ppo/docs/training/mini-fixed-route-2026-11-25/RESULTS.md`, `mini-fixed-route-continuation-2026-11-25/RESULTS.md` |
| Build or Wait | City mean 141.09, with 31/32 games scoring, against 129.25 for its parent (paired +11.84 [-10.59, 34.25], so the gain is uncertain) | `ppo/docs/training/build-wait-ppo-2026-11-25/RESULTS.md`, `INTERPRETATION.md` |
| Lesson duration, 60 s vs 300 s | The long arm reached 146.69 at 131,072 decisions, then fell to 98.47 at 262,144. The short arm ended at 106.19; the original policy scores 126.09 | `ppo/docs/training/mini-task-horizon-2026-11-25/RESULTS.md` |
| Route encoder | Practice successes rose from 20 to 27/32 (tight stock) and from 25 to 31/32 (generous stock). The city mean was 128.25 against 141.09 for its parent (paired -12.84 [-40.97, 10.41]). Four of its five development gates failed; only the city-mean gate passed | `ppo/docs/training/route-spatial-run-2026-11-25/RESULTS.md`, `review.json` |

## Why it was not the final method

PPO improved on its practice lessons, but those gains did not carry over to varied cities. City scores went up and down between checkpoints. The 22 November run did gain on reserved cities. The later studies (25 November) did not pass their development gates, so none of their candidates was frozen for a fresh test. Training was slow (hours per run), and the agent did not cover every game tool.

In the in-game comparison on main, C\* beat the PPO checkpoint by +710.8 trips over 100 unseen LA maps (`evolved_rules/final/runs-f35/README.md`, on main). The final study therefore used a GP/CMA-ES scoring rule.
