# Where the frozen planner can act

C* is the final in-bounds CMA-8 mean after generation 99. The native run freeze names `gp8-v1` at `7ac0cd65`; the champion text entered Git at `185492b`. The later paired full-policy evaluator on `mohammad` identifies `gp10-s01` at `2c4b007562cf6abd108f58161bfda9167fe59ad6` as its runtime. This experiment branches there. The policy file at that revision matches the copy on `origin/gp-8` byte for byte. Canonical policy ID `ca8dbf764e44edab`, file SHA-256 `7140f960fe396c30cd50a620deb98fade61f09bc82e3053bc02f4c1dbb5c6b10`. The file includes the five expressions, flags, cost weights, target weights and gate. [Freeze record](../../../evolved_rules/final/gp8/FREEZE.md) · [Champion](../../../evolved_rules/final/gp8/challengers/cstar.txt)

The normal entry is `python -m evolved_rules.evaluate --policy tree:evolved_rules/final/gp8/challengers/cstar.txt` with city, seeds, run, keyed randomness and cap. It constructs a TreePolicy and plays via TrafficHost, agent.play_game and agent.decide. The event tracker calls for decisions on changes including new buildings, stock, offers, shop timers and a fallback interval. Native fitness counts trips. The champion can take offers and place lights and roundabouts. Its remove expression is the constant −1. None of those tool actions has an action slot in Table 2. [Game entry](../../../evolved_rules/evaluate.py) · [Decision loop](../../../evolved_rules/agent.py)

On each route pass, the implementation finds coverage targets, searches legal grid paths, filters by stock and constructs candidate strokes. The frozen planner weights influence the search cost (payment, reuse, steps, junctions, nearby shops, foreign colours and current cars) and the selection of extra same-colour pairs (connection, detour, demand, overcrowding). The code supplies the search algorithm, legal geometry, route kinds, target limits and execution. It offers an evolved-cost path for up to eight coverage targets and tries qualifying target-head pairs. The priority tree ranks these candidates. The loop retains the earliest on equal scores and builds when the top finite score meets the finite hold threshold, then observes again, for up to 20 routes per decision. [Path generation](../../../evolved_rules/candidates.py) · [Weighted planner](../../../evolved_rules/planner7.py)

**Direct-transfer trace, step 0.** The five legal Sioux Falls actions already specify a road pair. Widening adds capacity without connecting any new endpoints. The native candidate generator needs a CityState, house, shops, and grid. It cannot generate a widening action. Even granting three proxy values (cost, remaining budget and uncongested time), passing them to the actual priority and hold methods raises missing-key errors at `bridges_needed` and `bridge_stock`, respectively. The expressions still use 40 other priority terminals and 15 other hold terminals after granting those proxies. No direct action, final allocation, elapsed solve time, savings or optimality gap can be assigned. [Executed interface probe and expression inspection](audit.json)

## Inputs to the executed diagnostic

The table covers every terminal in the priority and hold expressions. The last 16 globals are shared by both. The later v7 runtime reader also requires `driveway_turn` (binary) as an argument, though neither expression uses it. All raw values go through the original division by the scale shown. There is no clipping, fitting or change of sign. Flags are 0 or 1, degrees are 0–8, counts, distances and elapsed times are nonnegative, and supply margins are signed. Divisors are scales, not empirical maxima. The complete numeric vector from the common game fixture, including all zeros, is archived. [Transforms](../../../evolved_rules/gp.py) · [Feature definitions](../../../evolved_rules/features.py) · [Fixture values](native_context.json)

