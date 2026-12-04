"""Behaviour cloning of the teacher's decisions (StrokeNet, set-valued BC loss plus hazard heads) and the G0 metrics.

    python -m strokeq.train_bc --games output/strokeq/games/<waves or .npz files...> --setting B --flood 1
                               --out output/strokeq/models/<name> --steps N --batch 64 [--overfit 2000]
                               [--eval-heldout <wave>] [--workers 4] [--ckpt-every 1000] [--resume]
                               [--mask-cache output/strokeq/maskcache] [--init-from MODEL.pt] [--allow-legacy]
                               [--allow-point-tools]

Each (game file, decision) under the wait setting is one sample: the encoded planes and globals of the decision's
stored frame with the PrevAction rebuilt along the game's decision list from the moves sent (ruling R4); the
frame's legal mask; the target set, equivalent_set of the teacher's intended action (never the random move a
perturbed decision sent); the burst set; and the hazard labels. Masks and target sets are computed in the DataLoader
workers (torch threads 1 per worker). A decision whose intended action is illegal under its frame's mask is skipped
and counted (ruling R12; expected only for perturbed decisions). Each sample carries a bc_weight: 0 for every
decision of a weak game (rulings R19, R32: the hand / separated rules are not the teacher) and for every decision of
an eps game whose intended action is a wait (ruling R18: those wait labels depend on where the perturbations cut
the teacher's wait runs), 1 otherwise. The BC loss is the bc_weight-weighted mean (0 for a batch without weight);
the hazard and auxiliary losses use every sample. Each "train" row of metrics.jsonl counts the window's samples per
game kind (samples_by_kind), with weight (bc_samples) and without (bc0_weak, bc0_eps_wait), and the wait-label
histogram of the weighted samples (wait_hist), plus run totals (samples_by_kind_total, bc_samples_total).

DAgger files (kind dagger, sq1-v5, setting B only; Plan 2 Task 6): the target of a command label is
equivalent_set(frame, label); a wait label WAIT_k trains exactly [WAIT_k] when its run was complete (wait_censored_B
False, as in teacher files) and every legal WAIT_j with j >= k when it was censored (decision D2). A label the
frame's mask forbids, or one outside the action index (-1), is skipped under SKIPS reason "label". bc_weight is 1,
and the PrevAction is rebuilt from the student's sent moves (R4). Each train row adds skipped_label (window) and
skipped_label_total, dagger_censored_wait (window samples from censored wait labels) and its _total, and
dagger_label_differs_share (window share of DAgger samples whose label differs from the student's move) with its
_total. (The older skipped_illegal / skipped_perturbed / skipped_other fields are run totals; skipped_illegal
counts the label skips too.)

--init-from MODEL.pt starts from a train_bc model's weights (load_model's version and encoder checks;
--allow-legacy passes an older version in version.LEGACY_MODEL_VERSIONS) with a fresh optimiser and schedule;
config.json records its path, sha256 and version. On --resume the checkpoint wins (a resume that finds no ckpt.pt
starts again from the init weights), and --init-from must name the same file with the same sha256. Refused: another
architecture, and a source whose config.json lists training seeds (its "seeds") among the current --eval-heldout
seeds (its own heldout_seeds key is not read).

Refused before anything is written: training files whose seeds are not in seeds.TRAIN (seeds.SMOKE only with
--allow-smoke; HELDOUT, DEV and FINAL never); eps files without the
current perturb_scheme (ruling R17); an --eval-heldout folder that indexes nothing, or whose seeds are not all in
seeds.HELDOUT (unless --allow-nonheldout); held-out seeds that are also training seeds; a --resume whose --games
now index other seeds than the run's config.json; game files of kind online (always); --setting A with any DAgger
file; DAgger files with point_tool_frames > 0 unless --allow-point-tools; DAgger files whose seed is outside
seeds.dagger_wave_range(<wave folder>) (waves named smoke-* pass only with --allow-smoke, on SMOKE seeds); and every
--init-from refusal above.

Each worker streams its own share of the game files: it loads POOL files at a time, shuffles all their decisions
and yields them, so a file is read once per pass. Training is AdamW at LR with a cosine schedule over --steps, grad
clip GRAD_CLIP and AMP on CUDA. --overfit N trains on the first N decisions of the files (in path order) only.

The --out folder gets config.json (STROKEQ_VERSION, args, model arch, training seeds, git hash), metrics.jsonl (a
"train" row every --log-every steps, then "g0_overfit" / "g0_heldout" rows), ckpt.pt (model, optimiser,
scheduler and scaler state every --ckpt-every steps and at the end), model.pt (the final weights, load_model) and
g0.json. --resume continues from ckpt.pt with the same settings (only RESUME_MAY_CHANGE may differ); rows past the
checkpoint are dropped, and the data stream is reseeded with the step, so a resumed run sees a new order, not a
replay of the old one. --resume is refused when the code changed since the run last ran (another git HEAD,
uncommitted changes under strokeq/, or another encoder_hash: model.encoder_hash, which config.json and model.pt
store and load_model checks) unless --allow-code-change is given; each resume is recorded in config.json.

--mask-cache ROOT (default off) takes each sample's draw-mask block from the sidecar mask cache (strokeq.maskcache,
ruling R23) instead of computing it; the masks, and so the samples, are bit-identical either way. Before training,
every training and held-out game file's cache is checked, and the run is refused when any is missing or stale; a
worker that meets a stale cache anyway crashes (no silent fallback). Train rows count the window's samples whose mask
came from the cache (mask_cached).

Exit codes (python -m strokeq.train_bc): 0 done; 1 a crash (a launcher may retry with --resume); 2 a refused run;
5 (EXIT_NONFINITE) stopped after --max-nonfinite-windows log windows in a row (default 3) in which every step was
non-finite, before that step's checkpoint (an "abort" row goes to metrics.jsonl). Neither 2 nor 5 is worth a retry.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import torch
from torch.utils.data import DataLoader, IterableDataset, get_worker_info

from strokeq import maskcache, seeds
from strokeq.actions import GLOBALS, OFF_GLOBAL, decode
from strokeq.encode import CHANNELS, GLOBALS_IN, encode
from strokeq.env import PREV0, prev_after
from strokeq.gamefile import DAGGER_KINDS, check_gamefile_version, check_kind, file_settings, read_game
from strokeq.labels import burst_set, equivalent_set, hazard_labels, hazard_maps
from strokeq.mask import legal_mask
from strokeq.model import StrokeNet, encoder_hash, load_model, pad_sets, total_loss  # noqa: F401 (re-exported)
from strokeq.runlog import git_state, read_jsonl, write_json, write_jsonl
from strokeq.teacher import PERTURB_SCHEME
from strokeq.version import STROKEQ_VERSION

GAMES_DIR = Path("output") / "strokeq" / "games"
LR = 3e-4
GRAD_CLIP = 1.0
POOL = 16  # game files a training worker holds and shuffles together
TOPK = 5
UPGRADES = (OFF_GLOBAL + GLOBALS.index("UPGRADE_0"), OFF_GLOBAL + GLOBALS.index("UPGRADE_1"))
WAIT_1 = OFF_GLOBAL + GLOBALS.index("WAIT_1")  # the waits are the last GLOBALS
# Seed blocks no training file may ever come from (foresee's baseline uses this blacklist too). train_bc itself
# takes a whitelist on top of it: check_training_seeds.
NOT_FOR_TRAINING = (seeds.HELDOUT, seeds.DEV, seeds.FINAL, seeds.PANEL2, seeds.PANEL3, seeds.PANEL4) + seeds.AVOID
# Run-time knobs a resumed run may change.
# mask_cache: the cached masks are bit-identical to computed ones, so switching it changes no sample.
RESUME_MAY_CHANGE = ("workers", "log_every", "ckpt_every", "max_nonfinite_windows", "mask_cache")
# Game-file kinds train_bc never trains on: online games carry no labels (the pilot's Q trainer reads them).
REFUSED_KINDS = ("online",)
EXIT_REFUSED = 2  # a refused run (SystemExit with a message): a launcher must not retry it
EXIT_NONFINITE = 5  # --max-nonfinite-windows log windows in a row had no finite step: a launcher must not retry it
NOT_RUN_ARGS = ("resume", "allow_code_change")  # flags that are not settings of the run (never compared on resume)
_HAZARD_KEYS = ("gameover", "gameover_mask", "trips60", "trips60_mask")
# Why make_sample skips a decision: its intended action is illegal (ruling R12) in a teacher file, perturbed or
# other; a DAgger label that is illegal or outside the action index, label.
SKIPS = ("perturbed", "other", "label")
BC0 = ("weak", "eps_wait")  # why a sample has bc_weight 0 (rulings R18, R19, R32)
WAITS = tuple(name for name in GLOBALS if name.startswith("WAIT_"))  # WAIT_1 .. in index order
WAIT_END = WAIT_1 + len(WAITS)  # the waits are the flat indices WAIT_1 .. WAIT_END - 1, by length ascending


# --- the game index -------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class GameRef:
    path: str
    seed: int
    kind: str
    n: int  # decisions under the setting
    perturb_scheme: str | None = None  # eps games: the PerturbingSession scheme (meta perturb_scheme)
    point_tool_frames: int = 0  # dagger games: stored frames with a light or roundabout (meta point_tool_frames)


def list_games(sources) -> list[Path]:
    """Game files from folders (their *.npz in name order; partial .npz.tmp files are not matched) and files."""
    out = []
    for s in map(Path, sources):
        if s.is_dir():
            out.extend(sorted(s.glob("*.npz")))
        elif s.is_file():
            out.append(s)
        else:
            raise FileNotFoundError(f"no game folder or file {s}")
    return list(dict.fromkeys(out))


def index_games(paths, setting: str) -> list[GameRef]:
    """Seed, kind and decision count of each game file (reads only meta and decisions_<setting>); ValueError for a
    file whose version is not in version.GAMEFILE_VERSIONS, whose kind is not one gamefile.read_game accepts, or
    that does not hold setting (dagger and online files hold B only)."""
    refs = []
    for p in paths:
        with np.load(p) as z:
            meta = json.loads(z["meta"].tobytes().decode("utf-8"))
            check_gamefile_version(meta, p)
            check_kind(meta, p)
            if setting not in file_settings(meta):
                raise ValueError(f"{p}: a {meta['kind']} game file holds wait settings {file_settings(meta)} only, "
                                 f"not setting {setting!r} (DAgger files train under --setting B)")
            refs.append(GameRef(str(p), int(meta["seed"]), str(meta["kind"]), len(z[f"decisions_{setting}"]),
                                meta.get("perturb_scheme"), int(meta.get("point_tool_frames", 0))))
    return refs


def check_kinds(refs: list[GameRef], what: str = "training") -> None:
    """SystemExit for game files of a kind train_bc never trains on (REFUSED_KINDS: online)."""
    bad = sorted(r.path for r in refs if r.kind in REFUSED_KINDS)
    if bad:
        raise SystemExit(f"{what} files of kind online (exploration games carry no labels; train_bc refuses them): "
                         + ", ".join(bad[:5]))


def wave_of(path: str) -> str:
    """The wave of a game file: the name of the folder it is in."""
    return Path(path).parent.name


def dagger_file_refusal(ref: GameRef, allow_smoke: bool = False, allow_point_tools: bool = False) -> str | None:
    """Why a DAgger file may not train, or None: point_tool_frames > 0 without allow_point_tools (ruling R33); a
    wave named smoke-* without allow_smoke or with a seed outside seeds.SMOKE; any other wave whose
    seeds.dagger_wave_range is None or does not hold the seed. Files of other kinds: None."""
    if ref.kind != "dagger":
        return None
    if ref.point_tool_frames > 0 and not allow_point_tools:
        return f"point_tool_frames {ref.point_tool_frames} > 0 (pass --allow-point-tools)"
    wave = wave_of(ref.path)
    if wave.startswith("smoke-"):
        if not allow_smoke:
            return f"smoke wave {wave!r} (pass --allow-smoke)"
        return None if ref.seed in seeds.SMOKE else f"smoke wave {wave!r} with a seed outside seeds.SMOKE"
    rng = seeds.dagger_wave_range(wave)
    if rng is None:
        return f"wave {wave!r} has no seeds.dagger_wave_range"
    return None if ref.seed in rng else f"outside seeds.dagger_wave_range({wave!r}) = {rng.start}-{rng.stop - 1}"


def check_dagger_files(refs: list[GameRef], allow_smoke: bool = False, allow_point_tools: bool = False) -> None:
    """SystemExit when any DAgger file may not train (dagger_file_refusal)."""
    bad = [(r.path, why) for r in refs if (why := dagger_file_refusal(r, allow_smoke, allow_point_tools))]
    if bad:
        raise SystemExit(f"{len(bad)} DAgger files refused: " + "; ".join(f"{p}: {why}" for p, why in bad[:5]))


def training_seed_refusal(seed: int, allow_smoke: bool = False) -> str | None:
    """Why seed may not be a training seed, or None when it may: only seeds.TRAIN (50000-59899, which excludes
    seeds.HELDOUT), plus seeds.SMOKE when allow_smoke (tests and smoke runs). HELDOUT, DEV, FINAL, the avoided blocks
    and seeds in no block are always refused."""
    if (seed in seeds.TRAIN or seed in seeds.TRAIN2) and not any(seed in block for block in NOT_FOR_TRAINING):
        return None
    if seed in seeds.SMOKE:
        return None if allow_smoke else "SMOKE (pass --allow-smoke)"
    for name in ("HELDOUT", "DEV", "FINAL", "PANEL2", "PANEL3", "PANEL4"):
        if seed in getattr(seeds, name):
            return name
    return "AVOID" if any(seed in block for block in seeds.AVOID) else "in no seed block"


def check_training_seeds(refs: list[GameRef], allow_smoke: bool = False) -> None:
    """SystemExit when a training file's seed is not in the whitelist (training_seed_refusal)."""
    bad = [(r.seed, why) for r in refs if (why := training_seed_refusal(r.seed, allow_smoke)) is not None]
    if bad:
        raise SystemExit(f"training files from seeds that must not be trained on (only seeds.TRAIN "
                         f"{seeds.TRAIN.start}-{seeds.TRAIN.stop - 1} and seeds.TRAIN2 "
                         f"{seeds.TRAIN2.start}-{seeds.TRAIN2.stop - 1} less PANEL2 are allowed): "
                         + ", ".join(f"{seed} ({why})" for seed, why in sorted(bad)[:10]))


