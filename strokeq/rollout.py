"""File-free student rollouts with a pluggable labeller, and the per-game watchdog every game-playing CLI uses.

rollout_game plays one game in its own stepping loop with StrokeEnv's macro-step semantics (a command is one
decision and one 20-tick step; WAIT_k runs up to k primitive waits and stops early when interrupts.interrupted
fires for the student's wait setting, or when the game ends). The real game is a RecordingSession(gate=False), so
every primitive step's frame, request, accepted flag and per-second row are recorded exactly as in teacher files.
The labeller is advanced on every primitive step, inside WAIT_k too:

    "shadow"  shadow.ShadowTeacher: the frozen gated cma-1 loop in a helper thread against the student's game
    "markov"  teacher.teacher_label of the current state (stateless)
    None      no labels (step_label -1)

With probability beta per decision (rng default_rng([seed, *rng_key])) the decision is labeller-controlled: one
primitive step executing the label, or what override(ctx) returns instead when it returns a move. No file is
written; env.py is not used (its loop is replicated here so the labeller can see every primitive step).

watched_pool runs fn(job, heartbeat) in worker processes and kills a worker whose game makes no primitive-step
progress for stall_s (120 s) or runs past cap_s (1,800 s), yielding a failed row for it (Global Constraints,
per-game watchdog).
"""
from __future__ import annotations

import multiprocessing
import os
import threading
import time
import traceback
from collections import deque
from dataclasses import dataclass, field
from multiprocessing.connection import wait as wait_connections
from types import SimpleNamespace
from typing import Callable, Iterable, Iterator

import numpy as np

from strokeq import play
from strokeq.actions import GLOBALS, OFF_GLOBAL, decode, encode, from_request, to_request
from strokeq.env import PREV0, Obs, PrevAction, prev_after
from strokeq.frames import Frame
from strokeq.interrupts import WAIT_MENU, interrupted
from strokeq.mask import legal_mask
from strokeq.teacher import RecordingSession, teacher_label
from strokeq.version import STROKEQ_VERSION

WAIT_1 = OFF_GLOBAL + GLOBALS.index("WAIT_1")
LABELLERS = ("shadow", "markov", None)
STALL_S = 120.0
CAP_S = 1800.0


def move_index(request: dict | None) -> int:
    """The flat index of a primitive move (WAIT_1 for a wait), -1 for a command outside the action index."""
    if request is None:
        return WAIT_1
    try:
        return encode(from_request(request))
    except ValueError:
        return -1


def primitive_request(i: int) -> dict | None:
    """The request of flat index i as one primitive step: any WAIT_k is one wait (None)."""
    return to_request(decode(i))


def fold_prev(prev: PrevAction, request: dict | None) -> PrevAction:
    """prev_after for one executed primitive move (a wait counts as WAIT_1); a command outside the action index
    leaves prev unchanged."""
    i = move_index(request)
    return prev if i < 0 else prev_after(prev, decode(i))


class PlayStudent:
    """The deployed greedy policy (strokeq.play.Student's masked argmax, imported, not copied), with its wait
    setting."""

    def __init__(self, model, setting: str = "B", flood: bool = True):
        if setting not in WAIT_MENU:
            raise ValueError(f"wait setting {setting!r} is not one of {tuple(WAIT_MENU)}")
        self.model = model
        self.setting = setting
        self.flood = bool(flood)
        self._student = play.Student(model, self.flood)

    @classmethod
    def load(cls, model_path, allow_legacy: bool = False) -> "PlayStudent":
        """The student of a train_bc model folder, CPU, with its config's setting and flood (play.model_settings)."""
        from strokeq.model import load_model
        settings = play.model_settings(model_path, allow_legacy)
        model = load_model(model_path, allow_legacy=allow_legacy)
        return cls(model, settings["setting"], settings["flood"])

    def act(self, obs, mask: np.ndarray) -> int:
        return self._student.act(obs, mask)


