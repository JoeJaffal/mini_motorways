"""The pilot's probe and B6's step ladder (Plan 2 Task 16; B6, R49b).

    python -m strokeq.pilot_probe --init-from MODEL --labelled WAVE [...] --explore WAVE [...] --batch 64 --workers 8
                                  --setting B --flood 1 --mask-cache ROOT --out DIR [--device cuda]
    python -m strokeq.pilot_probe nb --probe DIR/probe.json --future-h-left [H ...] --out DIR/nb.json

The probe runs strokeq.train_q in this process with the given data and loader arguments (those of Task 17 Step 5's
train_q lines; --mask-cache is required): P = --mode q, 1,000 phase-A steps then 400 phase-B steps at
--td-weight 1, a log row and rho every 100 steps; C = --mode bc, 400 steps. From the rows' wall-clock "time":

    r_A       (1,000 - 200) / (time at step 1,000 - time at step 200): phase-A steps/s over steps 201-1,000
    r_P       300 / (time at phase-B step 400 - time at phase-B step 100), so loader warm-up is excluded
    r_C       the same over C's steps 100-400
    rho_raw   the raw rho (every weight 1: lambda_TD = lambda_BC = lambda_E = 1) on train_q's fixed TRAIN batch at
              phase-B steps 100, 200, 300 and 400; rho_probe = their median
    lambda_td clip(0.5 / rho_probe, 1, 10)
    t_a_h     T_A = 10,000 / r_A in hours
    n_cap     the largest rung of (60,000, 45,000, 30,000, 20,000) with T_A + N / r_P + N / r_C <= 5.35 h (1e-6 h
              tolerance); None (cancelled: "TD too slow on this hardware") if r_P < 1.85 or no rung fits

are printed and written with the probe's arguments to DIR/probe.json; the two runs' metrics are kept as
DIR/metrics-P.jsonl and DIR/metrics-C.jsonl and their model folders are deleted. A DIR that already holds
probe.json is refused; a stale probe-P / probe-C folder of an unfinished probe is removed first.

nb (run by the night script when it reaches P's line) fits N_B by the clock, B6's rule: H_left(tonight) = (the next
07:15 - now) - 0.25 h, from the clock; the later nights' H_left come from --future-h-left (the queue writer's
numbers through N23; none on N23 itself); N_B = n_b_by_clock(T_A, r_P, r_C, N_cap, H_left), the largest rung <=
N_cap with 1.2 * (T_A + N_B / r_P + N_B / r_C) <= sum(H_left). It writes N_B, lambda_TD (as td_weight) and every
input to --out, or {"cancelled": true, ...}; it refuses to overwrite an existing --out (exit 2), so N_B never
changes after P starts.

Exit codes: 0 done; 2 refused; any other is the exit code of the train_q run that failed.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import shutil
import sys
from pathlib import Path

import numpy as np
import torch

from strokeq.runlog import git_state, read_jsonl, write_json

RUNGS = (60_000, 45_000, 30_000, 20_000)
NOMINAL_H = 5.35
TOL_H = 1e-6
MIN_R_P = 1.85
DERATE = 1.2
STEPS_A_FULL = 10_000
PROBE_A, PROBE_B, PROBE_C = 1000, 400, 400
EVERY = 100
RHO_STEPS = (100, 200, 300, 400)
STOP_AT = (7, 15)
RESERVE_H = 0.25
EXIT_REFUSED = 2


def _hours(steps: int, rate: float) -> float:
    return steps / rate / 3600.0


def n_cap(t_a: float, r_p: float, r_c: float) -> int | None:
    """B6's nominal cap (module doc); None = cancelled."""
    if r_p < MIN_R_P:
        return None
    for n in RUNGS:
        if t_a + _hours(n, r_p) + _hours(n, r_c) <= NOMINAL_H + TOL_H:
            return n
    return None


def n_b_by_clock(t_a: float, r_p: float, r_c: float, n_cap: int | None, h_left: list[float]) -> int | None:
    """B6's clock fit: the largest rung <= n_cap with DERATE * (t_a + N / r_p + N / r_c) <= sum(h_left) hours;
    None (cancelled) when n_cap is None or no rung fits."""
    if n_cap is None:
        return None
    total = float(sum(h_left))
    for n in RUNGS:
        if n <= n_cap and DERATE * (t_a + _hours(n, r_p) + _hours(n, r_c)) <= total + TOL_H:
            return n
    return None


