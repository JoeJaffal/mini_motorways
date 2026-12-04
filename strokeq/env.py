"""StrokeEnv: one game as macro steps over the flat action index, on an evolved_rules GameSession.

Every command (draw, point tool, upgrade) is one decision and one 20-tick step; a rejected command still costs
its step and is counted by the session. WAIT_k runs up to k primitive waits and stops early when
interrupts.interrupted fires for the env's wait setting, or when the game ends. The session's recorder logs every
primitive step, so recording() is a verifiable AiReplay recording.

PrevAction (ruling R4) is the last-action context the encoder sees; prev_after is the one update rule, shared
with the training dataset.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from evolved_rules.host import Host
from evolved_rules.session import GameSession
from evolved_rules.state import CityState
from strokeq.actions import Action, decode, to_request
from strokeq.frames import Frame, ShopDemandAverager, TripWindow, pack_frame
from strokeq.interrupts import WAIT_MENU, interrupted
from strokeq.mask import legal_mask
from strokeq.version import STROKEQ_VERSION

_TOOL = {"draw": "draw", "light": "point", "round": "point", "remove": "point", "upgrade": "upgrade", "wait": "wait"}


@dataclass(frozen=True)
class PrevAction:
    """The last decision: end cell of the last draw (None before any), its tool ("none", "draw", "point",
    "upgrade" or "wait") and whether it was a command rather than a wait."""
    end_cell: tuple[int, int] | None
    tool: str
    in_burst: bool


PREV0 = PrevAction(None, "none", False)


def prev_after(prev: PrevAction, action: Action) -> PrevAction:
    """prev updated by action: the end cell moves only on draws; light, round and remove are the point tool."""
    end = action.end_cell() if action.kind == "draw" else prev.end_cell
    return PrevAction(end, _TOOL[action.kind], action.kind != "wait")


# eq=False: Frame and CityState hold numpy arrays.
@dataclass(frozen=True, eq=False)
class Obs:
    frame: Frame
    state: CityState
    prev: PrevAction


class StrokeEnv:
    def __init__(self, host: Host, seed: int, setting: str = "B", cap_s: float = 3600.0, record: bool = True):
        if setting not in WAIT_MENU:
            raise ValueError(f"wait setting {setting!r} is not one of {tuple(WAIT_MENU)}")
        self.setting = setting
        self.session = GameSession(host, seed, cap_s, record)
        self._averager = ShopDemandAverager()
        self._trip_window = TripWindow()
        self._obs: Obs | None = None

    def reset(self) -> Obs:
        state = self.session.reset()
        self._averager, self._trip_window = ShopDemandAverager(), TripWindow()
        self._observe()
        self._obs = Obs(self._frame(), state, PREV0)
        return self._obs

    def mask(self) -> np.ndarray:
        """legal_mask of the current frame in the env's wait setting."""
        return legal_mask(self._current().frame, self.setting)

    def step(self, i: int) -> tuple[Obs, float, bool, dict]:
        """Take decision i (a flat action index). Returns (obs, Δtrips, done, info); info has steps (primitive steps
        consumed), accepted (False only for a command the host rejected) and interrupted (a wait's last step fired
        an interrupt)."""
        cur = self._current()
        if self.session.done:
            raise RuntimeError("StrokeEnv: the game is over; call reset() for a new one")
        action = decode(i)
        if action.kind == "wait" and action.wait_k not in WAIT_MENU[self.setting]:
            raise ValueError(f"StrokeEnv: WAIT_{action.wait_k} is not in setting {self.setting}'s wait menu")
        if action.kind == "wait":
            accepted, steps, fired = True, 0, False
            while steps < action.wait_k and not fired and not self.session.done:
                before = self.session.state
                state = self.session.wait()
                self._observe()
                steps += 1
                fired = interrupted(before, state, self.setting)
        else:
            accepted, state = self.session.command(to_request(action))
            self._observe()
            steps, fired = 1, False
        self._obs = Obs(self._frame(), state, prev_after(cur.prev, action))
        reward = float(state.trips - cur.state.trips)
        return self._obs, reward, self.session.done, {"steps": steps, "accepted": accepted, "interrupted": fired}

    def recording(self) -> dict:
        """The session's AiReplay recording so far (GameSession's Recorder), for evolved_rules.verify."""
        if self.session.recorder is None:
            raise RuntimeError("StrokeEnv: recording is off (record=False)")
        self._current()  # raises before reset(): there is no final observation yet
        return self.session.recorder.recording(self.session.raw, f"strokeq {STROKEQ_VERSION}")

    def _current(self) -> Obs:
        if self._obs is None:
            raise RuntimeError("StrokeEnv: call reset() first")
        return self._obs

    def _observe(self) -> None:
        """Feed the session's latest observation to the demand averager and the trip window."""
        self._averager.observe(self.session.raw)
        self._trip_window.observe(self.session.raw)

    def _frame(self) -> Frame:
        """The frame of the session's latest observation (_observe has seen every primitive step)."""
        return pack_frame(self.session.raw, self._averager.averages(), self._trip_window.count())
