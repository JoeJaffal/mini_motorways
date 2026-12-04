# Carpark gate ignores red-light cars — 9 November 2026

[Report section 13](../../docs/training/simulator-repairs-2026-11-08/README.md#13-map-3101-a-red-light-car-held-the-carpark-gate-simulator-2026-11-087), [commit table](#simulator-repairs-of-8-9-november-2026-commits-and-invalidated-results). A car waiting at a red light can no longer take or keep the engineered carpark gate (simulator `2026-11-08.7`); this fixes LA 3101's late collapse. 85 core/7 environment/6 reward/10 map PASS. Deterministic lights comparison: 580.3 with lights vs 535.5 without (6 better, 4 worse). `main` carries the same simulator, as a simulator-only copy. No training.

# Carpark chunk arbitration — 8 November 2026

[Report section 12](../../docs/training/simulator-repairs-2026-11-08/README.md#12-carpark-lanes-as-original-chunks-gate-kept-simulator-2026-11-086), [commit table](#simulator-repairs-of-8-9-november-2026-commits-and-invalidated-results). Carpark lanes arbitrated as the original's chunks and registered as inbound lanes (simulator `2026-11-08.6`); removing the engineered gate deadlocks our entrance geometry, so it stays. 84 core/7 environment/6 reward/10 map PASS. Lights comparison 529.7 vs 535.5 without. Ready for the Evolved Rules re-evaluation and gp-5. No training here.

# Original traffic lights replicated — 8 November 2026

[Report section 11](../../docs/training/simulator-repairs-2026-11-08/README.md#11-original-traffic-lights-replicated-simulator-2026-11-085). Original traffic-light phases and permissions replicated from Mohammad's inspected rules (simulator `2026-11-08.5`). Three new checks fail on .4 and pass; 83 core/7 environment/6 reward/10 map PASS. Deterministic lights on/off (LA 3100-3109): stuck time up to 237 s → ≤4.7 s; lights 408.4→510.5 vs 513.2 without. Carpark chunk arbitration is next. No training.

# Original signal/carpark follow-up documented — 8 November2026

[Read-only response](../../docs/training/simulator-repairs-2026-11-08/ORIGINAL_SIGNALS_CARPARKS_ANSWER.md). Signal blocked-count/weights/amber semantics and carpark chunk arbitration documented with numeric evidence. No engine edits, model evaluations, training or deployment; runtime merge-toggle/other overrides remain uncertain.

# Carpark gate measures every car at one point — 8 November 2026

[Report section 9](../../docs/training/simulator-repairs-2026-11-08/README.md#9-carpark-gate-cars-passing-through-measured-at-the-same-point-simulator-2026-11-084), [note to Mohammad](../../docs/training/simulator-repairs-2026-11-08/NOTE_CARPARK_GATE_CHANGE.md). Carpark approach gate: cars passing through a shared lot are now gated at the same outside-approach point as arriving cars, and gate waits are visible to cycle recovery (simulator `2026-11-08.4`). The v20 lock reconstruction fails on .3 and passes; 82 core/7 environment/6 reward/10 map PASS. v20 replay: 620 trips, no deadlock. New finding: a signal phase that never switches in v21; question sent to Mohammad with a note on the gate change. No training.

# Original junction arbitration replicated — 8 November 2026

[Report section 8](../../docs/training/simulator-repairs-2026-11-08/README.md#8-original-junction-arbitration-replicated-simulator-2026-11-083), [commit table](#simulator-repairs-of-8-9-november-2026-commits-and-invalidated-results). The original's junction entry arbitration is replicated from Mohammad's rule description (simulator `2026-11-08.3`): lane-count gate, red light, blocking-cycle shove, shared-exit space test, committed-candidate eligibility and route-time registration. Three new checks fail on the previous engine; 81 core/7 environment/6 reward/10 map PASS. Replays v20 and v21 have no deadlock (490 and 488 trips). A carpark gate lock at shared lot 20 now ends them; not fixed, awaiting the user. No training.

# Original junction-rule answer documented — 8 November 2026

[Six-question response](../../docs/training/simulator-repairs-2026-11-08/ORIGINAL_SPACE_CHECK_RULE_ANSWER.md). Conditional gap checking plus eligible-prefix arbitration/blocking-cycle recovery confirmed; no blanket box rule or guarantee ofv21fix. Read-only source/config audit only; no engine/fixture/run changes. Runtime45sfeature and stopped-connection geometry remain unresolved.

# Simulator repairs after resume — 8 November 2026

[Report](../../docs/training/simulator-repairs-2026-11-08/README.md), [commit table and invalidated results](#simulator-repairs-of-8-9-november-2026-commits-and-invalidated-results). Reward-v4 drift isolated to the intended rule-77 native join (new fixture v5); stale `Waiting` on arrival fixed; additive `simulatorVersion` (`2026-11-08.2`); permanent roundabout/junction yield-cycle deadlock proven and fixed; v21 regenerated from the builder with the seven listed corrections (topology check passes 400/400). 79 core/7 environment/6 reward-v5/10 map PASS. A physical adjacent-junction gridlock ends v21 and awaits a user rule decision; Unity player not rebuilt; no training or push.

# Missing-file transfer ready locally — 8 November 2026

[Transfer bundle and review response](../../docs/training/full-replay-review-2026-11-08/LOCAL_TRANSFER_RESPONSE.md). Verified2368payloads,924MiBlocalZIP; no external upload. Simulator work remains stopped in this transfer iteration. Source77checks from Aya are recorded; reward-v4drift remains unexplained. No engine/fixture/training change.

# Resume check: reward-v4 regression found — 8 November 2026

[Resume review for approval](../../docs/training/full-replay-review-2026-11-08/RESUME_REVIEW_FOR_APPROVAL.md). Committed 77-suite source (`d6bc639`, including the dedup edit) re-checked on another machine: 77 core PASS, 10 map PASS; environment 6/7 (missing local `tmp/` only); **reward v4 FAILS: ordinary LA fixture now 23 trips/no game-over vs 13/game-over**, so the 75–77 changes alter ordinary play (cause not yet isolated). No engine, fixture or test changes. Awaiting Mohammad's approval and local files; no training.

# EMERGENCY STOP — 8 November 2026

User requested stop/save. Saved state and continuation plan (in branch history). Installed74-suite player; source77candidate ahead, final small dedup edit not retested. No active matching diagnostics found. Full replay/parity unvalidated; do not resume automatically. No training.

# Shared-carpark replay repair under verification — 8 November 2026

[Full review](../../docs/training/full-replay-review-2026-11-08/README.md): shared-lot through-routing independently implemented; initial71core/7environment/6reward/10mapPASS. Erased old motorway endpoint cleanup72PASS. v15reaches371/game-over957.05s with shared outside-turn deadlock; approach-boundary correction and bent mixed-flow regression pending. Strict input reconstruction435events still incomplete; partial scores are not a valid835comparison. Installed69-rule player unchanged. No learning, grants or score fitting.

# Movement audit installed; original event parity NOT matched — 8 November 2026

Missing reference movement factor3 and ordinary weighted/motorway minimum lookahead corrected.69 core/7 environment/6 reward-v4/10 map-version PASS; Unity prefix50/330/99 and startup verified. Installed with backup. [Audit and failing original timing gate](../../docs/training/event-parity-2026-11-08/README.md). Original first-delivery estimate17.418vs17.45, but later events still mismatch. No exact original state/full trace or identical behavior claim. No learning.

# Recorded carpark performance repair — 8 November 2026

Boundary reservation bypass and bay merge cycles repaired;67 core/7 environment/6 reward/10 map-version checks PASS. Same297.45s trace improves24/game-over→30/no game-over,330s37/no failure. [Details](../../docs/training/video-performance-repair-2026-11-08/README.md). Full original parity and later trace remain unvalidated; no demand/stock/seed tuning or learning. Player rebuilt/verified/installed with local backup; visible prefix330 reopened paused.

# Custom seed and scenario playback — 8 November 2026

Numeric seed input/CLI and fixed-event JSON playback installed in Original player.58 core checks plus Unity/headless scenario agreement and normal startup smoke pass. [Usage](../Scenarios/README.md), [evidence/limits](../../docs/training/custom-video-scenario-2026-11-08/README.md). Video reconstruction remains draft: original835 vs simulation24 at297.45s,84/780events; not exact recovered seed or validated full parity. Red dynamic parking blockage remains open; no gameplay fix to fit score.

# Current implementation status — 28 October 2026

This is the current snapshot. [VERSIONS.md](VERSIONS.md) specifies the rule sets; [Reports/README.md](../Reports/README.md) indexes the supporting evidence. Earlier reports and the decision history describe their dated milestones and may use smaller test counts.

## Implemented

| Area | Current behavior |
| --- | --- |
| Packaging | Separate Original and Custom apps, fixed rules per scene, one shared Unity-independent core |
| Cities | Los Angeles, Beijing, Tokyo, Dar es Salaam and London; Tokyo retains all six color groups |
| Original progression | Recovered playable bounds, expansion curves, starting offsets, demand ramps and schedule metadata |
| Original materials | City starting stocks, partial weekly package choices, retirement and material reuse |
| Motorways | Two-way links, vehicle paths, finite stock, retirement and endpoint editing retaining committed paths |
| Destinations | Scheduled circle upgrades, age eligibility, doubled demand, capacity 6 to 9, three-bay single lots |
| Shared lots | Two colors sharing nine bays and two entrances in four orientations |
| London rail | Train movement/stops, four-cell station platforms, batch demand and crossing closures/release |
| Original parking | Connected circulation/branch lanes, diagonal bay midpoint stops/headings, drive-through paths and release before lot exit |
| Custom | Fixed working area, unlimited construction, permanent spending, prices 2/5 additional/10/8, 30-second grace and approximate rejection; no motorways or trains |
| Headless | The same simulation files exposed through JSON requests and detached observations |
| AI replay (`mohammad` branch) | Exact ordinary-command recordings, per-command outcome validation, read-only Original player playback and final-map inspection; no gameplay rule changes |
| Driveway connections | Building a road at a visible driveway end automatically attaches the parcel; ordinary adjacent roads still require a drawn link |
| House driveway editing | Draw outward from a house with the Road tool to choose a cardinal or diagonal exit; invalid terrain and occupied parcels are rejected |
| Roundabout conversion | Placement accepts moving traffic; committed lane paths can clear while subsequent routes use the circle |
| Geometry and crossing clearance | Circular roundabout paths/rendering share the researched radius; road width and lane offset follow atlas constants; exit-section crossing reservations release without holding the previous lane |

## Evidence

- **39 shared suites** pass in .NET and Unity, including two AI replay checks added on `mohammad`. The Original player was rebuilt for replay support; earlier Original/Custom builds and geometry checks are documented in the [investigation](../Reports/traffic-and-scale-investigation.md). These checks show internal consistency, not original-game parity.
- The RNG component matches **180 installed-assembly values** across five seeds. Full random call order and seeded-run equivalence are unverified.
- All **53 ordered London rail cells**, loop flag and origin index match the installed topology component. This does not validate train movement timing.
- Live London observation and selected LA/London footage informed visual and parking corrections. These are exploratory structural comparisons, not synchronized motion measurements.
- An original London Classic journal is preserved privately. Its supported envelope is decoded; the full simulation object graph is not.

## Accepted for now

The user accepted the current parking entrance and concurrency approximations while work proceeds on other differences. Surface paths connect to entrance centers, access is conservatively serialized, and a trip retains its selected entrance for its return. These remain documented timing/capacity differences; they do not require another user decision.

## Remaining replication work

- Exact spawn placement, support-house logic, random draw ordering, seed initialization and fixed-point/process timing. (`2026-11-11.g1`, decisions 085–088: OriginalReference free play now follows the original's placement weights, building influence, dead zones, driveways, edges, house scheduling and double-lot/circle fallbacks; random draw ordering and process timing remain open.)
- Full motorway/traffic geometry, merge/conflict/rerouting rules and queue behavior.
- Weekly weighting/history, bridge/edit accounting and tunnels.
- Exact station placement, train stopping/motion, batch demand and crossing timing.
- Full original-journal graph import and controlled successive-state comparisons.
- Broader presentation/input differences. Independent viewer drawings are not original game artwork or UI.

`exactReplicaValidated` remains false, and `requireExact:true` refuses a reset. Internal tests show reconstruction consistency, not original-game equivalence. Numeric source hashes are in [REFERENCE_DATA.json](REFERENCE_DATA.json).

8 November fidelity repair: [roundabout concrete conservation](../../docs/training/roundabout-concrete-fix-2026-11-08/README.md) implemented in source;44 shared suites pass. Other approximation entries remain open; current Windows player has not been rebuilt.

8 November repairs: [verification/deployment](../../docs/training/gameplay-fidelity-repairs-2026-11-08/README.md),54 suites plus adapter/player checks. Supersedes parking entrance-center/whole-lot gate and tile-based material descriptions above for current source/Original build. Exact placement/RNG/traffic parity remains open. New recording request now freezes further changes: [comparison audit](../../docs/training/recorded-game-comparison-2026-11-08/README.md),835 original, matched simulator score unavailable.

# Simulator repairs of 8-9 November 2026: commits and invalidated results

Moved here from the 8 November simulator note. Full evidence: [simulator repairs report](../../docs/training/simulator-repairs-2026-11-08/README.md). Simulator version `2026-11-08.7`; later versions (f-series) are described in [VERSIONS.md](VERSIONS.md).

## Commits (in order, after `b2aa40c`)

| Commit | Change | Gameplay/scoring? | Protocol? |
| --- | --- | --- | --- |
| `eed2189` | Reward-v4 drift isolated to the rule-77 native join; new `reward-fixture-v5.json`; `test_rewards.py` points at v5 | No (test fixture only) | No |
| `098e0ac` | A car's current `Waiting` is cleared when it arrives home or parks | Yes, minor (traffic-light weighting starts from 0) | `waiting` values for home/parked cars |
| `9ec4696` | `simulatorVersion` on every reply; `TrafficHost --version` | No | Yes, additive |
| `b7486e6` | A car blocked by a stationary conflicting vehicle no longer holds junction priority (removes a permanent roundabout/junction deadlock) | **Yes** | No |
| `a6931fb` | Replay input v21 regenerated from the builder with the seven listed corrections | No (replay data only) | No |
| `c26988f`, `20fece0`, `ae113aa` | Documentation, the space-check request and its answer | No | No |
| `26e93e5` | **Original junction entry arbitration** (lane-count gate, shove, shared-exit space test, eligibility, route-time registration) for OriginalReference | **Yes** | No |
| `07f471a` | Documentation of `26e93e5` | No | No |
| `eb3e31a` | **Carpark gate:** cars passing through a shared lot are gated at the outside approach like arriving cars; gate waits visible to cycle recovery | **Yes** | No |
| `a323ba2`, `695b753`, `0863ae1` | Carpark-gate note, signals/carpark answer, stuck-light measurement | No | No |
| `b01bec4` | **Original traffic lights:** phase timing, nearby guard with same-chunk early stop, commitment-age weights, amber keeps permission, right on red | **Yes** | No |
| `b702524` | Documentation of `b01bec4` | No | No |
| `221ef56` | **Carpark chunk arbitration:** carpark lanes arbitrated as the original's chunks and registered as inbound lanes; engineered gate kept | **Yes** | No |
| `1bbf736`, `4537de8` | Documentation of `221ef56`; simulator README aligned with `main` | No | No |
| `4cf6ade` | **Carpark gate:** a car held by a red light may not take or keep the gate (fixes LA 3101's late collapse) | **Yes** | No |

Checks on `2026-11-08.7` (`4cf6ade`): 85 core suites, 7/7 environment, 6/6 reward and 10 five-map runs, all PASS.

## Which old results are invalid

**All Evolved Rules results made before this repair.** `gp4`'s simulation core is byte-identical to `64a1ee5` (28 October). The repaired simulator adds the 8 November fidelity repairs (`d6bc639`) as well as the commits above. Results from `64a1ee5` must not be reused or compared as if they came from the same simulator. Main gameplay changes since `64a1ee5`:

- **Movement:** a reference movement factor of 3 (cars much faster) and distance-weighted lookahead.
- **Construction:** concrete priced per connection, with refunds after traffic clears; roundabout concrete is conserved.
- **Demand and timing:** demand rates, per-colour supply cadence and demand/failure timing changed; weekly upgrade offers now use weighted offers (not-offered growth, milestones).
- **Parking:** carpark boundary/lane clearance, bay-merge reservations, an approach gate before the outside turn, and through-traffic across shared lots (doubled route cost, no delivery credit).
- **Roads and signals:** traffic-light phases kept for deleted connections until their cars clear; erased motorway-endpoint cells cleaned up later.
- **Native joins (rules 75 and 77):** a motorway onto a building's native driveway end attaches for free; two native stubs meeting at an empty cell join for free, including at spawn time. This alone changes ordinary games: the reward fixture went from 13 trips/game-over to 30 trips/game-over at 305 s.
- **Junction priority (`b7486e6`), then the original arbitration (`26e93e5`):** OriginalReference junction entry now follows the original's documented rules. This changes decisions wherever cars meet at junctions, including lights: green ignores crossing geometry, and a light on a tile with 2 or fewer lanes has no effect.

**PPO results** recorded on the 74-suite or older simulator are likewise historical: the native-join rules and `b7486e6` change ordinary games. Old results stay valid only for the simulator they were produced on. Recordings made on `64a1ee5` do not reproduce on `2026-11-08.2` or later, because gameplay changed; key cached results on `simulatorVersion` and record it with each game next to the simulator commit.

## Headless protocol

Backward compatible from `64a1ee5` to `2026-11-08.7`: no request or reply field was removed or renamed, and the observation layout is unchanged. Additions: `simulatorVersion` (string) on every reply, including errors and `drawchoices`, and in the `--run-scenario`/`--verify-replay` summaries; `TrafficHost --version` prints it. Hosts built before 8 November send no such field. Since `64a1ee5`: request `includeConnectivity` (reset) with replies `usefulConnectedHouses`/`usefulConnectivity`; command `drawchoices`; reply `networkVersion`; CLI `--run-scenario`. See the [headless README](../Headless/README.md) for semantics.

## Open at `2026-11-08.7`

- In the deterministic lights on/off comparison on LA 3100-3109, lights went from -104.8 to -2.7 trips after `.5`; map 3101 still lost 197 for an uninvestigated cause at that point (with the `.7` gate fix: 580.3 with lights vs 535.5 without, 6 maps better, 4 worse).
- The engineered carpark approach gate stays, because our entrance geometry deadlocks without it. Retiring it needs the entrance and exit lanes rebuilt.
- The original arbitration is replicated as described, but all-leader "pushing", the stopped-candidate geometry argument and the 45 s escape are not implemented.
- Exact parity, hidden RNG and action timing are unverified; `exactReplicaValidated` is false. Replay scores at that version (v21: 570 trips) were partial diagnostics, not a comparison with the 835-trip recording.
- Parallel hosts: a 10-host 0x800705AA crash had no host-side cause in measurement (about 56 MB, 177 handles and 8 threads per host) and was not reproduced. Eight hosts was the safe setting observed.
