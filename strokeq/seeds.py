"""StrokeQ seed blocks (LosAngeles). Every block is a half-open range; the plan writes them inclusive.

Training data comes only from TRAIN. HELDOUT is the G0 held-out block and is never trained on. Plan 1 scores the
student on DEV only; SMOKE is for tests and identity checks; FINAL stays untouched in Plan 1.
"""

TRAIN = range(50000, 59900)
HELDOUT = range(59900, 60000)
DEV = range(60000, 60200)
SMOKE = range(60500, 60600)
FINAL = range(61000, 61400)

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
