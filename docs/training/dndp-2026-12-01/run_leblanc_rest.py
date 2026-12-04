"""Score the published LeBlanc solver's feasible designs on Sioux Falls IDs 3-10."""
import contextlib
import io
import json
import math
import os
from pathlib import Path
import subprocess
import sys

archive = Path(__file__).resolve().parent
root = archive.parents[2]
dndp = root / "generalization/dndp"
upstream = root / "generalization/upstream/DNDP-path"
expected = "1478f7d77a9514eec94d96c6d47c6460f5c219b4"


def solve(instance):
    from run import network, total_time
    from src.Leblanc import Leblanc
    with contextlib.redirect_stdout(io.StringIO()):
        net = network(instance)
        solver = Leblanc(net)
        solver.BB()
        if solver.yopt is None:
            raise ValueError(f"No feasible incumbent for {instance}")
        links = {a.id for a in net.links2 if solver.yopt[a]}
        cost = sum(a.cost for a in net.links2 if a.id in links)
        verified = total_time(instance, links)
        if cost > net.B or not math.isfinite(verified):
            raise ValueError(f"Invalid design for {instance}")
    return dict(instance=instance, links=sorted(links), cost=cost, budget=net.B,
                solver_objective=solver.UB, verified_travel_time=verified,
                solver_relative_gap=solver.gap, tolerance=solver.params.BB_tol,
                solve_seconds=solver.rt, solver_ue_calls=solver.nUE, solver_so_calls=solver.nSO)


if __name__ == "__main__":
    if subprocess.check_output(["git", "-C", str(upstream), "rev-parse", "HEAD"], text=True).strip() != expected:
        raise ValueError("Unexpected DNDP-path revision")
    sys.path.insert(0, str(dndp))
    output = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else archive / "leblanc-rest.jsonl"
    os.chdir(dndp)
    import src
    src.__path__.append(str(upstream / "src"))
    with output.open("x", encoding="utf-8") as stream:
        for instance in range(3, 11):
            print(json.dumps(solve(instance)), file=stream, flush=True)
