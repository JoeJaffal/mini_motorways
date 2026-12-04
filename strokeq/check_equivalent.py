"""Ruling R21 / R21a: a lockstep check of labels.equivalent_set against the real host.

    python -m strokeq.check_equivalent --games DIR --draws N [--near-min N] [--min-games N] [--max-step N]
                                       [--probe SEED:K ...] [--workers N] [--seed N] --out DIR [--plan-only]

For a teacher draw i in stored frame f, equivalent_set(f, i) claims that every j in the set has the same effect on
the network as i. R21a checks the claim: from the same pre-state, the host network right after j must equal the
network right after i, and the host must accept every j as a network change.

The host has no snapshot, so a pre-state is reached by reset(seed) and a replay of the game's AiReplay recording
(the gamefile's `recording`: exactly the requests the gated teacher sent, one per 20-tick step).

    trunk (one per game)  replays the recording step by step and feeds ShopDemandAverager and TripWindow every
                          observation, as RecordingSession did, so at each sampled decision the frame it packs must
                          equal the stored frame (frames_equal; else a replay divergence). There it keeps the raw
                          pre-observation's sha256 and network, sends i (the recorded request: the teacher's own
                          draw in a clean game) and keeps the network of the draw reply's observation (every host
                          reply carries one, so "right after i" is before any step), then steps on.
    pair (one per j)      a fresh reset and replay to the same step, with each run of waits sent as one step of
                          20*n ticks (TrafficWorld.Step(n) is a loop of single ticks), must reach a raw observation
                          whose sha256 equals the trunk's (else a replay divergence: stronger than frame equality);
                          then it sends j and keeps the draw reply's accepted flag, networkVersion and network.
                          A host never goes on after a j: hidden host state (retired links) is not observed.

Every replayed step is also checked against the recording (accepted, afterTrips, afterTime).

network_state reads these observation keys and nothing else: infrastructure, connections, pendingRemovals (the
grids: road / bridge / roundabout / light tiles, link bits, removals); buildings (by id: isHouse, cell, width,
height, drivewayDirection, entrance, entrances, entranceDirections: footprints, access cells and driveways);
roundabouts (center, ring, pendingRemoval, planned); signals (cell, pairs); motorways (id, number, start, end,
pendingRemoval); and the stock: inventory, roadTilesAvailable, constructionSpent. The pair hash reads the whole raw
observation, only to prove two hosts are in the same state (nothing from it reaches a model).

Sampling (deterministic in --seed): the game files of DIR, TRAIN seeds only, are visited in a seeded random order
and scanned (no host): for each setting-B decision whose intended action is an unperturbed draw, legal in its frame,
with |equivalent_set| >= 2, a candidate; it is "near" when any stroke cell or one of its 8 neighbours is water
(bridges are on water), a bridge tile or a roundabout cell (centre or ring). Games are taken until at least
min(--min-games, --draws) games with candidates are in, there are --draws candidates, and (with --near-min > 0)
--near-min near candidates. The base sample is --draws candidates taken round-robin over those games, each game's
candidates in a seeded random order. With --near-min > 0 (the R21a mode) every near candidate of those games is
added. --max-step keeps only decisions at or before that primitive step (tests and quick smokes).
The candidates and their pairs come from labels.equivalent_set as this code defines it (the version and git head are
stamped into plan.json), so a re-run after a labels change samples the sets that change made.

--probe SEED:K (repeatable; ruling R35) forces setting-B decision K of game SEED.npz in DIR into the sample, on top of
the base and near samples (never counted toward --draws or --near-min, and not limited by --max-step). A probe must
be an unperturbed draw, legal in its frame, with |equivalent_set| >= 2 (else no pair could test it): any other probe,
a seed outside TRAIN or a game not in DIR is refused (exit 2, --plan-only too). A probe already in the sample is
marked, not added twice. Probe checks and their pair rows carry probe: true; report.json lists each probe's result
(summary.probes) next to the probe totals, and probe pairs count in the verdict exactly like sampled pairs.

Outputs in --out: plan.json (the sampled checks and the projected replay calls), pairs.jsonl (one row per pair),
mismatches.jsonl (one row per failing pair: game seed, decision k, step, i and j decoded with their requests, the
host's accepted flag and networkVersion, and the network diff), report.json (summary, version, simulator, git head;
"warnings" lists post_step_differs > 0, pairs whose observation one step after j differs from the one after i,
which is not part of the verdict).
Exit codes: 0 pass (every sampled pair checked, 0 mismatches, every j accepted and changing the network, no
infrastructure failure); 3 R21 fail (a mismatch or a rejected / no-op j among the checked pairs: a definite failure,
whatever else went wrong); 4 infrastructure failure (a replay divergence, a host error, an unchecked pair, a
simulator version that differs from the games', too few games or near draws, or any unexpected exception: a
worker's makes its game or pair unchecked, one in this process still writes report.json); 2 refused arguments.
"""
from __future__ import annotations

import argparse
import functools
import hashlib
import json
import math
import multiprocessing
import os
import subprocess
import sys
import time
import traceback
from concurrent.futures import FIRST_COMPLETED, Future, ProcessPoolExecutor, wait
from pathlib import Path

import numpy as np

from evolved_rules.host import Host, HostError
from evolved_rules.power import keep_awake
from evolved_rules.state import DIRS
from strokeq.actions import N_DRAW, decode, to_request
from strokeq.frames import ShopDemandAverager, TripWindow, frames_equal, pack_frame
from strokeq.gamefile import check_gamefile_version, read_game
from strokeq.labels import _cells, _Walker, equivalent_set
from strokeq.mask import BRIDGE, NONE, _Map, legal_mask
from strokeq.seeds import TRAIN
from strokeq.version import STROKEQ_VERSION