def lambda_td(rho: float) -> float:
    """clip(0.5 / rho, 1, 10) (rho 0 gives 10)."""
    value = 0.5 / rho if rho > 0 else float("inf")
    return float(min(max(value, 1.0), 10.0))


def _times(rows) -> dict[int, float]:
    return {int(r["step"]): float(r["time"]) for r in rows if r.get("kind") == "train"}


def summarise(p_rows, c_rows, steps_a: int = PROBE_A) -> dict:
    """The probe's numbers from the P and C runs' metrics rows (module doc)."""
    tp, tc = _times(p_rows), _times(c_rows)
    r_a = (steps_a - 200) / (tp[steps_a] - tp[200])
    r_p = (RHO_STEPS[-1] - RHO_STEPS[0]) / (tp[steps_a + RHO_STEPS[-1]] - tp[steps_a + RHO_STEPS[0]])
    r_c = (RHO_STEPS[-1] - RHO_STEPS[0]) / (tc[RHO_STEPS[-1]] - tc[RHO_STEPS[0]])
    by_step = {int(r["step"]): r["rho_raw"] for r in p_rows if r.get("rho_raw") is not None}
    rho_raw = [float(by_step[steps_a + s]) for s in RHO_STEPS]
    rho_probe = float(np.median(rho_raw))
    t_a_h = _hours(STEPS_A_FULL, r_a)
    cap = n_cap(t_a_h, r_p, r_c)
    reason = None
    if cap is None:
        reason = (f"TD too slow on this hardware: r_P {r_p:.3f} < {MIN_R_P}" if r_p < MIN_R_P
                  else "no rung of the ladder fits 5.35 h")
    return {"r_a": r_a, "r_p": r_p, "r_c": r_c, "t_a_h": t_a_h, "rho_raw": rho_raw, "rho_steps": list(RHO_STEPS),
            "rho_probe": rho_probe, "lambda_td": lambda_td(rho_probe), "n_cap": cap, "cancelled": cap is None,
            "reason": reason}


def _refuse(msg: str) -> int:
    print(f"refused: {msg}", file=sys.stderr, flush=True)
    return EXIT_REFUSED


def _run_train(argv: list[str]) -> int:
    """strokeq.train_q.main in this process; a refusal (SystemExit with a message) is EXIT_REFUSED."""
    from strokeq import train_q
    print("train_q " + " ".join(argv), flush=True)
    try:
        return int(train_q.main(argv))
    except SystemExit as e:
        if isinstance(e.code, str):
            print(e.code, file=sys.stderr, flush=True)
            return EXIT_REFUSED
        raise


def _probe_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m strokeq.pilot_probe", description=__doc__.split("\n\n")[0])
    p.add_argument("--init-from", required=True)
    p.add_argument("--labelled", nargs="+", required=True)
    p.add_argument("--explore", nargs="+", required=True)
    p.add_argument("--batch", type=int, default=64)
    p.add_argument("--workers", type=int, default=8)
    p.add_argument("--setting", choices=("B",), default="B")
    p.add_argument("--flood", type=int, choices=(0, 1), default=1)
    p.add_argument("--mask-cache", default=None, help="required: the sidecar mask cache root")
    p.add_argument("--out", required=True)
    p.add_argument("--device", default="cuda" if torch.cuda.is_available() else "cpu")
    p.add_argument("--allow-legacy", action="store_true")
    return p


