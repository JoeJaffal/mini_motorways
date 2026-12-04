"""Sidecar mask cache (rulings R23, R26a, R35 part 6): the draw block of mask.legal_mask for every stored frame of a
game file, built offline from the existing .npz files, so training workers skip the ~6 ms draw-mask computation.

    python -m strokeq.maskcache build  --games output/strokeq/games/w1-clean [...] --out output/strokeq/maskcache
                                       [--workers 6]
    python -m strokeq.maskcache verify --games output/strokeq/games/w1-clean [...] --cache output/strokeq/maskcache
                                       [--sample 2000] [--seed 0]

No generator or game-file change and no version bump: a cache file is a sidecar. The cache of game file
<games>/<wave>/<stem>.npz is <root>/<wave>/<stem>.npz (the wave folder name mirrored, so one root serves a
multi-wave --games list). It holds:

    key     UTF-8 JSON: format (FORMAT), game_sha256 (of the game file's bytes), game_version (the game file's own
            meta["version"], R35 part 6), mask_hash (sha256 of mask.py with line endings normalised to LF), n_frames,
            n_draw, game (the file name, informative only)
    idx     [n_frames] int32: the unique draw block of each stored frame; -1 for a frame with an offer pending
            (legal_mask then returns only the upgrades and never reads the draw block, so none is stored)
    delta   [n_unique, N_DRAW / 8] uint8: the unique draw blocks of the game (deduplicated within the game, in order
            of first use), bit-packed (np.packbits) and XOR-delta coded against the previous unique block, then
            compressed (np.savez_compressed). Consecutive masks of a game differ in few bits, so the XOR deltas are
            mostly zero: 20 w1-clean files measured ~95 KB per game this way, against ~1.28 MB per game for the
            packed blocks compressed without the delta (Task 12b report).

Only the draw block is cached: point tools (light, roundabout, remove) and the globals are recomputed from the frame
by full_mask, which mirrors the non-draw part of mask.legal_mask line by line (mask.py is not edited, so its hash, and
every built cache, stays valid). Each build checks full_mask against legal_mask on every frame (setting B) and on
every CHECK_A_EVERY-th frame in setting A, and refuses to write a cache that differs.

Stale caches never load. A cache whose key does not match the game file it is loaded for (other game bytes, another
version stamp, another mask.py, another format or shape) raises StaleCache; train_bc --mask-cache checks every game
file's cache before it trains and refuses the run (exit 2) when any is missing or stale, and a worker that meets one
anyway (a file changed during the run) crashes rather than falling back. Why raise, not fall back: a silent fallback
would hide a 1.6x slowdown and a partly built cache, while a refusal costs one rebuild (builds are resumable) and the
samples are identical either way.

build is resumable (a game whose cache is present and valid is skipped) and writes atomically (<stem>.npz.tmp, then
os.replace). verify checks every game's key and compares full_mask with legal_mask in both settings on --sample
randomly drawn stored frames; it exits 1 on any missing or stale cache or any mismatch.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import multiprocessing
import os
import sys
import time
from pathlib import Path

import numpy as np

from strokeq import mask as _mask
from strokeq.actions import GLOBALS, N_ACTIONS, N_DRAW, OFF_GLOBAL, OFF_LIGHT, OFF_REMOVE, OFF_ROUND
from strokeq.frames import Frame
from strokeq.gamefile import GameFile, read_game

FORMAT = 1
MASK_PY = Path(_mask.__file__)
CHECK_A_EVERY = 10  # build: frames also checked in setting A (B is checked on every frame)
MAX_WORKERS = 6
_N_OFFERS = _mask._G["n_offers"]
_INV0 = _mask._G["inv0"]
_WAITS = {s: [OFF_GLOBAL + GLOBALS.index(n) for n in ("WAIT_1", "WAIT_3", "WAIT_10") + (("WAIT_30",) if s == "B"
                                                                                           else ())]
          for s in _mask.SETTINGS}


class StaleCache(Exception):
    """A cache file that is missing or does not match the game file it is loaded for."""


def mask_hash() -> str:
    """sha256 of mask.py with its line endings normalised to LF (a CRLF and an LF checkout agree)."""
    return hashlib.sha256(MASK_PY.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def cache_path(root, game_path) -> Path:
    """<root>/<wave folder>/<stem>.npz for game file <...>/<wave folder>/<stem>.npz."""
    game_path = Path(game_path)
    return Path(root) / game_path.parent.name / (game_path.stem + ".npz")


def _offers(frame: Frame) -> bool:
    return int(frame.glob[_N_OFFERS]) > 0


def full_mask(frame: Frame, draw: np.ndarray | None, setting: str = "B") -> np.ndarray:
    """mask.legal_mask(frame, setting) with its draw block taken from draw ([N_DRAW] bool, the draw block of
    legal_mask for this frame) instead of computed. With an offer pending legal_mask itself is returned (it never
    reads the draw block; draw may be None). The non-draw part mirrors mask.legal_mask; tests and every build
    compare the two on real frames."""
    if setting not in _mask.SETTINGS:
        raise ValueError(f"wait setting {setting!r} is not one of {_mask.SETTINGS}")
    if _offers(frame):
        return _mask.legal_mask(frame, setting)
    if draw is None or draw.shape != (N_DRAW,) or draw.dtype != bool:
        raise ValueError(f"full_mask needs a [{N_DRAW}] bool draw block for a frame without offers")
    m = _mask._Map(frame)
    inv = frame.glob[_INV0:_INV0 + 6]
    out = np.zeros(N_ACTIONS, dtype=bool)
    out[:N_DRAW] = draw
    point = m.playable & ~m.blocked & ~m.in_building & ~m.pending
    if inv[3] > 0:
        out[OFF_LIGHT:OFF_ROUND] = (point & (m.infra == _mask.ROAD) & (m.degree >= 3)).ravel()
    if inv[4] > 0:
        clear = ~m.water & ~m.blocked & ~m.in_building & ~m.round_any & ~m.pending & (m.infra != _mask.LIGHT)
        ring = point & clear
        for ox, oy in _mask._RING:
            ring &= _mask._at(clear, ox, oy, False)
        out[OFF_ROUND:OFF_REMOVE] = ring.ravel()
    out[OFF_REMOVE:OFF_GLOBAL] = (point & ((m.infra == _mask.ROAD) | (m.infra == _mask.BRIDGE))).ravel()
    out[_WAITS[setting]] = True
    return out


class GameMasks:
    """The decoded cache of one game file: mask(i, frame, setting) is legal_mask of its stored frame i."""

    def __init__(self, idx: np.ndarray, packed: np.ndarray):
        self.idx, self.packed = idx, packed  # packed: [n_unique, N_DRAW / 8] uint8, decoded (no longer deltas)

    def draw(self, i: int) -> np.ndarray | None:
        j = int(self.idx[i])
        return None if j < 0 else np.unpackbits(self.packed[j], count=N_DRAW).view(bool)

    def mask(self, i: int, frame: Frame, setting: str) -> np.ndarray:
        draw = self.draw(i)
        if draw is None and not _offers(frame):
            raise StaleCache(f"stored frame {i} has no cached draw block but no offer pending")
        return full_mask(frame, draw, setting)


def _expected_key(sha: str, gf: GameFile, mhash: str) -> dict:
    return {"format": FORMAT, "game_sha256": sha, "game_version": gf.meta.get("version"), "mask_hash": mhash,
            "n_frames": int(len(gf.frame_step)), "n_draw": N_DRAW}


def _key_problems(key: dict, want: dict) -> list[str]:
    return [f"{k} {key.get(k)!r} != {v!r}" for k, v in want.items() if key.get(k) != v]


def read_key(path) -> dict:
    with np.load(path) as z:
        return json.loads(z["key"].tobytes().decode("utf-8"))


def load(root, game_path, sha: str, gf: GameFile, mhash: str | None = None) -> GameMasks:
    """The cache of game_path (whose bytes hash to sha and load as gf) under root; StaleCache when it is missing
    or its key does not match."""
    path = cache_path(root, game_path)
    if not path.exists():
        raise StaleCache(f"no mask cache {path} for {game_path}")
    want = _expected_key(sha, gf, mhash or mask_hash())
    with np.load(path) as z:
        key = json.loads(z["key"].tobytes().decode("utf-8"))
        problems = _key_problems(key, want)
        if problems:
            raise StaleCache(f"stale mask cache {path} for {game_path}: {'; '.join(problems)}")
        idx, delta = z["idx"], z["delta"]
    if idx.shape != (want["n_frames"],) or delta.ndim != 2 or delta.shape[1] != N_DRAW // 8 \
            or (len(idx) and idx.max() >= len(delta)):
        raise StaleCache(f"malformed mask cache {path}: idx {idx.shape}, delta {delta.shape}")
    return GameMasks(idx, np.bitwise_xor.accumulate(delta, axis=0) if len(delta) else delta)


def read_game_and_masks(game_path, root, mhash: str | None = None) -> tuple[GameFile, GameMasks]:
    """Read a game file once and load its cache, hashing the very bytes that were loaded."""
    data = Path(game_path).read_bytes()
    gf = read_game(io.BytesIO(data))
    return gf, load(root, game_path, hashlib.sha256(data).hexdigest(), gf, mhash)


def check(root, game_path, mhash: str | None = None) -> str | None:
    """Why game_path's cache under root cannot be used (missing, stale, malformed), or None when it can. Reads the
    game file's bytes and meta and the cache's key only."""
    path = cache_path(root, game_path)
    if not path.exists():
        return f"no mask cache {path}"
    data = Path(game_path).read_bytes()
    with np.load(io.BytesIO(data)) as z:
        meta = json.loads(z["meta"].tobytes().decode("utf-8"))
        n_frames = len(z["frame_step"])
    want = {"format": FORMAT, "game_sha256": hashlib.sha256(data).hexdigest(), "game_version": meta.get("version"),
            "mask_hash": mhash or mask_hash(), "n_frames": n_frames, "n_draw": N_DRAW}
    try:
        problems = _key_problems(read_key(path), want)
    except Exception as e:  # noqa: BLE001 - a truncated or foreign file is stale, not a crash
        return f"unreadable mask cache {path}: {e!r}"
    return f"stale mask cache {path}: {'; '.join(problems)}" if problems else None


def check_all(root, game_paths) -> list[tuple[str, str]]:
    """(game path, reason) for every game file whose cache under root cannot be used."""
    mhash = mask_hash()
    return [(str(p), why) for p in game_paths if (why := check(root, p, mhash)) is not None]


# --- build ------------------------------------------------------------------------------------------------------

def encode_game(gf: GameFile) -> tuple[np.ndarray, np.ndarray]:
    """(idx, delta) of a game: legal_mask's draw block of each stored frame without an offer, deduplicated, packed
    and XOR-delta coded. Every frame's full_mask is checked against legal_mask in setting B, and every
    CHECK_A_EVERY-th frame's in setting A; a difference raises AssertionError (nothing is written)."""
    n = len(gf.frame_step)
    idx = np.full(n, -1, dtype=np.int32)
    seen: dict[bytes, int] = {}
    uniques: list[np.ndarray] = []
    for i in range(n):
        frame = gf.frame(i)
        if _offers(frame):
            continue
        full = _mask.legal_mask(frame, "B")
        draw = full[:N_DRAW]
        if not np.array_equal(full_mask(frame, draw, "B"), full):
            raise AssertionError(f"full_mask differs from legal_mask (B) on stored frame {i}")
        if i % CHECK_A_EVERY == 0 and not np.array_equal(full_mask(frame, draw, "A"), _mask.legal_mask(frame, "A")):
            raise AssertionError(f"full_mask differs from legal_mask (A) on stored frame {i}")
        packed = np.packbits(draw)
        j = seen.setdefault(packed.tobytes(), len(uniques))
        if j == len(uniques):
            uniques.append(packed)
        idx[i] = j
    delta = np.stack(uniques) if uniques else np.zeros((0, N_DRAW // 8), dtype=np.uint8)
    if len(delta) > 1:
        delta[1:] ^= delta[:-1].copy()
    return idx, delta


def build_one(game_path: str, root: str) -> dict:
    """Build (or skip, when present and valid) the cache of one game file; returns a status row."""
    t0 = time.perf_counter()
    out = cache_path(root, game_path)
    data = Path(game_path).read_bytes()
    sha = hashlib.sha256(data).hexdigest()
    gf = read_game(io.BytesIO(data))
    mhash = mask_hash()
    want = _expected_key(sha, gf, mhash)
    if out.exists():
        try:
            if not _key_problems(read_key(out), want):
                return {"game": game_path, "status": "skipped", "bytes": out.stat().st_size}
        except Exception:  # noqa: BLE001 - an unreadable cache is rebuilt
            pass
    idx, delta = encode_game(gf)
    key = {**want, "game": Path(game_path).name}
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.name + ".tmp")
    with open(tmp, "wb") as f:
        np.savez_compressed(f, key=np.frombuffer(json.dumps(key).encode("utf-8"), dtype=np.uint8), idx=idx,
                            delta=delta)
    os.replace(tmp, out)
    return {"game": game_path, "status": "built", "bytes": out.stat().st_size, "frames": len(idx),
            "unique": len(delta), "offer_frames": int((idx < 0).sum()), "seconds": time.perf_counter() - t0}


def _build_star(a):
    try:
        return build_one(*a)
    except Exception as e:  # noqa: BLE001 - reported per game, the build goes on
        return {"game": a[0], "status": "failed", "error": repr(e)}


def list_games(sources) -> list[Path]:
    """Game files from folders (their *.npz in name order) and files (as train_bc.list_games)."""
    out = []
    for s in map(Path, sources):
        if s.is_dir():
            out.extend(sorted(s.glob("*.npz")))
        elif s.is_file():
            out.append(s)
        else:
            raise FileNotFoundError(f"no game folder or file {s}")
    return list(dict.fromkeys(out))


def build(sources, root, workers: int = MAX_WORKERS, log=print) -> dict:
    paths = [str(p) for p in list_games(sources)]
    workers = max(1, min(workers, MAX_WORKERS))
    t0 = time.perf_counter()
    rows = []
    jobs = [(p, str(root)) for p in paths]
    if workers == 1:
        results = map(_build_star, jobs)
        pool = None
    else:
        pool = multiprocessing.get_context("spawn").Pool(workers)
        results = pool.imap_unordered(_build_star, jobs)
    try:
        for row in results:
            rows.append(row)
            if row["status"] == "failed":
                log(f"FAILED {row['game']}: {row['error']}")
            if len(rows) % 100 == 0 or len(rows) == len(jobs):
                log(f"{len(rows)}/{len(jobs)} games, {time.perf_counter() - t0:.0f} s")
    finally:
        if pool is not None:
            pool.close()
            pool.join()
    built = [r for r in rows if r["status"] == "built"]
    summary = {"games": len(rows), "built": len(built), "skipped": sum(r["status"] == "skipped" for r in rows),
               "failed": [r["game"] for r in rows if r["status"] == "failed"],
               "bytes_total": sum(r.get("bytes", 0) for r in rows if r["status"] != "failed"),
               "wall_s": time.perf_counter() - t0, "workers": workers}
    if built:
        summary.update({"bytes_per_built_game": sum(r["bytes"] for r in built) / len(built),
                        "cpu_s_per_built_game": sum(r["seconds"] for r in built) / len(built),
                        "frames_per_built_game": sum(r["frames"] for r in built) / len(built),
                        "unique_per_built_game": sum(r["unique"] for r in built) / len(built)})
    return summary


# --- verify -----------------------------------------------------------------------------------------------------

def verify(sources, root, sample: int = 2000, seed: int = 0) -> dict:
    """Every game's key, then full_mask (from the cache) == legal_mask in both settings on sample random stored
    frames of the games with a valid cache."""
    paths = list_games(sources)
    mhash = mask_hash()
    bad = [(str(p), why) for p in paths if (why := check(root, p, mhash)) is not None]
    valid = [p for p in paths if str(p) not in {b for b, _ in bad}]
    rng = np.random.default_rng(seed)
    counts = {}
    for p in valid:
        with np.load(p) as z:
            counts[p] = len(z["frame_step"])
    total = sum(counts.values())
    picks: dict[Path, list[int]] = {}
    if total and sample > 0:
        flat = rng.choice(total, size=min(sample, total), replace=False)
        starts = np.cumsum([0] + [counts[p] for p in valid])
        for f in np.sort(flat):
            g = int(np.searchsorted(starts, f, side="right") - 1)
            picks.setdefault(valid[g], []).append(int(f - starts[g]))
    checked = offer = 0
    mismatches = []
    for p, frames in picks.items():
        gf, gm = read_game_and_masks(p, root, mhash)
        for i in frames:
            frame = gf.frame(i)
            offer += _offers(frame)
            for s in _mask.SETTINGS:
                got, want = gm.mask(i, frame, s), _mask.legal_mask(frame, s)
                if got.dtype != want.dtype or got.shape != want.shape or not np.array_equal(got, want):
                    mismatches.append({"game": str(p), "frame": i, "setting": s})
            checked += 1
    return {"games": len(paths), "valid": len(valid), "missing_or_stale": len(bad),
            "bad": [f"{p}: {why}" for p, why in bad[:10]], "frames_checked": checked, "offer_frames_checked": offer,
            "settings": list(_mask.SETTINGS), "mismatches": len(mismatches), "mismatch_examples": mismatches[:10]}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m strokeq.maskcache", description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="build (resumably) the caches of game files")
    b.add_argument("--games", nargs="+", required=True, help="wave folders and/or game files")
    b.add_argument("--out", required=True, help="cache root (one sub-folder per wave folder)")
    b.add_argument("--workers", type=int, default=MAX_WORKERS, help=f"processes (at most {MAX_WORKERS})")
    v = sub.add_parser("verify", help="check keys and compare cached masks with legal_mask")
    v.add_argument("--games", nargs="+", required=True)
    v.add_argument("--cache", required=True, help="cache root")
    v.add_argument("--sample", type=int, default=2000, help="stored frames to compare (both settings)")
    v.add_argument("--seed", type=int, default=0)
    args = p.parse_args(argv)
    if args.cmd == "build":
        summary = build(args.games, args.out, args.workers, log=lambda s: print(s, flush=True))
        print(json.dumps(summary), flush=True)
        return 1 if summary["failed"] else 0
    report = verify(args.games, args.cache, args.sample, args.seed)
    print(json.dumps(report, indent=1), flush=True)
    return 1 if report["missing_or_stale"] or report["mismatches"] else 0


if __name__ == "__main__":
    sys.exit(main())
