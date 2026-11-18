"""Check 1 (identity) and Check 2 (off-trajectory) of Plan 2: the shadow teacher against the gated teacher when the
student, t13-main, takes over for sticky 12-game-second spans (bar B2).

One roll clock for every arm (is_roll_point, Span): every primitive step whose controller request is a command, and
the first step of each run of wait requests, is a roll point (the per-decision-v1 points of
PerturbingSession._replace); gate-skipped no-op draws are no step and no roll point; no roll point is counted
inside a span. At each roll point one draw from default_rng([seed, 11, rep]); under p_dev it fires and opens a
deviation span of 12 game-seconds, in which t13-main plays its own macro decisions through student_move (masked
argmax; a WAIT_k runs as primitive waits under interrupts.interrupted, setting B). PrevAction is prev_after folded
over every executed primitive move from PREV0 (a primitive wait counts as WAIT_1). A deviation is a span with at
least one executed move that differs from the controller's request at that step.

Arms: S = rollout.rollout_game with the shadow labeller, beta 1.0 (the labels are executed) and override = the
span; M = the same with the Markov labeller; T = the gated cma-1 under StudentPerturbingSession, driven by this
module's copy of the normal loop (its own decide continues after a span and sees each sent move's accepted flag
and the true state, PerturbingSession's feedback).

    python -m strokeq.offtraj --arm {S,T,M} --seeds A-B --reps R0-R1 --p-dev P --student MODEL --run NAME
                              --workers 6 [--random-eps E] [--allow-legacy] [--cap-s 3600] [--out DIR]
    python -m strokeq.offtraj --identity --seeds A-B --run NAME --workers 6 [--allow-legacy] [--out DIR]

Identity (Check 1, bar B1): per seed, play_teacher_game(host, seed, policy, "normal", eps=0.0, gate=True)
unmodified against (a) arm S's path with no deviation (rollout_game, shadow, beta 1.0, no override) and (b) arm T's
path at p_dev 0; every primitive step's request and accepted flag (the AiReplay actions, with trips and time after
each step) and the trips must be identical; first_divergent_step is reported per comparison.

Games run through rollout.watched_pool (stall 120 s, backstop 1,800 s); a failed game is retried once. The run
folder <out>/<NAME>/ gets config.json, games.jsonl and summary.json. Every (arm, rep) used is appended to
<out>/offtraj-ledger.jsonl, and a rep index already used for that arm by another run is refused. Seeds outside
SMOKE are refused. Exit code 0 when every game is ok (identity: and identical), 1 otherwise, 2 for a refused run.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
import traceback
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from evolved_rules.agent import EventTracker, decide, places
from strokeq import seeds as seed_blocks
from strokeq.actions import GLOBALS, OFF_GLOBAL, decode
from strokeq.env import PREV0, PrevAction
from strokeq.interrupts import interrupted
from strokeq.mask import legal_mask
from strokeq.rollout import fold_prev, move_index, primitive_request, rollout_game, watched_pool
from strokeq.runlog import git_state, read_jsonl, repair_jsonl, write_json
from strokeq.teacher import FrameMasks, PerturbingSession, play_teacher_game
from strokeq.version import STROKEQ_VERSION

WAIT_1 = OFF_GLOBAL + GLOBALS.index("WAIT_1")
SPAN_S = 12.0
RNG_TAG = 11
ARMS = ("S", "T", "M")
RUNS_DIR = Path("output") / "strokeq" / "runs"
LEDGER = "offtraj-ledger.jsonl"
REPO = Path(__file__).resolve().parents[1]
POLICY_FILE = REPO / "evolved_rules" / "seeds" / "gp7" / "cma1_3tree.txt"
POLICY_SHA256 = "4e946a5dd5149802d2978949f8e0201ef369af3b4bfc34192f97e3c981fa7c38"
STALL_S, BACKSTOP_S = 120.0, 1800.0


# --- the roll clock and the span ----------------------------------------------------------------------------------

def _is_wait(request) -> bool:
    return request is None or (isinstance(request, (int, np.integer)) and int(request) == WAIT_1)


def is_roll_point(request, prev_was_wait: bool, skipped_noop: bool, in_span: bool) -> bool:
    """Bar B2's roll clock: a command step, or the first step of a run of wait requests; never a gate-skipped no-op
    draw and never a step inside a deviation span. request is the controller's request (a request dict, None for a
    wait, or a flat index, WAIT_1 for a wait); prev_was_wait says whether its previous request was a wait."""
    if skipped_noop or in_span:
        return False
    return not _is_wait(request) or not prev_was_wait


def prev_after_moves(moves) -> PrevAction:
    """prev_after folded over executed primitive moves (request dicts, None for a wait = WAIT_1, or flat indices)
    from PREV0."""
    prev = PREV0
    for m in moves:
        prev = fold_prev(prev, primitive_request(int(m)) if isinstance(m, (int, np.integer)) else m)
    return prev


def student_move(model, frame, prev: PrevAction, flood: bool = True, mask: np.ndarray | None = None,
                 log: list | None = None) -> int:
    """t13-main's greedy move (strokeq.play.Student's masked argmax over the encoded planes and globals of frame and
    prev, with mask = legal_mask(frame, "B") unless given). log, if given, gets (planes, glob, mask)."""
    from strokeq import play
    if mask is None:
        mask = legal_mask(frame, "B")
    if log is not None:
        from strokeq.encode import encode
        planes, glob = encode(frame, prev, flood)
        log.append((planes, glob, np.array(mask, copy=True)))
    return play.Student(model, flood).act(SimpleNamespace(frame=frame, prev=prev), mask)


class Span:
    """The roll clock and the 12-game-second span state machine of one game (rng default_rng([seed, 11, rep])).

    step(...) is called once per primitive step of the controller with its request at that step and returns the move
    to execute instead (a flat index; inside a span every step returns one, even when it equals the request), or
    None when the request is executed. With random_eps set, a fired roll sends one PerturbingSession random move
    instead of opening a span (the descriptive S'/T' add-on)."""

    def __init__(self, model, seed: int, rep: int, p_dev: float, *, flood: bool = True, span_s: float = SPAN_S,
                 random_eps: float | None = None, trace: bool = False):
        if not 0.0 <= p_dev <= 1.0:
            raise ValueError(f"p_dev {p_dev} is not in [0, 1]")
        self.model, self.flood, self.span_s = model, flood, span_s
        self.p_dev = p_dev if random_eps is None else random_eps
        self.random_eps = random_eps
        self.rng = np.random.default_rng([seed, RNG_TAG, rep])
        self.rolls = self.fired = self.spans = self.deviations = 0
        self.deviated_spans: list[bool] = []  # per span (or fired random move): did it deviate
        self._end: float | None = None
        self._deviated = False
        self._wait_left = 0
        self._wait_before = None
        self.trace = [] if trace else None  # fired rolls: dict(step, request, move, inputs)
        self._inputs = [] if trace else None

    def in_span(self, state) -> bool:
        return self._end is not None and state.time < self._end

    def step(self, request, prev_was_wait: bool, frame, mask, prev: PrevAction, state, step: int,
             masks: FrameMasks | None = None) -> int | None:
        if self._end is not None and state.time >= self._end:
            self._end, self._wait_left = None, 0
        req_index = WAIT_1 if _is_wait(request) else (int(request) if isinstance(request, (int, np.integer))
                                                      else move_index(request))
        if self._end is None:
            if not is_roll_point(request, prev_was_wait, False, False):
                return None
            self.rolls += 1
            if self.rng.random() >= self.p_dev:
                return None
            self.fired += 1
            if self.random_eps is not None:
                move = self._random_move(request, frame, masks)
                self.deviations += move != req_index
                self.deviated_spans.append(move != req_index)
                if self.trace is not None:
                    self.trace.append({"step": step, "request": req_index, "move": move, "inputs": None})
                return move
            self.spans += 1
            self.deviated_spans.append(False)
            self._end, self._deviated, self._wait_left = state.time + self.span_s, False, 0
            n_inputs = len(self._inputs) if self._inputs is not None else 0
            move = self._span_move(frame, mask, prev, state)
            if self.trace is not None:
                self.trace.append({"step": step, "request": req_index, "move": move,
                                   "inputs": self._inputs[n_inputs] if len(self._inputs) > n_inputs else None})
        else:
            move = self._span_move(frame, mask, prev, state)
        if move != req_index and not self._deviated:
            self._deviated = True
            self.deviations += 1
            self.deviated_spans[-1] = True
        return move

    def _span_move(self, frame, mask, prev: PrevAction, state) -> int:
        if self._wait_left > 0 and not interrupted(self._wait_before, state, "B"):
            self._wait_left -= 1
            self._wait_before = state
            return WAIT_1
        self._wait_left = 0
        i = student_move(self.model, frame, prev, self.flood, mask, self._inputs)
        a = decode(i)
        if a.kind == "wait":
            self._wait_left, self._wait_before = a.wait_k - 1, state
            return WAIT_1
        return i

    def _random_move(self, request, frame, masks: FrameMasks | None) -> int:
        masks = masks if masks is not None else FrameMasks(frame)
        req = primitive_request(int(request)) if isinstance(request, (int, np.integer)) else request
        holder = SimpleNamespace(masks=masks, _frame=frame, rng=self.rng)
        sent, _ = PerturbingSession._random_move(holder, req)
        return move_index(sent)

    def counters(self) -> dict:
        return {"rolls": self.rolls, "fired": self.fired, "spans": self.spans, "deviations": self.deviations}


# --- arm T --------------------------------------------------------------------------------------------------------

class StudentPerturbingSession(PerturbingSession):
    """PerturbingSession with only the move source (Span: t13-main's spans), the rng key ([seed, 11, rep]) and
    p_dev replaced; the gate, the recording and the feedback (the teacher's decide gets the sent move's accepted
    flag and the true state) are PerturbingSession's. heartbeat(step), if given, is called after every step."""

    def __init__(self, host, seed: int, cap_s: float = 3600.0, record: bool = True, *, policy, gate: bool = True,
                 model, rep: int, p_dev: float, flood: bool = True, random_eps: float | None = None,
                 heartbeat=None, trace: bool = False):
        self.model, self.rep, self.p_dev, self.flood = model, rep, p_dev, flood
        self.random_eps, self.heartbeat, self.trace = random_eps, heartbeat, trace
        super().__init__(host, seed, cap_s, record, policy=policy, gate=gate,
                         eps=p_dev if random_eps is None else random_eps)

    def _start_recording(self) -> None:
        super()._start_recording()
        self.span = Span(self.model, self.seed, self.rep, self.p_dev, flood=self.flood, random_eps=self.random_eps,
                         trace=self.trace)
        self.rng = self.span.rng
        self._prev = PREV0
        self._prev_was_wait = False

    def _replace(self, request: dict | None) -> dict | None:
        move = self.span.step(request, self._prev_was_wait, self._frame, self.masks.get("legal"), self._prev,
                              self.state, len(self.requests), masks=self.masks)
        self._prev_was_wait = request is None
        self.perturb_rolls, self.perturb_fired = self.span.rolls, self.span.fired
        if move is None or move == move_index(request):
            return request
        self.perturbed_steps += 1
        sent = primitive_request(move)
        self.perturb_draws += sent is not None and sent["command"] == "draw"
        return sent

    def _step(self, request: dict | None):
        accepted, state = super()._step(request)
        self._prev = fold_prev(self._prev, self.requests[-1])
        if self.heartbeat is not None:
            self.heartbeat(len(self.requests))
        return accepted, state

    def perturb_meta(self) -> dict:
        return {**super().perturb_meta(), "perturb_scheme": "offtraj-span-v1", **self.span.counters()}


def run_normal_loop(session, policy) -> None:
    """offtraj's copy of teacher.play_teacher_game's normal loop on a reset session (agent.play_game's loop with
    begin_burst)."""
    tracker = EventTracker(kinds=places(policy))
    acts = getattr(policy, "acts", True)
    while not session.done:
        if acts and tracker.should_decide(session.state):
            session.begin_burst()
            decide(session, policy)
        else:
            session.wait()


def play_T(host, seed: int, policy, model, rep: int, p_dev: float, *, flood: bool = True, cap_s: float = 3600.0,
           random_eps: float | None = None, heartbeat=None, trace: bool = False) -> tuple[dict, StudentPerturbingSession]:
    """Arm T's game: (its row fields, the session)."""
    session = StudentPerturbingSession(host, seed, cap_s, policy=policy, gate=True, model=model, rep=rep,
                                       p_dev=p_dev, flood=flood, random_eps=random_eps, heartbeat=heartbeat,
                                       trace=trace)
    session.reset()
    run_normal_loop(session, policy)
    commands = sum(r is not None for r in session.requests)
    row = {"trips": int(session.state.trips), "seconds": float(session.state.time),
           "terminated": bool(session.terminated), "rejected": int(session.rejected), "commands": commands,
           "steps": len(session.requests), **session.span.counters(), "label_violations": None,
           "held_steps": None, "holds_ge5": None, "replans": None, "replans_timer": None,
           "skipped_noops": session.skipped_noops, "forced_offers": session.forced_offers,
           "reversed_draws": session.reversed_draws, "mask_violations": session.mask_violations}
    return row, session


# --- arms S and M -------------------------------------------------------------------------------------------------

def span_override(span: Span):
    """rollout_game's override for arms S and M: the span's move at the labeller's roll points and spans."""
    def override(ctx):
        move = span.step(ctx.label, ctx.prev_was_wait, ctx.frame, ctx.mask, ctx.prev, ctx.state, ctx.step)
        return None if move is None or move == ctx.label else move
    return override


def play_S(host, seed: int, policy, model, rep: int, p_dev: float, labeller: str = "shadow", *, flood: bool = True,
           cap_s: float = 3600.0, random_eps: float | None = None, heartbeat=None, trace: bool = False,
           span: Span | None = None) -> tuple[dict, Span, object]:
    """Arm S's (labeller "shadow") or M's ("markov") game: (its row fields, the span, the DaggerGame). span, if
    given, replaces the game's Span (tests)."""
    if span is None:
        span = Span(model, seed, rep, p_dev, flood=flood, random_eps=random_eps, trace=trace)
    row, _, game = rollout_game(host, seed, None, labeller, policy=policy, beta=1.0, cap_s=cap_s,
                                override=span_override(span), heartbeat=heartbeat)
    shadow = labeller == "shadow"
    out = {"trips": row["trips"], "seconds": row["seconds"], "terminated": row["terminated"],
           "rejected": row["rejected"], "commands": row["commands"], "steps": row["steps"], **span.counters(),
           "label_violations": row.get("label_violations"),
           **{k: (row.get(k) if shadow else None) for k in ("held_steps", "holds_ge5", "replans", "replans_timer")},
           "label_wall_s": row["label_wall_s"]}
    if shadow:
        out["hold_lengths"] = row["hold_lengths"]
        out["thread_leaked"] = row["thread_leaked"]
        out.update({k: row[k] for k in ("forced_offers", "skipped_noops", "reversed_draws", "route_breaks")})
    return out, span, game


# --- identity (Check 1) -------------------------------------------------------------------------------------------

class HeartbeatHost:
    """Delegates to a host and calls heartbeat() after every step call (the unmodified play_teacher_game has no
    hook of its own)."""

    def __init__(self, host, heartbeat):
        self._host, self._heartbeat = host, heartbeat

    def __getattr__(self, name):
        return getattr(self._host, name)

    def call(self, **request):
        reply = self._host.call(**request)
        if request.get("command") == "step" and self._heartbeat is not None:
            self._heartbeat()
        return reply

    def reset(self, *args, **kwargs):
        return self._host.reset(*args, **kwargs)


def first_divergent_step(ref_actions: list, other_actions: list) -> int | None:
    """The first primitive step whose AiReplay action (request, accepted, trips and time after it) differs, the
    shorter length when one is a prefix of the other, None when both are identical."""
    for j, (a, b) in enumerate(zip(ref_actions, other_actions)):
        if a != b:
            return j
    return None if len(ref_actions) == len(other_actions) else min(len(ref_actions), len(other_actions))


def identity_row(seed: int, ref: dict, others: dict[str, dict]) -> dict:
    """Check 1's row of one seed: ref and each of others hold "actions" (AiReplay actions) and "trips"."""
    row = {"seed": seed, "trips": ref["trips"], "steps": len(ref["actions"]), "first_divergent_step": {},
           "identical": {}}
    for name, g in others.items():
        k = first_divergent_step(ref["actions"], g["actions"])
        row["first_divergent_step"][name] = k
        row["identical"][name] = k is None and g["trips"] == ref["trips"]
        row[f"trips_{name}"] = g["trips"]
    row["pass"] = all(row["identical"].values())
    return row


def play_identity(host, seed: int, policy, cap_s: float = 3600.0, heartbeat=None) -> dict:
    t0 = time.monotonic()
    ref = play_teacher_game(HeartbeatHost(host, heartbeat), seed, policy, "normal", eps=0.0, cap_s=cap_s, gate=True)
    t1 = time.monotonic()
    s_row, rec, _ = rollout_game(host, seed, None, "shadow", policy=policy, beta=1.0, cap_s=cap_s,
                                 heartbeat=heartbeat)
    t2 = time.monotonic()
    t_row, t_session = play_T(host, seed, policy, None, 0, 0.0, cap_s=cap_s, heartbeat=heartbeat)
    t3 = time.monotonic()
    t_rec = t_session.recorder.recording(t_session.raw, "offtraj-T")
    row = identity_row(seed, {"actions": ref.recording["actions"], "trips": ref.trips},
                       {"S": {"actions": rec["actions"], "trips": s_row["trips"]},
                        "T": {"actions": t_rec["actions"], "trips": t_row["trips"]}})
    row.update({"label_violations": s_row["label_violations"], "label_wall_s": s_row["label_wall_s"],
                "wall_ref_s": round(t1 - t0, 1), "wall_S_s": round(t2 - t1, 1), "wall_T_s": round(t3 - t2, 1),
                "T_rolls": t_row["rolls"], "T_fired": t_row["fired"]})
    return row


# --- the CLI ------------------------------------------------------------------------------------------------------

_CACHE: dict = {}


def _policy():
    if "policy" not in _CACHE:
        from evolved_rules.evaluate import make_policy
        sha = hashlib.sha256(POLICY_FILE.read_bytes()).hexdigest()
        if sha != POLICY_SHA256:
            raise RuntimeError(f"{POLICY_FILE}: sha256 {sha} is not the teacher's {POLICY_SHA256}")
        _CACHE["policy"] = make_policy("tree:" + str(POLICY_FILE))
    return _CACHE["policy"]


def _model(path: str | None, allow_legacy: bool):
    if path is None:
        return None
    if _CACHE.get("model_path") != path:
        import torch
        from strokeq.model import load_model
        torch.set_num_threads(1)
        _CACHE["model"], _CACHE["model_path"] = load_model(path, allow_legacy=allow_legacy), path
    return _CACHE["model"]


def _host(factory):
    if _CACHE.get("host") is None:
        _CACHE["host"] = factory()
    return _CACHE["host"]


def _drop_host() -> None:
    host = _CACHE.pop("host", None)
    if host is not None:
        try:
            host.close()
        except Exception:  # noqa: BLE001
            pass


def _default_host():
    from evolved_rules.host import Host
    return Host()


def play_job(job: dict, heartbeat) -> dict:
    """One watched game (module level: watched_pool spawns its workers)."""
    start = time.monotonic()
    key = {"seed": job["seed"]} | ({"rep": job["rep"]} if "rep" in job else {})
    try:
        host = _host(job.get("host_factory") or _default_host)
        policy = _policy()
        if job["mode"] == "identity":
            row = play_identity(host, job["seed"], policy, job["cap_s"], heartbeat)
        else:
            model = _model(job["student"], job["allow_legacy"])
            if job["arm"] == "T":
                row, _ = play_T(host, job["seed"], policy, model, job["rep"], job["p_dev"], flood=job["flood"],
                                cap_s=job["cap_s"], random_eps=job["random_eps"], heartbeat=heartbeat)
            else:
                row, _, _ = play_S(host, job["seed"], policy, model, job["rep"], job["p_dev"],
                                   "shadow" if job["arm"] == "S" else "markov", flood=job["flood"],
                                   cap_s=job["cap_s"], random_eps=job["random_eps"], heartbeat=heartbeat)
    except Exception:  # noqa: BLE001 - a failed game is a row; the caller retries it once
        _drop_host()
        return {**key, "status": "failed", "error": traceback.format_exc()[-2000:],
                "wall_s": round(time.monotonic() - start, 1)}
    row.pop("seed", None)
    return {**key, "status": "ok", **row, "wall_s": round(time.monotonic() - start, 1)}


def parse_range(spec: str) -> list[int]:
    lo_text, sep, hi_text = spec.strip().partition("-")
    try:
        lo, hi = int(lo_text), int(hi_text) if sep else int(lo_text)
    except ValueError:
        raise ValueError(f"not an integer or an inclusive range A-B: {spec!r}") from None
    if lo > hi:
        raise ValueError(f"empty range {spec!r}")
    return list(range(lo, hi + 1))


def ledger_rows(out: Path) -> list[dict]:
    return read_jsonl(out / LEDGER)[0]


def used_reps(out: Path, arm: str, other_than: str | None = None) -> set[int]:
    """Rep indices the ledger has for arm, except those of run other_than."""
    return {int(r["rep"]) for r in ledger_rows(out) if r.get("arm") == arm and r.get("run") != other_than}


def _summary(rows: list[dict], mode: str) -> dict:
    latest: dict = {}
    for r in rows:
        key = (r["seed"], r.get("rep"))
        if r.get("status") == "ok" or key not in latest or latest[key].get("status") != "ok":
            latest[key] = r
    ok = [r for r in latest.values() if r.get("status") == "ok"]
    walls = np.array([r["wall_s"] for r in rows if "wall_s" in r], dtype=float)
    out = {"version": STROKEQ_VERSION, "games": len(ok), "failed": len(latest) - len(ok),
           "status_counts": {s: sum(r.get("status") == s for r in rows) for s in ("ok", "failed", "stall", "timeout")},
           "wall_max_s": float(walls.max()) if len(walls) else None,
           "wall_p99_s": float(np.percentile(walls, 99)) if len(walls) else None}
    if not ok:
        return out
    trips = np.array([r["trips"] for r in ok], dtype=float)
    out.update({"mean": float(trips.mean()), "median": float(np.median(trips)), "best": int(trips.max())})
    if mode == "identity":
        out["identical"] = sum(bool(r["pass"]) for r in ok)
        return out
    for k in ("rolls", "fired", "spans", "deviations", "holds_ge5", "replans", "replans_timer", "held_steps"):
        vals = [r[k] for r in ok if r.get(k) is not None]
        out[f"mean_{k}"] = float(np.mean(vals)) if vals else None
    out["label_violations"] = sum(r.get("label_violations") or 0 for r in ok)
    rolls = sum(r["rolls"] for r in ok)
    out["deviations_per_100_rolls"] = 100.0 * sum(r["deviations"] for r in ok) / rolls if rolls else None
    return out


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m strokeq.offtraj", description=__doc__.split("\n\n")[0])
    p.add_argument("--arm", choices=ARMS)
    p.add_argument("--identity", action="store_true")
    p.add_argument("--seeds", required=True, help="inclusive range A-B inside SMOKE")
    p.add_argument("--reps", help="inclusive rep range R0-R1 (arms only)")
    p.add_argument("--p-dev", type=float)
    p.add_argument("--student", type=Path, help="model.pt of the student (t13-main)")
    p.add_argument("--run", required=True)
    p.add_argument("--workers", type=int, default=6)
    p.add_argument("--random-eps", type=float, default=None)
    p.add_argument("--allow-legacy", action="store_true")
    p.add_argument("--cap-s", type=float, default=3600.0)
    p.add_argument("--out", type=Path, default=RUNS_DIR, help="folder of the runs and of the ledger")
    p.add_argument("--stall-s", type=float, default=STALL_S, help=argparse.SUPPRESS)
    p.add_argument("--backstop-s", type=float, default=BACKSTOP_S, help=argparse.SUPPRESS)
    return p


def _refuse(msg: str) -> int:
    print(f"refused: {msg}", file=sys.stderr)
    return 2


def main(argv: list[str] | None = None, host_factory=None) -> int:
    args = _parser().parse_args(argv)
    if args.identity == (args.arm is not None):
        return _refuse("give exactly one of --arm and --identity")
    try:
        seeds = parse_range(args.seeds)
        reps = parse_range(args.reps) if args.reps else None
    except ValueError as e:
        return _refuse(str(e))
    outside = [s for s in seeds if s not in seed_blocks.SMOKE]
    if outside:
        return _refuse(f"seed {outside[0]} ({len(outside)} in all) is outside SMOKE {seed_blocks.SMOKE}")
    if args.workers < 1:
        return _refuse("--workers must be at least 1")
    config = {"version": STROKEQ_VERSION, "mode": "identity" if args.identity else "arm", "arm": args.arm,
              "seeds": args.seeds, "cap_s": args.cap_s, "policy_sha256": POLICY_SHA256,
              "allow_legacy": bool(args.allow_legacy)}
    flood = True
    if not args.identity:
        if reps is None or args.p_dev is None or args.student is None:
            return _refuse("--arm needs --reps, --p-dev and --student")
        if not 0.0 <= args.p_dev <= 1.0:
            return _refuse(f"--p-dev {args.p_dev} is not in [0, 1]")
        from strokeq.play import model_settings
        student = args.student.resolve()
        try:
            settings = model_settings(student, args.allow_legacy)
            from strokeq.model import load_model
            load_model(student, allow_legacy=args.allow_legacy)
        except (ValueError, OSError) as e:
            return _refuse(str(e))
        if settings["setting"] != "B":
            return _refuse(f"{student}: the student's wait setting is {settings['setting']!r}, not 'B'")
        flood = settings["flood"]
        config.update({"reps": args.reps, "p_dev": args.p_dev, "random_eps": args.random_eps,
                       "student": str(student), "student_sha256": hashlib.sha256(student.read_bytes()).hexdigest(),
                       "flood": flood})
    out = args.out
    run_dir = out / args.run
    config_path = run_dir / "config.json"
    git, dirty = git_state(("strokeq",))
    if config_path.exists():
        written = json.loads(config_path.read_text(encoding="utf-8"))
        old = {k: written.get(k) for k in config}
        if old != config:
            return _refuse(f"{config_path} was written with other settings: {old} (now {config})")
        if written.get("git") != git or dirty or written.get("git_dirty"):
            return _refuse(f"{run_dir} would resume across a code change or with uncommitted changes under "
                           f"strokeq/ (git {git[:12]}, run {str(written.get('git'))[:12]})")
    if reps is not None:
        clash = sorted(set(reps) & used_reps(out, args.arm, other_than=args.run))
        if clash:
            return _refuse(f"rep(s) {clash} of arm {args.arm} are already in {out / LEDGER}; take the next unused "
                           f"reps (used: {sorted(used_reps(out, args.arm))})")
    run_dir.mkdir(parents=True, exist_ok=True)
    if not config_path.exists():
        write_json(config_path, {**config, "workers": args.workers, "git": git, "git_dirty": dirty,
                                 "started": time.strftime("%Y-%m-%dT%H:%M:%S")})
    if reps is not None:
        mine = {int(r["rep"]) for r in ledger_rows(out) if r.get("arm") == args.arm and r.get("run") == args.run}
        with open(out / LEDGER, "a", encoding="utf-8") as ledger:
            for rep in reps:
                if rep not in mine:
                    ledger.write(json.dumps({"arm": args.arm, "rep": rep, "run": args.run, "p_dev": args.p_dev,
                                             "git": git, "time": time.strftime("%Y-%m-%dT%H:%M:%S")}) + "\n")

    games_path = run_dir / "games.jsonl"
    rows = repair_jsonl(games_path)
    base = {"mode": config["mode"], "cap_s": args.cap_s, "host_factory": host_factory,
            "allow_legacy": bool(args.allow_legacy)}
    if args.identity:
        keys = [(s, None) for s in seeds]
    else:
        base.update({"arm": args.arm, "student": str(config["student"]), "p_dev": args.p_dev,
                     "random_eps": args.random_eps, "flood": flood})
        keys = [(s, r) for r in reps for s in seeds]

    def finished(key) -> bool:
        mine = [r for r in rows if (r["seed"], r.get("rep")) == key]
        return any(r.get("status") == "ok" for r in mine) or len(mine) >= 2

    def job(key) -> dict:
        return {**base, "seed": key[0], **({"rep": key[1]} if key[1] is not None else {})}

    todo = [k for k in keys if not finished(k)]
    print(f"run {args.run}: {len(keys) - len(todo)} of {len(keys)} games done, {len(todo)} to play on "
          f"{min(args.workers, max(len(todo), 1))} worker(s)", flush=True)
    with open(games_path, "a", encoding="utf-8") as games:
        def record(row: dict) -> None:
            rows.append(row)
            games.write(json.dumps(row) + "\n")
            games.flush()
            print(f"{row['seed']}" + (f" rep {row['rep']}" if "rep" in row else "") + f" {row['status']} "
                  f"trips={row.get('trips')} wall={row.get('wall_s')}s"
                  + (f" pass={row.get('pass')} first_divergent_step={row.get('first_divergent_step')}"
                     if args.identity else "")
                  + (f" error={row['error'][-200:]!r}" if "error" in row else ""), flush=True)

        for attempt in range(2):
            pending = [k for k in todo if not finished(k)] if attempt else todo
            if not pending:
                break
            for j, result in watched_pool(play_job, [job(k) for k in pending], args.workers,
                                          stall_s=args.stall_s, cap_s=args.backstop_s):
                record({"seed": j["seed"], **({"rep": j["rep"]} if "rep" in j else {}), **result})
    ok = {(r["seed"], r.get("rep")) for r in rows if r.get("status") == "ok" and (not args.identity or r.get("pass"))}
    bad = any(k not in ok for k in keys)
    summary = _summary(rows, config["mode"])
    write_json(run_dir / "summary.json", summary)
    print(f"run {args.run}: {json.dumps(summary)}", flush=True)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
