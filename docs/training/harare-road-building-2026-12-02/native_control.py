"""Record the first route C* actually builds in the keyed game on LA seed 1."""
import argparse
import hashlib
import os
from pathlib import Path
from unittest.mock import patch

from evolved_rules import agent
from evolved_rules.host import Host, RANDOMNESS_ENV, default_host_dll, simulator_version
from evolved_rules.session import GameSession
from inspect_transfer import ROOT, champion, write_json


def run(out):
    os.environ[RANDOMNESS_ENV] = "keyed"
    tree = champion()
    tree.decision_log = []
    tree_inputs = []
    executed = []
    native_priority = tree.priority
    native_execute = agent.execute_route

    def record_priority(values):
        score = native_priority(values)
        tree_inputs.append(dict(raw=values.copy(), priority=score))
        return score

    def record_route(session, candidate):
        selection = dict(kind=candidate.kind, house=candidate.house_id, shops=list(candidate.shop_ids),
                         path=candidate.path, time=session.state.time)
        ok = native_execute(session, candidate)
        executed.append(dict(**selection, ok=ok))
        return ok

    with Host() as host:
        session = GameSession(host, seed=1, cap_s=3600, record=True, scenario="LosAngeles")
        session.reset()
        tracker = agent.EventTracker(kinds=agent.places(tree))
        with patch.object(tree, "priority", record_priority), patch.object(agent, "execute_route", record_route):
            while not session.done and not executed:
                if tracker.should_decide(session.state):
                    tree_inputs.clear()
                    agent.decide(session, tree)
                elif tracker.placement_due(session.state):
                    if not agent._place_one(session, tree, session.memory, True):
                        session.wait()
                else:
                    session.wait()
    logged = tree.decision_log[-1]
    assert executed and executed[0]["ok"] and logged["built"]
    scores = logged["p"]
    assert logged["best"] == max(range(len(scores)), key=scores.__getitem__)
    rows = tree_inputs[:len(scores)]
    assert [r["priority"] for r in rows] == scores
    assert executed[0]["time"] == logged["t"] and max(scores) >= logged["hold"]
    for row, kind in zip(rows, logged["kind"]):
        row["kind"] = kind
    write_json(out / "native-control.json", dict(
        city="LosAngeles", seed=1, randomness="keyed", simulator=simulator_version(),
        dll_sha256=hashlib.sha256(default_host_dll().read_bytes()).hexdigest(), candidates=rows,
        hold=logged["hold"], winner=logged["best"], first_route=executed[0]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "output/harare-transfer")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    run(args.out)
