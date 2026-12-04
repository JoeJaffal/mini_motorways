# Local measurements

Access is the number of seeds achieving universal access. AD is mean final official travel distance. Cost is mean total new road weight. First access is the mean build at which every parcel became reachable. A failed run contributes infinite AD. Distances and cost are in the released layout units.

| Map | Method | Access | AD | Cost | Builds | First access |
|---|---|---:|---:|---:|---:|---:|
| Harare | Adapted C* | 1/1 | 0.531803 | 4.5366 | 33 | 10.00 |
| Harare | HS-MC reconstruction | 3/3 | 0.627286 | 4.7878 | 33 | 11.33 |
| Harare | DRL-GNN reproduction | 3/3 | 0.557004 | 4.7737 | 33 | 10.00 |
| Harare | Cheapest legal (control) | 1/1 | 0.839574 | 3.8471 | 33 | 11.00 |
| Cape Town A | Adapted C* | 1/1 | 1.032289 | 8.8136 | 38 | 13.00 |
| Cape Town A | HS-MC reconstruction | 3/3 | 1.091570 | 8.7881 | 38 | 14.67 |
| Cape Town A | DRL-GNN reproduction | 3/3 | 1.119110 | 8.5221 | 38 | 14.00 |
| Cape Town A | Cheapest legal (control) | 1/1 | 1.809194 | 7.2285 | 38 | 14.00 |
| Cape Town B | Adapted C* | 1/1 | 1.490482 | 17.5292 | 72 | 29.00 |
| Cape Town B | HS-MC reconstruction | 3/3 | 1.556418 | 17.3636 | 72 | 32.67 |
| Cape Town B | DRL-GNN reproduction | 3/3 | 1.647777 | 16.2139 | 72 | 32.67 |
| Cape Town B | Cheapest legal (control) | 1/1 | 2.216397 | 14.2888 | 72 | 35.00 |
| Mumbai | Adapted C* | 1/1 | 1.576363 | 22.6728 | 87 | 32.00 |
| Mumbai | HS-MC reconstruction | 3/3 | 1.637293 | 22.6795 | 87 | 37.67 |
| Mumbai | DRL-GNN reproduction | 3/3 | 1.573454 | 22.8187 | 87 | 30.00 |
| Mumbai | Cheapest legal (control) | 1/1 | 2.811988 | 19.2768 | 87 | 45.00 |

## How often C* determined the first segment

C* tie diagnostics use its archived visited states. A top tie counts when different first segments share the maximum within 1e−12. A tie between complete routes can be harmless if they start with the same segment.

| Map | States | Tied best routes | Tied first segments | Tie rate | States offering every legal first segment |
|---|---:|---:|---:|---:|---:|
| Harare | 33 | 2 | 2 | 6.1% | 33 |
| Cape Town A | 38 | 9 | 9 | 23.7% | 38 |
| Cape Town B | 72 | 10 | 10 | 13.9% | 72 |
| Mumbai | 87 | 18 | 18 | 20.7% | 87 |

## Heuristic decisions

Counts are pooled across the three seeds. Fallback selects the cheapest legal segment when no usable proposed path remains.

| Map | Deepest-class access | Detour bisection | Fallback |
|---|---:|---:|---:|
| Harare | 34 | 65 | 0 |
| Cape Town A | 44 | 70 | 0 |
| Cape Town B | 98 | 118 | 0 |
| Mumbai | 113 | 148 | 0 |

## Local training budget per seed

Sampler wall time includes optimization and excludes initial graph loading, final inference and abandoned sizing runs. Each row used 100 updates and four optimization epochs. Seeds trained concurrently on a single local rig.

| Map | Seed | Completed episodes | Transitions | Sampler + optimizer minutes |
|---|---:|---:|---:|---:|
| Harare | 0 | 800 | 26,400 | 6.01 |
| Harare | 1 | 800 | 26,400 | 5.95 |
| Harare | 2 | 800 | 26,400 | 5.93 |
| Cape Town A | 0 | 800 | 30,400 | 7.80 |
| Cape Town A | 1 | 800 | 30,400 | 7.82 |
| Cape Town A | 2 | 800 | 30,400 | 7.89 |
| Cape Town B | 0 | 900 | 64,800 | 6.12 |
| Cape Town B | 1 | 900 | 64,800 | 6.10 |
| Cape Town B | 2 | 900 | 64,800 | 6.15 |
| Mumbai | 0 | 800 | 69,600 | 7.27 |
| Mumbai | 1 | 800 | 69,600 | 7.42 |
| Mumbai | 2 | 800 | 69,600 | 7.31 |

## Individual trajectories