def check_perturb_scheme(refs: list[GameRef]) -> None:
    """SystemExit when an eps file lacks the current perturb_scheme (ruling R17: eps files recorded before the
    per-decision scheme, or under another one, are never trained or scored on)."""
    bad = sorted(r.seed for r in refs if r.kind == "eps" and r.perturb_scheme != PERTURB_SCHEME)
    if bad:
        raise SystemExit(f"eps game files without perturb_scheme {PERTURB_SCHEME!r} (ruling R17): seeds {bad[:10]}")


def check_heldout(heldout: list[GameRef], allow_nonheldout: bool) -> None:
    """SystemExit when the held-out index is empty, or (unless allow_nonheldout) holds a seed outside seeds.HELDOUT.
    A subset of HELDOUT is accepted with a note of its coverage."""
    if not heldout:
        raise SystemExit("--eval-heldout: no held-out game files (an empty or unfinished folder)")
    outside = sorted(r.seed for r in heldout if r.seed not in seeds.HELDOUT)
    if outside and not allow_nonheldout:
        raise SystemExit(f"--eval-heldout: seeds outside seeds.HELDOUT {seeds.HELDOUT}: {outside[:10]} "
                         "(pass --allow-nonheldout to score on them anyway)")
    covered = len({r.seed for r in heldout} & set(seeds.HELDOUT))
    if covered < len(seeds.HELDOUT):
        print(f"note: the held-out files cover {covered} of the {len(seeds.HELDOUT)} seeds.HELDOUT seeds",
              flush=True)


