"""Paired comparison of two sets of runs on the same maps (Plan 2 Task 2; used by B2, B4, B5 and B7).

    python -m strokeq.compare --a RUN [RUN ...] --b RUN [RUN ...] [--level 0.95] [--cluster-by seed]
                              [--intersect] [--se-only] --out JSON

load_run reads one run folder into {(seed, rep): ok row} (rep 0 when the run has none). It recognises
(a) a strokeq.play run (games.jsonl + config.json), (b) an offtraj run (games.jsonl rows with "rep"), (c) a game-wave
folder (dagger, pilot-x, pilot-panel-*: every progress*.jsonl in it, including progress-m4.jsonl, whose keys must be
disjoint), and (d) an evolved_rules.evaluate run (games.jsonl with scenario_seed and rejected_actions; summary.json
must exist, since evaluate writes it last and a folder without it is not a result). Rows are read through
runlog.read_jsonl (a crash tail is dropped, the file is not rewritten); per key the last ok row counts, as in
play.summarize. Every row format shares seed, rep (offtraj only), status, trips, seconds, terminated, rejected,
commands. "commands" means what each writer counts: student commands for strokeq.play, primitive steps for
evolved_rules.evaluate, so rejected rates are comparable only between runs of one writer.

paired(a, b) pairs by key: n and mean / median / best of each side, the mean difference a - b with its SE (sample SD
/ sqrt n) and a BCa CI (scipy.stats.bootstrap, `resamples` resamples, random_state=seed: the legacy RandomState
stream, which reproduces G1's [-332.8, -224.9] exactly), wins / ties / losses, survival at 300-1500 s, collapses
< 600 s and rejected rates. With cluster_by="seed" the unit is the seed: the CI and SE are over the per-seed means
of the rep differences, n is the number of seeds, and the within-seed correlation rho_w of the differences
(one-way ANOVA ICC) is reported; wins stay per pair, cluster wins are added.

Refusals (exit 2): differing key sets unless --intersect (n and the dropped counts are stated; with --cluster-by
seed whole seeds with incomplete or differing reps are dropped); unequal reps per seed when clustering; overlapping keys
between runs merged on one side or between the progress files of one wave; any FINAL seed. --se-only (B2's
extension trigger) prints and writes only n and the (cluster) SE of a - b.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
from scipy import stats

from strokeq.runlog import read_jsonl, write_json
from strokeq.seeds import FINAL

SURVIVAL_S = (300, 600, 900, 1200, 1500)  # as strokeq.play (not imported: play pulls in torch)
COLLAPSE_S = 600
FIELDS = ("trips", "seconds", "terminated", "rejected", "commands")


class Refused(ValueError):
    """An input compare will not use (the CLI exits 2)."""


def _log(msg: str) -> None:
    print(msg, file=sys.stderr)


def _read(path: Path) -> list[dict]:
    return read_jsonl(path, log=_log)[0]


def _keyed_ok(rows: list[dict], source: Path, *, evaluate: bool = False) -> tuple[dict, set]:
    """({key: normalised ok row}, every key seen in any status) of one file's rows; the last ok row per key wins."""
    ok: dict[tuple[int, int], dict] = {}
    seen: set[tuple[int, int]] = set()
    if len({"rep" in r for r in rows}) > 1:
        raise Refused(f"{source}: some rows carry 'rep' and some do not")
    for r in rows:
        if evaluate:
            key = (int(r["scenario_seed"]), 0)
            norm = {"trips": r["trips"], "seconds": r["seconds"], "terminated": r["terminated"],
                    "rejected": r["rejected_actions"], "commands": r.get("commands")}
            status = "ok"  # evaluate writes only finished games; a failed run has no summary.json
        else:
            key = (int(r["seed"]), int(r.get("rep", 0)))
            status = r.get("status")
            norm = {f: r.get(f) for f in FIELDS}
        seen.add(key)
        if status == "ok":
            ok[key] = norm
    return ok, seen


