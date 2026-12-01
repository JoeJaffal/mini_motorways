"""Build and combine lookup tables from machine-local Stage 0 outputs."""
import argparse
import hashlib
import json
import pickle
from dataclasses import dataclass, field
from pathlib import Path

from evolved_rules.ops import s01, s0twin
from .library import BASE, ENTRIES, entry_text
from .trigger import GRID

VERSION = "2026-11-21.f35"
CITIES = ("LosAngeles", "Beijing", "Tokyo", "DarEsSalaam")


def map_ids(seeds):
    return {(city, seed) for city in CITIES for seed in seeds}


def live_receipt(path):
    return path.with_name(path.name + ".live.json")


def file_digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()[:16]


@dataclass
class Table:
    maps: list = field(default_factory=list)
    base: dict = field(default_factory=dict)
    states: dict = field(default_factory=dict)
    diff: dict = field(default_factory=dict)
    ended: dict = field(default_factory=dict)
    excluded: list = field(default_factory=list)
    chains: dict = field(default_factory=dict)
    cap: float = s01.DEFAULT_CAP


def map_key(tag, row):
    return f"{tag}|{row['city']}|{row['seed']}"


def check_source(directory, pool_meta, pool):
    meta = s01.load_meta(directory)
    for key in ("machine", "cap", "randomness", "simulator_version", "policies", "pythonhashseed"):
        if meta.get(key) != pool_meta[key]:
            raise ValueError(f"{directory}: inconsistent {key}")
    if Path(meta["base"]).resolve() != pool.resolve():
        raise ValueError(f"{directory}: wrong base directory")
    return meta


def build(tag, pool, series, twin_dirs):
    if "|" in tag:
        raise ValueError("invalid tag")
    meta = s01.load_meta(pool)
    text = BASE.read_text()
    if (meta["simulator_version"] != VERSION or meta["randomness"] != "keyed"
            or meta["pythonhashseed"] != "0" or list(meta["snap_minutes"]) != list(GRID)
            or list(meta["policies"].values()) != [digest(text)]):
        raise ValueError("expected a keyed f35 C* pool with the full grid and hash seed 0")
    games = s01.load_games(pool)
    if not games or set(meta["expected"]) != set(games):
        raise ValueError("incomplete base pool")
    check_source(series, meta, pool)
    rows = s0twin.load_rows(series)
    t = Table(cap=meta["cap"])
    for key, game in sorted(games.items()):
        k = map_key(tag, game)
        if (not 400 <= game["seed"] <= 499 or game.get("error")
                or game["simulator_version"] != VERSION + "-keyed"):
            raise ValueError(f"invalid base game {key}")
        row = rows[s0twin.row_key(dict(game, minute=None, variant="series"))]
        if row.get("error") or row["mismatch"] is not None or row["final_trips"] != game["trips"]:
            raise ValueError(f"bad series replay {key}")
        # A decision can issue several simulator commands before the next loop
        # boundary. The per-step series can therefore see a grid time earlier
        # than the live policy (and earlier than the twin's actual snapshot).
        snaps = game["snaps"]
        grid = [m for m in GRID if str(m) in snaps]
        if not grid or grid != list(GRID[:len(grid)]) or len(grid) != len(snaps):
            raise ValueError(f"inconsistent grid snapshots for {key}")
        states = dict(row["state"])
        for m in GRID:
            label = str(m)
            if label not in snaps:
                states.pop(label, None)
                continue
            boundary = snaps[label]
            if label in states and states[label]["time"] == round(boundary["time"], 4):
                continue
            filename = s01.key_of(game["policy"], game["city"], game["seed"], m) + ".pkl"
            snap = pickle.loads((pool / "snaps" / filename).read_bytes())
            state = snap["session"].state
            if snap["step"] != boundary["step"] or state.time != boundary["time"]:
                raise ValueError(f"snapshot boundary differs for {key} at {m}")
            from evolved_rules.features import global_features
            states[label] = {feature: round(float(v), 4) for feature, v in global_features(state, None).items()}
        t.maps.append(k)
        t.ended[k] = grid[-1]
        t.states[k] = states
        t.base[k], t.chains[k] = game["trips"], game["chain"]
    for name, directory in twin_dirs.items():
        twin_meta = check_source(directory, meta, pool)
        if twin_meta["edit_sha"] != digest(entry_text(text, ENTRIES[name])):
            raise ValueError(f"incorrect donor for {name}")
        for row in s0twin.load_rows(directory).values():
            k, m = map_key(tag, row), row["minute"]
            if row["variant"] != "edit" or m not in GRID or str(m) not in t.states[k]:
                raise ValueError(f"unexpected twin {k} {m}")
            if any(row.get(flag) is not None for flag in ("error", "prefix_mismatch", "skipped")):
                t.excluded.append(dict(row, entry=name, map=k))
                continue
            t.diff[k, m, name] = row["trips"] - t.base[k]
            t.chains[f"{k}|{m}|{name}"] = row["chain"]
    return t


def merge(tables):
    result = Table(cap=tables[0].cap)
    seen = set()
    for t in tables:
        ids = {k.split("|", 1)[1] for k in t.maps}
        if seen & ids or t.cap != result.cap:
            raise ValueError("duplicate city/seed or inconsistent time cap")
        seen.update(ids)
        result.maps.extend(t.maps)
        result.excluded.extend(t.excluded)
        for key in ("base", "states", "diff", "ended", "chains"):
            getattr(result, key).update(getattr(t, key))
    return result


def outcome(t, map_key, minute, entry):
    if minute is None or minute > t.ended[map_key]:
        return 0
    return t.diff[map_key, minute, entry]


def save(t, path):
    diff = {f"{k}|{m}|{e}": v for (k, m, e), v in t.diff.items()}
    s01._write_atomic(path, json.dumps(dict(vars(t), diff=diff)).encode())


def load(path):
    data = json.loads(path.read_text())
    diff = {}
    for key, value in data["diff"].items():
        k, m, e = key.rsplit("|", 2)
        diff[k, int(m), e] = value
    return Table(**dict(data, diff=diff))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("--tag", required=True)
    for key in ("pool", "series"):
        b.add_argument("--" + key, required=True, type=Path)
    b.add_argument("--twins", nargs="+", required=True)
    m = sub.add_parser("merge")
    m.add_argument("files", nargs="+", type=Path)
    for cmd in (b, m):
        cmd.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    if args.cmd == "build":
        twins = dict(x.split("=", 1) for x in args.twins)
        t = build(args.tag, args.pool, args.series, {k: Path(v) for k, v in twins.items()})
    else:
        t = merge([load(p) for p in args.files])
    save(t, args.out)
    print(f"{len(t.maps)} maps, {len(t.diff)} cells, {len(t.excluded)} excluded twin rows")


if __name__ == "__main__":
    main()
