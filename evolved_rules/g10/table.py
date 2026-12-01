"""gp-10 g10: the outcome table of the trigger growth rule.

One table holds, for every map, the base game's final trips (C* played unchanged), its per-minute game states (from
`s0twin series`) and, for every (grid minute, library entry), the final-trips difference of the twin that swapped the
entry in at that minute (from `s0twin twin --variants edit`) minus the base game's. A rule's outcome on a map is then a
lookup: fire minute from the states (trigger.fire_minute), difference from `outcome`.

Map key: "<tag>|<city>|<seed>". Diff key: (map, minute, entry). One physical map (city, seed) is in one table only:
`merge` refuses the same (city, seed) under two tags (search.split reads only the seed, so it would count twice).
Each twin dir must be the s0twin run of its entry on the pool given: its meta.json is checked (edit_tree, edit_sha of
the entry's edited C* text, base) and a mismatch raises. A twin row that errored or whose refeed did not
reproduce the base game is left out of `diff` and listed in `excluded`; asking `outcome` for that cell raises KeyError.
A base game or series row that errored drops its map (listed in `excluded`).

    python -m evolved_rules.g10.table build --tag T --pool P --series S --twins entry=DIR ... --out FILE
    python -m evolved_rules.g10.table merge A B ... --out FILE
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from evolved_rules.g10.library import BASE, LIBRARY, entry_text
from evolved_rules.g10.trigger import GRID
from evolved_rules.ops import s01, s0twin

_BAD_ROW_FIELDS = ("error", "mismatch", "prefix_mismatch", "skipped")   # as s01 and s0twin check them


@dataclass
class Table:
    maps: list[str]
    base: dict[str, int]
    states: dict[str, dict[str, dict[str, float]]]
    diff: dict[tuple[str, int, str], int]
    ended: dict[str, int]
    excluded: list[dict]


def _map_key(tag: str, row: dict) -> str:
    return f"{tag}|{row['city']}|{row['seed']}"


def _bad_reason(row: dict) -> str | None:
    for f in _BAD_ROW_FIELDS:
        if row.get(f):
            return f
    return None


def _excluded(kind: str, key: str, row: dict | None, reason: str, entry: str | None = None) -> dict:
    return {"kind": kind, "map": key, "minute": None if row is None else row.get("minute"), "entry": entry,
            "reason": reason, "detail": None if row is None else row.get(reason)}


def _check_twin_meta(entry: str, d: Path, pool: Path, base_text: str) -> None:
    """ValueError unless twin dir d is the s0twin twin run of the entry on this pool: its meta.json has
    edit_tree == the entry's tree, edit_sha == the hash of the entry's edited C* text, and base == the pool path."""
    e = next(x for x in LIBRARY if x.name == entry)
    want = {"edit_tree": e.tree, "edit_sha": hashlib.sha256(entry_text(base_text, e).encode()).hexdigest()[:16]}
    meta = s01.load_meta(Path(d))
    if not meta:
        raise ValueError(f"twin dir {d} for entry {entry!r} has no meta.json")
    bad = [f"{k} is {meta.get(k)!r}, not {v!r}" for k, v in want.items() if meta.get(k) != v]
    if meta.get("base") is None or Path(meta["base"]) != Path(pool):
        bad.append(f"base is {meta.get('base')!r}, not the pool {str(pool)!r}")
    if bad:
        raise ValueError(f"twin dir {d} is not the {entry!r} twin run on {pool}: " + "; ".join(bad))


def build(tag: str, pool: Path, series: Path, twin_dirs: dict[str, Path]) -> Table:
    """The table of one machine's base pool, its series and its twin runs (entry name -> s0twin twin output dir)."""
    if not tag or "|" in tag:
        raise ValueError(f"tag {tag!r} must be non-empty and contain no '|' (it is a field of the map key)")
    names = {e.name for e in LIBRARY}
    for entry in twin_dirs:
        if entry not in names:
            raise ValueError(f"unknown library entry {entry!r}")
    base_text = BASE.read_text(encoding="utf-8")
    for entry, d in twin_dirs.items():
        _check_twin_meta(entry, Path(d), Path(pool), base_text)
    t = Table([], {}, {}, {}, {}, [])

    # base games: final trips and the last grid minute each reached
    policy: dict[str, str] = {}
    dropped: set[str] = set()
    for g in s01.load_games(pool).values():
        key = _map_key(tag, g)
        if key in policy:
            raise ValueError(f"two base games for map {key} in {pool} (one pool must hold one policy)")
        policy[key] = g["policy"]
        if _bad_reason(g):
            dropped.add(key)
            t.excluded.append(_excluded("base", key, g, _bad_reason(g)))
            continue
        reached = [m for m in GRID if str(m) in g["snaps"]]
        if not reached:
            raise ValueError(f"base game {key} has no snapshot on the grid {GRID}")
        t.base[key] = int(g["trips"])
        t.ended[key] = max(reached)

    # series: the per-minute states of each base game
    rows: dict[str, dict] = {}
    for r in s0twin.load_rows(Path(series)).values():
        if r.get("variant") != "series":
            continue
        key = _map_key(tag, r)
        if key not in policy:
            raise ValueError(f"series row for map {key}, which is not in the pool {pool}")
        if r["policy"] != policy[key]:
            raise ValueError(f"series row for map {key} is of policy {r['policy']!r}, the pool's is {policy[key]!r}")
        rows[key] = r
    for key in sorted(t.base, key=lambda k: (k.split("|")[1], int(k.split("|")[2]))):
        r = rows.get(key)
        reason = "missing" if r is None else _bad_reason(r)
        if reason:
            dropped.add(key)
            t.excluded.append(_excluded("series", key, r, reason))
            continue
        t.maps.append(key)
        t.states[key] = r["state"]
    for key in dropped & set(t.base):
        del t.base[key], t.ended[key]

    # twins: final trips minus the base game's
    for entry, d in twin_dirs.items():
        for _, r in sorted(s0twin.load_rows(Path(d)).items()):
            if str(r.get("variant")).split("@", 1)[0] != "edit":
                continue                                    # inert, null and undo twins are not outcomes
            key, m = _map_key(tag, r), r.get("minute")
            if m not in GRID:
                raise ValueError(f"twin row {s0twin.row_key(r)} in {d}: minute {m!r} is not on the grid {GRID}")
            if key not in policy:
                raise ValueError(f"twin row {s0twin.row_key(r)} in {d}: map {key} is not in the pool {pool}")
            if r["policy"] != policy[key]:
                raise ValueError(f"twin row {s0twin.row_key(r)} in {d}: policy {r['policy']!r}, the pool's is "
                                 f"{policy[key]!r}")
            if key in dropped:
                continue
            reason = _bad_reason(r)
            if reason:
                t.excluded.append(_excluded("twin", key, r, reason, entry))
                continue
            if m > t.ended[key]:
                raise ValueError(f"twin row {s0twin.row_key(r)} in {d}: minute {m} is after the base game's last "
                                 f"snapshot ({t.ended[key]})")
            cell = (key, m, entry)
            if cell in t.diff:
                raise ValueError(f"two twin rows for cell {cell} (second: {s0twin.row_key(r)} in {d})")
            t.diff[cell] = int(r["trips"]) - t.base[key]
    return t