| Terminal(s) | Native meaning and unit | Divisor | Sioux Falls input used |
|---|---|---:|---|
| tiles_needed | Road inventory charged for the candidate | 64 | One unit for a paired widening. Budget proxy. |
| bridges_needed | Bridge inventory consumed | 64 | Fixture. No bridge items in the task. |
| path_len, turns | Grid steps and changes of direction on proposed path | 64 each | Fixture. A two-node arc has no construction strokes. |
| new_junctions, shared_cells | Newly formed junction count and path cells serving another colour | 64 each | Fixture. Widening preserves topology and has no colour. |
| is_attach, is_direct, is_separated, is_clean, is_evo | Five native route-kind flags | 1 each | Fixture. Widening has no route kind. |
| path_cost_s | Uncongested seconds over planned path and onward to the target shop | 1024 | Mean free-flow seconds of the paired road segments. A segment proxy for an end-to-end path. |
| house_served | Origin house already reaches a same-colour shop | 1 | Fixture. Zone trips have no assigned house/colour. |
| shop_demand, shop_unassigned, shop_capacity | Outstanding pins, unreserved pins and shop pin capacity | 64 each | Fixture. OD volume and road capacity do not count pins. |
| shop_overcrowded | Seconds the target shop has been overcrowded | 1024 | Fixture. Static assignment has no shop timer. |
| shop_rate, shop_houses | Pins/minute from a sliding observation window, count of connected same-colour houses | 64 each | Fixture. No shop history or households. |
| colour_margin | Estimated supply minus pin demand for the house colour, trips/minute | 64 | Fixture. No dispatch fleet or colour. |
| near_shop_junctions, ends_near_shop | Count of route cells gaining a junction link near a doorstep, endpoint-near-doorstep flag | 64, 1 | Fixture. No doorsteps or grid radii. |
| shop_doorstep_degree | Maximum road degree at target shop doorsteps | 8 | Fixture. Intersection degree lacks the doorstep meaning. |
| shop_heading, shop_stuck | Cars heading to target shop, stuck cars near it | 64 each | Fixture. Equilibrium link volumes have neither vehicle stages nor positions. |
| pair_connected, tiles_saved | Connected target-pair flag, old network path length minus proposed length for a shortcut | 1, 64 | Fixture. No new path or native target-pair candidate. |
| road_stock, bridge_stock | Remaining inventory of road units and bridge items | 64 each | Remaining lane budget for road_stock (1–10 at decisions). Fixture for bridge_stock. |
| time | Game seconds since start | 4096 | Fixture. No clock advances between lane choices. |
| unserved_houses, unserved_shops | Houses with a matching shop but no connection, shops with no connected matching house | 64 each | Fixture. OD pairs remain routable. |
| pending_refunds | Road tiles awaiting removal/refund | 64 | Fixture. No removal state. |
| next_offer_s | Seconds until next inventory offer | 1024 | Fixture. No offers. |
| disconnected_components | Excess serving components across colours | 64 | Fixture. A connected road graph has no colour-service partition. |
| edge_distance | Nearest building's distance to playable border in tiles | 64 | Fixture. No comparable border or tile units. |
| worst_overcrowded, worst_margin | Maximum shop timer in seconds and minimum colour supply margin in trips/minute | 1024, 64 | Fixture. No shop timers or colour supply. |
| shops, houses | Counts of spawned shops and houses | 64 each | Fixture. A zone aggregates origins and destinations. |
| worst_doorstep_degree | Largest shop doorstep degree | 8 | Fixture. No doorsteps. |
| most_stuck_near_shop, stuck_cars | Maximum stuck cars near a shop, count of all stuck driving cars | 64 each | Fixture. No individual driving-speed observations. |

The fixture is the first legal route of the existing one-house, one-shop `test_candidates._layout()` at game time zero. It supplies a complete internally observed reference vector before the three overrides. Native candidate and global inputs are sampled before building, and demand-rate memory updates per observation. Only remaining budget changes over diagnostic steps. The five free-flow times are 72, 108, 144, 144 and 108 seconds, versus 10 seconds for the fixture route. Division by 1,024 yields 0.0703–0.1406 for the adapter. We did not measure the champion's training distribution. There is no evidence for equating these road times with Mini Motorways service paths.

In this fixture the native worst-overcrowding timer is zero, so its interaction with path time drops out. Across candidates the only varying term is +0.2488 times scaled path time. The diagnostic therefore prefers the longest free-flow segment available. Removing the time proxy would tie every eligible action at each step. Another common context could change both the sign (through the timer interaction) and the hold decision. The same frozen context and rule were used in all five cases.
