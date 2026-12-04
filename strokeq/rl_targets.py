"""The pilot's RL targets (Plan 2 Task 13; the pilot design R49), per decision of a game file's setting.

Times are game-seconds from ps_time: decision k starts at primitive step p_k = frame_step[decisions[k, 0]] at time
t_k = ps_time[p_k] and ends at p_k + steps_k (the next decision's start; the last ends at the game's end T =
ps_time[-1]). One primitive step is 1.0 s (the game's last step may be shorter). gamma is per game-second.

    decision_rewards  r_k = sum over the decision's primitive steps j of gamma^(ps_time[j] - t_k) * dtrips_j (a step's
                      trips are discounted from the step's start, so the first step is undiscounted) plus the shaping
                      F_k = gamma^(t_{k+1} - t_k) * phi(s_{k+1}) - phi(s_k), with s the per-second row at the
                      decision's start and end.
    phi               -c * sum over the shops present (NaN = absent) of softplus((overcrowdedFor - 20) / 5), c = 0.5;
                      fixed (nothing tuned) and frozen at death: the last row's value is used as it is, never zeroed.
    nstep_targets     the time-based n-step window of decision k ends at the first decision m > k with
                      t_m - t_k >= 30 s, or at m = k + 32, whichever comes first: ret = sum_{i=k}^{m-1}
                      gamma^(t_i - t_k) * r_i, disc = gamma^(t_m - t_k), next_idx = m, done False. A window that
                      reaches the game's end ends there: after a death (meta terminated) next_idx -1, done True, disc
                      gamma^(T - t_k), every reward to the end in ret. The 3,600 s cap is truncation (terminated
                      False): no window is done, and since no frame is stored after the last decision, a window that
                      would reach the end bootstraps from the last decision n - 1 (next_idx n - 1, ret over k..n-2);
                      the last decision itself has no target (valid False, next_idx -1, ret its own reward, disc 0).
                      valid is True everywhere else.
    realised_return   G_k = sum_{i>=k} gamma^(t_i - t_k) * r_i exactly to the game's end (phi frozen at death; no
                      bootstrap after a truncation either).

With 1.0 s steps a window of 32 decisions spans at least 32 s, so the 32-decision bound only binds when steps are
shorter than 1 s; the 30-s bound ends every window of a real game.
"""
from __future__ import annotations

import numpy as np

RL_TARGETS_VERSION = "rl1"
GAMMA = 0.99
SHAPING_C = 0.5
NSTEP_SECONDS = 30.0
NSTEP_MAX = 32
CROWD_CENTER, CROWD_SCALE = 20.0, 5.0


def _phi_rows(overcrowded, c: float = SHAPING_C) -> np.ndarray:
    """phi of every per-second row of overcrowded [rows, shops] (NaN = shop absent)."""
    oc = np.asarray(overcrowded, dtype=np.float64)
    x = np.where(np.isnan(oc), -np.inf, (oc - CROWD_CENTER) / CROWD_SCALE)  # softplus(-inf) = 0: an absent shop
    return -float(c) * np.logaddexp(0.0, x).sum(axis=-1)


def phi(overcrowded_row: np.ndarray, c: float = SHAPING_C) -> float:
    """The shaping potential of one per-second row of overcrowdedFor values (NaN = shop absent)."""
    return float(_phi_rows(np.asarray(overcrowded_row, dtype=np.float64)[None], c)[0])


def _trace(gf, setting: str):
    """(decisions, start step, end step, ps_time) of gf's setting, checked to tile the game's primitive steps."""
    dec = np.asarray(gf.decisions[setting], dtype=np.int64).reshape(-1, 4)
    time = np.asarray(gf.per_second["time"], dtype=np.float64)
    start = np.asarray(gf.frame_step, dtype=np.int64)[dec[:, 0]]
    end = start + dec[:, 2]
    if not len(dec) or start[0] != 0 or end[-1] != len(time) - 1 or not np.array_equal(start[1:], end[:-1]):
        raise ValueError(f"rl_targets: the {len(dec)} decisions of setting {setting} do not tile the game's "
                         f"{len(time) - 1} primitive steps")
    return dec, start, end, time


def decision_rewards(gf, setting: str = "B", *, gamma: float = GAMMA, c: float = SHAPING_C) -> np.ndarray:
    """r_k per decision [n] (float64): the decision's discounted trips plus the shaping F_k (see the module doc)."""
    dec, start, end, time = _trace(gf, setting)
    n = len(dec)
    trips = np.asarray(gf.per_second["trips"], dtype=np.float64)
    owner = np.repeat(np.arange(n), dec[:, 2])
    weight = np.power(gamma, time[:-1] - time[start][owner])
    r = np.bincount(owner, weights=weight * np.diff(trips), minlength=n)
    if c != 0.0:
        pot = _phi_rows(gf.per_second["overcrowded"], c)
        r = r + np.power(gamma, time[end] - time[start]) * pot[end] - pot[start]
    return r


def nstep_targets(gf, setting: str = "B", *, gamma: float = GAMMA, c: float = SHAPING_C,
                  seconds: float = NSTEP_SECONDS, max_decisions: int = NSTEP_MAX) -> dict:
    """The time-based n-step targets per decision: next_idx [n] int64, ret [n], disc [n] (float64), done [n] and
    valid [n] (bool); see the module doc."""
    dec, start, _, time = _trace(gf, setting)
    n = len(dec)
    r = decision_rewards(gf, setting, gamma=gamma, c=c)
    t = time[start]
    t_ext = np.r_[t, time[-1]]  # index n: the game's end
    terminated = bool(gf.meta["terminated"])
    next_idx = np.full(n, -1, dtype=np.int64)
    ret = np.zeros(n)
    disc = np.zeros(n)
    done = np.zeros(n, dtype=bool)
    valid = np.ones(n, dtype=bool)
    for k in range(n):
        m = min(int(np.searchsorted(t_ext, t[k] + seconds, side="left")), n)
        while m > k + 1 and t_ext[m - 1] - t[k] >= seconds:  # exact on the differences, not on t_k + seconds
            m -= 1
        while m < n and t_ext[m] - t[k] < seconds:
            m += 1
        m = min(max(m, k + 1), k + max_decisions, n)
        if m == n and not terminated:  # truncation: bootstrap from the last stored decision
            if k == n - 1:
                valid[k] = False
                ret[k] = r[k]
                continue
            m = n - 1
        ret[k] = float(np.sum(np.power(gamma, t[k:m] - t[k]) * r[k:m]))
        disc[k] = gamma ** (t_ext[m] - t[k])
        if m == n:
            done[k] = True
        else:
            next_idx[k] = m
    return {"next_idx": next_idx, "ret": ret, "disc": disc, "done": done, "valid": valid}


def realised_return(gf, setting: str = "B", *, gamma: float = GAMMA, c: float = SHAPING_C) -> np.ndarray:
    """G_k per decision [n]: the discounted return exactly to the game's end (phi frozen at death)."""
    dec, start, _, time = _trace(gf, setting)
    r = decision_rewards(gf, setting, gamma=gamma, c=c)
    t_ext = np.r_[time[start], time[-1]]
    step = np.power(gamma, np.diff(t_ext))
    g = np.zeros(len(dec))
    acc = 0.0
    for k in range(len(dec) - 1, -1, -1):
        acc = r[k] + step[k] * acc if k < len(dec) - 1 else r[k]
        g[k] = acc
    return g