def _physical(key: str) -> str:
    """The "<city>|<seed>" part of a map key: the map itself, whichever machine (tag) played it."""
    return key.split("|", 1)[1]


def merge(tables: list[Table]) -> Table:
    """The union of tables whose physical maps (city, seed) are disjoint, i.e. different seed shares. The same
    (city, seed) in two tables raises ValueError, under the same tag or not, usable or excluded: search.split reads
    only the seed, so a map played on two machines would silently count twice."""
    out = Table([], {}, {}, {}, {}, [])
    seen: dict[str, int] = {}                               # physical map -> index of the table it came from
    for i, t in enumerate(tables):
        phys = {_physical(k) for k in t.maps} | {_physical(x["map"]) for x in t.excluded}
        dup = sorted(p for p in phys if p in seen)
        if dup:
            raise ValueError(f"map {dup[0]} (city|seed) is in tables {seen[dup[0]] + 1} and {i + 1} "
                             f"({len(dup)} maps in common): one physical map must come from one machine only")
        seen.update({p: i for p in phys})
        out.maps += t.maps
        out.base.update(t.base)
        out.states.update(t.states)
        out.diff.update(t.diff)
        out.ended.update(t.ended)
        out.excluded += t.excluded
    return out


def outcome(t: Table, map_key: str, minute: int | None, entry: str) -> int:
    """Final trips of the twin that swapped `entry` in at `minute`, minus the base game's. 0 when the rule never
    fired (minute None) or the game was over by then (minute after its last grid snapshot). KeyError when the cell
    should exist but does not (an excluded twin row, or a twin that was never run)."""
    if minute is None or minute > t.ended[map_key]:
        return 0
    return t.diff[(map_key, minute, entry)]


def to_json(t: Table) -> dict:
    return {"maps": t.maps, "base": t.base, "states": t.states, "ended": t.ended, "excluded": t.excluded,
            "diff": {f"{m}|{minute}|{entry}": v for (m, minute, entry), v in t.diff.items()}}


def from_json(d: dict) -> Table:
    diff = {}
    for k, v in d["diff"].items():
        m, minute, entry = k.rsplit("|", 2)
        diff[(m, int(minute), entry)] = v
    return Table(d["maps"], d["base"], d["states"], diff, d["ended"], d["excluded"])


def save(t: Table, path: Path) -> None:
    Path(path).write_text(json.dumps(to_json(t)) + "\n", encoding="utf-8")


def load(path: Path) -> Table:
    return from_json(json.loads(Path(path).read_text(encoding="utf-8")))


def _summary(t: Table) -> str:
    why = Counter((x["kind"], x["reason"]) for x in t.excluded)
    lines = [f"{len(t.maps)} maps, {len(t.diff)} cells, {len(t.excluded)} excluded"]
    lines += [f"  excluded {kind} {reason}: {n}" for (kind, reason), n in sorted(why.items())]
    return "\n".join(lines)


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else list(argv)
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    bp, mp = sub.add_parser("build"), sub.add_parser("merge")
    bp.add_argument("--tag", required=True)
    bp.add_argument("--pool", required=True, help="s01 play output dir (the base games)")
    bp.add_argument("--series", required=True, help="s0twin series output dir")
    bp.add_argument("--twins", nargs="+", required=True, metavar="ENTRY=DIR", help="s0twin twin output dir per entry")
    mp.add_argument("tables", nargs="+")
    for q in (bp, mp):
        q.add_argument("--out", required=True)
    a = p.parse_args(argv)
    if a.cmd == "build":
        twin_dirs: dict[str, Path] = {}
        for spec in a.twins:
            entry, eq, d = spec.partition("=")
            if not eq or not d or entry in twin_dirs:
                p.error(f"--twins wants distinct ENTRY=DIR items, got {spec!r}")
            twin_dirs[entry] = Path(d)
        t = build(a.tag, Path(a.pool), Path(a.series), twin_dirs)
    else:
        t = merge([load(Path(f)) for f in a.tables])
    save(t, Path(a.out))
    print(_summary(t))
    return 0


if __name__ == "__main__":
    sys.exit(main())