def load_run(path) -> dict[tuple[int, int], dict]:
    """Per (seed, rep), the ok row of the run folder at path (trips, seconds, terminated, rejected, commands)."""
    path = Path(path)
    if not path.is_dir():
        raise Refused(f"{path}: not a run folder")
    games = path / "games.jsonl"
    if games.exists():
        rows = _read(games)
        if rows and all("scenario_seed" in r and "seed" not in r for r in rows):
            if not (path / "summary.json").exists():
                raise Refused(f"{path}: evolved_rules.evaluate run without summary.json (unfinished or failed)")
            return _keyed_ok(rows, games, evaluate=True)[0]
        return _keyed_ok(rows, games)[0]
    progress = sorted(path.glob("progress*.jsonl"))
    if not progress:
        raise Refused(f"{path}: no games.jsonl and no progress*.jsonl")
    out: dict[tuple[int, int], dict] = {}
    seen_by: dict[tuple[int, int], Path] = {}
    for p in progress:
        ok, seen = _keyed_ok(_read(p), p)
        clash = sorted(k for k in seen if k in seen_by)
        if clash:
            raise Refused(f"{path}: {p.name} and {seen_by[clash[0]].name} share {len(clash)} keys "
                          f"(first {clash[0]})")
        seen_by.update({k: p for k in seen})
        out.update(ok)
    return out


def merge_runs(runs: list[dict]) -> dict[tuple[int, int], dict]:
    """The union of several load_run results; their keys must be disjoint."""
    out: dict[tuple[int, int], dict] = {}
    for i, run in enumerate(runs):
        clash = sorted(out.keys() & run.keys())
        if clash:
            raise Refused(f"run {i + 1} on one side overlaps the earlier runs on {len(clash)} keys "
                          f"(first {clash[0]})")
        out.update(run)
    return out


def _side(rows: list[dict]) -> dict:
    trips = np.array([r["trips"] for r in rows], dtype=float)
    seconds = np.array([r["seconds"] for r in rows], dtype=float)
    terminated = np.array([bool(r["terminated"]) for r in rows])
    rejected = sum(int(r["rejected"] or 0) for r in rows)
    commands = sum(int(r["commands"]) for r in rows) if all(r.get("commands") is not None for r in rows) else None
    return {
        "games": len(rows), "mean": float(trips.mean()), "median": float(np.median(trips)),
        "best": int(trips.max()),
        "alive_at": {str(t): float(np.mean(~terminated | (seconds >= t))) for t in SURVIVAL_S},
        f"collapses_before_{COLLAPSE_S}s": int(np.sum(terminated & (seconds < COLLAPSE_S))),
        "rejected": rejected, "commands": commands,
        "rejected_rate": rejected / commands if commands else None,
    }


def _cluster(keys: list, d: np.ndarray, cluster_by) -> tuple[np.ndarray, list[np.ndarray]]:
    """(unit differences, groups of pair differences per unit; [] when unclustered)."""
    if cluster_by is None:
        return d, []
    if cluster_by != "seed":
        raise ValueError(f"cluster_by must be None or 'seed', not {cluster_by!r}")
    groups: dict[int, list[float]] = {}
    for (seed, _rep), x in zip(keys, d):
        groups.setdefault(seed, []).append(x)
    arrs = [np.array(groups[s]) for s in sorted(groups)]
    sizes = {len(g) for g in arrs}
    if len(sizes) > 1:
        raise Refused(f"unequal reps per seed ({min(sizes)}-{max(sizes)}): a cluster is the mean of all its reps "
                      "(use --intersect to drop seeds with incomplete reps)")
    return np.array([g.mean() for g in arrs]), arrs


def _rho_w(groups: list[np.ndarray]) -> float | None:
    """One-way ANOVA intraclass correlation of the pair differences within seed (None when undefined)."""
    k, sizes = len(groups), np.array([len(g) for g in groups])
    n_tot = sizes.sum()
    if k < 2 or n_tot <= k:
        return None
    grand = np.concatenate(groups).mean()
    msb = sum(len(g) * (g.mean() - grand) ** 2 for g in groups) / (k - 1)
    msw = sum(((g - g.mean()) ** 2).sum() for g in groups) / (n_tot - k)
    n0 = (n_tot - (sizes ** 2).sum() / n_tot) / (k - 1)
    denom = msb + (n0 - 1) * msw
    return float((msb - msw) / denom) if denom > 0 else None


