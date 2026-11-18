"""Game files: one recorded teacher game as a compressed .npz, holding its decisions under wait settings A and B.

The primitive steps of a TeacherGame become decisions per setting: each command is one decision (its action index
from actions.from_request), and each run of waits becomes the WAIT_k decisions interrupts.chunk_waits gives for
that setting, using the interrupt flags recorded after every step (ruling R5). A perturbed step (a PerturbingSession
sent a random move in place of the teacher's) is always its own 1-step decision, even when it or the teacher's move
is a wait, so it cuts the wait run it falls in: its action is the move sent and its intended action the teacher's
move (WAIT_1 for a wait). Under perturb_scheme per-decision-v1 (ruling R18) a perturbed teacher wait is always the
first step of its wait run, so the cut falls at the run's start. Every other decision's intended action is its action. Frames are stored only at the union
of the decision boundaries of A and B.

Keys of the .npz:

    f_<name>          the stored frames, frames.stack layout (frame i = unstack(..., i))
    frame_step        [m] int32: the primitive step each stored frame comes before
    decisions_<s>     [n, 4] int32 per setting: stored frame index, action index (the move sent), steps consumed,
                      Δtrips
    intended_<s>      [n] int32: the teacher's action index (BC targets use this, never the action sent)
    perturbed_<s>     [n] bool: the move sent is not the teacher's (then intended_<s> != the action)
    burst_id_<s>      [n] int32: the teacher decision (agent.decide call) the intended command belongs to, numbered
                      0, 1, ... in game order; -1 when the intended move is a wait
    accepted_<s>      [n] bool: the host accepted the command sent (always True for waits)
    ps_time, ps_trips [steps + 1]: per observation, row 0 the reset and row j + 1 after primitive step j
    ps_shop_ids       [k] int32, ps_overcrowded [steps + 1, k] float32 (NaN before the shop exists)
    meta              UTF-8 JSON: version, seed, policy, kind, trips, seconds, terminated, failed_shop, the gate and
                      its counters, and more; an eps game adds perturb_scheme and the PerturbingSession counters
    recording         UTF-8 JSON of the game's AiReplay recording (absent when it was not recorded)

Setting-B-only kinds (sq1-v5, Plan 2 decision D9): "dagger" (a student rollout labelled by the shadow or Markov
teacher) and "online" (an exploration game, no labeller), written by write_dagger_game from a rollout trace (the
DaggerGame of strokeq.rollout, read by attribute name; this module imports nothing from rollout, shadow or offtraj,
so the trainer's import closure is unchanged). Their keys are the B keys above with these meanings, plus:

    decisions_B       [n, 4] int32: stored frame index (= decision index), the STUDENT's move sent (its macro index),
                      primitive steps consumed, Δtrips
    intended_B        [n] int32: the label. A command label is the labeller's label at the decision's first step; a
                      wait label is WAIT_k from dagger_wait_targets (hindsight chunking along the student's steps,
                      D2); -1 for a label outside the action index and for every decision of kind online
    wait_censored_B   [n] bool: True only for a censored wait label (the student commanded before the labeller's
                      wait run ended: train on every legal WAIT_j with j >= k); False otherwise
    perturbed_B       [n] bool: the student's move != the label (False for kind online, which has no label)
    burst_id_B        [n] int32: the labeller's burst of a command label, numbered 0, 1, ... in game order; -1 else
    controller_B      [n] uint8: 1 for a labeller-controlled decision (beta), 0 for the student's
    explore_B         [n] uint8, behav_logp_B [n] float32: the exploring student's flags (kind online; zeros for
                      kind dagger)
    meta              adds round, model, model_sha256, labeller ("shadow-v1", "markov" or "none"), beta, exploration
                      (online), counters (the labeller's) and point_tool_frames; "settings" is ["B"]

read_game gives every file its settings (GameFile.settings: ("B", "A") for teacher files, ("B",) for dagger and
online); asking a file for a setting it does not hold raises ValueError.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple

import numpy as np

from strokeq.actions import GLOBALS, OFF_GLOBAL, encode, from_request
from strokeq.frames import Frame, stack, unstack
from strokeq.interrupts import WAIT_MENU, chunk_waits
from strokeq.teacher import TeacherGame
from strokeq.version import GAMEFILE_VERSIONS, STROKEQ_VERSION

SETTINGS = tuple(WAIT_MENU)
KINDS = ("clean", "eps", "weak")  # teacher kinds: write_game and generate.py
DAGGER_KINDS = ("dagger", "online")  # setting-B-only kinds: write_dagger_game
READ_KINDS = KINDS + DAGGER_KINDS  # what read_game accepts
DAGGER_SETTINGS = ("B",)
DAGGER_LABELLERS = ("shadow-v1", "markov", "none")
WAIT_1 = OFF_GLOBAL + GLOBALS.index("WAIT_1")


class Decision(NamedTuple):
    step: int  # the decision's first primitive step
    action: int  # the move sent
    steps: int  # primitive steps consumed
    dtrips: int
    burst: int  # raw burst id of the intended move (TeacherGame.bursts)
    accepted: bool
    intended: int  # the teacher's move
    perturbed: bool


def _json_bytes(obj) -> np.ndarray:
    return np.frombuffer(json.dumps(obj).encode("utf-8"), dtype=np.uint8)


def _action(request: dict | None) -> int:
    return WAIT_1 if request is None else encode(from_request(request))


def decisions(tg: TeacherGame, setting: str) -> list[Decision]:
    """Every decision of tg under wait setting setting, in game order."""
    trips = tg.per_second["trips"]
    n = len(tg.requests)
    out = []
    j = 0
    while j < n:
        sent, own = tg.requests[j], tg.intended[j]
        if sent is not None or own is not None:
            a, i = _action(sent), _action(own)
            out.append(Decision(j, a, 1, int(trips[j + 1] - trips[j]), tg.bursts[j], tg.accepted[j], i, a != i))
            j += 1
            continue
        end = j
        while end < n and tg.requests[end] is None and tg.intended[end] is None:
            end += 1
        for label, steps in chunk_waits(end - j, tg.interrupts[setting][j:end], setting):
            a = OFF_GLOBAL + GLOBALS.index(label)
            out.append(Decision(j, a, steps, int(trips[j + steps] - trips[j]), -1, True, a, False))
            j += steps
    return out


def write_game(path, tg: TeacherGame, meta: dict) -> int:
    """Write tg to path (atomically: path + ".tmp", then os.replace) and return the bytes written.

    meta must give seed, policy and kind (clean, eps or weak: KINDS; the dagger and online kinds are written by
    write_dagger_game); the version, the outcome and the gate counters are added from tg."""
    missing = {"seed", "policy", "kind"} - set(meta)
    if missing:
        raise ValueError(f"write_game: meta lacks {sorted(missing)}")
    if meta["kind"] not in KINDS:
        raise ValueError(f"write_game: kind {meta['kind']!r} is not one of {KINDS}")
    path = Path(path)
    per = {s: decisions(tg, s) for s in SETTINGS}
    steps = sorted({d.step for s in SETTINGS for d in per[s]})
    index = {j: i for i, j in enumerate(steps)}
    bursts = {b: i for i, b in enumerate(sorted({b for b in tg.bursts if b >= 0}))}

    arrays = {"f_" + k: v for k, v in stack([tg.frames[j] for j in steps]).items()}
    arrays["frame_step"] = np.asarray(steps, dtype=np.int32)
    for s in SETTINGS:
        arrays[f"decisions_{s}"] = np.asarray([(index[d.step], d.action, d.steps, d.dtrips) for d in per[s]],
                                              dtype=np.int32).reshape(-1, 4)
        arrays[f"intended_{s}"] = np.asarray([d.intended for d in per[s]], dtype=np.int32)
        arrays[f"perturbed_{s}"] = np.asarray([d.perturbed for d in per[s]], dtype=bool)
        arrays[f"burst_id_{s}"] = np.asarray([bursts.get(d.burst, -1) for d in per[s]], dtype=np.int32)
        arrays[f"accepted_{s}"] = np.asarray([d.accepted for d in per[s]], dtype=bool)
    for k, v in tg.per_second.items():
        arrays["ps_" + k] = v
    arrays["meta"] = _json_bytes({
        **meta, "version": STROKEQ_VERSION, "trips": int(tg.trips), "seconds": float(tg.seconds),
        "terminated": bool(tg.terminated), "failed_shop": tg.failed_shop, "steps": len(tg.requests),
        "gate": tg.gate, "skipped_noops": tg.skipped_noops, "forced_offers": tg.forced_offers,
        "reversed_draws": tg.reversed_draws, "mask_violations": tg.mask_violations,
        "simulator_version": tg.simulator_version, **(tg.perturb or {})})
    if tg.recording is not None:
        arrays["recording"] = _json_bytes(tg.recording)

    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "wb") as f:
        np.savez_compressed(f, **arrays)
    os.replace(tmp, path)
    return path.stat().st_size


# --- setting-B-only kinds: dagger and online (sq1-v5) -----------------------------------------------------------

def _wait_k(steps: int) -> int:
    """The largest wait in setting B's menu that is <= steps (interrupts.chunk_waits' first chunk of a run)."""
    return next(m for m in WAIT_MENU["B"] if m <= steps)


def dagger_wait_targets(step_label_is_wait, step_student_cmd, decision_steps) -> list[tuple[int, bool] | None]:
    """The hindsight wait target of each decision (decision D2), from per-primitive-step flags: step_label_is_wait[p]
    (the labeller's label at step p is a wait) and step_student_cmd[p] (the move sent at step p is a command), and
    decision_steps, the first primitive step of each decision.

    None for a decision whose label is a command. For a wait label at its first step p, the labeller's wait run is
    followed along the student's steps, across decision boundaries, while the student also waits:
      - the label turns into a command at step q while the student waited at every step p..q-1: a complete run of
        r = q - p steps, target (k, False) with k the largest menu value <= r (exactly {WAIT_k}, as in teacher files);
      - the student sends a command at step q while the label is still a wait: censored after m = q - p + 1 observed
        wait labels (the decision's own counted, so m >= 1), target (k, True) with k the largest menu value <= m
        (every legal WAIT_j with j >= k);
      - the game ends inside the run: complete, r = the steps left (as chunk_waits treats a teacher file's last run).
    """
    is_wait = np.asarray(step_label_is_wait, dtype=bool)
    cmd = np.asarray(step_student_cmd, dtype=bool)
    if is_wait.shape != cmd.shape:
        raise ValueError(f"dagger_wait_targets: {len(is_wait)} label flags, {len(cmd)} student flags")
    n = len(is_wait)
    out: list[tuple[int, bool] | None] = []
    for p in map(int, decision_steps):
        if not 0 <= p < n:
            raise ValueError(f"dagger_wait_targets: decision step {p} outside 0..{n - 1}")
        if not is_wait[p]:
            out.append(None)
            continue
        q = p
        target = None
        while q < n:
            if not is_wait[q]:
                target = (_wait_k(q - p), False)
                break
            if cmd[q]:
                target = (_wait_k(q - p + 1), True)
                break
            q += 1
        out.append(target if target is not None else (_wait_k(n - p), False))
    return out


def write_dagger_game(path, dg, meta: dict) -> int:
    """Write a rollout trace dg (rollout.DaggerGame, read by attribute name) as a setting-B-only game file of kind
    dagger or online (atomically, like write_game) and return the bytes written.

    meta must give seed, kind (DAGGER_KINDS), round, model, model_sha256, labeller (DAGGER_LABELLERS: "none" exactly
    for kind online) and beta, and for kind online also exploration (the exploring student's parameters); the
    version, settings, the outcome, counters and point_tool_frames are added from dg."""
    missing = {"seed", "kind", "round", "model", "model_sha256", "labeller", "beta"} - set(meta)
    if missing:
        raise ValueError(f"write_dagger_game: meta lacks {sorted(missing)}")
    kind = meta["kind"]
    if kind not in DAGGER_KINDS:
        raise ValueError(f"write_dagger_game: kind {kind!r} is not one of {DAGGER_KINDS} (teacher kinds: write_game)")
    if meta["labeller"] not in DAGGER_LABELLERS:
        raise ValueError(f"write_dagger_game: labeller {meta['labeller']!r} is not one of {DAGGER_LABELLERS}")
    if (kind == "online") != (meta["labeller"] == "none"):
        raise ValueError(f"write_dagger_game: kind {kind!r} with labeller {meta['labeller']!r} (online games have "
                         "no labeller, dagger games need one)")
    if kind == "online" and "exploration" not in meta:
        raise ValueError("write_dagger_game: an online game's meta needs exploration (the student's parameters)")
    path = Path(path)
    dec = np.asarray(dg.decisions, dtype=np.int64).reshape(-1, 4)
    n = len(dec)
    step_label = np.asarray(dg.step_label, dtype=np.int64)
    step_sent = np.asarray(dg.step_sent, dtype=np.int64)
    steps = len(step_sent)
    starts = np.concatenate([[0], np.cumsum(dec[:, 2])[:-1]]).astype(np.int64) if n else np.zeros(0, np.int64)
    if len(dg.frames) != n or int(dec[:, 2].sum()) != steps or len(step_label) != steps \
            or len(dg.ps_time) != steps + 1 or (n and not np.array_equal(dec[:, 0], np.arange(n))):
        raise ValueError(f"write_dagger_game: inconsistent trace ({n} decisions, {len(dg.frames)} frames, "
                         f"{int(dec[:, 2].sum())} decision steps, {steps} primitive steps, {len(dg.ps_time)} ps rows)")
    if n and not np.array_equal(np.asarray(dg.step_decision)[starts], np.arange(n)):
        raise ValueError("write_dagger_game: step_decision does not start each decision where its steps begin")

    if kind == "dagger":
        labels = step_label[starts]
        targets = dagger_wait_targets(step_label == WAIT_1, step_sent != WAIT_1, starts)
        intended = np.asarray([labels[d] if t is None else OFF_GLOBAL + GLOBALS.index(f"WAIT_{t[0]}")
                               for d, t in enumerate(targets)], dtype=np.int32)
        censored = np.asarray([t is not None and t[1] for t in targets], dtype=bool)
        perturbed = dec[:, 1] != intended
        command = (intended >= 0) & (intended < WAIT_1)
        raw = np.where(command, np.asarray(dg.burst, dtype=np.int64)[starts], -1)
        bursts = {b: i for i, b in enumerate(sorted({int(b) for b in raw if b >= 0}))}
        burst_id = np.asarray([bursts.get(int(b), -1) for b in raw], dtype=np.int32)
        explore = np.zeros(n, dtype=np.uint8)
        logp = np.zeros(n, dtype=np.float32)
    else:
        intended = np.full(n, -1, dtype=np.int32)
        censored = np.zeros(n, dtype=bool)
        perturbed = np.zeros(n, dtype=bool)
        burst_id = np.full(n, -1, dtype=np.int32)
        explore = np.asarray(dg.explore, dtype=np.uint8)
        logp = np.asarray(dg.behav_logp, dtype=np.float32)

    arrays = {"f_" + k: v for k, v in stack(list(dg.frames)).items()}
    arrays["frame_step"] = starts.astype(np.int32)
    arrays["decisions_B"] = dec.astype(np.int32)
    arrays["intended_B"] = intended
    arrays["wait_censored_B"] = censored
    arrays["perturbed_B"] = np.asarray(perturbed, dtype=bool)
    arrays["burst_id_B"] = burst_id
    arrays["accepted_B"] = np.asarray(dg.accepted, dtype=bool)
    arrays["controller_B"] = np.asarray(dg.controller, dtype=np.uint8)
    arrays["explore_B"] = explore
    arrays["behav_logp_B"] = logp
    for k in ("time", "trips", "shop_ids", "overcrowded"):
        arrays["ps_" + k] = np.asarray(getattr(dg, "ps_" + k))
    arrays["meta"] = _json_bytes({
        **meta, "version": STROKEQ_VERSION, "settings": list(DAGGER_SETTINGS), "trips": int(dg.trips),
        "seconds": float(dg.seconds), "terminated": bool(dg.terminated),
        "failed_shop": None if dg.failed_shop is None else int(dg.failed_shop), "steps": steps,
        "counters": dict(dg.counters), "point_tool_frames": int(dg.point_tool_frames)})
    if dg.recording is not None:
        arrays["recording"] = _json_bytes(dg.recording)

    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "wb") as f:
        np.savez_compressed(f, **arrays)
    os.replace(tmp, path)
    return path.stat().st_size


# --- reading ----------------------------------------------------------------------------------------------------

class PerSetting(dict):
    """A setting -> array dict whose missing setting raises ValueError (a dagger or online file holds B only)."""

    def __missing__(self, setting):
        raise ValueError(f"wait setting {setting!r}: this game file holds settings {tuple(self)} only "
                         f"(dagger and online files are setting B only)")


def file_settings(meta: dict) -> tuple[str, ...]:
    """The wait settings a game file holds, from its meta: ("B",) for the dagger and online kinds, else ("B", "A")."""
    return DAGGER_SETTINGS if meta.get("kind") in DAGGER_KINDS else SETTINGS


def check_kind(meta: dict, path) -> None:
    """ValueError unless a game file's kind is one read_game accepts (READ_KINDS)."""
    if meta.get("kind") not in READ_KINDS:
        raise ValueError(f"{path}: game file kind {meta.get('kind')!r} is not one of {READ_KINDS}")


@dataclass(eq=False)
class GameFile:
    meta: dict
    frame_step: np.ndarray
    decisions: dict[str, np.ndarray]
    intended: dict[str, np.ndarray]
    perturbed: dict[str, np.ndarray]
    burst_id: dict[str, np.ndarray]
    accepted: dict[str, np.ndarray]
    per_second: dict[str, np.ndarray]
    frames: dict[str, np.ndarray]  # frames.stack layout
    recording: np.ndarray | None  # UTF-8 JSON bytes
    settings: tuple[str, ...] = SETTINGS
    wait_censored: dict[str, np.ndarray] | None = None  # dagger files; all False for the other kinds
    controller: np.ndarray | None = None  # dagger and online files (setting B); None for teacher files
    explore: np.ndarray | None = None
    behav_logp: np.ndarray | None = None

    def frame(self, i: int) -> Frame:
        """Stored frame i (the frame index of decisions_<s>)."""
        return unstack(self.frames, int(i))

    def recording_json(self) -> str | None:
        return None if self.recording is None else self.recording.tobytes().decode("utf-8")


def check_gamefile_version(meta: dict, path) -> None:
    """ValueError unless a game file's meta version is one this code reads (version.GAMEFILE_VERSIONS: this
    STROKEQ_VERSION and older versions whose recorded data it left unchanged, ruling R35)."""
    if meta.get("version") not in GAMEFILE_VERSIONS:
        raise ValueError(f"{path}: game file version {meta.get('version')!r}, this code ({STROKEQ_VERSION!r}) reads "
                         f"{sorted(GAMEFILE_VERSIONS)}")


def read_game(path) -> GameFile:
    """Load a game file; ValueError if its version is not in version.GAMEFILE_VERSIONS or its kind not in
    READ_KINDS. The GameFile holds the file's settings only (file_settings); its per-setting dicts raise ValueError
    for any other setting."""
    with np.load(path) as z:
        meta = json.loads(z["meta"].tobytes().decode("utf-8"))
        check_gamefile_version(meta, path)
        check_kind(meta, path)
        settings = file_settings(meta)

        def per(key):
            return PerSetting({s: z[f"{key}_{s}"] for s in settings})

        b_only = meta["kind"] in DAGGER_KINDS
        return GameFile(
            meta=meta,
            frame_step=z["frame_step"],
            decisions=per("decisions"),
            intended=per("intended"),
            perturbed=per("perturbed"),
            burst_id=per("burst_id"),
            accepted=per("accepted"),
            per_second={k[3:]: z[k] for k in z.files if k.startswith("ps_")},
            frames={k[2:]: z[k] for k in z.files if k.startswith("f_")},
            recording=z["recording"] if "recording" in z.files else None,
            settings=settings,
            wait_censored=per("wait_censored") if b_only else PerSetting(
                {s: np.zeros(len(z[f"intended_{s}"]), dtype=bool) for s in settings}),
            controller=z["controller_B"] if b_only else None,
            explore=z["explore_B"] if b_only else None,
            behav_logp=z["behav_logp_B"] if b_only else None,
        )