def check_resume_seeds(config: dict, refs: list[GameRef]) -> None:
    """SystemExit when the re-indexed training files are not the seeds the run was started on."""
    now, then = [r.seed for r in refs], list(config["seeds"])
    if sorted(now) != sorted(then):
        added, gone = sorted(set(now) - set(then)), sorted(set(then) - set(now))
        raise SystemExit(f"--resume: --games now index other seeds than {len(then)} the run started on "
                         f"(added {added[:10]}, missing {gone[:10]})")


def select(refs: list[GameRef], limit: int | None = None) -> list[tuple[str, np.ndarray]]:
    """(path, decision indices) per file: every decision, or the first limit decisions in file order."""
    items, left = [], limit
    for r in refs:
        n = r.n if left is None else min(r.n, left)
        if n > 0:
            items.append((r.path, np.arange(n)))
        if left is not None:
            left -= n
            if left <= 0:
                break
    return items


# --- samples ----------------------------------------------------------------------------------------------------

class _Game:
    """One loaded game file and the per-game parts of its samples: hazard labels, the PrevAction before each
    decision (rebuilt from the moves sent, as StrokeEnv sees them) and, with mask_cache (a maskcache root), the
    game's cached draw masks (maskcache.StaleCache when its cache is missing or stale)."""

    def __init__(self, path: str, setting: str, mask_cache: str | None = None):
        if mask_cache:
            self.gf, self.masks = maskcache.read_game_and_masks(path, mask_cache)
        else:
            self.gf, self.masks = read_game(path), None
        self.hz = hazard_labels(self.gf, setting)
        prevs = [PREV0]
        for a in self.gf.decisions[setting][:-1, 1]:  # a DAgger move outside the action index (-1) changes nothing
            prevs.append(prev_after(prevs[-1], decode(int(a))) if a >= 0 else prevs[-1])
        self.prevs = prevs


def bc0_reason(kind: str, intended: int) -> str:
    """Why a decision of a game of this kind carries bc_weight 0, or "" when it carries 1: "weak" for every decision
    of a weak game (the hand / separated rules are not the teacher; rulings R19, R32), "eps_wait" for an eps game's
    decision whose intended action is a wait (those labels depend on where the perturbations cut the teacher's wait
    runs; ruling R18)."""
    if kind == "weak":
        return "weak"
    if kind == "eps" and intended >= WAIT_1:
        return "eps_wait"
    return ""


def dagger_target(frame, intended: int, censored: bool, mask: np.ndarray) -> np.ndarray:
    """The BC target set of a legal DAgger label: equivalent_set for a command; for a wait WAIT_k exactly [WAIT_k]
    when its run was complete, every legal WAIT_j with j >= k when it was censored (decision D2)."""
    if intended >= WAIT_1 and censored:
        return (np.flatnonzero(mask[intended:WAIT_END]) + intended).astype(np.int64)
    return equivalent_set(frame, intended, mask=mask)


