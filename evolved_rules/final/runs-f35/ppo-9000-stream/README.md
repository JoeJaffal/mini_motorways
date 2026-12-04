# PPO checkpoint on simulator f35 (stream randomness), LA 9000-9099

Checkpoint `evolved_rules/final/ppo/validation-best.zip` (sha256 d069ff97217c01d8b31e7c1cca3b5fbaec5ef53c818cadbcbe993bbf79510af5), played with `training/evaluate_checkpoint.py` (Mohammad Jaffal's evaluator, commit a652042) against a Release build of `simulation/Headless` from this tree (simulator 2026-11-21.f35). The evaluator has no keyed-randomness option, so the host runs its default stream mode, which reproduces f34 game randomness.

Five blocks of 20 seeds per mode; the sampling seed per map is 43 + the map's offset within its block, as in the original head-to-head. Cap 3600 s. Replays not verified (the evaluator does not verify them).

Command per block (s = 9000, 9020, ..., 9080; mode = sampled or deterministic):

    python training/evaluate_checkpoint.py --checkpoint evolved_rules/final/ppo/validation-best.zip \
      --output ppo-<mode>-stream-<s>.json --seed-start <s> --seed-count 20 --mode <mode> \
      --rng-seed 43 --cap 3600 --dotnet dotnet --host-dll simulation/Headless/bin/Release/net8.0/TrafficHost.dll

| Mode | n | Mean trips | Median |
| --- | ---: | ---: | ---: |
| sampled | 100 | 557.24 | 534 |
| deterministic | 100 | 536.31 | 523.5 |