SETTING = "B"
TICKS = 20
EXIT_PASS, EXIT_REFUSED, EXIT_R21_FAIL, EXIT_INFRA = 0, 2, 3, 4
MP_CONTEXT = multiprocessing.get_context("spawn")
MAX_WORKERS = 6  # the laptop's RAM budget (one TrafficHost per worker)

NETWORK_GRIDS = ("infrastructure", "connections", "pendingRemovals")
BUILDING_KEYS = ("isHouse", "cell", "width", "height", "drivewayDirection", "entrance", "entrances",
                 "entranceDirections")
ROUNDABOUT_KEYS = ("center", "ring", "pendingRemoval", "planned")
SIGNAL_KEYS = ("cell", "pairs")
MOTORWAY_KEYS = ("id", "number", "start", "end", "pendingRemoval")
STOCK_KEYS = ("inventory", "roadTilesAvailable", "constructionSpent")
W, H = 50, 30


# ----------------------------------------------------------------------------------------------- network state

def _pick(d: dict, keys) -> dict:
    return {k: d.get(k) for k in keys}


def network_state(obs: dict) -> dict:
    """Everything of one raw host observation that defines the road network, the driveways and the stock (the keys
    are listed in the module docstring), as plain JSON values; two states are equal when the dicts are equal."""
    return {
        **{k: list(obs[k]) for k in NETWORK_GRIDS},
        "buildings": {str(b["id"]): _pick(b, BUILDING_KEYS) for b in obs["buildings"]},
        "roundabouts": [_pick(r, ROUNDABOUT_KEYS) for r in obs.get("roundabouts") or []],
        "signals": [_pick(s, SIGNAL_KEYS) for s in obs.get("signals") or []],
        "motorways": [_pick(m, MOTORWAY_KEYS) for m in obs.get("motorways") or []],
        "stock": _pick(obs, STOCK_KEYS),
    }