def make_sample(game: _Game, k: int, setting: str, flood: bool) -> tuple[dict | None, str]:
    """Decision k of game as a sample, or (None, reason) when its intended action is illegal under the frame's mask:
    "perturbed" or "other" for a teacher file (ruling R12; this skip holds for every kind, so each sample has a legal
    target set), "label" for a DAgger file (also for a label outside the action index, -1). The sample's bc_weight
    is 0 for weak games and eps intended waits (bc0_reason, kept in "bc0"), else 1; its hazard and auxiliary labels
    train either way. "kind" is the game's kind; "wait_censored" and "label_differs" (the label is not the student's
    move) are True only for DAgger samples."""
    gf = game.gf
    kind = str(gf.meta.get("kind"))
    dagger = kind in DAGGER_KINDS
    intended = int(gf.intended[setting][k])
    fi = int(gf.decisions[setting][k, 0])
    frame = gf.frame(fi)
    mask = legal_mask(frame, setting) if game.masks is None else game.masks.mask(fi, frame, setting)
    if dagger and not 0 <= intended < len(mask):
        return None, "label"
    if not mask[intended]:
        if dagger:
            return None, "label"
        return None, "perturbed" if gf.perturbed[setting][k] else "other"
    censored = dagger and bool(gf.wait_censored[setting][k])
    bc0 = bc0_reason(kind, intended)
    planes, glob = encode(frame, game.prevs[k], flood)
    hazard, hazard_w = hazard_maps(game.hz, k)
    target = dagger_target(frame, intended, censored, mask) if dagger else equivalent_set(frame, intended, mask=mask)
    sample = {"planes": planes, "glob": glob, "mask": mask, "target": target,
              "burst": burst_set(gf, setting, k), "intended": intended, "hazard": hazard, "hazard_w": hazard_w,
              "bc_weight": 0.0 if bc0 else 1.0, "bc0": bc0, "kind": kind, "mask_cached": game.masks is not None,
              "wait_censored": censored, "label_differs": dagger and bool(gf.perturbed[setting][k])}
    for key in _HAZARD_KEYS:
        sample[key] = float(game.hz[key][k])
    return sample, ""


def _load_game(path: str, setting: str, mask_cache: str | None = None) -> _Game:
    try:
        return _Game(path, setting, mask_cache)
    except Exception as e:  # noqa: BLE001 - re-raised with the game file
        raise RuntimeError(f"could not load game file {path}: {e!r}") from e


def _shard(items: list[tuple[str, np.ndarray]], wid: int, nw: int) -> list[tuple[str, np.ndarray]]:
    """A worker's share: whole files when there are at least as many files as workers, else every nw-th decision."""
    if len(items) >= nw:
        return items[wid::nw]
    return [(p, ks[wid::nw]) for p, ks in items if len(ks[wid::nw])]


class DecisionStream(IterableDataset):
    """Samples of the given decisions. train: endless, reshuffled each pass (per worker: POOL files at a time, their
    decisions shuffled together); otherwise one pass in file and decision order. Each sample carries the number of
    decisions this worker skipped since its previous sample (skip_perturbed, skip_other, skip_label)."""

    def __init__(self, items, setting: str, flood: bool, seed: int = 0, train: bool = True,
                 mask_cache: str | None = None):
        self.items, self.setting, self.flood, self.seed, self.train = items, setting, flood, seed, train
        self.mask_cache = str(mask_cache) if mask_cache else None

    def __iter__(self):
        info = get_worker_info()
        wid, nw = (info.id, info.num_workers) if info is not None else (0, 1)
        mine = _shard(self.items, wid, nw)
        if not mine:
            return
        skipped = dict.fromkeys(SKIPS, 0)
        epoch = 0
        while True:
            rng = np.random.default_rng([self.seed, wid, epoch])
            order = rng.permutation(len(mine)) if self.train else np.arange(len(mine))
            pool = POOL if self.train else 1
            yielded = 0
            for start in range(0, len(order), pool):
                group = [mine[j] for j in order[start:start + pool]]
                games = [_load_game(p, self.setting, self.mask_cache) for p, _ in group]
                pairs = [(g, int(k)) for g, (_, ks) in enumerate(group) for k in ks]
                if self.train:
                    pairs = [pairs[j] for j in rng.permutation(len(pairs))]
                for g, k in pairs:
                    try:
                        sample, why = make_sample(games[g], k, self.setting, self.flood)
                    except Exception as e:  # noqa: BLE001 - re-raised with the game and decision, never skipped
                        raise RuntimeError(f"make_sample failed on {group[g][0]} decision k={k}: {e!r}") from e
                    if sample is None:
                        skipped[why] += 1
                        continue
                    for why in SKIPS:
                        sample["skip_" + why] = skipped[why]
                    skipped = dict.fromkeys(SKIPS, 0)
                    yielded += 1
                    yield sample
            if not self.train:
                return
            if not yielded:
                raise RuntimeError(f"worker {wid}: every decision of its {len(mine)} files was skipped")
            epoch += 1


def collate(samples: list[dict]) -> dict:
    out = {key: torch.from_numpy(np.stack([s[key] for s in samples]))
           for key in ("planes", "glob", "mask", "hazard", "hazard_w")}
    out["target"] = pad_sets([s["target"] for s in samples])
    out["burst"] = pad_sets([s["burst"] for s in samples])
    out["intended"] = torch.as_tensor([s["intended"] for s in samples], dtype=torch.int64)
    for key in _HAZARD_KEYS:
        out[key] = torch.as_tensor([s[key] for s in samples], dtype=torch.float32)
    for why in SKIPS:
        out["skip_" + why] = sum(s.get("skip_" + why, 0) for s in samples)
    out["bc_weight"] = torch.as_tensor([s["bc_weight"] for s in samples], dtype=torch.float32)
    out["bc0"] = [s["bc0"] for s in samples]
    out["kind"] = [s["kind"] for s in samples]
    out["wait_censored"] = [bool(s.get("wait_censored")) for s in samples]
    out["label_differs"] = [bool(s.get("label_differs")) for s in samples]
    out["mask_cached"] = sum(bool(s.get("mask_cached")) for s in samples)
    return out


