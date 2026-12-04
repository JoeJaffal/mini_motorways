"""StrokeQ seed blocks (LosAngeles). Every block is a half-open range; the plan writes them inclusive.

Training data comes only from TRAIN. HELDOUT is the G0 held-out block and is never trained on. Plan 1 scores the
student on DEV only; SMOKE is for tests and identity checks; FINAL stays untouched in Plan 1.
"""

TRAIN = range(50000, 59900)
HELDOUT = range(59900, 60000)
DEV = range(60000, 60200)
SMOKE = range(60500, 60600)
FINAL = range(61000, 61400)
# Plan 2 exploratory item 4 (ruling R73, 2026-11-22): a second training block, because TRAIN is fully used. It lies
# clear of FINAL and of every avoided block; it holds dagger-r3's fresh maps and PANEL2 (scored only, never trained).
TRAIN2 = range(62000, 66000)

# Seeds used elsewhere (earlier GP/CMA-ES runs, evals, race probes, Mohammad's blocks): never used by StrokeQ.
AVOID: tuple[range, ...] = (
    range(1, 1000),
    range(1500, 1750),
    range(3300, 3600),
    range(5100, 5400),
    range(6100, 7100),
    range(8100, 8200),
    range(9000, 9100),
    range(10000, 50000),
    range(100000, 10**7 + 1),
    range(2000, 5000),  # Mohammad
    range(6000, 6100),  # Mohammad
)


def overlaps(a: range, b: range) -> bool:
    """True when the step-1 ranges a and b share at least one seed."""
    return max(a.start, b.start) < min(a.stop, b.stop)


def _incl(a: int, b: int) -> range:
    """The plan's inclusive block a-b as a half-open range."""
    return range(a, b + 1)


# Plan 2 (Task 1). Training waves already played inside TRAIN, by wave folder name.
USED_TRAIN: dict[str, range] = {
    "w1-clean": _incl(50000, 51599),
    "w2-fill": _incl(51600, 52199),
    "w1-weak-hand": _incl(52200, 52349),
    "w1-weak-separated": _incl(52350, 52499),
    "w2-clean": _incl(52500, 56499),
    "w2-extra": _incl(56500, 57499),
}
# DAgger waves on fresh maps (never played by the teacher).
DAGGER_FRESH: dict[str, range] = {"dagger-r1": _incl(57500, 58699), "dagger-r2": _incl(58700, 59899),
                                   "dagger-r3": _incl(62000, 64999)}  # r3: in TRAIN2 (R73)
# The most a DAgger re-use wave may take from w2-clean's maps; the wave uses the first x seeds (x in R44a).
DAGGER_REUSE_MAX: dict[str, range] = {"dagger-r1x": _incl(52500, 54299), "dagger-r2x": _incl(54300, 56099)}
# Plan 3 pilot exploration list (kind online), in this order; disjoint from both re-use ranges by construction.
PILOT_EXPLORE: tuple[int, ...] = tuple(_incl(56100, 57499)) + tuple(_incl(50000, 52199))
# Pilot power panel (scored only, never trained): inside dagger-r2's fresh block.
PILOT_PANEL: range = _incl(58700, 59699)
# R73 panel (scored only, never trained): the last 1,000 seeds of TRAIN2, disjoint from every training wave.
PANEL2: range = _incl(65000, 65999)
# R76 panel (scored only, never trained; checked clear of every gp range, R76-F): the seed-averaged C2 block.
PANEL3: range = _incl(66000, 66999)
# R78 panel (scored only, never trained; checked clear of every gp range, R78): the longer-student (C) block.
PANEL4: range = _incl(67000, 67999)


def dagger_wave_range(wave: str) -> range | None:
    """The fresh range, or the re-use maximum, of a DAgger wave folder name; None for any other name."""
    return DAGGER_FRESH.get(wave, DAGGER_REUSE_MAX.get(wave))
