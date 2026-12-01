"""gp-10 g10: the trigger growth rule played live, and the check that live play equals the table lookup.

`play_live` plays C* from minute 0 and swaps the rule's library entry in at the rule's fire minute, in one game.
The table predicts the same game from three recordings: the condition is read on the `s0twin series` state of each
grid minute, and the outcome is the twin that `s0twin twin --variants edit` branched from the pool's minute snapshot.
Live play mirrors those recordings exactly:

- Condition state. `s0twin._series` records, at the first *step* observation of each new game minute
  (int(time // 60)), `minute_record` of it: features.global_features(state, None) rounded to 4 decimals. A loop
  iteration can span several steps (a decision sends one command per step), so that observation can lie inside a
  decision, before the iteration the snapshot is taken at (Tokyo 400: minute 13 is recorded at t=780 s, its snapshot
  is at t=802 s). Live play records the same state with the same function on every logged observation, and the rule
  reads that record, not the state at the iteration.
- Swap point. `s01._play` snapshots minute m at the first loop iteration whose time is >= 60 m (the hook runs at the
  top of the iteration, before the tracker is asked), and the twin plays on from there with the edited formula. Live
  play evaluates the rule at exactly that iteration (the same hook test) and, on the first grid minute >= min_minute
  whose recorded state satisfies the condition, ends the loop there (s01.STOP) and re-enters it with
  TreePolicy(entry_text(...)) on the same session and tracker, as s0twin's undo variant swaps formulas.

A fire minute after the base game's last snapshot has no iteration to swap at: the table gives it outcome 0 and live
play never swaps, so `predict` reports it as no fire.

    PYTHONHASHSEED=0 PY -m evolved_rules.g10.live check --table FILE --rules FILE --maps N [--tag TAG]
                                                        [--pool TAG=DIR ...] [--workers W] [--out FILE]

  Plays every rule of FILE (a JSON list of trigger.to_json rules; evolved_rules/g10/check_rules.json is the R2 set)
  live on N maps of the table (spread evenly over its map list, or over the maps of TAG only with --tag) and compares
  fire minute and final trips with the table's prediction, and steps and observation chain with the game the
  prediction comes from (the twin row, or the pool's base game when the rule does not fire). The table carries no run
  conditions, so the cap, randomness, policy text and simulator version come from each tag's pool (default: the
  `pool` directory next to the table, as run_table.sh lays it out) and its twin directories (`twin-<entry>` next to
  the pool). Exit 0 iff every pair is identical.

  Run it on each machine, on that machine's own table (run_table.sh's table.json) with its own pool, and --tag set to
  that machine's TAG. Observation digests differ between Windows and macOS while the games are otherwise the same,
  so a chain comparison means something only on the platform that played the pool; a map of another machine has no
  pool here anyway.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
from pathlib import Path

from evolved_rules.g10 import table as tbl
from evolved_rules.g10.library import BASE, LIBRARY, entry_text
from evolved_rules.g10.trigger import GRID, Rule, fire_minute, from_json, holds, to_json
from evolved_rules.ops import s01, s0twin


def _require_hash_seed() -> None:
    if sys.flags.hash_randomization or os.environ.get("PYTHONHASHSEED") != s01.HASH_SEED:
        raise RuntimeError("live play needs PYTHONHASHSEED=0 from interpreter start, as the pool was played")


def play_live(rule: Rule, base_text: str, city: str, seed: int, cap: float, host=None) -> dict:
    """One game of base_text with the rule live. Returns trips, chain, fired_at (the grid minute it swapped at, or
    None), steps, and seconds, trace, simulator_version and fired_time (game time of the swap iteration).

    Randomness comes from the host's environment (EVOLVED_RULES_RANDOMNESS, as for every s01 game); host defaults to
    this process's long-lived worker host, which is left open."""
    from evolved_rules import agent
    from evolved_rules.gp import TreePolicy
    from evolved_rules.state import parse_observation
    _require_hash_seed()
    swap_text = entry_text(base_text, next(e for e in LIBRARY if e.name == rule.entry))
    TreePolicy(swap_text)                                   # parses under the same flags and planner, or fails here
    policy = TreePolicy(base_text)
    session = s01._new_session(host if host is not None else s01._host(), seed, city, cap)
    tracker = agent.EventTracker(kinds=agent.places(policy))

    # condition states: s0twin._series's minute records, from the same observations with the same function
    rec: dict = {}
    seen: set = set()

    def note(obs: dict) -> None:
        m = int(float(obs["time"]) // 60)
        if str(m) not in rec.get("state", {}):
            s0twin.minute_record(parse_observation(obs), seen, rec, m)

    note(session.raw)
    log = session.recorder.log

    def logged(request, accepted, obs):
        log(request, accepted, obs)
        note(obs)
    session.recorder.log = logged

    # swap point: s01._play's snapshot hook test, at the top of the loop iteration
    pending = list(GRID)
    fired: dict = {}

    def hook(sess, trk):
        while pending and sess.state.time >= pending[0] * 60.0:
            m = pending.pop(0)
            states = rec.get("state", {})
            if m >= rule.min_minute and str(m) in states and holds(rule.cond, states[str(m)]):
                fired.update(minute=m, time=float(sess.state.time))
                return s01.STOP
        return None

    if s01._loop(session, tracker, policy, hook):
        s01._loop(session, tracker, TreePolicy(swap_text))
    st, r = session.state, session.recorder
    return {"trips": int(st.trips), "chain": s01.chain_of(r.digests), "fired_at": fired.get("minute"),
            "steps": len(r.requests), "seconds": st.time, "trace": s01.trace_of(r.actions),
            "simulator_version": getattr(session.host, "simulator_version", None), "fired_time": fired.get("time")}


# --------------------------------------------------------------------------------------------------------
# The check: live play against the table
# --------------------------------------------------------------------------------------------------------

def predict(t: tbl.Table, map_key: str, rule: Rule) -> tuple[int | None, int]:
    """The table's (fire minute, trips difference) of a rule on a map. A fire minute after the game's last grid
    snapshot is None: the game was over before an iteration to swap at, and outcome gives 0."""
    m = fire_minute(rule, t.states[map_key])
    if m is not None and m > t.ended[map_key]:
        m = None
    return m, tbl.outcome(t, map_key, m, rule.entry)


def maps_of_tag(maps: list[str], tag: str | None) -> list[str]:
    """The maps whose key's tag field is `tag` (all maps when tag is None). ValueError if none has it."""
    if tag is None:
        return list(maps)
    out = [k for k in maps if k.split("|", 1)[0] == tag]
    if not out:
        tags = sorted({k.split("|", 1)[0] for k in maps})
        raise ValueError(f"the table has no map of tag {tag!r} (its tags: {tags})")
    return out


def load_rules(path: Path) -> list[Rule]:
    """The rules of a --rules file: a non-empty JSON list of trigger.to_json rules."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, list) or not data:
        raise ValueError(f"{path}: expected a non-empty JSON list of rules")
    return [from_json(d) for d in data]


def pick_maps(maps: list[str], n: int) -> list[str]:
    """n maps spread evenly over the list (the table lists maps by city, then seed), or all of them."""
    if n >= len(maps):
        return list(maps)
    return [maps[i * len(maps) // n] for i in range(n)]


def _live_job(job: dict) -> dict:
    head = {"map": job["map"], "rule": job["rule"]}
    t0 = time.perf_counter()
    try:
        os.environ[s01.RANDOMNESS_ENV] = job["randomness"]
        r = play_live(from_json(job["rule"]), job["text"], job["city"], job["seed"], job["cap"])
    except Exception as e:
        s01._close()
        return {**head, "error": f"{type(e).__name__}: {e}"[:2000]}
    return {**head, **r, "wall": time.perf_counter() - t0}


def _rule_label(rule: Rule) -> str:
    return json.dumps(to_json(rule), separators=(",", ":"))


def check(table_path: Path, rules: list[Rule], n_maps: int, pools: dict[str, Path], workers: int,
          tag: str | None = None) -> list[dict]:
    """Play every rule live on n_maps maps of the table (of the maps of `tag` only, if given); one result row per
    (map, rule), with `same`."""
    _require_hash_seed()
    t = tbl.load(table_path)
    base_text = BASE.read_text(encoding="utf-8")
    base_hash = hashlib.sha256(base_text.encode()).hexdigest()[:16]
    maps = pick_maps(maps_of_tag(t.maps, tag), n_maps)
    jobs, refs, twin_rows = [], {}, {}
    for key in maps:
        tag, city, seed = key.split("|")
        pool = pools.get(tag, Path(table_path).parent / "pool")
        meta = s01.load_meta(pool)
        if not meta:
            raise SystemExit(f"map {key}: pool {pool} has no meta.json (pass --pool {tag}=DIR)")
        game = next((g for g in s01.load_games(pool).values() if g["city"] == city and g["seed"] == int(seed)), None)
        if game is None:
            raise SystemExit(f"map {key}: no base game in {pool}")
        if meta.get("policies", {}).get(game["policy"]) != base_hash:
            raise SystemExit(f"map {key}: pool {pool} did not play {BASE} (policy {game['policy']!r})")
        if int(game["trips"]) != t.base[key]:
            raise SystemExit(f"map {key}: pool game has {game['trips']} trips, the table {t.base[key]}")
        for rule in rules:
            m, diff = predict(t, key, rule)
            if m is None:
                ref = game
            else:
                d = pool.parent / f"twin-{rule.entry}"
                if (tag, rule.entry) not in twin_rows:
                    twin_rows[(tag, rule.entry)] = s0twin.load_rows(d) if d.is_dir() else {}
                ref = twin_rows[(tag, rule.entry)].get(f"{s01.key_of(game['policy'], city, int(seed), m)}_edit")
            label = _rule_label(rule)
            refs[(key, label)] = {"fire": m, "trips": t.base[key] + diff, "ref": ref,
                                  "simulator_version": game.get("simulator_version")}
            jobs.append({"map": key, "rule": to_json(rule), "city": city, "seed": int(seed), "cap": float(meta["cap"]),
                         "randomness": s01.check_randomness(meta["randomness"]), "text": base_text})
    from evolved_rules import evaluate as ev
    out = []
    with ProcessPoolExecutor(max_workers=workers, mp_context=ev.MP_CONTEXT, initializer=ev._init_worker) as ex:
        pending = {ex.submit(_live_job, j) for j in jobs}
        while pending:
            done, pending = wait(pending, return_when=FIRST_COMPLETED)
            for fut in done:
                r = fut.result()
                p = refs[(r["map"], _rule_label(from_json(r["rule"])))]
                ref = p["ref"]
                row = {**r, "table_fire": p["fire"], "table_trips": p["trips"],
                       "ref_steps": None if ref is None else ref.get("steps"),
                       "ref_chain": None if ref is None else ref.get("chain"),
                       "table_simulator_version": p["simulator_version"]}
                row["same_fire_trips"] = not r.get("error") and (r["fired_at"], r["trips"]) == (p["fire"], p["trips"])
                row["same_chain"] = None if ref is None or r.get("error") else \
                    (r["steps"], r["chain"]) == (ref.get("steps"), ref.get("chain"))
                row["same_simulator"] = not r.get("error") and r["simulator_version"] == p["simulator_version"]
                row["same"] = bool(row["same_fire_trips"] and row["same_chain"] is not False and row["same_simulator"])
                print(_line(row), flush=True)
                out.append(row)
    return out


def _line(r: dict) -> str:
    rule = json.dumps(r["rule"], separators=(",", ":"))
    if r.get("error"):
        return f"DIFF {r['map']} {rule}: error {r['error']}"
    chain = "n/a" if r["same_chain"] is None else ("same" if r["same_chain"] else
                                                   f"DIFF ({r['steps']} {r['chain']} vs {r['ref_steps']} {r['ref_chain']})")
    return (f"{'SAME' if r['same'] else 'DIFF'} {r['map']} {rule}: fire table={r['table_fire']} live={r['fired_at']}"
            f" | trips table={r['table_trips']} live={r['trips']} | steps+chain {chain}"
            + ("" if r["same_simulator"] else f" | simulator {r['simulator_version']} vs {r['table_simulator_version']}"))


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else list(argv)
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    cp = sub.add_parser("check")
    cp.add_argument("--table", required=True)
    cp.add_argument("--rules", required=True, help="JSON list of rules (trigger.to_json)")
    cp.add_argument("--maps", type=int, required=True)
    cp.add_argument("--tag", default=None, help="only the maps of this tag (this machine's run_table.sh TAG)")
    cp.add_argument("--pool", action="append", default=[], metavar="TAG=DIR",
                    help="the s01 pool of a tag (default: the pool dir next to the table)")
    cp.add_argument("--workers", type=int, default=4)
    cp.add_argument("--out", default="", help="write the result rows as JSON")
    a = p.parse_args(argv)
    pools: dict[str, Path] = {}
    for spec in a.pool:
        tag, eq, d = spec.partition("=")
        if not eq or not d or tag in pools:
            p.error(f"--pool wants distinct TAG=DIR items, got {spec!r}")
        pools[tag] = Path(d)
    try:
        rules = load_rules(Path(a.rules))
        if a.tag is not None:
            maps_of_tag(tbl.load(Path(a.table)).maps, a.tag)
    except ValueError as e:
        p.error(str(e))
    if a.maps < 1:
        p.error("need at least one map")
    rows = check(Path(a.table), rules, a.maps, pools, a.workers, a.tag)
    if a.out:
        Path(a.out).write_text(json.dumps(rows, indent=1), encoding="utf-8")
    same = sum(r["same_fire_trips"] for r in rows)
    chains = [r["same_chain"] for r in rows if r["same_chain"] is not None]
    print(f"{same}/{len(rows)} identical (fire minute, trips)")
    print(f"{sum(chains)}/{len(chains)} identical (steps, chain) where the predicted game's row exists"
          f" ({len(rows) - len(chains)} without one)")
    return 0 if rows and all(r["same"] for r in rows) else 1


if __name__ == "__main__":
    sys.exit(main())
