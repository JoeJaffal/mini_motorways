# Validation and reference evidence

Reports establish their stated scope only. Passing reconstruction checks is not proof of original-game equivalence. The current feature/limitation snapshot is [IMPLEMENTATION_STATUS.md](../Docs/IMPLEMENTATION_STATUS.md).

## Current checks

| Report | Scope |
| --- | --- |
| [simulation-checks.txt](simulation-checks.txt) | Last shared suite run recorded by the Unity build (42 suites); the current headless `--self-test` reports 99 |
| [traffic-and-scale-investigation.md](traffic-and-scale-investigation.md) | Local geometry/junction research, controlled before/after runs, proportions and remaining limits |
| [five-map-protocol-checks.json](five-map-protocol-checks.json) | Ten map/version Debug-host runs, status and protocol checks |
| [repository-verification.json](repository-verification.json) | Checks rerun for repository organization and publication |
| [training-readiness.md](training-readiness.md) / [training-readiness.json](training-readiness.json) | OriginalReference: 60 bounded episodes/replays without training; interface gaps and required observation filtering |

Reproduce the shared checks with `dotnet run --project simulation/Headless -- --self-test` from the repository root. Then run `python scripts/verify_five_maps.py`. Unity's build entry point also runs the shared suites; it writes `simulation-checks.txt`.

## Original reference evidence

| Report | What it establishes |
| --- | --- |
| [reference-random-vectors.json](reference-random-vectors.json) | 180 values invoked from the installed RNG component; not complete spawn equivalence |
| [reference-london-rail.json](reference-london-rail.json) | 53 ordered cells, loop and origin match the installed topology component; not train timing |
| [reference-london-journal-envelope.json](reference-london-journal-envelope.json) | Sanitized metadata from an original London snapshot; full simulation graph remains undecoded |
| [live-london-observations.md](live-london-observations.md) | Exploratory live comparison, input limitations and station-display correction |
| [parking-reference-update.md](parking-reference-update.md) | Footage links/timestamps, parking changes, checks and remaining approximations |
| [Reference provenance](../Docs/REFERENCE_DATA.json) | Installed assembly/bundle hashes and numeric export scope |

No raw journals, original assemblies, original art or decompiled classes are included. The journal report omits device strings. Reproduction tools are documented in [scripts/README.md](../../scripts/README.md).

## Earlier milestones

Earlier dated milestone reports (the 17-suite baseline, separate-app and five-map milestones, bounded Custom evaluations, and the destination/RNG and shared-lot/London updates) are preserved in Git history, not on this branch.
