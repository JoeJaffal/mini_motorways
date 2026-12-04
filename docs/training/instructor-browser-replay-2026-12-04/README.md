# Instructor browser replay validation

On 4 December 2026, the Part 2B exporter was tested against the Part 1 C* recording from the instructor checkout. The recording was an existing keyed Los Angeles game, seed 7000, on simulator f35. Its SHA-256 was `8b1ac0979b1667c5836d0703fbe7308d13f229c8d6e18e89af7fbdf09ee533e6`.

```sh
dotnet run --project simulation/Headless -c Release -- --browser-replay output/evolved_rules/runs/demo/replays/7000.json
```

| Check | Observed result |
| --- | --- |
| Export with the shared Unity replay engine | Verified 1,473 commands, 1,095 trips |
| Open HTML directly in Microsoft Edge on Windows | Paused at command 0, seed 7000, Los Angeles |
| Play at 16×, pause, step, seek, restart | Command counter advanced, sought to 740 and returned to 0 |
| Inspect a destination | Building ID, tile and demand displayed |
| Select Final map | Command 1,473, 1,095 trips and 1,472.85 seconds, matching the Unity check |
| Reverse the first recorded acceptance in a separate input | Exit code 1, divergence at command 1, no HTML produced |

The [browser capture](midgame.png) shows the network at command 740. The HTML and full replay are local generated files. This check covered one recording and Edge on Windows.

The subsequent double-click walkthrough includes the default HTML in the instructor folder. Its SHA-256 on the tested Windows checkout was `94b90be05b91ed13cf5f669e5add189a0625bd96726f0fed4e6e3e2f1d5b7170`. Edge playback and inspection checks passed against that distributed copy. The Windows launcher resolved the Part 1 recording when started from outside the repository.
