# Sioux Falls frozen-priority transfer
Copied ten published 10-project Sioux Falls instances, trips, and the UE assignment source dependency closure from https://github.com/davidrey123/DNDP-path at 1478f7d77a9514eec94d96c6d47c6460f5c219b4. Only unused llist imports were removed. The 25% budget and flow/time scaling follow the authors' Sioux Falls experiments. IDs 1 and 2 have embedded rounded BPC references from https://optimization-online.org/wp-content/uploads/2024/11/Preprint-1.pdf.

The frozen formula comes from gp10-s01 at ff7431f, evolved_rules/final/gp8/challengers/cstar.txt. Only the C* priority expression ranks affordable directed projects. The fixed translation treats 1000 project-cost units as one tile, remaining budget in the same units as road stock, free-flow time as path cost, and incoming scaled trips at the endpoint as demand. Each candidate is direct. Missing game-only features are zero. These are engineering proxies. Hold, placement, planner and upgrades are outside this experiment. Pick the highest score, breaking ties by file order, until nothing fits. The greedy comparator evaluates marginal equilibrium travel-time reduction per cost and stops when no improvement remains. Runtimes include assignment and setup. No matched-deadline BPC runtime comparison was performed.

From this directory run python -m unittest -q followed by python run.py --instances 1 2 --policies cstar greedy. The command emits one JSON object per design. IDs 3 through 10 are also supported. baseline.jsonl preserves the initial two-instance check. See docs/training/dndp-2026-12-01/README.md for the measured comparison.

## GP-8 native construction decisions
From the integration worktree root, run:
```powershell
.\.venv\Scripts\python.exe generalization/dndp/run.py --instances 1 2 --policies gp8
```
The environment needs deap==1.4.4. The gp8 option loads the merged GP-8 final C* file through TreePolicy and uses native priority scaling, the hold tree, and the native build threshold. Each decision records its score and threshold. The published instance supplies directed candidate projects. This bypasses the native grid route generator. DNDP has no upgrade offers, junction placement, or tile removals. The cstar option retains the earlier unscaled priority-only comparison. Project inputs are identical across adapters. The initial GP-8 run scored development instances 1 and 2. New measurements are archived in docs/training/dndp-2026-12-01/gp8-development.jsonl.

## Held-out speed and quality
The frozen GP-8 construction adapter and local greedy comparator have now been evaluated on all eight remaining instances. See the [protocol](../../docs/training/dndp-2026-12-01/heldout-protocol.md), [per-instance table](../../docs/training/dndp-2026-12-01/heldout-summary.csv) and [figure](../../docs/training/dndp-2026-12-01/heldout-speed-quality.png). To reproduce timings from the integration root, choose a fresh output path:
```powershell
.\.venv\Scripts\python.exe docs/training/dndp-2026-12-01/run_heldout.py --output heldout-repeat.jsonl
```

The top-level replication and the authors' LeBlanc comparison cover all eight remaining IDs. See the [three-method results](../../docs/training/dndp-2026-12-01/rest-results.csv) and [archived measurements](../../docs/training/dndp-2026-12-01/README.md).

[Cost-matched ranking controls on 10- and 20-project instances](../../docs/training/dndp-2026-12-01/ranking-pairs.csv). Run .venv/Scripts/python.exe docs/training/dndp-2026-12-01/run_rankings.py --output ranking-repeat.jsonl from the root with the upstream clone available.
