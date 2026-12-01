"""gp-10 g10: the library of alternative trees for the trigger growth rule."""


def test_library_has_eight_distinct_entries():
    from evolved_rules.g10.library import LIBRARY
    assert len(LIBRARY) == 8
    assert len({e.name for e in LIBRARY}) == 8
    assert {e.tree for e in LIBRARY} == {"priority", "upgrade", "hold"}


def test_every_entry_parses_on_cstar_and_changes_its_tree():
    from evolved_rules.g10.library import LIBRARY, BASE, entry_text
    from evolved_rules.gp import TreePolicy
    base = BASE.read_text(encoding="utf-8")
    for e in LIBRARY:
        t = entry_text(base, e)
        TreePolicy(t)                      # same flags/planner, parses
        assert t != base
        changed = [a for a, b in zip(base.splitlines(), t.splitlines()) if a != b]
        assert len(changed) == 1 and changed[0].startswith(e.tree + ":")