def _se(units: np.ndarray) -> float:
    return float(units.std(ddof=1) / np.sqrt(len(units))) if len(units) > 1 else float("nan")


def _check_keys(a: dict, b: dict) -> list:
    if a.keys() != b.keys():
        raise Refused(f"ok key sets differ: {len(a.keys() - b.keys())} only in a, {len(b.keys() - a.keys())} only "
                      "in b (use --intersect)")
    if not a:
        raise Refused("no ok games to compare")
    return sorted(a)


def intersect(a: dict, b: dict, *, cluster_by=None) -> tuple[dict, dict, dict]:
    """(a, b, dropped counts) restricted to the keys ok on both sides. With cluster_by="seed" whole seeds are kept or
    dropped: a seed stays only when its rep set is the same in a and b and has the most reps of any seed (B2: a seed
    still failing a rep is dropped from all arms)."""
    common = a.keys() & b.keys()
    out = {"a_only": len(a.keys() - b.keys()), "b_only": len(b.keys() - a.keys())}
    if cluster_by == "seed":
        reps_a: dict[int, set] = {}
        reps_b: dict[int, set] = {}
        for s, r in a:
            reps_a.setdefault(s, set()).add(r)
        for s, r in b:
            reps_b.setdefault(s, set()).add(r)
        full = max((len(reps_a[s]) for s in reps_a.keys() & reps_b.keys() if reps_a[s] == reps_b[s]), default=0)
        keep = {s for s in reps_a.keys() & reps_b.keys() if reps_a[s] == reps_b[s] and len(reps_a[s]) == full}
        out["seeds_dropped"] = len({s for s, _ in common} - keep)
        common = {k for k in common if k[0] in keep}
    return {k: a[k] for k in common}, {k: b[k] for k in common}, out


def se_only(a: dict, b: dict, *, cluster_by=None) -> dict:
    """n and the (cluster) SE of a - b; nothing else is computed."""
    keys = _check_keys(a, b)
    d = np.array([a[k]["trips"] - b[k]["trips"] for k in keys], dtype=float)
    units, _ = _cluster(keys, d, cluster_by)
    return {"n": len(units), "se": _se(units)}


def paired(a, b, *, resamples=10000, seed=0, level=0.95, cluster_by=None) -> dict:
    """Paired comparison of two load_run results with identical key sets (see the module docstring)."""
    keys = _check_keys(a, b)
    d = np.array([a[k]["trips"] - b[k]["trips"] for k in keys], dtype=float)
    units, groups = _cluster(keys, d, cluster_by)
    if len(units) < 2 or np.all(units == units[0]):
        ci = [float(units.mean()), float(units.mean())]  # BCa is undefined for a degenerate sample
    else:
        res = stats.bootstrap((units,), np.mean, n_resamples=resamples, method="BCa", confidence_level=level,
                              random_state=seed)
        ci = [float(res.confidence_interval.low), float(res.confidence_interval.high)]
    out = {
        "n": len(units), "pairs": len(keys), "cluster_by": cluster_by,
        "a": _side([a[k] for k in keys]), "b": _side([b[k] for k in keys]),
        "diff": {"mean": float(units.mean()), "se": _se(units), "ci": ci, "level": level,
                 "method": "BCa", "resamples": resamples, "seed": seed},
        "wins": int(np.sum(d > 0)), "ties": int(np.sum(d == 0)), "losses": int(np.sum(d < 0)),
    }
    if cluster_by is not None:
        out["cluster_wins"] = int(np.sum(units > 0))
        out["rho_w"] = _rho_w(groups)
    return out


def _share(x: float) -> str:
    """A share as EXPERIMENTS writes it: at least 2 and at most 3 decimals (1.00, 0.88, 0.945)."""
    t = f"{x:.3f}"
    return t[:-1] if t.endswith("0") else t


