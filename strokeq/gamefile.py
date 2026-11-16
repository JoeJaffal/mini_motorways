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
KINDS = ("clean", "eps", "weak")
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

    meta must give seed, policy and kind (clean, eps or weak); the version, the outcome and the gate counters
    are added from tg."""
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
    """Load a game file; ValueError if its version is not in version.GAMEFILE_VERSIONS."""
    with np.load(path) as z:
        meta = json.loads(z["meta"].tobytes().decode("utf-8"))
        check_gamefile_version(meta, path)
        return GameFile(
            meta=meta,
            frame_step=z["frame_step"],
            decisions={s: z[f"decisions_{s}"] for s in SETTINGS},
            intended={s: z[f"intended_{s}"] for s in SETTINGS},
            perturbed={s: z[f"perturbed_{s}"] for s in SETTINGS},
            burst_id={s: z[f"burst_id_{s}"] for s in SETTINGS},
            accepted={s: z[f"accepted_{s}"] for s in SETTINGS},
            per_second={k[3:]: z[k] for k in z.files if k.startswith("ps_")},
            frames={k[2:]: z[k] for k in z.files if k.startswith("f_")},
            recording=z["recording"] if "recording" in z.files else None,
        )