@dataclass(eq=False)
class DaggerGame:
    """One rollout's trace (read by gamefile.write_dagger_game by attribute name).

    Decision d starts at primitive step step_decision.index(d) and is stored as frames[d]; decisions[d] = (frame
    index d, move sent (the student's macro index, or the primitive move of a labeller-controlled decision), primitive
    steps consumed, Δtrips). Per primitive step p: step_label (the labeller's flat label, -1 with no labeller or for
    a label outside the action index), step_sent (the primitive move sent, WAIT_1 for waits), step_decision and burst
    (the labeller's decision counter, -1 when the label is a wait). ps_* have steps + 1 rows, row 0 the reset."""
    frames: list[Frame]
    decisions: np.ndarray
    controller: np.ndarray
    accepted: np.ndarray
    explore: np.ndarray
    behav_logp: np.ndarray
    step_label: np.ndarray
    step_sent: np.ndarray
    step_decision: np.ndarray
    burst: np.ndarray
    ps_time: np.ndarray
    ps_trips: np.ndarray
    ps_shop_ids: np.ndarray
    ps_overcrowded: np.ndarray
    trips: int
    seconds: float
    terminated: bool
    failed_shop: int | None
    counters: dict = field(default_factory=dict)
    point_tool_frames: int = 0
    recording: dict | None = None


class _NoLabeller:
    name = None

    def __init__(self, *_):
        self.wall_s = 0.0

    def start(self, session) -> None:
        pass

    def label(self) -> tuple[int, dict | None, int]:
        return -1, None, -1

    def after_step(self, sent, accepted) -> None:
        pass

    def counters(self) -> dict:
        return {}

    def close(self) -> None:
        pass


class _MarkovLabeller(_NoLabeller):
    """teacher_label of the current state at every primitive step; consecutive command labels share a burst, as
    MarkovTeacher's commands do."""
    name = "markov"

    def __init__(self, policy):
        super().__init__()
        self.policy = policy
        self.label_violations = 0
        self._burst = -1
        self._open = False
        self._session = None

    def start(self, session) -> None:
        self._session = session

    def label(self) -> tuple[int, dict | None, int]:
        s = self._session
        t0 = time.perf_counter()
        i = teacher_label(s.state, s.memory, self.policy, s.frame, masks=s.masks)
        self.wall_s += time.perf_counter() - t0
        if i == WAIT_1:
            self._open = False
            return i, None, -1
        if not s.masks.get("legal")[i]:
            self.label_violations += 1
        if not self._open:
            self._burst += 1
            self._open = True
        return i, to_request(decode(i)), self._burst

    def counters(self) -> dict:
        return {"label_violations": self.label_violations}


class _ShadowLabeller(_NoLabeller):
    name = "shadow"

    def __init__(self, policy):
        super().__init__()
        from strokeq.shadow import ShadowTeacher
        self.shadow = ShadowTeacher(policy)

    def start(self, session) -> None:
        self.shadow.start(session)

    def label(self) -> tuple[int, dict | None, int]:
        t0 = time.perf_counter()
        i = self.shadow.label()
        self.wall_s += time.perf_counter() - t0
        return i, self.shadow.label_request(), self.shadow.burst()

    def after_step(self, sent, accepted) -> None:
        self.shadow.after_step(sent, accepted)

    def counters(self) -> dict:
        return {**self.shadow.counters(), "thread_leaked": self.shadow.alive}

    def close(self) -> None:
        self.shadow.close()


def _labeller(name, policy):
    if name not in LABELLERS:
        raise ValueError(f"labeller {name!r} is not one of {LABELLERS}")
    if name is None:
        return _NoLabeller()
    if policy is None:
        raise ValueError(f"labeller {name!r} needs the teacher policy (policy=...)")
    return _MarkovLabeller(policy) if name == "markov" else _ShadowLabeller(policy)


