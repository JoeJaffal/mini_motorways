# Online GP: one-switch trigger rule

The online policy starts with C*. At the first qualifying grid observation it replaces one tree permanently. Rule search uses recorded outcomes offline. Stage 0 is in [s01.py](../ops/s01.py) and [s0twin.py](../ops/s0twin.py).

## Table and equivalence check

Run from the repository root in the existing evolved-rules Python environment. Set `PYTHON` to its interpreter if needed. The Release TrafficHost must report f35. Keyed resets report f35-keyed in each game. Keep the base pool, replays and twins on their originating machine. Transfer the completed table JSON for the merge.

```bash
export PYTHONHASHSEED=0
TAG=smoke SEEDS=400 CITIES=Tokyo W=4 bash evolved_rules/online_gp/run_table.sh
```

For the full experiment, assign disjoint subsets of 400–449, all four cities, to the machines. Each invocation writes to `../s0-out/g10-$TAG`. Invalid twin rows are listed in the table. An absent reachable cell raises an error during scoring. A game that ended before the grid minute contributes zero.

```bash
python -m evolved_rules.online_gp.table merge shard-1.json shard-2.json --out merged.json
echo '[{"cond":["Leaf","time",">",360],"min_minute":3,"entry":"prio_gp3"}]' > check-rules.json
python -m evolved_rules.online_gp.live check --table merged.json --rules check-rules.json --maps 8
python -m evolved_rules.online_gp.search --table merged.json --search 400-437 --select 438-449 --top 5 --out frozen.json
```

The live check compares fire minute, final trips and observation chain. It writes a checksum-bound receipt beside the table. Use `--maps 1` for the one-map smoke. Search thresholds are the nine interior deciles of reachable search-grid observations. Both searches require at least 10% search-map firing. Selection ranks eligible rules by paired mean, then condition size. Static and time-only controls are chosen on search maps. The hindsight upper bound allows keeping C* on each map.

## Fresh validation

Continue only when the best unconditional cell's search mean exceeds +20 trips on the complete pilot split. On each participating machine, use its assigned subset of seeds 450–499 for the following pool. The example uses one seed.

```bash
python -m evolved_rules.ops.s01 play --policy f0=evolved_rules/final/gp8/challengers/cstar.txt \
  --cities LosAngeles,Tokyo,DarEsSalaam,Beijing --seeds 450 \
  --snap-minutes 0,3,5,7,9,11,13,15,17,19,21 --out val-pool --workers 4 --resume
python -m evolved_rules.ops.s0twin series --base val-pool --out val-series --workers 4 --resume
python -m evolved_rules.online_gp.validate run --rules frozen.json --pool val-pool --series val-series --out val-results --workers 4
python -m evolved_rules.online_gp.validate report --results val-results --pool val-pool --out partial.json
```

For the pooled report pass all machine result directories after `--results`. The optional `--pool` checks the first shard against its base chains. The manifests bind the frozen rules, cap and expected fired jobs to each base map. Missing or invalid results stop reporting. The final two rows are the static and time-only controls. Only the first selected rule decides the claim, on all 200 maps. Each of its three paired differences must be positive at one-sided p < .05. Each row includes the mean, SE and one-sided paired t p-value. With constant differences the report uses the limiting directional result, and assigns p=1 to an all-zero contrast.

## Checkpoint acceleration on a single host

With the checkpoint-capable Release host, set `G10_CHECKPOINTS=1` on the table launcher. After its inert test it groups the eight donors by city, seed and grid minute. One verified Stage 0 replay reaches the switch. Each remaining donor receives a fresh process-local copy of the C# world and the original Python policy snapshot. The tool checks the restored observation digest. Unsupported managed checkpoint types use the original verified refeed path. Final observations and scores retain the existing table format.

To continue a prepared pool from an earlier revision, finish its base, series and inert check with its original tools, then run the following from the new checkout on the same machine. The grouped runner imports the completed original donor rows and resumes its own atomic group files.

```bash
export PYTHONHASHSEED=0
python -m evolved_rules.online_gp.checkpoints --root ../s0-out/g10-rig438-449 --tag rig438-449 --workers 32
```

After both table shards complete, the following command runs the eight live comparisons concurrently, freezes the five selected candidates and applies the pre-registered validation gate. If the gate passes, validation uses all four cities and seeds 450–499. Identical donor/city/seed/minute requests share one measured game. Per-rule paired reporting still includes every map.

```bash
CONTROL_DIR=../s0-out/g10-local-pilot W=32 bash evolved_rules/online_gp/finish_pilot.sh \
  ../s0-out/g10-rig400-437/table.json ../s0-out/g10-rig438-449/table.json
```
