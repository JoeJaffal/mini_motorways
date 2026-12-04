"""Development-only time to a feasible design within 5% of the published reference."""
import argparse
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
from time import perf_counter

archive = Path(__file__).resolve().parent
root = archive.parents[2]
dndp = root / "generalization/dndp"
revision = "1478f7d77a9514eec94d96c6d47c6460f5c219b4"


class TargetReached(Exception):
    pass


def leblanc(instance, upstream):
    sys.path.insert(0, str(dndp))
    os.chdir(dndp)
    import src
    src.__path__.append(str(upstream / "src"))
    from src.Leblanc import Leblanc
    from run import REFERENCE, network
    threshold = 1.05 * REFERENCE[instance]
    with contextlib.redirect_stdout(io.StringIO()):
        net = network(instance)
        solver = Leblanc(net)
        original = net.tapas
        hits = []
        def observed(assignment, design):
            value = original(assignment, design)
            if assignment == "UE" and value <= threshold:
                assert sum(a.cost for a in net.links2 if design[a]) <= net.B
                hits.append(value)
                raise TargetReached()
            return value
        net.tapas = observed
        try:
            solver.BB()
        except TargetReached:
            pass
    print(json.dumps(dict(travel_time=hits[0] if hits else solver.UB)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("upstream", type=Path)
    parser.add_argument("--worker", type=int, choices=(1, 2))
    args = parser.parse_args()
    source = args.upstream.resolve()
    if args.worker:
        leblanc(args.worker, source)
        sys.exit(0)
    commit = subprocess.check_output(["git", "-C", str(source), "rev-parse", "HEAD"], text=True).strip()
    if commit != revision:
        raise ValueError("Upstream revision mismatch")
    with (archive / "development-target.jsonl").open("x") as out:
        for repeat in range(3):
            for instance, threshold in ((1, 6219.7*1.05), (2, 6530.4*1.05)):
                policies = ("gp8","leblanc") if (repeat+instance)%2 else ("leblanc","gp8")
                for policy in policies:
                    cmd = ([str(dndp/"run.py"), "--instances", str(instance), "--policies", "gp8"]
                           if policy=="gp8" else [__file__, str(source), "--worker", str(instance)])
                    start = perf_counter()
                    raw = subprocess.check_output([sys.executable, *cmd], text=True)
                    elapsed = perf_counter()-start
                    score = json.loads(raw)["travel_time"]
                    row = dict(instance=instance, policy=policy, repeat=repeat+1, target=threshold,
                               travel_time=score, hit=score<=threshold, cli_seconds=elapsed)
                    out.write(json.dumps(row)+"\n")
                    out.flush()