def batch_counts(batch: dict) -> dict:
    """Sample counts of a collated batch: per game kind (samples_by_kind), with bc_weight > 0 (bc_samples), with
    bc_weight 0 per reason (bc0_weak, bc0_eps_wait), the wait-label histogram of the bc-weighted samples
    (wait_hist: the intended WAIT_k of each, by name), and the DAgger samples built from a censored wait label
    (dagger_censored_wait) or whose label differs from the student's move (dagger_label_differs)."""
    out: dict = {"samples_by_kind": {}, "bc_samples": 0, **{"bc0_" + why: 0 for why in BC0},
                 "wait_hist": dict.fromkeys(WAITS, 0), "dagger_censored_wait": 0, "dagger_label_differs": 0}
    n = len(batch["kind"])
    out["dagger_censored_wait"] = sum(batch.get("wait_censored", [False] * n))
    out["dagger_label_differs"] = sum(batch.get("label_differs", [False] * n))
    for kind, bc0, intended in zip(batch["kind"], batch["bc0"], batch["intended"].tolist()):
        out["samples_by_kind"][kind] = out["samples_by_kind"].get(kind, 0) + 1
        if bc0:
            out["bc0_" + bc0] += 1
            continue
        out["bc_samples"] += 1
        if intended >= WAIT_1:
            out["wait_hist"][WAITS[intended - WAIT_1]] += 1
    return out


def add_counts(total: dict, part: dict) -> dict:
    """total + part for batch_counts dicts (nested dicts added key by key); returns total."""
    for key, value in part.items():
        if isinstance(value, dict):
            add_counts(total.setdefault(key, {}), value)
        else:
            total[key] = total.get(key, 0) + value
    return total


def _worker_init(_worker_id: int) -> None:
    torch.set_num_threads(1)


def make_loader(items, setting: str, flood: bool, batch: int, workers: int, seed: int, train: bool,
                pin: bool = False, mask_cache: str | None = None) -> DataLoader:
    extra = {"worker_init_fn": _worker_init, "prefetch_factor": 4} if workers else {}
    return DataLoader(DecisionStream(items, setting, flood, seed, train, mask_cache), batch_size=batch,
                      collate_fn=collate, num_workers=workers, pin_memory=pin, **extra)


# --- training ---------------------------------------------------------------------------------------------------

def _to(batch: dict, device: torch.device) -> dict:
    return {k: v.to(device, non_blocking=True) if isinstance(v, torch.Tensor) else v for k, v in batch.items()}


def _train_step(model, opt, sched, scaler, batch: dict, device: torch.device, amp: bool) -> dict:
    b = _to(batch, device)
    with torch.autocast(device_type=device.type, dtype=torch.float16, enabled=amp):
        out = model(b["planes"], b["glob"])
    loss, parts = total_loss(out, b["mask"], b["target"], b)
    opt.zero_grad(set_to_none=True)
    scaler.scale(loss).backward()
    scaler.unscale_(opt)
    grad_norm = torch.nn.utils.clip_grad_norm_(model.parameters(), GRAD_CLIP)
    scaler.step(opt)
    scaler.update()
    sched.step()
    return {"loss": loss.item(), "bc": parts["bc"].item(), "hazard": parts["hazard"].item(),
            "bc_weight_sum": parts["bc_weight_sum"].item(), "grad_norm": grad_norm.item()}


def _save(obj, path: Path) -> None:
    tmp = path.with_name(path.name + ".tmp")
    torch.save(obj, tmp)
    os.replace(tmp, path)


def _git() -> tuple[str, bool]:
    """(HEAD, whether strokeq/ has uncommitted changes)."""
    return git_state(("strokeq",))


def resume_code_problems(config: dict, git: str, dirty: bool, enc: str) -> list[str]:
    """Why resuming the run of config on this code would cross a code change: a STROKEQ_VERSION other than the run's
    (ruling R35: a sq1-v3 run is not resumed under sq1-v4), a git HEAD other than the one the run last ran on (its
    latest resume's, else its start's), uncommitted changes under strokeq/, or an encoder_hash other than the run's
    (a run from before encoder hashes has none). Empty when the code is the same."""
    last = config["resumes"][-1] if config.get("resumes") else config
    problems = []
    if config.get("version") != STROKEQ_VERSION:
        problems.append(f"the run is version {config.get('version')!r}, this code is {STROKEQ_VERSION!r}")
    if git != last.get("git"):
        problems.append(f"git HEAD {git[:12] or '?'} is not the run's {str(last.get('git'))[:12]}")
    if dirty:
        problems.append("strokeq/ has uncommitted changes")
    run_enc = last.get("encoder_hash", config.get("encoder_hash"))
    if enc != run_enc:
        problems.append(f"encoder_hash {enc[:12]}.. is not the run's {str(run_enc)[:12]}")
    return problems


def check_mask_cache(root, paths) -> None:
    """SystemExit when any game file's mask cache under root is missing or stale (maskcache.check_all): a run with
    --mask-cache never falls back to computed masks part of the way."""
    bad = maskcache.check_all(root, paths)
    if bad:
        raise SystemExit(f"--mask-cache {root}: {len(bad)} of {len(paths)} game files have no valid mask cache "
                         f"(python -m strokeq.maskcache build); first: " + "; ".join(why for _, why in bad[:3]))


def load_init(path, arch: dict, allow_legacy: bool, heldout_seeds) -> tuple[dict, dict]:
    """(state_dict, record) of an --init-from model.pt: load_model's version and encoder checks (allow_legacy for an
    older version in version.LEGACY_MODEL_VERSIONS), then SystemExit when its architecture is not arch, when it has
    no config.json beside it, or when that config's training seeds ("seeds") include any of heldout_seeds. record
    is {"path", "sha256", "version"} for config.json."""
    p = Path(path)
    if not p.is_file():
        raise SystemExit(f"--init-from: no model file {p}")
    sha = hashlib.sha256(p.read_bytes()).hexdigest()
    try:
        model = load_model(p, allow_legacy=allow_legacy)
    except ValueError as e:
        raise SystemExit(f"--init-from: {e}") from None
    saved = torch.load(p, map_location="cpu", weights_only=True)
    if dict(saved["arch"]) != dict(arch):
        raise SystemExit(f"--init-from {p}: architecture {saved['arch']} is not this run's {arch}")
    config_path = p.with_name("config.json")
    if not config_path.is_file():
        raise SystemExit(f"--init-from {p}: no config.json beside it, so its training seeds cannot be checked")
    source_seeds = set(json.loads(config_path.read_text(encoding="utf-8")).get("seeds") or [])
    leak = sorted(source_seeds & set(heldout_seeds or []))
    if leak:
        raise SystemExit(f"--init-from {p}: the source model trained on held-out seeds of this run: {leak[:10]}")
    return model.state_dict(), {"path": str(path), "sha256": sha, "version": saved["version"]}


