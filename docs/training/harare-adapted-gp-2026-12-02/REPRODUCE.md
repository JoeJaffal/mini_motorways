# Reproduce the competition

Use Python 3.12 on Linux. The reported runs used a local Ryzen 9 3950X, one Torch/BLAS thread per process, and CPU training. The official README describes an older PyTorch runtime. This work used PyTorch 2.9.1+cu126 with CPU tensors. These commands start in this experiment's worktree root. Use a fresh HARARE_OUTPUT directory for an independent run. Only unpickle the pinned public release maps after verifying the source revision.

Once the sources and environment are available, the sequential commands above use no additional services. Different layouts/seeds can run concurrently in separate processes. Separate model seeds use separate files and training directories. Logs, partial sizing trials and 12 final policy state dictionaries are local-only under output/harare-adapted. The archive keeps model hashes, all final actions, observed costs and access counts, and the actual number of PPO episodes and transitions at each update. Elapsed time will vary.

## Validate the archive without fitting a model

After setting the environment and paths above, the following commands cold-replay the archived builds and independently reconstruct both the result tables and map. Each audit uses all nine trajectories per map including the cheapest-edge control. The per-map graph JSON stores the ordered edge list, coordinates and original edge weights, so any trace's zero-based edge IDs can be plotted. The initial map comes from the official .mg file on replay.

```bash
for layout in Epworth_Demo CapeTown1 CapeTown2 india; do
    python audit.py "$layout" --source "$archive/measurements"
done
python summarize.py "$archive/measurements" "$HARARE_OUTPUT/from-archive.md"
cmp RESULTS.md "$HARARE_OUTPUT/from-archive.md"
python map_figure.py "$archive/measurements" "$HARARE_OUTPUT/from-archive.png"
cmp harare-plans.png "$HARARE_OUTPUT/from-archive.png"
```

The graph hash and policy revision are pinned by the benchmark and freeze commits. No weights are distributed. The external modules are imported without modifying their checkouts. For the rollout sizing check, repeat the same four-episode, one-update Harare seed using --label bench and --label bench-array --array-rollout, then compare the two state dictionaries tensor by tensor. The serialized file hash also includes the archive name, so it is unsuitable for comparing differently named Torch saves.

## Source history

| Revision | Decision |
|---|---|
| 1e05aad | Base of codex/harare-adapted-gp. Preserves the previous strict-interface report. |
| a3d86fb | Zheng et al. release. Same public data and evaluator for all competitors. |
| 2232a3d | Brelsford original for independent access-phase HS-MC validation. |
| f5f5eeb | Segment-count protocol, metric ordering, seeds, development split. |
| cd8b621 | PPO budget and final-checkpoint rule before score comparisons. |
| 48953a0 | Working adapter, heuristic and training entry frozen after Harare diagnostics and before held-out runs. |

The data, graph, policy and training entry are available from the [official release](https://github.com/tsinghua-fib-lab/road-planning-for-slums/tree/a3d86fbb201545415ddc1e09ea997b20089effd1). The construction-cost cases in Appendix E.3 have separate budgets. This experiment uses Table 3's segment-count task throughout. [Paper](https://arxiv.org/pdf/2305.13060)
