# Adapted C* road planning on four parcel maps

**Against the local competitors, adapted C* beat HS-MC on all four maps and the map-trained DRL-GNN on three.** On Harare its final travel distance was 0.531803, compared with 0.627286 for HS-MC and 0.557004 for the GNN. Mumbai reversed the GNN comparison by 0.18%. Its three GNN seeds ranged from 1.526405 to 1.643914, straddling C* at 1.576363.

**The access result and the advantage over the local heuristic held on all three development-held-out layouts.** C* beat every GNN seed on both Cape Town layouts and one of three seeds on Mumbai. These are measured results for these maps and training seeds. The published GNN scored better than C* on three of four maps, including Harare.

## Measured competition

| Map | Builds per method | Adapted C* | HS-MC | Local DRL-GNN |
| --- | ---: | ---: | ---: | ---: |
| Harare | 33 | 0.531803 | 0.627286 | 0.557004 |
| Cape Town A | 38 | 1.032289 | 1.091570 | 1.119110 |
| Cape Town B | 72 | 1.490482 | 1.556418 | 1.647777 |
| Mumbai | 87 | 1.576363 | 1.637293 | 1.573454 |

## Published segment-count references

Table 3 reports the following tuples of first universal-access build, final AD and construction cost. These are the authors' reported values. Their mask-compatible HS-MC trajectory driver, exact random seeds and final GNN checkpoint were unavailable. The local comparison uses the documented reconstruction and training exposure. [Zheng et al., Table 3](https://arxiv.org/pdf/2305.13060) · [Original code](https://github.com/tsinghua-fib-lab/road-planning-for-slums/tree/a3d86fbb201545415ddc1e09ea997b20089effd1)

| Map | Published HS-MC (first, AD, cost) | Published DRL-GNN (first, AD, cost) | Cheapest legal control, local and published |
|---|---|---|---|
| Harare | 13, 0.62, 5.31 | 9, 0.50, 4.60 | 11, 0.84, 3.85 |
| Cape Town A | 16, 1.09, 9.09 | 13, 0.93, 8.24 | 14, 1.81, 7.23 |
| Cape Town B | 37, 1.55, 16.98 | 31, 1.51, 15.62 | 35, 2.22, 14.29 |
| Mumbai | 43, 1.61, 23.00 | 29, 1.51, 22.82 | 45, 2.81, 19.28 |

C* finished below the published HS-MC distance on all four maps. It finished below the published DRL-GNN distance on Cape Town B and above it on Harare, Cape Town A and Mumbai. The cheapest-edge control matched all twelve printed values at publication precision. The medium construction-cost results in Appendix E.3, Table 5 use a different budget and are excluded.

![Retained C*, HS-MC and local DRL-GNN plans](harare-plans.png)

## Audit and reproduction

The HS access checks covered 34 decision states, 762 candidate paths and 102 independent weighted draws against the original source. The fixed-budget post-access bisection is a reconstruction. The fallback cheapest-edge rule was unused. The GNN uses 100 local PPO updates per seed, with eight nominal episodes per update and minibatch 64, versus the released configuration's 1,200 and 1,024. Thus the local GNN comparison measures reduced-exposure training. A new head-to-head with the original final model remains unresolved. [HS checks](measurements/hs-validation.json) · [Training, route generation and limitations](METHODS.md) · [Reproduction commands](REPRODUCE.md) · [Archive hashes](manifest.json)

The historical strict-interface report at commit 1e05aad covers the earlier raw-segment question. This experiment adds a new planner and preserves that report. [Earlier report](../harare-road-building-2026-12-02/README.md)