def _wave(name: str) -> Path:
    p = Path(name)
    return p if p.exists() else GAMES_DIR / name


def _append(path: Path, row: dict) -> None:
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(row) + "\n")


def _drop_rows_after(path: Path, step: int) -> None:
    """Keep only the train rows up to step (a resumed run re-logs everything after its checkpoint). A crash-truncated
    or NUL-filled last line is dropped with a message, a corrupt line before it raises (runlog.read_jsonl); the file
    is replaced through a .tmp file and os.replace."""
    if not path.exists():
        return
    rows, _ = read_jsonl(path)
    write_jsonl(path, [r for r in rows if r.get("kind") == "train" and r["step"] <= step])


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m strokeq.train_bc", description=__doc__.split("\n\n")[0])
    p.add_argument("--games", nargs="+", required=True, help="wave folders and/or game files")
    p.add_argument("--setting", choices=("A", "B"), default="B")
    p.add_argument("--flood", type=int, choices=(0, 1), default=1)
    p.add_argument("--out", required=True)
    p.add_argument("--steps", type=int, required=True)
    p.add_argument("--batch", type=int, default=64)
    p.add_argument("--overfit", type=int, default=None, help="train on the first N decisions only")
    p.add_argument("--eval-heldout", default=None, help="wave folder (or name under output/strokeq/games)")
    p.add_argument("--allow-nonheldout", action="store_true",
                   help="let --eval-heldout hold seeds outside seeds.HELDOUT")
    p.add_argument("--allow-smoke", action="store_true", help="let training files come from seeds.SMOKE (tests)")
    p.add_argument("--workers", type=int, default=4)
    p.add_argument("--device", default="cuda" if torch.cuda.is_available() else "cpu")
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--log-every", type=int, default=50)
    p.add_argument("--ckpt-every", type=int, default=1000)
    p.add_argument("--resume", action="store_true", help="continue the run in --out from its ckpt.pt")
    p.add_argument("--allow-code-change", action="store_true",
                   help="let --resume cross a git HEAD, dirty strokeq/ or encoder change (recorded in config.json)")
    p.add_argument("--mask-cache", default=None,
                   help="sidecar mask cache root (strokeq.maskcache build --out); default off: masks are computed")
    p.add_argument("--init-from", default=None,
                   help="start from this train_bc model.pt's weights (fresh optimiser and schedule)")
    p.add_argument("--allow-legacy", action="store_true",
                   help="let --init-from load a model of an older version in version.LEGACY_MODEL_VERSIONS")
    p.add_argument("--allow-point-tools", action="store_true",
                   help="let DAgger files with point_tool_frames > 0 train (ruling R33 moves them out)")
    p.add_argument("--max-nonfinite-windows", type=int, default=3,
                   help=f"stop with exit {EXIT_NONFINITE} after this many log windows in a row with no finite step "
                        "(0: never)")
    return p


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    run_args = {k: v for k, v in vars(args).items() if k not in NOT_RUN_ARGS}
    out = Path(args.out)
    config_path, ckpt_path, metrics_path = out / "config.json", out / "ckpt.pt", out / "metrics.jsonl"
    device = torch.device(args.device)
    amp = device.type == "cuda"
    flood = bool(args.flood)

    try:
        refs = index_games(list_games(args.games), args.setting)
    except (ValueError, FileNotFoundError) as e:  # another STROKEQ_VERSION, a missing folder: a refusal, not a crash
        raise SystemExit(str(e)) from None
    if not refs:
        raise SystemExit("no game files")
    check_kinds(refs)
    check_training_seeds(refs, args.allow_smoke)
    check_perturb_scheme(refs)
    check_dagger_files(refs, args.allow_smoke, args.allow_point_tools)
    items = select(refs, args.overfit)
    if not items:
        raise SystemExit("no decisions to train on")
    heldout = None
    if args.eval_heldout:
        try:
            heldout = index_games(list_games([_wave(args.eval_heldout)]), args.setting)
        except (ValueError, FileNotFoundError) as e:
            raise SystemExit(f"--eval-heldout: {e}") from None
        check_kinds(heldout, "--eval-heldout")
        check_heldout(heldout, args.allow_nonheldout)
        check_perturb_scheme(heldout)
        shared = sorted({r.seed for r in heldout} & {r.seed for r in refs})
        if shared:
            raise SystemExit(f"held-out seeds also in the training files: {shared[:10]}")
    if args.mask_cache:
        check_mask_cache(args.mask_cache, [r.path for r in refs] + [r.path for r in heldout or []])

    git, dirty = _git()
    enc = encoder_hash()
    code_problems: list[str] = []
    arch = {"in_ch": len(CHANNELS), "n_glob": len(GLOBALS_IN), "width": 32, "levels": 4}
    init_state, init_from = None, None
    if args.init_from:
        init_state, init_from = load_init(args.init_from, arch, args.allow_legacy,
                                          [r.seed for r in heldout] if heldout else [])
    if config_path.exists():
        if not args.resume:
            raise SystemExit(f"{out} already holds a run; pass --resume to continue it")
        config = json.loads(config_path.read_text(encoding="utf-8"))
        parser = _parser()  # a flag added since the run started counts as its default there
        changed = sorted(k for k in config["args"].keys() | run_args.keys() if k not in RESUME_MAY_CHANGE
                         and config["args"].get(k, parser.get_default(k)) != run_args.get(k, parser.get_default(k)))
        if changed:
            raise SystemExit(f"--resume with other settings than {config_path}: {changed}")
        check_resume_seeds(config, refs)
        if config.get("init_from") != init_from:
            raise SystemExit(f"--resume: init_from {init_from} is not the run's {config.get('init_from')}")
        code_problems = resume_code_problems(config, git, dirty, enc)
        if code_problems and not args.allow_code_change:
            raise SystemExit(f"--resume refused, the code changed since the run last ran: {'; '.join(code_problems)} "
                             "(pass --allow-code-change to resume anyway; it is recorded in config.json)")
        if code_problems:
            print(f"warning: resuming across a code change (--allow-code-change): {'; '.join(code_problems)}",
                  file=sys.stderr, flush=True)
    elif args.resume:
        raise SystemExit(f"nothing to resume in {out}")
    else:
        out.mkdir(parents=True, exist_ok=True)
        config = {"version": STROKEQ_VERSION, "args": run_args, "arch": arch, "seeds": [r.seed for r in refs],
                  "kinds": sorted({r.kind for r in refs}), "decisions": sum(len(ks) for _, ks in items),
                  "heldout_seeds": [r.seed for r in heldout] if heldout else None, "git": git, "git_dirty": dirty,
                  "encoder_hash": enc, "init_from": init_from, "resumes": []}
        write_json(config_path, config)

    torch.manual_seed(args.seed)
    model = StrokeNet(**arch).to(device)
    opt = torch.optim.AdamW(model.parameters(), lr=LR)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=args.steps)
    scaler = torch.amp.GradScaler("cuda", enabled=amp)
    start, skipped, seen = 0, dict.fromkeys(SKIPS, 0), {}
    if init_state is not None:  # the init weights; a checkpoint loaded below replaces them (the checkpoint wins)
        model.load_state_dict(init_state)
    if args.resume:
        if ckpt_path.exists():
            ckpt = torch.load(ckpt_path, map_location=device, weights_only=True)
            model.load_state_dict(ckpt["model"])
            opt.load_state_dict(ckpt["optimizer"])
            sched.load_state_dict(ckpt["scheduler"])
            scaler.load_state_dict(ckpt["scaler"])
            start = ckpt["step"]
            skipped = {why: ckpt["skipped"].get(why, 0) for why in SKIPS}
            seen = ckpt.get("seen", {})  # checkpoints before the bc_weight change have no sample counts
        _drop_rows_after(metrics_path, start)
        config["resumes"].append({"step": start, "git": git, "git_dirty": dirty, "encoder_hash": enc,
                                  "allow_code_change": bool(code_problems), "code_changes": code_problems})
        write_json(config_path, config)

    def checkpoint(step: int) -> None:
        _save({"model": model.state_dict(), "optimizer": opt.state_dict(), "scheduler": sched.state_dict(),
               "scaler": scaler.state_dict(), "step": step, "skipped": skipped, "seen": seen}, ckpt_path)

    model.train()
    if start < args.steps:
        batches = iter(make_loader(items, args.setting, flood, args.batch, args.workers, args.seed + start,
                                   train=True, pin=amp, mask_cache=args.mask_cache))
        window, waited, t_window, counts = [], 0.0, time.perf_counter(), {}
        cached = 0  # samples of the window whose mask came from the mask cache
        skipped_window = dict.fromkeys(SKIPS, 0)
        bad_windows = 0  # log windows in a row in which no step was finite
        for step in range(start + 1, args.steps + 1):
            t0 = time.perf_counter()
            batch = next(batches)
            waited += time.perf_counter() - t0
            for why in SKIPS:
                skipped[why] += batch["skip_" + why]
                skipped_window[why] += batch["skip_" + why]
            cached += batch["mask_cached"]
            part = batch_counts(batch)
            add_counts(counts, part)
            add_counts(seen, part)
            lr = opt.param_groups[0]["lr"]
            window.append(_train_step(model, opt, sched, scaler, batch, device, amp))
            if step % args.log_every == 0 or step == args.steps:
                elapsed = time.perf_counter() - t_window
                # AMP skips the optimiser step when the scaled gradients overflow (a non-finite grad norm).
                norms = [m["grad_norm"] for m in window if np.isfinite(m["grad_norm"])]
                bc_w = sum(m.get("bc_weight_sum", 1.0) for m in window)  # bc: weighted by each step's weight sum
                row = {"kind": "train", "step": step, "lr": lr,
                       **{k: float(np.mean([m[k] for m in window])) for k in ("loss", "hazard")},
                       "bc": float(sum(m["bc"] * m.get("bc_weight_sum", 1.0) for m in window) / bc_w) if bc_w
                       else None,
                       "grad_norm": float(np.mean(norms)) if norms else None,
                       "nonfinite_steps": len(window) - len(norms),
                       "steps_per_s": len(window) / elapsed, "samples_per_s": len(window) * args.batch / elapsed,
                       "data_wait": waited / elapsed, "skipped_illegal": sum(skipped.values()),
                       "skipped_perturbed": skipped["perturbed"], "skipped_other": skipped["other"],
                       "skipped_label": skipped_window["label"], "skipped_label_total": skipped["label"],
                       **counts, "samples_by_kind_total": dict(seen.get("samples_by_kind", {})),
                       "bc_samples_total": seen.get("bc_samples", 0), "mask_cached": cached,
                       "dagger_censored_wait_total": seen.get("dagger_censored_wait", 0),
                       "dagger_label_differs_share": _rate(counts.get("dagger_label_differs", 0),
                                                           counts.get("samples_by_kind", {}).get("dagger", 0)),
                       "dagger_label_differs_share_total": _rate(seen.get("dagger_label_differs", 0),
                                                                 seen.get("samples_by_kind", {}).get("dagger", 0))}
                if amp:
                    row["gpu_mem_gb"] = torch.cuda.max_memory_allocated(device) / 1024 ** 3
                _append(metrics_path, row)
                print(json.dumps(row), flush=True)
                bad_windows = bad_windows + 1 if row["nonfinite_steps"] == len(window) else 0
                if args.max_nonfinite_windows and bad_windows >= args.max_nonfinite_windows:
                    msg = (f"aborted at step {step}: {bad_windows} log windows in a row with no finite step (loss or "
                           f"gradients NaN/inf); ckpt.pt keeps the last checkpoint before this window and no model.pt is "
                           "written")
                    _append(metrics_path, {"kind": "abort", "step": step, "reason": "nonfinite", "message": msg})
                    print(msg, file=sys.stderr, flush=True)
                    return EXIT_NONFINITE
                window, waited, t_window, counts, cached = [], 0.0, time.perf_counter(), {}, 0
                skipped_window = dict.fromkeys(SKIPS, 0)
            if step % args.ckpt_every == 0 or step == args.steps:
                checkpoint(step)
        del batches

    _save({"version": STROKEQ_VERSION, "arch": arch, "state_dict": model.state_dict(), "encoder_hash": enc},
          out / "model.pt")
    model.eval()
    reports = {}
    if args.overfit:
        reports["g0_overfit"] = g0_report(model, [r.path for r in refs], args.setting, flood=flood,
                                          limit=args.overfit, batch=args.batch, workers=args.workers,
                                          mask_cache=args.mask_cache)
    if heldout:
        reports["g0_heldout"] = g0_report(model, [r.path for r in heldout], args.setting, flood=flood,
                                          batch=args.batch, workers=args.workers, mask_cache=args.mask_cache)
    for kind, rep in reports.items():
        row = {"kind": kind, "step": args.steps, **rep}
        _append(metrics_path, row)
        print(json.dumps(row), flush=True)
    (out / "g0.json").write_text(json.dumps(reports, indent=1), encoding="utf-8")
    return 0