def markdown(res: dict, name_a: str, name_b: str) -> str:
    """The EXPERIMENTS score-table rows (mean, median, best and n side by side) and the survival rows."""
    pct = f"{res['diff']['level'] * 100:g}"
    unit = "seeds" if res["cluster_by"] else "games"
    lo, hi = res["diff"]["ci"]
    col = f"collapses_before_{COLLAPSE_S}s"
    lines = [f"| arm | games | mean | median | best | paired diff vs {name_b} ({pct}% BCa CI) | beats {name_b} "
             f"| collapses < {COLLAPSE_S} s | rejected / commands |",
             "|---|---|---|---|---|---|---|---|---|"]
    for name, side, is_a in ((name_b, res["b"], False), (name_a, res["a"], True)):
        coll = f"{side[col]} ({100 * side[col] / side['games']:.3g}%)"
        cmds = f"{side['commands']:,}" if side["commands"] is not None else "?"
        rej = f"{side['rejected']:,} / {cmds}"
        if is_a:
            diff = (f"{res['diff']['mean']:.1f} [{lo:.1f}, {hi:.1f}] (SE {res['diff']['se']:.1f}, "
                    f"n = {res['n']} {unit})")
            wins = f"{res['wins']}/{res['pairs']}"
        else:
            diff = wins = "—"
        lines.append(f"| {name} | {side['games']} | {side['mean']:.1f} | {side['median']:.1f} | {side['best']} "
                     f"| {diff} | {wins} | {coll} | {rej} |")
    lines += ["", "| arm | " + " | ".join(str(t) for t in SURVIVAL_S) + " |",
              "|---|" + "---|" * len(SURVIVAL_S)]
    for name, side in ((name_b, res["b"]), (name_a, res["a"])):
        lines.append(f"| {name} | " + " | ".join(_share(side['alive_at'][str(t)]) for t in SURVIVAL_S) + " |")
    if res["cluster_by"]:
        rho = "undefined" if res["rho_w"] is None else f"{res['rho_w']:.3f}"
        lines += ["", f"clusters: {res['n']} seeds, {res['pairs']} pairs; cluster wins {res['cluster_wins']}/"
                      f"{res['n']}; rho_w {rho}"]
    return "\n".join(lines)


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m strokeq.compare",
                                description="Paired comparison of two sets of runs on the same maps.")
    p.add_argument("--a", nargs="+", required=True, help="run folder(s) of arm a (merged; keys disjoint)")
    p.add_argument("--b", nargs="+", required=True, help="run folder(s) of arm b (merged; keys disjoint)")
    p.add_argument("--level", type=float, default=0.95)
    p.add_argument("--cluster-by", choices=["seed"], default=None)
    p.add_argument("--intersect", action="store_true", help="compare only the keys with an ok row on both sides")
    p.add_argument("--se-only", action="store_true", help="print and write only n and the (cluster) SE of a - b")
    p.add_argument("--resamples", type=int, default=10000)
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--out", required=True, help="result JSON")
    return p


def _name(paths: list[str]) -> str:
    return "+".join(Path(p).name for p in paths)


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        a = merge_runs([load_run(p) for p in args.a])
        b = merge_runs([load_run(p) for p in args.b])
        final = sorted({s for s, _ in a.keys() | b.keys() if s in FINAL})
        if final:
            raise Refused(f"{len(final)} FINAL seeds ({final[0]}-{final[-1]}): compare does not read FINAL runs")
        dropped = None
        if args.intersect:
            a, b, dropped = intersect(a, b, cluster_by=args.cluster_by)
        if args.se_only:
            res = se_only(a, b, cluster_by=args.cluster_by)
            write_json(Path(args.out), res)
            print(f"n = {res['n']}  se = {res['se']:.2f}")
            return 0
        res = paired(a, b, resamples=args.resamples, seed=args.seed, level=args.level, cluster_by=args.cluster_by)
    except Refused as e:
        print(f"refused: {e}", file=sys.stderr)
        return 2
    res = {"a_runs": args.a, "b_runs": args.b, "intersect": dropped, **res}
    write_json(Path(args.out), res)
    if dropped is not None:
        extra = f", {dropped['seeds_dropped']} incomplete seeds" if "seeds_dropped" in dropped else ""
        print(f"--intersect: n = {res['n']} ({dropped['a_only']} keys only in a and {dropped['b_only']} only in b "
              f"dropped{extra})")
    print(markdown(res, _name(args.a), _name(args.b)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
