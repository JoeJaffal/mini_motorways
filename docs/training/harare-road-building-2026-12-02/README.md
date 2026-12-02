# Can frozen GP8 choose new roads in Harare?

**C* produced no valid segment choice.** On the initial Harare map the official mask offered 12 different new roads. All 12 had the same contribution from the three structural inputs that could be estimated by treating a segment as a one-hop route. Forty other priority inputs and all 16 hold inputs lacked a native interpretation. C* therefore has no Harare construction trajectory, connectivity result, average distance, construction cost or segment count. This is an interface failure before the first build. [Decision traces and observed inputs](probe.json)

## Harare decision trace

Harare starts with 20 outer roads among 85 segments and 12 of 32 places inaccessible. Edge 42 joins graph nodes 25 and 22, at (0.81, 0.91) and (0.81, 0.84). Its endpoints have road degrees 2 and 0. It passes the official mask, costs 0.068023 graph-length units, and would create one junction. Edges 0 and 63 cost 0.164507 and 0.169501. All three provide the same structural inputs: one hop, no internal turn and one new junction. A segment's continuous cost does not specify its game road-tile cost.

At every sampled state, the native target generator first requests houses. The parcel graph has faces and boundary nodes, but cannot supply houses with same-colour shops. Calling the actual priority and hold methods separately also fails at the first missing keys, `tiles_needed` and `road_stock`. The missing quantities can change the ranking itself. In a separate native Los Angeles decision, C* scored an attach candidate **0.306638** and an evolved-route candidate **1.821638**. Only their route-kind flags differed among the inputs. The second cleared the **−1.270766** hold threshold and C* built its five-step route from house 1 to shop 0. Giving a Harare edge one of these labels would let the adapter supply a score difference of **1.515**. [Native inputs, scores and executed path](native-control.json)

The table shows what survives if each edge is generously treated as a straight one-hop route. Its three-term contribution is (0.3561 × hops − 0.9594 × turns − 0.0515 × new junctions) / 64. The full scores remain undefined. Forward and reverse columns apply C*’s first-on-tie rule **only to the partial contribution**. We never used that contribution to construct the next state.

| Witness builds completed | Inaccessible places | Eligible edges | Tied for largest partial contribution | First forward / reversed | Actual C* action |
|---:|---:|---:|---:|---|---|
| 0 | 12 | 12 | 12 | 0 / 63 | Undefined |
| 1 | 11 | 13 | 2 | 30 / 41 | Undefined |
| 3 | 9 | 13 | 1 | 45 / 45 | Undefined |
| 5 | 7 | 11 | 4 | 18 / 82 | Undefined |
| 11 | 0 | 33 | 9 | 3 / 82 | Undefined |

The initial partial contribution was **0.004759375** for every candidate. Later, junction count was the only structural discriminator. Reversing enumeration changed the partial winner in **4 of 5** states. Across the **82 candidate observations**, the full priority returned no numerical scores in either order. A tie rate for actual C* is consequently undefined. [All candidate IDs, coordinates, official features, structural values and results](probe.json)

To obtain independent later states, we selected the shortest masked edge, breaking equal lengths by lower edge index. From the initial state this chose **42**, spent **0.068023**, and reduced inaccessible places from 12 to 11. The complete sequence was **42, 41, 43, 57, 17, 52, 54, 58, 18, 14, 5**. At first universal access it had built **11 segments**, spent **1.287433** and achieved average distance **1.260571**. This diagnostic stopped at first connectivity to observe the second mask regime. It has no Medium-budget performance interpretation. [Final map](witness-map.png)

## Published medium construction-cost results

In the linked arXiv PDF the requested **0.65 / 0.70** pair is in **Table 5, Medium**. Section E.3 identifies Table 6 as the high-cost retraining experiment (Harare **0.51 / 0.64**). All four published Medium rows report universal connectivity for both methods. Average distance (AD) is in weighted road-graph length units. The exact numeric Medium cutoff, any last-edge overspend rule, and the executed cost and segment count for the Medium rows were unavailable. [Paper, Appendix E.3 and Tables 5–6, PDF page 16](https://arxiv.org/pdf/2305.13060#page=16)

| Map | Places / segments checked locally | Published universal connectivity, DRL / HS-MC | Published AD, DRL-GNN | Published AD, HS-MC | Local C* |
|---|---:|---|---:|---:|---|
| Harare (Epworth) | 32 / 85 | Yes / Yes | 0.65 | 0.70 | Undefined |
| Cape Town A | 34 / 91 | Yes / Yes | 1.24 | 1.41 | No valid run |
| Cape Town B | 59 / 164 | Yes / Yes | 1.76 | 1.96 | No valid run |
| Mumbai | 92 / 208 | Yes / Yes | 1.85 | 2.09 | No valid run |

**Neither comparator score was reproduced locally.** The release provides map data, graph updates and DRL training code. Its shipped stopping rule uses a segment-count fraction. We found no numeric Medium cost configuration or trained weights. HS-MC’s original path-sampling code is public, but its matching cost-budget procedure and stochastic run settings were unavailable. We checked the initial observations and native target-generator interface on the other three maps. All use the same parcel schema and encounter the same missing house/target interface. Their performance under a new adapter remains unmeasured. These observations concern access and road distance. This benchmark has no vehicle traffic assignment. [Source audit and reproducible commands](REPRODUCE.md) · [Protocol frozen before probes](protocol.json)
