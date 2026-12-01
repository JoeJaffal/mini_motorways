"""Frozen single-tree substitutions for the C* pilot."""
from pathlib import Path
from typing import NamedTuple

from evolved_rules.ops.s0twin import edited_text

HERE = Path(__file__).resolve().parent
BASE = HERE.parent / "final/gp8/challengers/cstar.txt"


class Entry(NamedTuple):
    name: str
    tree: str
    donor: str


def _entry(name):
    donor = (HERE / "donors" / f"{name}.txt").read_text()
    return Entry(name, donor.partition(":")[0], donor)


LIBRARY = tuple(map(_entry, (
    "prio_gp3", "prio_cma7", "prio_cma1", "prio_gp7", "prio_mut1",
    "upg_gp3", "upg_cma7", "hold_gp3",
)))
ENTRIES = {entry.name: entry for entry in LIBRARY}


def entry_text(base_text, entry):
    return edited_text(base_text, entry.tree, entry.donor)
