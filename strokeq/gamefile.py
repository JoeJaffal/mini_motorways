"""Game files: one recorded teacher game as a compressed .npz, holding its decisions under wait settings A and B.

The primitive steps of a TeacherGame become decisions per setting: each command is one decision (its action index
from actions.from_request), and each run of waits becomes the WAIT_k decisions interrupts.chunk_waits gives for
that setting, using the interrupt flags recorded after every step (ruling R5). Frames are stored only at the union
of the decision boundaries of A and B.

Keys of the .npz:

    f_<name>          the stored frames, frames.stack layout (frame i = unstack(..., i))
    frame_step        [m] int32: the primitive step each stored frame comes before
    decisions_<s>     [n, 4] int32 per setting: stored frame index, action index, steps consumed, Δtrips
    burst_id_<s>      [n] int32: the teacher decision (agent.decide call) that sent the command, numbered 0, 1, ...
                      in game order; -1 for waits
    accepted_<s>      [n] bool: the host accepted the command (always True for waits)
    ps_time, ps_trips [steps + 1]: per observation, row 0 the reset and row j + 1 after primitive step j
    ps_shop_ids       [k] int32, ps_overcrowded [steps + 1, k] float32 (NaN before the shop exists)
    meta              UTF-8 JSON: version, seed, policy, kind, trips, seconds, terminated, failed_shop, the gate and
                      its counters, and more
    recording         UTF-8 JSON of the game's AiReplay recording (absent when it was not recorded)
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from strokeq.actions import GLOBALS, OFF_GLOBAL, encode, from_request
from strokeq.frames import Frame, stack, unstack
from strokeq.interrupts import WAIT_MENU, chunk_waits
from strokeq.teacher import TeacherGame
from strokeq.version import STROKEQ_VERSION

SETTINGS = tuple(WAIT_MENU)
KINDS = ("clean", "eps", "weak")


def _json_bytes(obj) -> np.ndarray:
    return np.frombuffer(json.dumps(obj).encode("utf-8"), dtype=np.uint8)


def decisions(tg: TeacherGame, setting: str) -> list[tuple[int, int, int, int, int, bool]]:
    """(first primitive step, action index, steps consumed, Δtrips, raw burst id, accepted) of every decision."""
    trips = tg.per_second["trips"]
    n = len(tg.requests)
    out = []
    j = 0
    while j < n:
        if tg.requests[j] is not None:
            a = encode(from_request(tg.requests[j]))
            out.append((j, a, 1, int(trips[j + 1] - trips[j]), tg.bursts[j], tg.accepted[j]))
            j += 1
            continue
        end = j
        while end < n and tg.requests[end] is None:
            end += 1
        for label, steps in chunk_waits(end - j, tg.interrupts[setting][j:end], setting):
            out.append((j, OFF_GLOBAL + GLOBALS.index(label), steps, int(trips[j + steps] - trips[j]), -1, True))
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
    steps = sorted({d[0] for s in SETTINGS for d in per[s]})
    index = {j: i for i, j in enumerate(steps)}
    bursts = {b: i for i, b in enumerate(sorted({b for b in tg.bursts if b >= 0}))}

    arrays = {"f_" + k: v for k, v in stack([tg.frames[j] for j in steps]).items()}
    arrays["frame_step"] = np.asarray(steps, dtype=np.int32)
    for s in SETTINGS:
        arrays[f"decisions_{s}"] = np.asarray([(index[j], a, k, dt) for j, a, k, dt, _, _ in per[s]],
                                              dtype=np.int32).reshape(-1, 4)
        arrays[f"burst_id_{s}"] = np.asarray([bursts.get(b, -1) for *_, b, _ in per[s]], dtype=np.int32)
        arrays[f"accepted_{s}"] = np.asarray([acc for *_, acc in per[s]], dtype=bool)
    for k, v in tg.per_second.items():
        arrays["ps_" + k] = v
    arrays["meta"] = _json_bytes({
        **meta, "version": STROKEQ_VERSION, "trips": int(tg.trips), "seconds": float(tg.seconds),
        "terminated": bool(tg.terminated), "failed_shop": tg.failed_shop, "steps": len(tg.requests),
        "gate": tg.gate, "skipped_noops": tg.skipped_noops, "forced_offers": tg.forced_offers,
        "reversed_draws": tg.reversed_draws, "mask_violations": tg.mask_violations, "simulator_version": tg.simulator_version})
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


def read_game(path) -> GameFile:
    """Load a game file; ValueError if it was written by another STROKEQ_VERSION."""
    with np.load(path) as z:
        meta = json.loads(z["meta"].tobytes().decode("utf-8"))
        if meta.get("version") != STROKEQ_VERSION:
            raise ValueError(f"{path}: game file version {meta.get('version')!r}, this code is {STROKEQ_VERSION!r}")
        return GameFile(
            meta=meta,
            frame_step=z["frame_step"],
            decisions={s: z[f"decisions_{s}"] for s in SETTINGS},
            burst_id={s: z[f"burst_id_{s}"] for s in SETTINGS},
            accepted={s: z[f"accepted_{s}"] for s in SETTINGS},
            per_second={k[3:]: z[k] for k in z.files if k.startswith("ps_")},
            frames={k[2:]: z[k] for k in z.files if k.startswith("f_")},
            recording=z["recording"] if "recording" in z.files else None,
        )
