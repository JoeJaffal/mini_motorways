# Online GP implementation check (Tokyo seed 400)

A one-map smoke test of the online GP code in [evolved_rules/online_gp](../../../evolved_rules/online_gp/README.md), run on 30 November 2026 before the multi-map study. It starts from the Stage 0 tools in `evolved_rules/ops`.

## Design

The hypothesis is that switching one C* tree in response to the state of a map can improve final trips over C*, a static replacement and an unconditional timed replacement. The library fixes five priority donors, two upgrade donors and one hold donor. Rules observe 16 global state features on grid minutes 0, 3, 5, 7, 9, 11, 13, 15, 17, 19 and 21. An unfired rule contributes zero difference from C*. Live play rounds observations to four decimals because the Stage 0 recorder stores that precision. Search and validation share the first-fire rule.

The planned search uses 152 maps on seeds 400-437, selection 48 maps on seeds 438-449, and the pre-registered fresh comparison 200 maps on seeds 450-499. The smoke measurements apply only to Tokyo seed 400.

## Reproduction

The f35 Release host, keyed randomness, hash seed 0, Python 3.12 and a base cap of 3600 game seconds. The pool and twins are written to `../s0-out/g10-smoke/`.

```bash
export PYTHONHASHSEED=0
python -m pytest -q evolved_rules/tests/test_online_gp.py
python -m pytest -q evolved_rules/tests -m 'not host'
```

## Measured checks ([checks.json](checks.json))

Tokyo 400 reached every grid minute. Its 780-trip base produced 88 reachable edit cells (8 donors x 11 minutes), with zero excluded rows. One inert twin reproduced the base exactly. Two full games fired at minute 7 and matched the lookup table in fire minute, final trips and observation chain: the GP3 priority rule finished at 986 trips and the CMA7 upgrade rule at 374. These one-map checks establish replay agreement only; they say nothing about performance.

[Complete smoke table](table.json)