def network_diff(a: dict, b: dict) -> dict:
    """Where network states a and b differ: per grid, [x, y, a, b] of each differing cell; per building id, the
    differing keys as [a, b]; any other differing part as [a, b]. Empty when a == b."""
    out = {}
    for k in NETWORK_GRIDS:
        cells = [[i % W, i // W, va, vb] for i, (va, vb) in enumerate(zip(a[k], b[k])) if va != vb]
        if cells or len(a[k]) != len(b[k]):
            out[k] = cells
    ba, bb = a["buildings"], b["buildings"]
    bdiff = {}
    for bid in sorted(set(ba) | set(bb), key=int):
        x, y = ba.get(bid), bb.get(bid)
        if x != y:
            bdiff[bid] = ({k: [x[k], y[k]] for k in BUILDING_KEYS if x[k] != y[k]} if x is not None and y is not None
                          else [x, y])
    if bdiff:
        out["buildings"] = bdiff
    for k in ("roundabouts", "signals", "motorways", "stock"):
        if a[k] != b[k]:
            out[k] = [a[k], b[k]]
    return out


def obs_hash(obs: dict) -> str:
    """sha256 of the whole raw observation (sorted keys): equal hashes mean the hosts are in the same observed
    state."""
    return hashlib.sha256(json.dumps(obs, sort_keys=True).encode("utf-8")).hexdigest()


def observed_effect(pre: dict, post: dict) -> tuple[set, set, set]:
    """(new links, new tiles, driveway turns) between two raw observations, in labels._Walker's form: links as
    sorted cell pairs whose bit appeared, tiles whose infrastructure went from None to a tile, (house cell,
    direction) of each house whose drivewayDirection changed."""
    c0, c1 = pre["connections"], post["connections"]
    links = set()
    for idx, (u, v) in enumerate(zip(c0, c1)):
        new = (v & ~u) & 255
        for d in range(8):
            if (new >> d) & 1:
                a = (idx % W, idx // W)
                b = (a[0] + DIRS[d][0], a[1] + DIRS[d][1])
                links.add((a, b) if a < b else (b, a))
    tiles = {(i % W, i // W) for i, (u, v) in enumerate(zip(pre["infrastructure"], post["infrastructure"]))
             if u == NONE and v != NONE}
    before = {b["id"]: b["drivewayDirection"] for b in pre["buildings"] if b["isHouse"]}
    turns = {((b["cell"]["x"], b["cell"]["y"]), b["drivewayDirection"]) for b in post["buildings"]
             if b["isHouse"] and b["id"] in before and before[b["id"]] != b["drivewayDirection"]}
    return links, tiles, turns


# ------------------------------------------------------------------------------------------------ the recording

def _request(action: dict) -> dict | None:
    """The host request of one AiReplay action; None for a wait."""
    c = action["command"]
    if c == "wait":
        return None
    if c == "draw":
        return {"command": "draw", "x": action["x"], "y": action["y"], "toX": action["toX"], "toY": action["toY"]}
    if c == "upgrade":
        return {"command": "upgrade", "choice": action["choice"]}
    if c == "build":
        return {"command": "build", "tool": action["tool"], "x": action["x"], "y": action["y"]}
    raise ValueError(f"recording action {c!r} is not replayable")


@functools.lru_cache(maxsize=4)
def load_recording(path: str) -> tuple[int, str | None, tuple[dict, ...]]:
    """(seed, simulator_version, actions) of a game file's recording, refusing versions outside GAMEFILE_VERSIONS."""
    with np.load(path) as z:
        meta = json.loads(z["meta"].tobytes().decode("utf-8"))
        check_gamefile_version(meta, path)
        if "recording" not in z.files:
            raise ValueError(f"{path}: the game file has no recording")
        rec = json.loads(z["recording"].tobytes().decode("utf-8"))
    if int(rec["seed"]) != int(meta["seed"]):
        raise ValueError(f"{path}: recording seed {rec['seed']} != meta seed {meta['seed']}")
    return int(meta["seed"]), meta.get("simulator_version"), tuple(rec["actions"])


class Divergence(Exception):
    """The replay left the recorded game (an infrastructure failure, not an R21 failure)."""


def _check_step(action: dict, obs: dict, where: int) -> None:
    if obs["tripsCompleted"] != action["afterTrips"] or float(obs["time"]) != float(action["afterTime"]):
        raise Divergence(f"after step {where}: trips {obs['tripsCompleted']} time {obs['time']}, recording "
                         f"{action['afterTrips']} {action['afterTime']}")


def _send(host: Host, request: dict, action: dict, where: int) -> None:
    reply = host.call(**request)
    if bool(reply["accepted"]) != bool(action["accepted"]):
        raise Divergence(f"step {where}: {request} accepted={reply['accepted']}, recording {action['accepted']}")


def replay_merged(host: Host, seed: int, actions, stop: int) -> tuple[dict, int]:
    """reset(seed) and replay actions[:stop], each run of waits as one step of 20*n ticks. Returns the last
    observation and the number of host calls. Divergence when a reply disagrees with the recording."""
    obs = host.reset(seed)["observation"]
    calls, t = 1, 0
    while t < stop:
        a = actions[t]
        if a["command"] == "wait":
            e = t
            while e < stop and actions[e]["command"] == "wait":
                e += 1
            obs = host.call(command="step", ticks=TICKS * (e - t))["observation"]
            calls += 1
            _check_step(actions[e - 1], obs, e - 1)
            t = e
            continue
        _send(host, _request(a), a, t)
        obs = host.call(command="step", ticks=TICKS)["observation"]
        calls += 2
        _check_step(a, obs, t)
        t += 1
    return obs, calls


def merged_calls(actions, stop: int) -> int:
    """The host calls replay_merged makes to reach step stop (for the cost projection)."""
    calls, t = 1, 0
    while t < stop:
        if actions[t]["command"] == "wait":
            while t < stop and actions[t]["command"] == "wait":
                t += 1
            calls += 1
        else:
            calls += 2
            t += 1
    return calls


# ------------------------------------------------------------------------------------------------- the scan

def near_hot(frame) -> np.ndarray:
    """[H, W] bool: water (bridges stand on water), bridge tiles and roundabout cells (centre and ring)."""
    m = _Map(frame)
    return m.water | (frame.infra == BRIDGE) | m.round_any


def is_near(hot: np.ndarray, i: int) -> bool:
    a = decode(i)
    return any(hot[max(0, y - 1):y + 2, max(0, x - 1):x + 2].any() for x, y in _cells(a.x, a.y, a.d, a.length))


def scan_game(path: str, max_step: int | None = None) -> dict:
    """The R21 candidates of one game file (no host): every setting-B decision whose intended action is an
    unperturbed draw, legal in its frame, with |equivalent_set| >= 2."""
    g = read_game(path)
    seed, _, actions = load_recording(path)
    dec, intended, perturbed = g.decisions[SETTING], g.intended[SETTING], g.perturbed[SETTING]
    out = {"path": path, "seed": seed, "draws": 0, "illegal": 0, "perturbed": 0, "singletons": 0,
           "roundabout_frames": int(np.count_nonzero(np.diff(g.frames["roundabouts_off"]))), "candidates": []}
    for k in range(len(dec)):
        i = int(intended[k])
        if i >= N_DRAW:
            continue
        f = int(dec[k, 0])
        s = int(g.frame_step[f])
        if max_step is not None and s > max_step:
            continue
        out["draws"] += 1
        if perturbed[k] or int(dec[k, 1]) != i:
            out["perturbed"] += 1
            continue
        frame = g.frame(f)
        legal = legal_mask(frame, SETTING)
        if not legal[i]:
            out["illegal"] += 1
            continue
        eq = equivalent_set(frame, i, legal)
        if len(eq) < 2:
            out["singletons"] += 1
            continue
        out["candidates"].append({"k": k, "f": f, "s": s, "i": i, "js": [int(j) for j in eq if j != i],
                                  "near": bool(is_near(near_hot(frame), i)), "calls": merged_calls(actions, s)})
    return out


def probe_check(path: str, k: int) -> dict:
    """The check of a --probe: decision k of the game file at path, in scan_game's candidate form plus path, seed and
    probe True. ValueError when it cannot be a check (see the module docstring)."""
    g = read_game(path)
    seed, _, actions = load_recording(path)
    dec, intended, perturbed = g.decisions[SETTING], g.intended[SETTING], g.perturbed[SETTING]
    where = f"--probe {seed}:{k}"
    if not 0 <= k < len(dec):
        raise ValueError(f"{where}: the game has decisions 0..{len(dec) - 1}")
    i = int(intended[k])
    if i >= N_DRAW:
        raise ValueError(f"{where}: the intended action {i} ({decode(i).kind}) is not a draw")
    if perturbed[k] or int(dec[k, 1]) != i:
        raise ValueError(f"{where}: the decision is perturbed")
    f = int(dec[k, 0])
    s = int(g.frame_step[f])
    frame = g.frame(f)
    legal = legal_mask(frame, SETTING)
    if not legal[i]:
        raise ValueError(f"{where}: the draw {i} is not legal in its frame")
    eq = equivalent_set(frame, i, legal)
    if len(eq) < 2:
        raise ValueError(f"{where}: equivalent_set of draw {i} holds only {i}, so there is no pair to check")
    return {"path": path, "seed": seed, "k": k, "f": f, "s": s, "i": i, "js": [int(j) for j in eq if j != i],
            "near": bool(is_near(near_hot(frame), i)), "calls": merged_calls(actions, s), "probe": True}


def add_probes(checks: list[dict], probes: list[dict]) -> list[dict]:
    """checks (select's) with every probe marked (when sampled already) or added, sorted as select sorts."""
    by_key = {(c["seed"], c["k"]): c for c in checks}
    for p in probes:
        if (p["seed"], p["k"]) in by_key:
            by_key[(p["seed"], p["k"])]["probe"] = True
        else:
            by_key[(p["seed"], p["k"])] = dict(p)
    return sorted(by_key.values(), key=lambda c: (c["seed"], c["s"]))


def select(scans, draws: int, near_min: int, min_games: int, seed: int) -> tuple[list[dict], dict]:
    """The sampled checks from scans (in visiting order; only the leading scans the rule needs are used) and
    selection stats. See the module docstring."""
    need_games = min(min_games, draws)
    used, n_cand, n_near = [], 0, 0
    for sc in scans:
        if len(used) >= need_games and n_cand >= draws and (near_min <= 0 or n_near >= near_min):
            break
        if not sc["candidates"]:
            continue
        used.append(sc)
        n_cand += len(sc["candidates"])
        n_near += sum(c["near"] for c in sc["candidates"])
    queues = []
    for sc in used:
        order = np.random.default_rng([seed, sc["seed"]]).permutation(len(sc["candidates"]))
        queues.append([(sc, sc["candidates"][o]) for o in order])
    chosen: dict[tuple[int, int], tuple[dict, dict]] = {}
    r = 0
    while len(chosen) < draws and any(r < len(q) for q in queues):
        for q in queues:
            if r < len(q) and len(chosen) < draws:
                sc, c = q[r]
                chosen[(sc["seed"], c["k"])] = (sc, c)
        r += 1
    base = len(chosen)
    if near_min > 0:
        for q in queues:
            for sc, c in q:
                if c["near"]:
                    chosen.setdefault((sc["seed"], c["k"]), (sc, c))
    checks = [{"path": sc["path"], "seed": sc["seed"], **c, "probe": False} for sc, c in chosen.values()]
    checks.sort(key=lambda c: (c["seed"], c["s"]))
    stats = {"games_scanned_used": len(used), "candidates_in_used_games": n_cand, "near_in_used_games": n_near,
             "base_sample": base, "need_games": need_games,
             "games_ok": len(used) >= need_games, "draws_ok": base >= draws,
             "near_ok": near_min <= 0 or sum(c["near"] for c in checks) >= near_min}
    return checks, stats


# ------------------------------------------------------------------------------------------- host-side work

def trunk(host: Host, path: str, checks: list[dict]) -> list[dict]:
    """Replay one game step by step and run the i side of each check (checks of this game, any order). One result
    per check, in step order: ok False with reason on a divergence (the checks after it get the same reason)."""
    checks = sorted(checks, key=lambda c: c["s"])
    seed, sim_version, actions = load_recording(path)
    g = read_game(path)
    results = []
    t0 = time.monotonic()
    averager, window = ShopDemandAverager(), TripWindow()

    def observed(o: dict) -> None:
        averager.observe(o)
        window.observe(o)

    try:
        obs = host.reset(seed)["observation"]
        if sim_version is not None and host.simulator_version != sim_version:
            raise Divergence(f"host simulator {host.simulator_version!r}, game recorded on {sim_version!r}")
        observed(obs)
        t = 0
        for c in checks:
            if t > c["s"]:
                raise Divergence(f"two sampled decisions at step {c['s']}")
            while t < c["s"]:
                a = actions[t]
                request = _request(a)
                if request is not None:
                    _send(host, request, a, t)
                obs = host.call(command="step", ticks=TICKS)["observation"]
                _check_step(a, obs, t)
                observed(obs)
                t += 1
            frame = pack_frame(obs, averager.averages(), window.count())
            if not frames_equal(frame, g.frame(c["f"])):
                raise Divergence(f"step {t}: the replayed frame differs from stored frame {c['f']}")
            a = actions[t]
            request = to_request(decode(c["i"]))
            if _request(a) != request:
                raise Divergence(f"step {t}: recording sent {_request(a)}, decision {c['k']} intends {request}")
            pre_net = network_state(obs)
            reply = host.call(**request)
            if bool(reply["accepted"]) != bool(a["accepted"]):
                raise Divergence(f"step {t}: i accepted={reply['accepted']}, recording {a['accepted']}")
            post = reply["observation"]
            net_i = network_state(post)
            ai = decode(c["i"])
            walk = _Walker(frame).effect(_cells(ai.x, ai.y, ai.d, ai.length))
            seen = observed_effect(obs, post)
            effect_ok = (set(walk[0]), set(walk[1]), set(walk[2])) == seen
            res = {"k": c["k"], "s": t, "ok": True, "pre_hash": obs_hash(obs), "pre_net": pre_net, "net_i": net_i,
                   "accepted_i": bool(reply["accepted"]), "nv_i": reply.get("networkVersion"),
                   "changed_i": net_i != pre_net, "effect_ok": effect_ok}
            if not effect_ok:
                res["effect_detail"] = {"walker": [sorted(map(list, x)) for x in walk],
                                        "host": [sorted(map(list, x)) for x in seen]}
            obs = host.call(command="step", ticks=TICKS)["observation"]
            _check_step(a, obs, t)
            observed(obs)
            res["post_hash"] = obs_hash(obs)
            t += 1
            results.append(res)
    except Divergence as e:
        done = {r["k"] for r in results}
        results += [{"k": c["k"], "s": c["s"], "ok": False, "reason": str(e)} for c in checks if c["k"] not in done]
    for r in results:
        r["seed"] = seed
    if results:
        results[-1]["trunk_wall_s"] = round(time.monotonic() - t0, 3)
        results[-1]["trunk_steps"] = max(r["s"] for r in results) + 1
    return results


def pair(host: Host, path: str, s: int, j: int, pre_hash: str) -> dict:
    """Reach step s by a fresh merged replay, prove the raw observation hashes to pre_hash, send draw j, step once.
    The result holds the j side of the check: accepted, networkVersion, the network right after j, whether it
    changed the network, and the post-step observation hash."""
    t0 = time.monotonic()
    seed, _, actions = load_recording(path)
    try:
        obs, calls = replay_merged(host, seed, actions, s)
    except Divergence as e:
        return {"ok": False, "reason": str(e), "wall_s": round(time.monotonic() - t0, 3)}
    if obs_hash(obs) != pre_hash:
        return {"ok": False, "reason": f"step {s}: the merged replay's raw observation differs from the trunk's",
                "wall_s": round(time.monotonic() - t0, 3)}
    pre_net = network_state(obs)
    reply = host.call(**to_request(decode(j)))
    net = network_state(reply["observation"])
    after = host.call(command="step", ticks=TICKS)["observation"]
    return {"ok": True, "accepted": bool(reply["accepted"]), "nv": reply.get("networkVersion"), "net": net,
            "changed": net != pre_net, "post_hash": obs_hash(after), "calls": calls + 2,
            "wall_s": round(time.monotonic() - t0, 3)}


def judge(check: dict, tr: dict, pr: dict, j: int) -> dict:
    """One pair's row: equal (network after j == after i), rejected_or_noop (j not accepted or no network change),
    and, when it fails, the network diff."""
    row = {"seed": check["seed"], "k": check["k"], "s": check["s"], "i": check["i"], "j": j, "near": check["near"],
           "probe": bool(check.get("probe")), "ok": pr["ok"], "wall_s": pr["wall_s"]}
    if not pr["ok"]:
        row["reason"] = pr["reason"]
        if pr.get("host_error"):  # counted as a host error in the report, not as a replay divergence
            row["host_error"] = True
        return row
    equal = pr["net"] == tr["net_i"]
    row.update(equal=equal, accepted=pr["accepted"], changed=pr["changed"],
               rejected_or_noop=not (pr["accepted"] and pr["changed"]), post_step_equal=pr["post_hash"] == tr["post_hash"],
               calls=pr["calls"])
    return row


def mismatch_detail(check: dict, tr: dict, pr: dict, row: dict) -> dict:
    ai, aj = decode(check["i"]), decode(row["j"])
    return {**{k: row[k] for k in ("seed", "k", "s", "near", "probe", "equal", "accepted", "changed",
                                   "rejected_or_noop")},
            "path": check["path"],
            "i": {"index": check["i"], "action": vars(ai), "request": to_request(ai), "accepted": tr["accepted_i"],
                  "networkVersion": tr["nv_i"], "changed": tr["changed_i"]},
            "j": {"index": row["j"], "action": vars(aj), "request": to_request(aj), "accepted": pr["accepted"],
                  "networkVersion": pr["nv"], "changed": pr["changed"]},
            "diff_i_vs_j": network_diff(tr["net_i"], pr["net"]),
            "diff_pre_vs_j": network_diff(tr["pre_net"], pr["net"]),
            "diff_pre_vs_i": network_diff(tr["pre_net"], tr["net_i"])}


# ---------------------------------------------------------------------------------------------- the workers

class _Worker:
    """One process's host (made on first use, restarted once after a HostError)."""

    def __init__(self):
        self.host: Host | None = None

    def _host(self) -> Host:
        if self.host is None:
            self.host = Host()
        return self.host

    def _run(self, fn, *args):
        for attempt in (0, 1):
            try:
                return fn(self._host(), *args)
            except HostError as e:
                self.close()
                if attempt:
                    return {"host_error": str(e)[:2000]}
        raise AssertionError("unreachable")

    def scan(self, path: str, max_step: int | None) -> dict:
        return scan_game(path, max_step)

    def trunk(self, path: str, checks: list[dict]) -> list[dict] | dict:
        return self._run(trunk, path, checks)

    def pair(self, path: str, s: int, j: int, pre_hash: str) -> dict:
        r = self._run(pair, path, s, j, pre_hash)
        if "host_error" in r:
            return {"ok": False, "reason": "host error: " + r["host_error"], "wall_s": 0.0, "host_error": True}
        return r

    def close(self) -> None:
        if self.host is not None:
            self.host.close()
            self.host = None


_WORKER: _Worker | None = None


def _init_worker() -> None:
    global _WORKER
    _WORKER = _Worker()


def _call(method: str, *args):
    return getattr(_WORKER, method)(*args)


class _InProcess:
    """The executor of --workers 1: runs each task at once, in this process."""

    def __init__(self):
        self.worker = _Worker()

    def submit(self, _fn, method: str, *args) -> Future:
        f: Future = Future()
        try:
            f.set_result(getattr(self.worker, method)(*args))
        except BaseException as e:  # noqa: BLE001 - handed to the caller through the future
            f.set_exception(e)
        return f

    def shutdown(self, wait: bool = True, cancel_futures: bool = False) -> None:
        self.worker.close()


# -------------------------------------------------------------------------------------------------- the CLI

def _git_head() -> str:
    try:
        out = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, timeout=10)
        return out.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def _game_files(games: Path) -> list[Path]:
    """The .npz files of games, refusing any whose name is not a TRAIN seed."""
    files = sorted(games.glob("*.npz"))
    bad = [f.name for f in files if not f.stem.isdigit() or int(f.stem) not in TRAIN]
    if bad:
        raise ValueError(f"{games}: files outside the TRAIN seeds {TRAIN.start}-{TRAIN.stop - 1}: {bad[:5]}")
    return files


def _probe_arg(text: str) -> tuple[int, int]:
    seed, sep, k = text.partition(":")
    if not sep or not seed.strip().isdigit() or not k.strip().isdigit():
        raise argparse.ArgumentTypeError(f"--probe takes SEED:K (two non-negative integers), not {text!r}")
    return int(seed), int(k)


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m strokeq.check_equivalent", description=__doc__.split("\n\n")[0])
    p.add_argument("--games", type=Path, required=True, help="folder of game files (TRAIN seeds only)")
    p.add_argument("--draws", type=int, required=True, help="base sample of draws with |equivalent_set| >= 2")
    p.add_argument("--near-min", type=int, default=0,
                   help="R21a mode when > 0: add every near draw of the sampled games, taking games until this many")
    p.add_argument("--min-games", type=int, default=30, help="games to spread over (capped at --draws)")
    p.add_argument("--max-step", type=int, default=None, help="only decisions at or before this primitive step")
    p.add_argument("--probe", type=_probe_arg, action="append", default=[], metavar="SEED:K",
                   help="force setting-B decision K of game SEED into the sample (repeatable; not limited by "
                        "--max-step)")
    p.add_argument("--workers", type=int, default=MAX_WORKERS)
    p.add_argument("--seed", type=int, default=0, help="sampling seed")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--plan-only", action="store_true", help="sample and project the replay cost; no host")
    return p


def _log(msg: str) -> None:
    print(time.strftime("%H:%M:%S ") + msg, flush=True)


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if not 1 <= args.workers <= MAX_WORKERS:
        print(f"refused: --workers must be 1..{MAX_WORKERS}", file=sys.stderr)
        return EXIT_REFUSED
    if args.draws < 1 or args.near_min < 0 or args.min_games < 1:
        print("refused: --draws and --min-games must be >= 1, --near-min >= 0", file=sys.stderr)
        return EXIT_REFUSED
    try:
        files = _game_files(args.games)
    except ValueError as e:
        print(f"refused: {e}", file=sys.stderr)
        return EXIT_REFUSED
    if not files:
        print(f"refused: no game files in {args.games}", file=sys.stderr)
        return EXIT_REFUSED
    try:
        probes = _probes(args.probe, files)
    except ValueError as e:
        print(f"refused: {e}", file=sys.stderr)
        return EXIT_REFUSED
    args.out.mkdir(parents=True, exist_ok=True)
    start = time.monotonic()
    order = [files[o] for o in np.random.default_rng(args.seed).permutation(len(files))]

    if args.workers == 1:
        executor = _InProcess()
    else:
        os.environ["PYTHONHASHSEED"] = "0"
        executor = ProcessPoolExecutor(max_workers=args.workers, mp_context=MP_CONTEXT, initializer=_init_worker)
    try:
        with keep_awake():
            return _run(args, order, executor, start, probes)
    except Exception:  # noqa: BLE001 - any unexpected failure still leaves a report and reads as infrastructure
        return _crash_report(args, start, traceback.format_exc())
    finally:
        executor.shutdown(wait=True, cancel_futures=True)


def _probes(wanted: list[tuple[int, int]], files: list[Path]) -> list[dict]:
    """The checks of the --probe decisions (deduplicated, in the order given); ValueError for a probe that cannot be
    one (a seed outside TRAIN, a game not in --games, or see probe_check)."""
    by_seed = {int(f.stem): f for f in files}
    out = []
    for seed, k in dict.fromkeys(wanted):
        if seed not in TRAIN:
            raise ValueError(f"--probe {seed}:{k}: seed {seed} is not a TRAIN seed")
        if seed not in by_seed:
            raise ValueError(f"--probe {seed}:{k}: no {seed}.npz in --games")
        out.append(probe_check(str(by_seed[seed]), k))
    return out


def _crash_report(args, start, tb: str) -> int:
    """report.json for a run that an unexpected exception stopped (exit EXIT_INFRA): never a pass."""
    report = {"summary": None, "verdict": "infrastructure failure", "exit_code": EXIT_INFRA,
              "error": tb[-4000:], "version": STROKEQ_VERSION, "git_head": _git_head(),
              "wall_s": round(time.monotonic() - start, 1),
              "args": {k: (str(v) if isinstance(v, Path) else v) for k, v in vars(args).items()}}
    (args.out / "report.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    _log(f"infrastructure failure (unexpected exception): {tb.strip().splitlines()[-1]}")
    return EXIT_INFRA


def _scan_in_order(args, order, executor) -> list[dict]:
    """Scan games in visiting order, in parallel batches, until select's rule is met (or the folder is done)."""
    scans: list[dict] = []
    batch = max(1, args.workers) * 2
    need_games = min(args.min_games, args.draws)
    for b in range(0, len(order), batch):
        futures = [executor.submit(_call, "scan", str(p), args.max_step) for p in order[b:b + batch]]
        scans += [f.result() for f in futures]
        with_c = [s for s in scans if s["candidates"]]
        n_cand = sum(len(s["candidates"]) for s in with_c)
        n_near = sum(c["near"] for s in with_c for c in s["candidates"])
        if len(with_c) >= need_games and n_cand >= args.draws and (args.near_min <= 0 or n_near >= args.near_min):
            break
    return scans


def _run(args, order, executor, start, probes=()) -> int:
    scans = _scan_in_order(args, order, executor)
    checks, stats = select(scans, args.draws, args.near_min, args.min_games, args.seed)
    checks = add_probes(checks, list(probes))
    used = sorted({c["seed"] for c in checks})
    n_pairs = sum(len(c["js"]) for c in checks)
    trunk_calls = {}
    for c in checks:
        trunk_calls[c["seed"]] = max(trunk_calls.get(c["seed"], 0), c["s"] + 1)
    sizes = [len(c["js"]) + 1 for c in checks]
    plan = {"args": {k: (str(v) if isinstance(v, Path) else v) for k, v in vars(args).items()},
            "version": STROKEQ_VERSION, "git_head": _git_head(),
            "selection": stats, "games": used, "n_draws": len(checks), "n_near": sum(c["near"] for c in checks),
            "n_probes": sum(c["probe"] for c in checks),
            "probes": [{k: c[k] for k in ("seed", "k", "s", "i", "near")} | {"n_j": len(c["js"])}
                       for c in checks if c["probe"]],
            "n_pairs": n_pairs, "set_size_hist": np.bincount(sizes).tolist() if sizes else [],
            "projected_pair_calls": int(sum(c["calls"] * len(c["js"]) for c in checks)),
            "projected_trunk_steps": int(sum(trunk_calls.values())),
            "scan_counts": {k: int(sum(s[k] for s in scans if s["seed"] in used))
                            for k in ("draws", "illegal", "perturbed", "singletons", "roundabout_frames")},
            "checks": [{k: c[k] for k in ("seed", "k", "s", "i", "near", "probe", "calls")} | {"n_j": len(c["js"])}
                       for c in checks]}
    (args.out / "plan.json").write_text(json.dumps(plan, indent=1), encoding="utf-8")
    _log(f"plan: {len(checks)} draws ({plan['n_near']} near, {plan['n_probes']} probes) over {len(used)} games, "
         f"{n_pairs} pairs, "
         f"projected {plan['projected_pair_calls']} pair calls + {plan['projected_trunk_steps']} trunk steps; "
         f"selection {stats}")
    if args.plan_only:
        return EXIT_PASS

    # Trunks: one per game.
    by_game: dict[int, list[dict]] = {}
    for c in checks:
        by_game.setdefault(c["seed"], []).append(c)
    trunks: dict[tuple[int, int], dict] = {}
    infra: list[str] = []
    futures = {executor.submit(_call, "trunk", cs[0]["path"], cs): seed for seed, cs in by_game.items()}
    trunk_walls = []
    for f in _as_done(futures):
        try:
            res = f.result()
        except Exception as e:  # noqa: BLE001 - a worker's unexpected exception: that game's checks are infra
            res = {"host_error": f"worker exception {e!r}"}
        if isinstance(res, dict):  # host error twice, or a worker exception
            infra.append(f"trunk {futures[f]}: host error {res['host_error'][:300]}")
            for c in by_game[futures[f]]:
                trunks[(c["seed"], c["k"])] = {"ok": False, "reason": "host error"}
            continue
        for r in res:
            trunks[(r["seed"], r["k"])] = r
            if "trunk_wall_s" in r:
                trunk_walls.append((r["trunk_wall_s"], r["trunk_steps"]))
        _log(f"trunk {futures[f]}: {sum(r['ok'] for r in res)}/{len(res)} checks reached")

    # Pairs: one per (check, j), longest replays first.
    tasks = []
    for c in checks:
        tr = trunks[(c["seed"], c["k"])]
        if not tr["ok"]:
            continue
        tasks += [(c, j) for j in c["js"]]
    tasks.sort(key=lambda t: -t[0]["calls"])
    futures = {executor.submit(_call, "pair", c["path"], c["s"], j, trunks[(c["seed"], c["k"])]["pre_hash"]): (c, j)
               for c, j in tasks}
    rows = []
    n_mis = 0
    total = len(futures)
    with open(args.out / "pairs.jsonl", "w", encoding="utf-8") as pairs_f, \
            open(args.out / "mismatches.jsonl", "w", encoding="utf-8") as mis_f:
        for n, f in enumerate(_as_done(futures), 1):
            c, j = futures.pop(f)  # the future holds the pair's network dict: let both go once judged
            tr = trunks[(c["seed"], c["k"])]
            try:
                pr = f.result()
            except Exception as e:  # noqa: BLE001 - a worker's unexpected exception: an unchecked pair (infra)
                pr = {"ok": False, "reason": f"worker exception {e!r}", "wall_s": 0.0, "host_error": True}
            del f
            row = judge(c, tr, pr, j)
            rows.append(row)
            pairs_f.write(json.dumps(row) + "\n")
            if row["ok"] and (not row["equal"] or row["rejected_or_noop"]):
                n_mis += 1
                mis_f.write(json.dumps(mismatch_detail(c, tr, pr, row)) + "\n")
                mis_f.flush()
            pr.pop("net", None)
            if n % 50 == 0 or n == total:
                pairs_f.flush()
                _log(f"pairs {n}/{total}, failing so far {n_mis}")

    return _report(args, checks, plan, trunks, rows, infra, trunk_walls, start)


def _as_done(futures: dict):
    pending = set(futures)
    while pending:
        done, pending = wait(pending, return_when=FIRST_COMPLETED)
        yield from done


def _probe_summary(checks, trunks, rows) -> dict:
    """The probe totals and one entry per probe: its pairs (checked, failing), whether the trunk reached it, and the
    walker-vs-host effect of i. Probe pairs are also in every verdict count; this only reports them apart."""
    probes = []
    for c in checks:
        if not c["probe"]:
            continue
        tr = trunks.get((c["seed"], c["k"]), {"ok": False})
        mine = [r for r in rows if r["seed"] == c["seed"] and r["k"] == c["k"] and r["ok"]]
        probes.append({"seed": c["seed"], "k": c["k"], "s": c["s"], "i": c["i"], "near": c["near"],
                       "n_pairs": len(c["js"]), "pairs_checked": len(mine),
                       "failing_pairs": sum((not r["equal"]) or r["rejected_or_noop"] for r in mine),
                       "reached": bool(tr["ok"]), "effect_ok_i": tr.get("effect_ok")})
    return {"probe_draws": len(probes), "probe_pairs": sum(p["n_pairs"] for p in probes),
            "probe_pairs_checked": sum(p["pairs_checked"] for p in probes),
            "probe_failing_pairs": sum(p["failing_pairs"] for p in probes), "probes": probes}


def _report(args, checks, plan, trunks, rows, infra, trunk_walls, start) -> int:
    ok_rows = [r for r in rows if r["ok"]]
    trunk_div = [t for t in trunks.values() if not t["ok"]]
    pair_div = [r for r in rows if not r["ok"] and not r.get("host_error")]
    host_err = [r for r in rows if r.get("host_error")]
    unchecked = plan["n_pairs"] - len(ok_rows)
    mismatches = sum(not r["equal"] for r in ok_rows)
    rejected = sum(r["rejected_or_noop"] for r in ok_rows)
    walls = np.asarray([r["wall_s"] for r in ok_rows]) if ok_rows else np.zeros(0)
    calls = np.asarray([r["calls"] for r in ok_rows]) if ok_rows else np.zeros(0)
    good_trunks = [t for t in trunks.values() if t["ok"]]
    sim = load_recording(checks[0]["path"])[1] if checks else None
    summary = {
        "n_games": len(plan["games"]), "n_draws": plan["n_draws"], "n_near": plan["n_near"],
        "n_pairs": plan["n_pairs"], "pairs_checked": len(ok_rows),
        "mismatches": mismatches, "rejected_or_noop_j": rejected,
        "rejected_not_accepted": sum(not r["accepted"] for r in ok_rows),
        "noop_no_network_change": sum(not r["changed"] for r in ok_rows),
        "accepted_false_but_changed": sum((not r["accepted"]) and r["changed"] for r in ok_rows),
        "failing_pairs": sum((not r["equal"]) or r["rejected_or_noop"] for r in ok_rows),
        "failing_draws": len({(r["seed"], r["k"]) for r in ok_rows if (not r["equal"]) or r["rejected_or_noop"]}),
        "near_failing_pairs": sum(r["near"] and ((not r["equal"]) or r["rejected_or_noop"]) for r in ok_rows),
        "replay_divergences": len(trunk_div) + len(pair_div),
        "trunk_divergences": len(trunk_div), "pair_divergences": len(pair_div),
        "host_errors": len(host_err) + len(infra), "unchecked_pairs": unchecked,
        "i_rejected_or_noop": sum(not (t["accepted_i"] and t["changed_i"]) for t in good_trunks),
        "post_step_differs": sum(not r["post_step_equal"] for r in ok_rows),
        "walker_effect_vs_host_mismatch_i": sum(not t["effect_ok"] for t in good_trunks),
        "selection_ok": plan["selection"]["games_ok"] and plan["selection"]["draws_ok"] and plan["selection"]["near_ok"],
        "wall_s": round(time.monotonic() - start, 1),
        "pair_wall_s": {"mean": float(walls.mean()) if len(walls) else None,
                        "median": float(np.median(walls)) if len(walls) else None,
                        "max": float(walls.max()) if len(walls) else None, "sum": float(walls.sum())},
        "pair_s_per_call": float(walls.sum() / calls.sum()) if len(calls) and calls.sum() else None,
        "trunk_wall_s_sum": round(sum(w for w, _ in trunk_walls), 1),
        "trunk_s_per_step": (sum(w for w, _ in trunk_walls) / sum(s for _, s in trunk_walls)) if trunk_walls else None,
        **_probe_summary(checks, trunks, rows),
    }
    infra_fail = (summary["replay_divergences"] or summary["host_errors"] or unchecked
                  or not summary["selection_ok"])
    r21_fail = mismatches or rejected
    code = EXIT_R21_FAIL if r21_fail else EXIT_INFRA if infra_fail else EXIT_PASS
    warnings = []
    if summary["post_step_differs"]:  # equal networks right after i and j, yet the next step's observations differ
        examples = [{k: r[k] for k in ("seed", "k", "s", "i", "j")} for r in ok_rows if not r["post_step_equal"]]
        warnings.append({"warning": "post_step_differs", "count": summary["post_step_differs"],
                         "note": "the observation one step after j differs from the one after i although the "
                                 "check is on the network right after them (not part of the verdict)",
                         "examples": examples[:10]})
        _log(f"warning: post_step_differs = {summary['post_step_differs']}")
    report = {"summary": summary, "verdict": {EXIT_PASS: "pass", EXIT_R21_FAIL: "R21 fail",
                                              EXIT_INFRA: "infrastructure failure"}[code], "exit_code": code,
              "version": STROKEQ_VERSION, "simulator": sim, "git_head": _git_head(),
              "args": plan["args"], "selection": plan["selection"], "scan_counts": plan["scan_counts"],
              "set_size_hist": plan["set_size_hist"],
              "divergences": [t.get("reason") for t in trunk_div][:20] + [r["reason"] for r in pair_div][:20],
              "infra_notes": infra[:20], "warnings": warnings,
              "walker_effect_examples": [{"seed": t["seed"], "k": t["k"], **t["effect_detail"]}
                                         for t in good_trunks if not t["effect_ok"]][:10]}
    (args.out / "report.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    _log(f"{report['verdict']}: {json.dumps(summary)}")
    return code


if __name__ == "__main__":
    sys.exit(main())