def rollout_game(host, seed: int, student, labeller: str | None, *, policy=None, beta: float = 0.0,
                 cap_s: float = 3600.0, rng_key=(11,), override=None, heartbeat=None) -> tuple[dict, dict, DaggerGame]:
    """One student game with a labeller advanced on every primitive step. Returns (row, recording, game): row holds
    the game's summary fields (trips, seconds, decisions, steps, commands, rejected, terminated, kinds, label
    agreement, deviations, the labeller's counters, point_tool_frames, label_wall_s), recording its AiReplay
    recording (also game.recording).

    student: act(obs, mask) -> flat index, with obs an env.Obs (frame, state, prev) and mask legal_mask in the
    student's setting (attribute setting, default "B"); optional last_info() -> {"explore", "logp"} and
    observe_label(label), called with the current primitive label before each act.
    override(ctx) -> int | None is called at every labeller-controlled primitive step; ctx has label, frame, mask,
    prev (PrevAction over the executed primitive moves), prev_was_wait (the labeller's previous request was a
    wait), state and step; a non-None return is executed (one primitive step) instead of the label.
    heartbeat(step), if given, is called after every primitive step."""
    if not 0.0 <= beta <= 1.0:
        raise ValueError(f"beta {beta} is not in [0, 1]")
    if labeller is None and beta != 0.0:
        raise ValueError("beta > 0 needs a labeller")
    setting = getattr(student, "setting", "B") if student is not None else "B"
    if setting not in WAIT_MENU:
        raise ValueError(f"wait setting {setting!r} is not one of {tuple(WAIT_MENU)}")
    lab = _labeller(labeller, policy)
    rng = np.random.default_rng([seed, *rng_key])
    session = RecordingSession(host, seed, cap_s=cap_s, record=True, gate=False)
    session.reset()

    frames: list[Frame] = []
    dec_rows: list[tuple[int, int, int, int]] = []
    controller, accepted_d, explore, logp = [], [], [], []
    step_label, step_sent, step_decision, bursts = [], [], [], []
    kinds: dict[str, int] = {}
    agree = {"cmd": [0, 0], "wait": [0, 0]}  # student-controlled steps: [label followed, steps] by label kind
    deviations = 0
    point_tool_frames = 0
    prev = PREV0
    prev_was_wait = False
    start = time.monotonic()

    def get_label():
        if session.done:
            raise RuntimeError("rollout_game: label asked after the game ended")
        return lab.label()

    def primitive(request: dict | None, label: tuple[int, dict | None, int], d: int, student_step: bool) -> bool:
        nonlocal prev, prev_was_wait, deviations
        if request is None:
            session.wait()
            acc = True
        else:
            acc, _ = session.command(request)
        lab.after_step(request, acc)
        sent = move_index(request)
        step_label.append(label[0])
        step_sent.append(sent)
        step_decision.append(d)
        bursts.append(label[2] if label[0] != WAIT_1 else -1)
        if lab.name is not None:
            followed = sent == label[0] and (sent >= 0 or request == label[1])
            deviations += not followed
            if student_step:
                kind = "wait" if label[0] == WAIT_1 else "cmd"
                agree[kind][0] += followed
                agree[kind][1] += 1
            prev_was_wait = label[0] == WAIT_1
        prev = fold_prev(prev, request)
        if heartbeat is not None:
            heartbeat(len(step_sent))
        return acc

    lab.start(session)
    try:
        while not session.done:
            d = len(dec_rows)
            frame, state0 = session.frame, session.state
            frames.append(frame)
            point_tool_frames += bool(len(frame.signals) or len(frame.roundabouts))
            first = len(step_sent)
            label = get_label()
            if lab.name is not None and beta > 0.0 and rng.random() < beta:
                move = label[0]
                request = label[1]
                if override is not None:
                    ctx = SimpleNamespace(label=label[0], frame=frame, mask=session.masks.get("legal"),
                                          prev=prev, prev_was_wait=prev_was_wait, state=state0, step=first)
                    o = override(ctx)
                    if o is not None:
                        move, request = int(o), primitive_request(int(o))
                acc = primitive(request, label, d, False)
                sent = move_index(request)
                controller.append(1)
                explore.append(0)
                logp.append(0.0)
                kind = decode(sent).kind if sent >= 0 else "draw"
                dec_rows.append((d, sent, 1, int(session.state.trips - state0.trips)))
                accepted_d.append(acc)
            else:
                mask = session.masks.get("legal") if setting == "B" else legal_mask(frame, setting)
                if hasattr(student, "observe_label"):
                    student.observe_label(label[0])
                i = int(student.act(Obs(frame, state0, prev), mask))
                info = student.last_info() if hasattr(student, "last_info") else {}
                action = decode(i)
                kind = action.kind
                if action.kind == "wait":
                    if action.wait_k not in WAIT_MENU[setting]:
                        raise ValueError(f"WAIT_{action.wait_k} is not in setting {setting}'s wait menu")
                    n, fired = 0, False
                    while n < action.wait_k and not fired and not session.done:
                        if n > 0:
                            label = get_label()
                        before = session.state
                        primitive(None, label, d, True)
                        n += 1
                        fired = interrupted(before, session.state, setting)
                    acc = True
                else:
                    acc = primitive(to_request(action), label, d, True)
                    n = 1
                controller.append(0)
                explore.append(int(info.get("explore", 0)))
                logp.append(float(info.get("logp", 0.0)))
                dec_rows.append((d, i, n, int(session.state.trips - state0.trips)))
                accepted_d.append(acc)
            kinds[kind] = kinds.get(kind, 0) + 1
    finally:
        lab.close()

    state = session.state
    failed_shop = None
    if session.terminated and state.shops():
        failed_shop = max(state.shops(), key=lambda s: (s.overcrowded_for, -s.id)).id
    ps = session.per_second()
    recording = session.recorder.recording(session.raw, f"strokeq {STROKEQ_VERSION}")
    counters = lab.counters()
    game = DaggerGame(
        frames=frames,
        decisions=np.asarray(dec_rows, dtype=np.int64).reshape(-1, 4),
        controller=np.asarray(controller, dtype=np.uint8),
        accepted=np.asarray(accepted_d, dtype=bool),
        explore=np.asarray(explore, dtype=np.uint8),
        behav_logp=np.asarray(logp, dtype=np.float32),
        step_label=np.asarray(step_label, dtype=np.int64),
        step_sent=np.asarray(step_sent, dtype=np.int64),
        step_decision=np.asarray(step_decision, dtype=np.int64),
        burst=np.asarray(bursts, dtype=np.int64),
        ps_time=ps["time"], ps_trips=ps["trips"], ps_shop_ids=ps["shop_ids"], ps_overcrowded=ps["overcrowded"],
        trips=int(state.trips), seconds=float(state.time), terminated=bool(session.terminated),
        failed_shop=failed_shop, counters=counters, point_tool_frames=point_tool_frames, recording=recording)
    commands = int(np.sum(game.step_sent != WAIT_1))
    row = {"trips": game.trips, "seconds": game.seconds, "terminated": game.terminated,
           "decisions": len(dec_rows), "steps": len(step_sent), "commands": commands,
           "rejected": int(session.rejected), "kinds": dict(sorted(kinds.items())),
           "labeller": lab.name, "beta": beta, "deviations": deviations,
           "agree_cmd": agree["cmd"][0] / agree["cmd"][1] if agree["cmd"][1] else None,
           "agree_wait": agree["wait"][0] / agree["wait"][1] if agree["wait"][1] else None,
           "point_tool_frames": point_tool_frames, "label_wall_s": round(lab.wall_s, 3),
           "game_wall_s": round(time.monotonic() - start, 3), **counters}
    return row, recording, game