def probe_main(argv: list[str]) -> int:
    args = _probe_parser().parse_args(argv)
    if not args.mask_cache:
        return _refuse("--mask-cache ROOT is required (the probe measures the loader of the real runs, which read "
                       "the mask cache)")
    out = Path(args.out)
    if (out / "probe.json").exists():
        return _refuse(f"{out / 'probe.json'} exists: the probe ran already")
    common = ["--init-from", args.init_from, "--labelled", *args.labelled, "--batch", str(args.batch), "--workers",
              str(args.workers), "--setting", args.setting, "--flood", str(args.flood), "--mask-cache",
              args.mask_cache, "--log-every", str(EVERY), "--monitor-every", str(EVERY), "--ckpt-every",
              str(10 ** 9), "--device", args.device] + (["--allow-legacy"] if args.allow_legacy else [])
    p_dir, c_dir = out / "probe-P", out / "probe-C"
    p_argv = common + ["--mode", "q", "--explore", *args.explore, "--steps-a", str(PROBE_A), "--steps-b",
                       str(PROBE_B), "--td-weight", "1", "--out", str(p_dir)]
    c_argv = common + ["--mode", "bc", "--steps-b", str(PROBE_C), "--out", str(c_dir)]
    out.mkdir(parents=True, exist_ok=True)
    for d in (p_dir, c_dir):
        if d.exists():
            print(f"removing the stale {d} of an unfinished probe", flush=True)
            shutil.rmtree(d)
    for run in (p_argv, c_argv):
        code = _run_train(run)
        if code != 0:
            print(f"probe: train_q exited {code}", file=sys.stderr, flush=True)
            return code
    p_rows, _ = read_jsonl(p_dir / "metrics.jsonl")
    c_rows, _ = read_jsonl(c_dir / "metrics.jsonl")
    summary = summarise(p_rows, c_rows)
    init_sha = hashlib.sha256(Path(args.init_from).read_bytes()).hexdigest()
    git, dirty = git_state(("strokeq",))
    shutil.copyfile(p_dir / "metrics.jsonl", out / "metrics-P.jsonl")
    shutil.copyfile(c_dir / "metrics.jsonl", out / "metrics-C.jsonl")
    record = {**summary, "args": vars(args), "train_q": {"P": p_argv, "C": c_argv}, "init_from_sha256": init_sha,
              "steps": {"A": PROBE_A, "B": PROBE_B, "C": PROBE_C}, "git": git, "git_dirty": dirty,
              "written": dt.datetime.now().isoformat(timespec="seconds")}
    write_json(out / "probe.json", record)
    shutil.rmtree(p_dir)
    shutil.rmtree(c_dir)
    print(f"probe: r_A {summary['r_a']:.3f}, r_P {summary['r_p']:.3f}, r_C {summary['r_c']:.3f} steps/s, "
          f"T_A {summary['t_a_h']:.3f} h, rho_raw {summary['rho_raw']}, rho_probe {summary['rho_probe']:.4f}, "
          f"lambda_TD {summary['lambda_td']:.3f}, N_cap {summary['n_cap']}"
          + (f" (cancelled: {summary['reason']})" if summary["cancelled"] else ""), flush=True)
    return 0


def _now() -> dt.datetime:
    return dt.datetime.now()


def nb_main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="python -m strokeq.pilot_probe nb", description="B6's clock fit of N_B")
    p.add_argument("--probe", required=True, help="the probe's probe.json")
    p.add_argument("--future-h-left", nargs="*", type=float, default=[],
                   help="H_left of each later night through N23 (none on N23)")
    p.add_argument("--out", required=True, help="nb.json (never overwritten)")
    args = p.parse_args(argv)
    out = Path(args.out)
    if out.exists():
        return _refuse(f"{out} exists: N_B is fixed once and never changed after P starts")
    probe_path = Path(args.probe)
    probe = json.loads(probe_path.read_text(encoding="utf-8"))
    now = _now()
    stop = now.replace(hour=STOP_AT[0], minute=STOP_AT[1], second=0, microsecond=0)
    if stop <= now:
        stop += dt.timedelta(days=1)
    tonight = max(0.0, (stop - now).total_seconds() / 3600.0 - RESERVE_H)
    future = [float(h) for h in args.future_h_left]
    h_left = [tonight] + future
    cap = None if probe.get("cancelled") else probe.get("n_cap")
    n_b = n_b_by_clock(float(probe["t_a_h"]), float(probe["r_p"]), float(probe["r_c"]), cap, h_left)
    record = {"cancelled": n_b is None, "n_b": n_b, "td_weight": probe.get("lambda_td"), "n_cap": cap,
              "t_a_h": probe["t_a_h"], "r_p": probe["r_p"], "r_c": probe["r_c"], "rho_probe": probe.get("rho_probe"),
              "h_left_tonight": tonight, "future_h_left": future, "h_left": h_left, "h_left_sum": float(sum(h_left)),
              "derate": DERATE, "rungs": list(RUNGS), "now": now.isoformat(timespec="seconds"),
              "stop": stop.isoformat(timespec="seconds"), "reserve_h": RESERVE_H, "probe": str(probe_path),
              "probe_sha256": hashlib.sha256(probe_path.read_bytes()).hexdigest()}
    out.parent.mkdir(parents=True, exist_ok=True)
    write_json(out, record)
    print(json.dumps(record), flush=True)
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["nb"]:
        return nb_main(argv[1:])
    return probe_main(argv)


if __name__ == "__main__":
    sys.exit(main())
