"""The library of alternative trees the trigger growth rule swaps into C*.

Each entry names one tree (priority, upgrade or hold) and a donor file holding that tree's line, copied verbatim
from an earlier formula file (gp-3, cma-1, cma-7, gp-7 finals, or a gp-10 M4 mutant). Applying an entry to C*
replaces only that tree's line; flags, planner, place and remove stay C*'s.
"""
from __future__ import annotations

from pathlib import Path
from typing import NamedTuple

from evolved_rules.ops.s0twin import edited_text

BASE = Path("evolved_rules/final/gp8/challengers/cstar.txt")
_DONORS = "evolved_rules/g10/donors"


class Entry(NamedTuple):
    name: str
    tree: str
    donor: str  # path of the donor file, relative to the repo root


def _entry(name: str, tree: str) -> Entry:
    return Entry(name, tree, f"{_DONORS}/{name}.txt")


LIBRARY: tuple[Entry, ...] = (
    _entry("prio_gp3", "priority"),
    _entry("prio_cma7", "priority"),
    _entry("prio_cma1", "priority"),
    _entry("prio_gp7", "priority"),
    _entry("prio_mut1", "priority"),
    _entry("upg_gp3", "upgrade"),
    _entry("upg_cma7", "upgrade"),
    _entry("hold_gp3", "hold"),
)


def entry_text(base_text: str, entry: Entry) -> str:
    """base_text with the entry's tree line replaced by its donor's line."""
    donor = Path(entry.donor).read_text(encoding="utf-8")
    return edited_text(base_text, entry.tree, donor)
