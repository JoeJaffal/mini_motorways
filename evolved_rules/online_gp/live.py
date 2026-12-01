"""Compare one-switch live play with recorded twin outcomes."""
import argparse
import json
import os
from pathlib import Path

from evolved_rules import agent
from evolved_rules.features import global_features
from evolved_rules.gp import TreePolicy
from evolved_rules.ops import s01
from .library import BASE, ENTRIES, entry_text
from .table import file_digest, live_receipt, load, outcome
from .trigger import GRID, fire_minute, from_json, holds


class TriggerPolicy:
    def __init__(self, rule):
        self.rule = rule
        self.pending = iter(m for m in GRID if m >= rule.min_minute)
        self.next_minute = next(self.pending, None)
        self.fired_at = None

    def boundary(self, session, tracker):
        if self.next_minute is None or session.state.time < 60 * self.next_minute:
            return
        state = {k: round(float(v), 4) for k, v in global_features(session.state, None).items()}
        while self.next_minute is not None and session.state.time >= 60 * self.next_minute:
            minute = self.next_minute
            self.next_minute = next(self.pending, None)
            if holds(self.rule.cond, state):
                self.fired_at = minute
                return s01.STOP


def play_live(rule, base_text, city, seed, cap):
    os.environ[s01.RANDOMNESS_ENV] = "keyed"
    if os.environ.get("PYTHONHASHSEED") != "0":
        raise ValueError("start Python with PYTHONHASHSEED=0")
    session = s01._new_session(s01._host(), seed, city, cap)
    if session.host.simulator_version != "2026-11-21.f35-keyed":
        raise ValueError("unexpected simulator version")
    policy = TreePolicy(base_text)
    tracker = agent.EventTracker(kinds=agent.places(policy))
    trigger = TriggerPolicy(rule)
    if s01._loop(session, tracker, policy, trigger.boundary):
        edited = TreePolicy(entry_text(base_text, ENTRIES[rule.entry]))
        s01._loop(session, tracker, edited)
    return s01._summary(session, dict(policy="live", city=city, seed=seed), {}, dict(fired_at=trigger.fired_at))


def check(t, rules, maps, workers=1):
    if not rules or not maps:
        raise ValueError("live check needs maps and rules")
    if workers > 1:
        from concurrent.futures import ProcessPoolExecutor
        from evolved_rules import evaluate
        with ProcessPoolExecutor(min(workers, len(maps)), mp_context=evaluate.MP_CONTEXT,
                                 initializer=evaluate._init_worker) as executor:
            jobs = [executor.submit(check, t, rules, [k]) for k in maps]
            for job in jobs:
                job.result()
        return
    for k in maps:
        _, city, seed = k.split("|")
        for rule in rules:
            m = fire_minute(rule, t.states[k])
            reference = t.chains[k if m is None else f"{k}|{m}|{rule.entry}"]
            live = play_live(rule, BASE.read_text(), city, int(seed), t.cap)
            expected = (m, t.base[k] + outcome(t, k, m, rule.entry), reference)
            actual = (live["fired_at"], live["trips"], live["chain"])
            if actual != expected:
                raise ValueError(f"{k} {rule}: live {actual}, lookup {expected}")
            print(k, rule.entry, *actual, flush=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("command", choices=["check"])
    p.add_argument("--table", required=True, type=Path)
    p.add_argument("--rules", required=True, type=Path)
    p.add_argument("--maps", type=int, default=8)
    p.add_argument("--workers", type=int, default=1)
    a = p.parse_args()
    t = load(a.table)
    data = json.loads(a.rules.read_text())
    rules = data["rules"] if isinstance(data, dict) else data
    if not 0 < a.maps <= len(t.maps):
        p.error("requested map count exceeds table or is nonpositive")
    maps = t.maps[:a.maps]
    receipt = live_receipt(a.table)
    receipt.unlink(missing_ok=True)
    check(t, list(map(from_json, rules)), maps, a.workers)
    s01._write_atomic(receipt, json.dumps(dict(table_sha256=file_digest(a.table), maps=maps,
                                              rules=rules)).encode())


if __name__ == "__main__":
    main()
