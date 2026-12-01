"""Stage the existing search cells and review each prospective four-city block."""
import argparse
import json
import math
import os
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed
from functools import lru_cache
from pathlib import Path
from statistics import mean, stdev

from scipy.stats import t as student
from evolved_rules import evaluate
from evolved_rules.online_gp.checkpoints import branch_group
from evolved_rules.online_gp.library import BASE, ENTRIES, entry_text
from evolved_rules.online_gp.search import baselines, gp_search
from evolved_rules.online_gp.table import CITIES, Table, VERSION, digest, file_digest
from evolved_rules.online_gp.trigger import GRID, fire_minute, from_json, to_json
from evolved_rules.host import default_host_dll, simulator_version
from evolved_rules.ops import s01
from priority import CACHE, MINUTES, POOL, path_for, put, state

HERE = Path(__file__).resolve().parent
REPORTS = HERE / "results" / "rolling"
LOCAL = Path("../s0-out/g10-local-pilot")
HISTORY = LOCAL / "rolling-notes.md"


def block(first_seed):
    return [(city, seed) for seed in range(first_seed, first_seed + 4) for city in CITIES]


def record(path, value):
    if path.exists():
        if json.loads(path.read_text()) != value:
            raise ValueError(f"Frozen record changed: {path}")
    else:
        put(path, value)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", action="store_true", help="reproduce the archived 16-map readout from cached cells")
    parser.add_argument("--verify-fit", action="store_true", help="fit the first broad model using saved outcomes only")
    parser.add_argument("--first-broad", action="store_true", help="return after the first prospective full-library check")
    parser.add_argument("--observe-after", type=int, choices=range(412, 433, 4),
                        help="After an acknowledged checkpoint, report later blocks from cache only")
    args = parser.parse_args()
    meta = s01.load_meta(POOL)
    games = s01.load_games(POOL)
    base = BASE.read_text()
    signature = dict(host_sha256=file_digest(default_host_dll()), cap=meta["cap"],
                     simulator=VERSION, base=digest(base),
                     edits={e.name: digest(entry_text(base, e)) for e in ENTRIES.values()})
    if (json.loads((CACHE / "manifest.json").read_text()) != signature
            or meta["policies"] != {"f0": digest(base)} or meta["randomness"] != "keyed"
            or simulator_version() != VERSION or os.environ["PYTHONHASHSEED"] != "0"):
        raise ValueError("Search checkpoint provenance mismatch")
    os.environ[s01.RANDOMNESS_ENV] = "keyed"
    REPORTS.mkdir(exist_ok=True)

    def game(city, seed):
        return games[s01.key_of("f0", city, seed)]

    @lru_cache(maxsize=None)
    def states(city, seed):
        g = game(city, seed)
        return {str(m): state(g, m) for m in GRID if str(m) in g["snaps"]}

    def cached(city, seed, minute):
        path = path_for(city, seed, minute)
        if not path.exists():
            return {}
        r = json.loads(path.read_text())
        if (r["city"], r["seed"], r["minute"], r["base_chain"]) != (
                city, seed, minute, game(city, seed)["chain"]):
            raise ValueError(f"Stale checkpoint {path}")
        return r["results"]

    def fill(ex, requests):
        pending = {}
        for (city, seed, minute), entries in requests.items():
            old = cached(city, seed, minute)
            missing = sorted(set(entries) - old.keys())
            if missing:
                if args.observe_after is not None:
                    print(f"Awaiting saved outcomes on {city}/{seed} at minute {minute}", flush=True)
                    raise SystemExit(75)
                future = ex.submit(branch_group, POOL, meta["cap"], city, seed, minute, missing)
                pending[future] = old
        print(f"Computing {len(pending)} outstanding checkpoint groups", flush=True)
        for future in as_completed(pending):
            r = future.result()
            city, seed, minute = r["city"], r["seed"], r["minute"]
            r["base_chain"] = game(city, seed)["chain"]
            r["results"].update(pending[future])
            put(path_for(city, seed, minute), r)

    def fit(ex, keys):
        requests = {(c, s, int(m)): ENTRIES for c, s in keys for m in states(c, s)}
        if not args.verify_fit:
            fill(ex, requests)
        table = Table()
        for c, s in keys:
            k = s01.key_of("f0", c, s)
            table.maps.append(k)
            table.states[k] = states(c, s)
            table.ended[k] = max(map(int, table.states[k]))
            for m in table.states[k]:
                for e, r in cached(c, s, int(m)).items():
                    table.diff[k, int(m), e] = r["trips"] - game(c, s)["trips"]
        rule, _, _ = gp_search(table, table.maps)[0]
        controls = baselines(table, table.maps)
        m, e, _ = controls["time_only"]
        return dict(rule=to_json(rule), grid=list(GRID), timed=[e, m],
                    static=[controls["static"][0], 0], fit_maps=keys)

    def check(ex, label, model, keys):
        # JSON round-trip normalizes tuples before idempotence checks on resume.
        if not args.verify:
            record(REPORTS / f"{label}-frozen.json", json.loads(json.dumps(model)))
        rule = from_json(model["rule"])
        cells = {}
        requests = defaultdict(set)
        for c, s in keys:
            obs = {m: v for m, v in states(c, s).items() if int(m) in model["grid"]}
            m = fire_minute(rule, obs)
            cells[c, s] = [(rule.entry, m), model["timed"], model["static"]]
            for e, minute in cells[c, s]:
                if str(minute) in obs:
                    requests[c, s, minute].add(e)
        if not args.verify:
            fill(ex, requests)
        rows = []
        for c, s in keys:
            g = game(c, s)
            d, timed, static = [
                cached(c, s, m)[e]["trips"] - g["trips"] if str(m) in g["snaps"] else 0
                for e, m in cells[c, s]]
            rows.append(dict(city=c, seed=s, fire=cells[c, s][0][1],
                             vs_base=d, vs_timed=d-timed, vs_static=d-static))
        means = {k: mean(r[k] for r in rows) for k in ("vs_base", "vs_timed", "vs_static")}
        if args.verify:
            expected = json.loads((HERE / "results/gp32/observations.json").read_text())
            reference = [(r["fire"], r["delta"], r["delta"]-r["timed"], r["delta"]-r["static"]) for r in expected["maps"]]
            observed = [(r["fire"], r["vs_base"], r["vs_timed"], r["vs_static"]) for r in rows]
            if observed != reference:
                raise ValueError("Per-map comparisons differ from the archived GP readout")
            print("All 16 archived fire minutes and three paired comparisons matched.")
            return
        record(REPORTS / f"{label}.json", dict(maps=rows, means=means))
        note = (f"Rolling GP check {label} on 16 search maps averaged {means['vs_base']:+.1f} "
                f"trips vs C*, {means['vs_timed']:+.1f} vs timed and {means['vs_static']:+.1f} "
                f"vs static. [Paired observations](../docs/training/{HERE.name}/results/rolling/{label}.json)")
        if note not in (HISTORY.read_text() if HISTORY.exists() else ""):
            with HISTORY.open("a") as stream:
                stream.write("\n" + note + "\n")
        print(note, flush=True)
        return [mean(r["vs_base"] for r in rows if r["seed"] == seed)
                for seed in sorted({s for _, s in keys})]

    with ProcessPoolExecutor(32, mp_context=evaluate.MP_CONTEXT, initializer=evaluate._init_worker) as ex:
        old = json.loads((HERE / "results/gp32/observations.json").read_text())
        quick = dict(rule=old["rule"][0], timed=old["timed"], static=old["static"],
                     grid=list(MINUTES), fit_maps=block(400))
        if args.verify_fit:
            print(json.dumps(fit(ex, block(400))))
            return
        if args.verify:
            check(ex, "verify", quick, block(404))
            return
        if args.observe_after is None:
            check(ex, "probe408", quick, block(408))
        fit_maps = block(400)
        previous = None
        for start in range(412, 433, 4):
            if args.observe_after is not None and (start <= args.observe_after or
                    (REPORTS / f"full{start}.json").is_file()):
                fit_maps += block(start)
                continue
            model = fit(ex, fit_maps)
            current = check(ex, f"full{start}", model, block(start))
            if args.first_broad:
                return
            if args.observe_after is not None:
                last = json.loads((REPORTS / f"full{start - 4}.json").read_text())["maps"]
                previous = [mean(r["vs_base"] for r in last if r["seed"] == seed)
                            for seed in sorted({r["seed"] for r in last})]
            if previous is not None and mean(previous) <= 0 and mean(current) <= 0:
                both = previous + current
                upper = mean(both) + student.ppf(.95, len(both)-1)*stdev(both)/math.sqrt(len(both))
                if upper < 0:
                    pause = dict(last_block=start, upper=float(upper), two_block_mean=mean(both))
                    if args.observe_after is not None:
                        record(REPORTS / f"full{start}-spending-review.json", pause)
                        note = (f"The rolling spending criterion was met after full{start}. "
                                f"Two-block mean {mean(both):+.1f} trips, upper estimate {upper:+.1f}. "
                                "The authorized full comparison continues.")
                        if note not in (HISTORY.read_text() if HISTORY.exists() else ""):
                            with HISTORY.open("a") as stream:
                                stream.write("\n" + note + "\n")
                        print(note, flush=True)
                        fit_maps += block(start)
                        previous = current
                        continue
                    record(REPORTS / "review-pause.json", pause)
                    put(LOCAL / "rolling-review-pause.json", pause)
                    note = f"Paused the pilot for compute review after full{start}. Two-block mean {mean(both):+.1f} trips; descriptive upper estimate {upper:+.1f}. All checkpoints are resumable."
                    with HISTORY.open("a") as stream:
                        stream.write("\n" + note + "\n")
                    print(note, flush=True)
                    return
            previous = current
            fit_maps += block(start)


if __name__ == "__main__":
    main()
