"""Paired full-policy evaluation in TrafficHost, run from the GP runtime checkout."""
import concurrent.futures
import itertools
import json
from pathlib import Path

from evolved_rules import agent, evaluate
from evolved_rules.gp import TreePolicy
from evolved_rules.ops import s01

ROOT = Path(__file__).resolve().parent
CITIES = ("LosAngeles", "Beijing", "Tokyo", "DarEsSalaam")
POLICIES = {"GP8": "evolved_rules/final/gp8/challengers/cstar.txt",
            "B7": "evolved_rules/final/gp7/challengers/gp7_final.txt"}


def play(job):
    city, seed, name = job
    policy = TreePolicy(Path(POLICIES[name]).read_text())
    session = s01._new_session(s01._host(), seed, city, 86400)
    s01._loop(session, agent.EventTracker(kinds=agent.places(policy)), policy)
    assert session.terminated
    return dict(city=city, seed=seed, policy=name, trips=session.state.trips,
                seconds=session.state.time, trace=s01.trace_of(session.recorder.actions))


if __name__ == "__main__":
    jobs = list(itertools.product(CITIES, range(61201, 61207), POLICIES))
    journal = ROOT / "local.jsonl"
    rows = [json.loads(line) for line in journal.read_text().splitlines()] if journal.exists() else []
    done = {(r["city"], r["seed"], r["policy"]) for r in rows}
    assert len(rows) == len(done) and done <= set(jobs)
    with concurrent.futures.ProcessPoolExecutor(24, initializer=evaluate._init_worker) as pool:
        futures = [pool.submit(play, job) for job in jobs if job not in done]
        with journal.open("a") as f:
            for future in concurrent.futures.as_completed(futures):
                r = future.result()
                f.write(json.dumps(r) + "\n")
                f.flush()