| Map | Method | Seed | All parcels | AD | Cost | Builds | First access |
|---|---|---:|---|---:|---:|---:|---:|
| Harare | [Adapted C*](measurements/cstar-Epworth_Demo-0.json) | 0 | Yes | 0.531803 | 4.536569 | 33 | 10 |
| Harare | [HS-MC reconstruction](measurements/hs-Epworth_Demo-0.json) | 0 | Yes | 0.642431 | 4.675401 | 33 | 12 |
| Harare | [HS-MC reconstruction](measurements/hs-Epworth_Demo-1.json) | 1 | Yes | 0.602560 | 4.840205 | 33 | 11 |
| Harare | [HS-MC reconstruction](measurements/hs-Epworth_Demo-2.json) | 2 | Yes | 0.636867 | 4.847918 | 33 | 11 |
| Harare | [DRL-GNN reproduction](measurements/gnn-Epworth_Demo-0.json) | 0 | Yes | 0.560719 | 5.041489 | 33 | 10 |
| Harare | [DRL-GNN reproduction](measurements/gnn-Epworth_Demo-1.json) | 1 | Yes | 0.556100 | 4.605826 | 33 | 10 |
| Harare | [DRL-GNN reproduction](measurements/gnn-Epworth_Demo-2.json) | 2 | Yes | 0.554194 | 4.673769 | 33 | 10 |
| Harare | [Cheapest legal (control)](measurements/greedy-Epworth_Demo-0.json) | 0 | Yes | 0.839574 | 3.847146 | 33 | 11 |
| Cape Town A | [Adapted C*](measurements/cstar-CapeTown1-0.json) | 0 | Yes | 1.032289 | 8.813571 | 38 | 13 |
| Cape Town A | [HS-MC reconstruction](measurements/hs-CapeTown1-0.json) | 0 | Yes | 1.119089 | 8.509741 | 38 | 14 |
| Cape Town A | [HS-MC reconstruction](measurements/hs-CapeTown1-1.json) | 1 | Yes | 1.100621 | 8.397972 | 38 | 15 |
| Cape Town A | [HS-MC reconstruction](measurements/hs-CapeTown1-2.json) | 2 | Yes | 1.055001 | 9.456573 | 38 | 15 |
| Cape Town A | [DRL-GNN reproduction](measurements/gnn-CapeTown1-0.json) | 0 | Yes | 1.115294 | 8.929587 | 38 | 14 |
| Cape Town A | [DRL-GNN reproduction](measurements/gnn-CapeTown1-1.json) | 1 | Yes | 1.118674 | 8.643302 | 38 | 14 |
| Cape Town A | [DRL-GNN reproduction](measurements/gnn-CapeTown1-2.json) | 2 | Yes | 1.123363 | 7.993448 | 38 | 14 |
| Cape Town A | [Cheapest legal (control)](measurements/greedy-CapeTown1-0.json) | 0 | Yes | 1.809194 | 7.228520 | 38 | 14 |
| Cape Town B | [Adapted C*](measurements/cstar-CapeTown2-0.json) | 0 | Yes | 1.490482 | 17.529161 | 72 | 29 |
| Cape Town B | [HS-MC reconstruction](measurements/hs-CapeTown2-0.json) | 0 | Yes | 1.597915 | 17.106521 | 72 | 32 |
| Cape Town B | [HS-MC reconstruction](measurements/hs-CapeTown2-1.json) | 1 | Yes | 1.540131 | 17.597618 | 72 | 33 |
| Cape Town B | [HS-MC reconstruction](measurements/hs-CapeTown2-2.json) | 2 | Yes | 1.531207 | 17.386779 | 72 | 33 |
| Cape Town B | [DRL-GNN reproduction](measurements/gnn-CapeTown2-0.json) | 0 | Yes | 1.550672 | 16.032446 | 72 | 34 |
| Cape Town B | [DRL-GNN reproduction](measurements/gnn-CapeTown2-1.json) | 1 | Yes | 1.868117 | 16.250004 | 72 | 33 |
| Cape Town B | [DRL-GNN reproduction](measurements/gnn-CapeTown2-2.json) | 2 | Yes | 1.524543 | 16.359118 | 72 | 31 |
| Cape Town B | [Cheapest legal (control)](measurements/greedy-CapeTown2-0.json) | 0 | Yes | 2.216397 | 14.288766 | 72 | 35 |
| Mumbai | [Adapted C*](measurements/cstar-india-0.json) | 0 | Yes | 1.576363 | 22.672788 | 87 | 32 |
| Mumbai | [HS-MC reconstruction](measurements/hs-india-0.json) | 0 | Yes | 1.648147 | 22.635636 | 87 | 38 |
| Mumbai | [HS-MC reconstruction](measurements/hs-india-1.json) | 1 | Yes | 1.653759 | 22.572235 | 87 | 38 |
| Mumbai | [HS-MC reconstruction](measurements/hs-india-2.json) | 2 | Yes | 1.609972 | 22.830559 | 87 | 37 |
| Mumbai | [DRL-GNN reproduction](measurements/gnn-india-0.json) | 0 | Yes | 1.550044 | 23.051059 | 87 | 30 |
| Mumbai | [DRL-GNN reproduction](measurements/gnn-india-1.json) | 1 | Yes | 1.526405 | 22.901021 | 87 | 30 |
| Mumbai | [DRL-GNN reproduction](measurements/gnn-india-2.json) | 2 | Yes | 1.643914 | 22.504084 | 87 | 30 |
| Mumbai | [Cheapest legal (control)](measurements/greedy-india-0.json) | 0 | Yes | 2.811988 | 19.276805 | 87 | 45 |