# --- G0 metrics -------------------------------------------------------------------------------------------------

def _rate(hits: int, n: int) -> float | None:
    return hits / n if n else None


@torch.no_grad()
def g0_report(model, files, setting: str = "B", *, flood: bool = True, limit: int | None = None, batch: int = 64,
              workers: int = 4, mask_cache: str | None = None) -> dict:
    """G0 metrics of model on the decisions of files (game files or wave folders; the first limit decisions in
    file order when limit is given), with the masked argmax / top-5 the student plays with:

        top1           argmax in the target set (equivalent_set of the teacher's intended action)
        top5_nonwait   decisions whose intended action is not a wait: any legal top-5 action in the target set or
                       the burst set
        top5_nonwait_noupgrade  the same on decisions that are neither waits nor upgrades (ruling R19: the G0 70%
                       bar is judged on this one; while an offer is pending only the upgrades are legal, so an
                       upgrade decision always hits the masked top-5)
        upgrade_acc    intended UPGRADE_i: argmax == intended
        wait_acc       intended WAIT_k: argmax == intended (the same k)
        illegal_argmax share of argmaxes the mask forbids (0 by construction: the argmax is masked)
        illegal_argmax_raw  the same for the argmax of the unmasked logits (report this one, ruling R19)

    Rates are None when no decision qualifies; n, n_nonwait, n_nonwait_noupgrade, n_upgrade and n_wait count the
    decisions scored, skipped_illegal (skipped_perturbed + skipped_other + skipped_label) those skipped as illegal
    targets (ruling R12; skipped_label counts DAgger labels). Only decisions with bc_weight 1 are scored:
    skipped_eps_wait counts the eps games' wait decisions (ruling R18) and skipped_weak the weak games' decisions
    (rulings R19, R32), which carry bc_weight 0."""
    param = next(model.parameters(), None)
    device = param.device if param is not None else torch.device("cpu")
    amp = device.type == "cuda"
    items = select(index_games(list_games(files), setting), limit)
    loader = make_loader(items, setting, flood, batch, workers, seed=0, train=False, pin=amp,
                         mask_cache=mask_cache)
    was_training = model.training
    model.eval()
    c = dict.fromkeys(("n", "top1", "n_nonwait", "top5_nonwait", "n_nonwait_noupgrade", "top5_nonwait_noupgrade",
                       "n_upgrade", "upgrade", "n_wait", "wait", "illegal", "illegal_raw", "skip_perturbed",
                       "skip_other", "skip_label", "skip_eps_wait", "skip_weak"), 0)
    for b in loader:
        for why in SKIPS:
            c["skip_" + why] += b["skip_" + why]
        b = _to(b, device)
        with torch.autocast(device_type=device.type, dtype=torch.float16, enabled=amp):
            logits = model(b["planes"], b["glob"])["logits"].float()
        for why in BC0:
            c["skip_" + why] += sum(r == why for r in b["bc0"])
        keep = b["bc_weight"] > 0  # score the bc-weighted decisions only
        logits = logits[keep]
        mask, intended = b["mask"][keep], b["intended"][keep]
        b = {**b, "target": b["target"][keep], "burst": b["burst"][keep]}
        top = logits.masked_fill(~mask, float("-inf")).topk(TOPK, dim=1).indices
        arg = top[:, 0]
        top_legal = mask.gather(1, top)
        in_sets = (top[:, :, None] == b["target"][:, None, :]).any(2) | (top[:, :, None] == b["burst"][:, None, :]).any(2)
        hit5 = (in_sets & top_legal).any(1)
        is_wait = intended >= WAIT_1
        is_upgrade = (intended == UPGRADES[0]) | (intended == UPGRADES[1])
        right = arg == intended
        c["n"] += len(intended)
        c["top1"] += int((b["target"] == arg[:, None]).any(1).sum())
        c["n_nonwait"] += int((~is_wait).sum())
        c["top5_nonwait"] += int((hit5 & ~is_wait).sum())
        c["n_nonwait_noupgrade"] += int((~is_wait & ~is_upgrade).sum())
        c["top5_nonwait_noupgrade"] += int((hit5 & ~is_wait & ~is_upgrade).sum())
        c["n_upgrade"] += int(is_upgrade.sum())
        c["upgrade"] += int((right & is_upgrade).sum())
        c["n_wait"] += int(is_wait.sum())
        c["wait"] += int((right & is_wait).sum())
        c["illegal"] += int((~top_legal[:, 0]).sum())
        c["illegal_raw"] += int((~mask.gather(1, logits.argmax(1, keepdim=True))).sum())
    model.train(was_training)
    return {"n": c["n"], "top1": _rate(c["top1"], c["n"]),
            "n_nonwait": c["n_nonwait"], "top5_nonwait": _rate(c["top5_nonwait"], c["n_nonwait"]),
            "n_nonwait_noupgrade": c["n_nonwait_noupgrade"],
            "top5_nonwait_noupgrade": _rate(c["top5_nonwait_noupgrade"], c["n_nonwait_noupgrade"]),
            "n_upgrade": c["n_upgrade"], "upgrade_acc": _rate(c["upgrade"], c["n_upgrade"]),
            "n_wait": c["n_wait"], "wait_acc": _rate(c["wait"], c["n_wait"]),
            "illegal_argmax": _rate(c["illegal"], c["n"]), "illegal_argmax_raw": _rate(c["illegal_raw"], c["n"]),
            "skipped_illegal": c["skip_perturbed"] + c["skip_other"] + c["skip_label"],
            "skipped_perturbed": c["skip_perturbed"], "skipped_other": c["skip_other"],
            "skipped_label": c["skip_label"],
            "skipped_eps_wait": c["skip_eps_wait"], "skipped_weak": c["skip_weak"]}


def _cli() -> int:
    """main for the command line: a refusal (SystemExit with a message) prints it and exits EXIT_REFUSED, so a
    launcher can tell it from a crash (exit 1)."""
    try:
        return main()
    except SystemExit as e:
        if isinstance(e.code, str):
            print(e.code, file=sys.stderr, flush=True)
            return EXIT_REFUSED
        raise


if __name__ == "__main__":
    sys.exit(_cli())
