"""gp-10 g10: the outcome table of the trigger growth rule.

One table holds, for every map, the base game's final trips (C* played unchanged), its per-minute game states (from
`s0twin series`) and, for every (grid minute, library entry), the final-trips difference of the twin that swapped the
entry in at that minute (from `s0twin twin --variants edit`) minus the base game's. A rule's outcome on a map is then a
lookup: fire minute from the states (trigger.fire_minute), difference from `outcome`.

Map key: "<tag>|<city>|<seed>". Diff key: (map, minute, entry). A twin row that errored or whose refeed did not
reproduce the base game is left out of `diff` and listed in `excluded`; asking `outcome` for that cell raises KeyError.
A base game or series row that errored drops its map (listed in `excluded`).

    python -m evolved_rules.g10.table build --tag T --pool P --series S --twins entry=DIR ... --out FILE
    python -m evolved_rules.g10.table merge A B ... --out FILE
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from evolved_rules.g10.library import LIBRARY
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


def build(tag: str, pool: Path, series: Path, twin_dirs: dict[str, Path]) -> Table:
    """The table of one machine's base pool, its series and its twin runs (entry name -> s0twin twin output dir)."""
    if not tag or "|" in tag:
        raise ValueError(f"tag {tag!r} must be non-empty and contain no '|' (it is a field of the map key)")
    names = {e.name for e in LIBRARY}
    for entry in twin_dirs:
        if entry not in names:
            raise ValueError(f"unknown library entry {entry!r}")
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


def merge(tables: list[Table]) -> Table:
    """The union of tables whose maps are disjoint (different tags or different seed shares)."""
    out = Table([], {}, {}, {}, {}, [])
    for t in tables:
        dup = [m for m in t.maps if m in out.base]
        if dup:
            raise ValueError(f"map {dup[0]} is in two tables ({len(dup)} maps in common)")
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