# --- per-game watchdog --------------------------------------------------------------------------------------------

_MP = multiprocessing.get_context("spawn")


def _exit_with_parent() -> None:
    parent = multiprocessing.parent_process()
    if parent is not None:
        parent.join()
        os._exit(1)


def _pool_worker(fn, slot: int, conn, beats) -> None:
    """A watched worker: announces itself, then runs fn(job, heartbeat) for each job it receives until None."""
    threading.Thread(target=_exit_with_parent, daemon=True).start()

    def heartbeat(step=None) -> None:
        beats[slot] = time.time()

    conn.send(("ready", None))
    while True:
        try:
            msg = conn.recv()
        except (EOFError, OSError):
            return
        if msg is None:
            return
        idx, job = msg
        heartbeat()
        try:
            result = fn(job, heartbeat)
        except Exception:  # noqa: BLE001 - reported as a failed row
            result = {"status": "failed", "error": traceback.format_exc()[-2000:]}
        conn.send((idx, result))


def watched_pool(fn: Callable, jobs: Iterable, workers: int, *, stall_s: float = STALL_S, cap_s: float = CAP_S,
                 poll_s: float = 0.5) -> Iterator[tuple[object, dict]]:
    """Run fn(job, heartbeat) for every job in up to workers spawned processes; yield (job, result) as each ends.

    Each heartbeat(step) call updates the worker's shared timestamp. A worker with no heartbeat for stall_s, or
    whose job has run for cap_s, is killed and replaced, and its job yields {"status": "stall" | "timeout",
    "wall_s": ...}; a worker that dies on its own yields {"status": "failed", "error": ...}. fn must be picklable
    (module level); it keeps any per-process cache (host, model, policy) itself. The caller writes the failed row and
    does the one retry. Every worker process is gone when the generator ends or is closed."""
    if workers < 1:
        raise ValueError("watched_pool: workers must be at least 1")
    jobs = list(jobs)
    pending = deque(range(len(jobs)))
    n = min(workers, len(jobs))
    beats = _MP.Array("d", max(n, 1), lock=False)
    slots: list[dict | None] = [None] * n
    boot_failures = [0] * n

    def spawn(k: int) -> None:
        if boot_failures[k] >= 3:
            raise RuntimeError(f"watched_pool: worker {k} died before it was ready three times in a row")
        parent_conn, child_conn = _MP.Pipe(duplex=True)
        proc = _MP.Process(target=_pool_worker, args=(fn, k, child_conn, beats), daemon=True)
        proc.start()
        child_conn.close()
        slots[k] = {"proc": proc, "conn": parent_conn, "ready": False, "job": None, "start": 0.0}

    def kill(k: int) -> None:
        slot = slots[k]
        if slot is None:
            return
        proc = slot["proc"]
        if proc.is_alive():
            proc.kill()
        proc.join(10)
        slot["conn"].close()
        slots[k] = None

    def assign(k: int) -> None:
        slot = slots[k]
        if slot is not None and slot["ready"] and slot["job"] is None and pending:
            idx = pending.popleft()
            slot["job"], slot["start"] = idx, time.time()
            beats[k] = slot["start"]
            slot["conn"].send((idx, jobs[idx]))

    try:
        for k in range(n):
            spawn(k)
        while pending or any(s is not None and s["job"] is not None for s in slots):
            for k in range(n):
                if slots[k] is None and pending:
                    spawn(k)
                assign(k)
            conns = {s["conn"]: k for k, s in enumerate(slots) if s is not None}
            for conn in wait_connections(list(conns), timeout=poll_s):
                k = conns[conn]
                slot = slots[k]
                try:
                    tag, result = conn.recv()
                except (EOFError, OSError):
                    continue  # a dead worker: handled below
                if tag == "ready":
                    slot["ready"] = True
                    boot_failures[k] = 0
                    assign(k)
                elif tag == slot["job"]:
                    slot["job"] = None
                    yield jobs[tag], result
                    assign(k)
            now = time.time()
            for k in range(n):
                slot = slots[k]
                if slot is None:
                    continue
                busy = slot["job"] is not None
                status = None
                if not slot["proc"].is_alive():
                    status = "failed"
                elif busy and now - beats[k] > stall_s:
                    status = "stall"
                elif busy and now - slot["start"] > cap_s:
                    status = "timeout"
                if status is None:
                    continue
                idx, started, code = slot["job"], slot["start"], slot["proc"].exitcode
                boot_failures[k] += not slot["ready"]
                kill(k)
                if idx is not None:
                    result = {"status": status, "wall_s": round(now - started, 1)}
                    if status == "failed":
                        result["error"] = f"worker process died (exit code {code})"
                    yield jobs[idx], result
    finally:
        for k in range(n):
            slot = slots[k]
            if slot is not None:
                try:
                    slot["conn"].send(None)
                except (OSError, ValueError):
                    pass
        deadline = time.time() + 5
        for k in range(n):
            slot = slots[k]
            if slot is not None:
                slot["proc"].join(max(0.0, deadline - time.time()))
                kill(k)
