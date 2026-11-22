"""The pilot's Q fine-tune and its matched BC continuation (Plan 2 Task 15; the pilot design R49).

    python -m strokeq.train_q --mode {q,bc} --init-from MODEL --labelled WAVE [...] [--explore WAVE ...]
                              [--steps-a 10000] --steps-b N [--td-weight W] --batch 64 --workers 8 --setting B
                              --flood 1 [--seed 0] --mask-cache ROOT [--eval-heldout heldout] --log-every 200
                              --ckpt-every 2000 --out DIR [--resume] [--device cuda]

Both modes start from W (--init-from, a train_bc model.pt; train_bc.load_init's checks) wrapped in qnet.QNet (the
max-dueling head Q(s, a) = V(s) + tau * (logits - max legal logit), tau fixed at 1.0) and share the loader, the
sampler, the optimiser (Adam), its LR (1e-4 constant), the gradient clip (10) and AMP (on CUDA):

    --mode q (arm P)   each batch is batch / 2 samples of the labelled pool L (--labelled: teacher kinds clean, eps,
                       weak) and batch / 2 of the exploration pool X (--explore: kind online). Phase A (--steps-a,
                       default 10,000): the value head only, TD only, Adam 1e-3; the trunk and every policy weight stay
                       W's. Phase B (--steps-b): every weight, Adam 1e-4, loss
                           lambda_TD * L_TD + lambda * CE(label set) + lambda * L_margin + 0.1 * CQL + 0.25 * hazard
                       with lambda (lambda_BC = lambda_E) linear from 1.0 at the first phase-B step to 0.3 at the last,
                       and lambda_TD = --td-weight (required, 1 <= W <= 10; the probe's clip(0.5 / rho_probe, 1, 10)).
    --mode q --no-explore (the descriptive P-nox arm, R72)  as --mode q with no X: every batch is batch samples
                       of L, TD runs on L's transitions, and the CQL term (X greedy samples only) is 0.
    --mode bc (arm C)  batch samples of L, --steps-b steps of CE(label set) + 0.25 * hazard (train_bc's total_loss
                       terms) at lambda 1.0, Adam 1e-4 constant; the value head is not trained.

Losses (fp32 under AMP):
    L_TD      double DQN on every realised transition (L and X): target y = ret + disc * Q_target(s', a*) with a* the
              online net's masked argmax logit at s' (rl_targets.nstep_targets: the time-based n-step window ending at
              the first decision >= 30 game-s or at 32 decisions; y = ret when the window ends in a death, done), and
              Q_target the Polyak (0.005 per step) target net; Huber(delta 1) on (y - Q(s, a_sent)) / 10 trips,
              averaged over the samples with a target. A decision with no target (rl_targets valid False: the last
              decision of a truncated game) or whose sent move is illegal under its frame's mask has no TD term.
    CE        model.bc_loss of the label set (train_bc's target: equivalent_set of the teacher's intended move),
              weighted by train_bc's bc_weight (0 for weak games and eps intended waits; X samples carry 0).
    L_margin  labelled samples, the same bc_weight: max over legal a of (Q(s, a) + m(a)) - max over the label set of
              Q(s, a), with m(a) = 2 trips for a legal move outside equivalent_set(label) and 0 inside it and for the
              point tools (light, roundabout, remove; the report's "smaller or zero margins" for tools the teacher
              never demonstrates). V and the max cancel, so with tau 1 this is a 2-logit margin.
    CQL       on X's greedy samples only (explore_B == 0): logsumexp over legal Q - Q(s, a_sent) = CE of the sent move
              (at tau 1), weight 0.1.
    hazard    model.hazard_loss on every sample, weight 0.25 (both pools; phase A has none).

Samples carry (s_k: planes, globals with the PrevAction rebuilt along the game's decisions, legal mask, from
--mask-cache when given; the move sent a_k; the label set or none; s_next = the frame, PrevAction and mask of the
window's next decision, its mask bit-packed until the GPU, mode q only; ret, disc, done; the explore flag). Labelled samples are
train_bc.make_sample's (a decision whose intended move is illegal is skipped and counted, R12). X games with
point_tool_frames > 0 are held back (R33; listed in config.json). Each worker streams its share of each pool as
train_bc does (POOL files at a time, shuffled together; uniform within a pool, no prioritised replay).

Monitors in metrics.jsonl ("train" rows every --log-every steps): td_loss_window_mean (the mean of the per-step TD
loss over every step of the window, never one batch), the window means of Q(s, a_data) over the TD samples
(q_data_mean), the n-step target (target_mean), V (v_mean) and the action gap (top-1 minus top-2 legal Q), the
losses, lambdas, LR, grad norm, rates and sample counts; every --monitor-every (2,000) steps rho and rho_raw (phase B
only; rho = ||d(lambda_TD L_TD)/d logits|| / ||d(lambda CE + lambda L_margin)/d logits|| on one fixed batch of 32 L +
32 X samples drawn once with seed 0; rho_raw the same with every lambda 1) and, with --eval-heldout, policy_change
= the share of a fixed 2,000-decision HELDOUT non-wait subsample (heldout_subsample, seed 0) whose masked argmax is
not in equivalent_set(W's argmax). A monitor step that is not a log step writes a "monitor" row.

Refused before anything is written (exit 2): --setting other than B; --mode q without --td-weight or with W outside
[1, 10], or without --explore; --explore, --steps-a or --td-weight with --mode bc; training files from DEV, SMOKE
(tests: --allow-smoke), FINAL, HELDOUT, an avoided block or no block (train_bc.check_training_seeds); any file in a
dagger-* or pilot-panel-* wave folder; kind online or dagger in --labelled; any kind but online in --explore; eps
files without the current perturb_scheme; --eval-heldout outside seeds.HELDOUT (tests: --allow-nonheldout) or sharing
a seed with the training files; with --explore, an --init-from whose sha256 differs from the collecting model's
model_sha256 in any explore game's meta; a missing or stale mask cache; train_bc.load_init's refusals.

The --out folder gets config.json (version, rl_targets_version, encoder_hash, args, arch "strokeq-q1", net_arch, the
seeds, git), metrics.jsonl, ckpt.pt (online net, Polyak target net, optimiser and its phase, scaler, step) and, at the
end, qnet.export's model.pt (a plain StrokeNet: play and explore load it), q_extra.pt and config.json. --resume
continues from ckpt.pt with the same settings (RESUME_MAY_CHANGE may differ; a resume that finds no ckpt.pt starts
again from the init weights, as train_bc); it is refused when the code changed: another STROKEQ_VERSION,
RL_TARGETS_VERSION, git HEAD, uncommitted changes under strokeq/ or another encoder_hash (no override).

Exit codes: 0 done; 1 a crash; 2 refused; 5 (EXIT_NONFINITE, as train_bc) after --max-nonfinite-windows log windows
in a row with no finite step, before that step's checkpoint; train.ps1 retries neither 2 nor 5.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path

import numpy as np
import torch
import torch.nn.functional as F
from torch.utils.data import DataLoader, IterableDataset, get_worker_info

from strokeq import train_bc as bc  # read only: the loader pieces, refusals and load_init (R45a: not edited)
from strokeq.actions import N_ACTIONS, OFF_GLOBAL, OFF_LIGHT
from strokeq.encode import CHANNELS, GLOBALS_IN, encode
from strokeq.labels import equivalent_set, hazard_maps
from strokeq.mask import legal_mask
from strokeq.model import HAZARD_WEIGHT, StrokeNet, bc_loss, encoder_hash, hazard_loss, load_model, pad_sets
from strokeq.qnet import ARCH, QNet, export, max_legal, net_arch, q_taken
from strokeq.rl_targets import RL_TARGETS_VERSION, nstep_targets
from strokeq.runlog import git_state, write_json
from strokeq.version import STROKEQ_VERSION

LR_A = 1e-3  # phase A: Adam on the value head, TD only
LR = 1e-4  # phase B and mode bc: Adam, constant
GRAD_CLIP = 10.0
POLYAK = 0.005
HUBER_DELTA = 1.0
TD_SCALE = 10.0  # Huber on (target - Q) / 10 trips
MARGIN = 2.0  # trips
LAMBDA_START, LAMBDA_END = 1.0, 0.3  # lambda_BC = lambda_E over phase B
LAMBDA_C = 0.1
TD_WEIGHT_MIN, TD_WEIGHT_MAX = 1.0, 10.0
DEFAULT_STEPS_A = 10_000
RHO_HALF = 32  # the fixed rho batch: 32 L + 32 X
POLICY_N = 2000  # the fixed HELDOUT non-wait subsample
MONITOR_EVERY = 2000
POOL = bc.POOL
SKIPS = bc.SKIPS
LABELLED_KINDS = ("clean", "eps", "weak")
EXPLORE_KIND = "online"
REFUSED_WAVES = ("dagger-", "pilot-panel-")
POOL_KEY = {"L": 0, "X": 1}
WAIT_1 = bc.WAIT_1
EXIT_REFUSED = bc.EXIT_REFUSED
EXIT_NONFINITE = bc.EXIT_NONFINITE
RESUME_MAY_CHANGE = bc.RESUME_MAY_CHANGE
NOT_RUN_ARGS = ("resume",)
_HAZARD_KEYS = bc._HAZARD_KEYS
_POINT = slice(OFF_LIGHT, OFF_GLOBAL)  # light, roundabout, remove


def _git() -> tuple[str, bool]:
    """(HEAD, whether strokeq/ has uncommitted changes)."""
    return git_state(("strokeq",))


# --- games and samples ------------------------------------------------------------------------------------------

class QGame:
    """One loaded game file (train_bc's _Game: the file, its cached masks, hazard labels and PrevActions) plus its
    n-step targets (rl_targets.nstep_targets, setting B; nstep overrides seconds / max_decisions, tests only)."""

    def __init__(self, path: str, mask_cache: str | None = None, nstep: dict | None = None):
        self.bc_game = bc._Game(path, "B", mask_cache)
        self.gf, self.masks, self.hz, self.prevs = (self.bc_game.gf, self.bc_game.masks, self.bc_game.hz,
                                                    self.bc_game.prevs)
        self.kind = str(self.gf.meta.get("kind"))
        self.targets = nstep_targets(self.gf, "B", **(nstep or {}))

    def frame_mask(self, k: int):
        fi = int(self.gf.decisions["B"][k, 0])
        frame = self.gf.frame(fi)
        mask = legal_mask(frame, "B") if self.masks is None else self.masks.mask(fi, frame, "B")
        return frame, mask


def load_q_game(path: str, mask_cache: str | None = None, nstep: dict | None = None) -> QGame:
    try:
        return QGame(path, mask_cache, nstep)
    except Exception as e:  # noqa: BLE001 - re-raised with the game file
        raise RuntimeError(f"could not load game file {path}: {e!r}") from e


def make_q_sample(game: QGame, k: int, flood: bool, pool: str, need_next: bool = True) -> tuple[dict | None, str]:
    """Decision k of game as a sample of pool "L" (labelled: train_bc.make_sample's sample, or (None, reason)) or
    "X" (online: no label, bc_weight 0), plus the move sent and its TD fields (see the module doc). need_next False
    (mode bc, which has no TD term) leaves the next state out, so the BC arm's workers do not encode it."""
    if pool == "L":
        s, why = bc.make_sample(game.bc_game, k, "B", flood)
        if s is None:
            return None, why
        explore = 0
    else:
        frame, mask = game.frame_mask(k)
        planes, glob = encode(frame, game.prevs[k], flood)
        hazard, hazard_w = hazard_maps(game.hz, k)
        s = {"planes": planes, "glob": glob, "mask": mask, "target": np.zeros(0, dtype=np.int64),
             "burst": np.zeros(0, dtype=np.int64), "intended": -1, "hazard": hazard, "hazard_w": hazard_w,
             "bc_weight": 0.0, "bc0": "", "kind": game.kind, "mask_cached": game.masks is not None}
        for key in _HAZARD_KEYS:
            s[key] = float(game.hz[key][k])
        explore = int(game.gf.explore[k]) if game.gf.explore is not None else 0
    mask = s["mask"]
    a = int(game.gf.decisions["B"][k, 1])
    legal = 0 <= a < len(mask) and bool(mask[a])
    t = game.targets
    td_ok = bool(t["valid"][k]) and legal
    s.update(action=a if legal else 0, td_ok=td_ok, sent_illegal=not legal, ret=float(t["ret"][k]),
             disc=float(t["disc"][k]), done=bool(t["done"][k]), explore=explore, pool=pool,
             cql_w=1.0 if pool == "X" and explore == 0 and legal else 0.0, has_next=False)
    m = int(t["next_idx"][k])
    if need_next and td_ok and m >= 0:
        nframe, nmask = game.frame_mask(m)
        n_planes, n_glob = encode(nframe, game.prevs[m], flood)
        s.update(has_next=True, next_planes=n_planes, next_glob=n_glob, next_mask=np.packbits(nmask))
    return s, ""


def collate_q(samples: list[dict]) -> dict:
    out = {key: torch.from_numpy(np.stack([s[key] for s in samples]))
           for key in ("planes", "glob", "mask", "hazard", "hazard_w")}
    out["target"] = pad_sets([s["target"] for s in samples])
    out["burst"] = pad_sets([s["burst"] for s in samples])
    out["intended"] = torch.as_tensor([s["intended"] for s in samples], dtype=torch.int64)
    for key in _HAZARD_KEYS:
        out[key] = torch.as_tensor([s[key] for s in samples], dtype=torch.float32)
    out["bc_weight"] = torch.as_tensor([s["bc_weight"] for s in samples], dtype=torch.float32)
    out["cql_w"] = torch.as_tensor([s["cql_w"] for s in samples], dtype=torch.float32)
    out["action"] = torch.as_tensor([s["action"] for s in samples], dtype=torch.int64)
    out["td_ok"] = torch.as_tensor([s["td_ok"] for s in samples], dtype=torch.bool)
    out["ret"] = torch.as_tensor([s["ret"] for s in samples], dtype=torch.float32)
    out["disc"] = torch.as_tensor([s["disc"] for s in samples], dtype=torch.float32)
    out["done"] = torch.as_tensor([s["done"] for s in samples], dtype=torch.bool)
    out["explore"] = torch.as_tensor([s["explore"] for s in samples], dtype=torch.bool)
    out["is_l"] = torch.as_tensor([s["pool"] == "L" for s in samples], dtype=torch.bool)
    nxt = [j for j, s in enumerate(samples) if s["has_next"]]
    out["next_pos"] = torch.as_tensor(nxt, dtype=torch.int64)
    if nxt:
        out["next_planes"] = torch.from_numpy(np.stack([samples[j]["next_planes"] for j in nxt]))
        out["next_glob"] = torch.from_numpy(np.stack([samples[j]["next_glob"] for j in nxt]))
        out["next_mask"] = torch.from_numpy(np.stack([samples[j]["next_mask"] for j in nxt]))
    for why in SKIPS:
        out["skip_" + why] = sum(s.get("skip_" + why, 0) for s in samples)
    out["kind"] = [s["kind"] for s in samples]
    out["pool"] = [s["pool"] for s in samples]
    out["sent_illegal"] = sum(bool(s["sent_illegal"]) for s in samples)
    out["mask_cached"] = sum(bool(s.get("mask_cached")) for s in samples)
    return out


def unpack_mask(packed: torch.Tensor, n: int = N_ACTIONS) -> torch.Tensor:
    """np.packbits rows (big bit order) -> [rows, n] bool, on packed's device."""
    shifts = torch.arange(7, -1, -1, device=packed.device, dtype=torch.uint8)
    bits = (packed.unsqueeze(-1) >> shifts) & 1
    return bits.reshape(len(packed), -1)[:, :n].bool()


def _samples(items, pool: str, wid: int, nw: int, seed: int, flood: bool, mask_cache: str | None,
             train: bool = True, nstep: dict | None = None, need_next: bool = True):
    """The samples of pool's items for worker wid of nw, as train_bc.DecisionStream streams them (POOL files at a
    time, their decisions shuffled together, reshuffled each pass); each carries the skips since the previous one."""
    mine = bc._shard(items, wid, nw)
    if not mine:
        return
    skipped = dict.fromkeys(SKIPS, 0)
    epoch = 0
    while True:
        rng = np.random.default_rng([seed, POOL_KEY[pool], wid, epoch])
        order = rng.permutation(len(mine)) if train else np.arange(len(mine))
        pool_n = POOL if train else 1
        yielded = 0
        for start in range(0, len(order), pool_n):
            group = [mine[j] for j in order[start:start + pool_n]]
            games = [load_q_game(p, mask_cache, nstep) for p, _ in group]
            pairs = [(g, int(k)) for g, (_, ks) in enumerate(group) for k in ks]
            if train:
                pairs = [pairs[j] for j in rng.permutation(len(pairs))]
            for g, k in pairs:
                try:
                    sample, why = make_q_sample(games[g], k, flood, pool, need_next)
                except Exception as e:  # noqa: BLE001 - re-raised with the game and decision, never skipped
                    raise RuntimeError(f"make_q_sample failed on {group[g][0]} decision k={k}: {e!r}") from e
                if sample is None:
                    skipped[why] += 1
                    continue
                for w in SKIPS:
                    sample["skip_" + w] = skipped[w]
                skipped = dict.fromkeys(SKIPS, 0)
                yielded += 1
                yield sample
        if not train:
            return
        if not yielded:
            raise RuntimeError(f"worker {wid}: every decision of its {len(mine)} {pool} files was skipped")
        epoch += 1


def _take(gen, n: int) -> list[dict]:
    out = []
    for s in gen:
        out.append(s)
        if len(out) == n:
            return out
    raise RuntimeError(f"a sample stream ended after {len(out)} of {n} samples")


class QBatchStream(IterableDataset):
    """Endless collated batches: n_l samples of the labelled items then n_x of the exploration items per batch,
    each worker streaming its own share of both pools."""

    def __init__(self, l_items, x_items, n_l: int, n_x: int, flood: bool, seed: int, mask_cache: str | None,
                 td: bool | None = None):
        self.l_items, self.x_items, self.n_l, self.n_x = l_items, x_items, n_l, n_x
        self.td = (n_x > 0) if td is None else bool(td)
        self.flood, self.seed = flood, seed
        self.mask_cache = str(mask_cache) if mask_cache else None

    def __iter__(self):
        info = get_worker_info()
        wid, nw = (info.id, info.num_workers) if info is not None else (0, 1)
        need_next = self.td  # mode q has TD (with or without an X share: --no-explore); mode bc does not
        gl = _samples(self.l_items, "L", wid, nw, self.seed, self.flood, self.mask_cache, need_next=need_next)
        gx = _samples(self.x_items, "X", wid, nw, self.seed, self.flood, self.mask_cache) if self.n_x else None
        while True:
            part = _take(gl, self.n_l) + (_take(gx, self.n_x) if gx is not None else [])
            yield collate_q(part)


def make_loader(l_items, x_items, n_l: int, n_x: int, flood: bool, workers: int, seed: int,
                mask_cache: str | None, pin: bool = False, td: bool | None = None) -> DataLoader:
    extra = {"worker_init_fn": bc._worker_init, "prefetch_factor": 4} if workers else {}
    return DataLoader(QBatchStream(l_items, x_items, n_l, n_x, flood, seed, mask_cache, td), batch_size=None,
                      num_workers=workers, pin_memory=pin, **extra)


def rho_batch(l_items, x_items, flood: bool, mask_cache: str | None) -> dict:
    """The fixed rho batch: the first RHO_HALF samples of each pool's stream with seed 0, in this process (so it
    does not depend on --workers or --seed)."""
    if not x_items:  # --no-explore (P-nox): the whole rho batch from L
        return collate_q(_take(_samples(l_items, "L", 0, 1, 0, flood, mask_cache), 2 * RHO_HALF))
    part = _take(_samples(l_items, "L", 0, 1, 0, flood, mask_cache), RHO_HALF)
    part += _take(_samples(x_items, "X", 0, 1, 0, flood, mask_cache), RHO_HALF)
    return collate_q(part)


# --- losses -----------------------------------------------------------------------------------------------------

def lam(step_b: int, n_b: int) -> float:
    """lambda_BC = lambda_E at phase-B step step_b (1-based) of n_b: linear from 1.0 to 0.3."""
    if n_b <= 1:
        return LAMBDA_START
    return LAMBDA_START + (LAMBDA_END - LAMBDA_START) * (step_b - 1) / (n_b - 1)


def weights_for(phase: str, step_b: int = 1, n_b: int = 1, td_weight: float = 1.0) -> dict:
    """The loss weights of a step: phase A TD only; phase B (mode q) the full loss; phase C (mode bc) BC + hazard."""
    if phase == "A":
        return {"td": 1.0}
    if phase == "C":
        return {"bc": 1.0, "hazard": HAZARD_WEIGHT}
    lb = lam(step_b, n_b)
    return {"td": float(td_weight), "bc": lb, "margin": lb, "cql": LAMBDA_C, "hazard": HAZARD_WEIGHT}


def margin_loss(logits: torch.Tensor, mask: torch.Tensor, target_sets: torch.Tensor, weight: torch.Tensor,
                tau=1.0) -> torch.Tensor:
    """The set-valued large-margin loss (module doc), bc_weight-weighted mean; 0 when no sample has weight."""
    z = logits.float().masked_fill(~mask, float("-inf")) * float(tau)
    in_e = torch.zeros_like(mask)
    rows, cols = (target_sets >= 0).nonzero(as_tuple=True)  # never the -1 padding (a scatter of it would hit 0)
    in_e[rows, target_sets[rows, cols]] = True
    in_e &= mask
    m = torch.full_like(z, MARGIN)
    m[:, _POINT] = 0.0
    m = m.masked_fill(in_e, 0.0)
    per = (z + m).max(dim=1).values - z.masked_fill(~in_e, float("-inf")).max(dim=1).values
    w = weight.float()
    keep = (w > 0) & in_e.any(dim=1)
    per = torch.where(keep, per, torch.zeros_like(per))
    return (per * w).sum() / torch.where(keep, w, torch.zeros_like(w)).sum().clamp(
        min=torch.finfo(torch.float32).tiny)


def td_terms(qnet: QNet, target: QNet, b: dict, v: torch.Tensor, logits: torch.Tensor, mask: torch.Tensor,
             amp: bool, device: torch.device) -> tuple[torch.Tensor, dict]:
    """(L_TD, stats): the Huber TD loss over the samples with a target, and Q(s, a_data) / target sums."""
    ok = b["td_ok"]
    q_sa = q_taken(v, logits, mask, b["action"], qnet.tau)
    with torch.no_grad():
        y = b["ret"].float().clone()
        pos = b["next_pos"]
        if len(pos):
            n_mask = unpack_mask(b["next_mask"], mask.shape[1])
            with torch.autocast(device_type=device.type, dtype=torch.float16, enabled=amp):
                online = qnet.features(b["next_planes"], b["next_glob"])
                tgt = target.features(b["next_planes"], b["next_glob"])
            a_star = online["logits"].float().masked_fill(~n_mask, float("-inf")).argmax(dim=1)
            q_next = q_taken(target.value(tgt["pooled"]), tgt["logits"].float(), n_mask, a_star, target.tau)
            y[pos] = y[pos] + b["disc"][pos].float() * q_next
    per = F.huber_loss(q_sa / TD_SCALE, y / TD_SCALE, reduction="none", delta=HUBER_DELTA)
    per = torch.where(ok, per, torch.zeros_like(per))
    n = ok.sum()
    loss = per.sum() / n.clamp(min=1)
    with torch.no_grad():
        okf = ok.float()
        stats = {"td_n": int(n), "q_sum": float((torch.where(ok, q_sa, torch.zeros_like(q_sa)) * okf).sum()),
                 "y_sum": float((torch.where(ok, y, torch.zeros_like(y)) * okf).sum())}
    return loss, stats


def grad_ratio(x: torch.Tensor, num: torch.Tensor, den: torch.Tensor) -> float:
    """||d num / d x|| / ||d den / d x|| (both losses must depend on the tensor x; the graph is kept)."""
    g_num = torch.autograd.grad(num, x, retain_graph=True, allow_unused=True)[0]
    g_den = torch.autograd.grad(den, x, retain_graph=True, allow_unused=True)[0]
    n_num = float(g_num.double().norm()) if g_num is not None else 0.0  # float64: ~1e7 entries per batch
    n_den = float(g_den.double().norm()) if g_den is not None else 0.0
    return n_num / n_den if n_den > 0 else float("inf")


def rho_on_batch(qnet: QNet, target: QNet, batch: dict, device: torch.device, td_weight: float,
                 lam_b: float) -> tuple[float, float]:
    """(rho, rho_raw) on the fixed batch (fp32): the gradient norms with respect to the logits tensor of
    td_weight * L_TD and of lam_b * (CE + L_margin); rho_raw with every weight 1."""
    b = bc._to(batch, device)
    out = qnet.features(b["planes"], b["glob"])
    logits = out["logits"].float()
    v = qnet.value(out["pooled"])
    td, _ = td_terms(qnet, target, b, v, logits, b["mask"], False, device)
    pol = (bc_loss(logits, b["mask"], b["target"], weight=b["bc_weight"])
           + margin_loss(logits, b["mask"], b["target"], b["bc_weight"], qnet.tau))
    raw = grad_ratio(logits, td, pol)
    return float(td_weight) / float(lam_b) * raw, raw


# --- the training step ------------------------------------------------------------------------------------------

def make_optimizer(qnet: QNet, phase: str) -> torch.optim.Optimizer:
    """Adam for the phase's parameters (requires_grad set to match, which polyak reads): A the value head at 1e-3;
    B every weight at 1e-4; C (mode bc) the StrokeNet at 1e-4."""
    train_base, train_v = {"A": (False, True), "B": (True, True), "C": (True, False)}[phase]
    qnet.base.requires_grad_(train_base)
    qnet.value_head.requires_grad_(train_v)
    params = [p for p in qnet.parameters() if p.requires_grad]
    return torch.optim.Adam(params, lr=LR_A if phase == "A" else LR)


def make_target(qnet: QNet) -> QNet:
    """A fresh QNet (its own trunk and hook) holding qnet's weights, frozen."""
    t = QNet(StrokeNet(**net_arch(qnet.base)), tau=float(qnet.tau)).to(next(qnet.parameters()).device)
    t.load_state_dict(qnet.state_dict())
    t.requires_grad_(False)
    return t


@torch.no_grad()
def polyak(target: QNet, online: QNet, tau: float = POLYAK) -> None:
    """target <- (1 - tau) target + tau online, for the weights the online net is training (requires_grad)."""
    for tp, op in zip(target.parameters(), online.parameters()):
        if op.requires_grad:
            tp.mul_(1.0 - tau).add_(op.detach(), alpha=tau)


def _train_step(qnet: QNet, target: QNet | None, opt, scaler, batch: dict, device: torch.device, amp: bool,
                phase: str, w: dict) -> dict:
    b = bc._to(batch, device)
    with torch.autocast(device_type=device.type, dtype=torch.float16, enabled=amp):
        if phase == "A":
            with torch.no_grad():
                out = qnet.features(b["planes"], b["glob"])
        else:
            out = qnet.features(b["planes"], b["glob"])
    logits, mask = out["logits"].float(), b["mask"]
    v = qnet.value(out["pooled"])
    zero = logits.new_zeros(())
    m: dict = {}
    loss = zero
    if w.get("td"):
        td, stats = td_terms(qnet, target, b, v, logits, mask, amp, device)
        loss = loss + w["td"] * td
        m.update(td=td.item(), **stats)
    if w.get("bc"):
        bcl = bc_loss(logits, mask, b["target"], weight=b["bc_weight"])
        loss = loss + w["bc"] * bcl
        m["bc"], m["bc_weight_sum"] = bcl.item(), float(b["bc_weight"].sum())
    if w.get("margin"):
        mg = margin_loss(logits, mask, b["target"], b["bc_weight"], qnet.tau)
        loss = loss + w["margin"] * mg
        m["margin"] = mg.item()
    if w.get("cql"):
        cq = bc_loss(logits, mask, b["action"][:, None], weight=b["cql_w"])
        loss = loss + w["cql"] * cq
        m["cql"] = cq.item()
    if w.get("hazard"):
        hz = hazard_loss(out, b)
        loss = loss + w["hazard"] * hz
        m["hazard"] = hz.item()
    params = [p for g in opt.param_groups for p in g["params"]]
    opt.zero_grad(set_to_none=True)
    scaler.scale(loss).backward()
    scaler.unscale_(opt)
    grad_norm = torch.nn.utils.clip_grad_norm_(params, GRAD_CLIP)
    if amp or torch.isfinite(grad_norm):  # AMP skips a non-finite step itself; on CPU it is skipped here
        scaler.step(opt)
    scaler.update()
    with torch.no_grad():
        z = logits.masked_fill(~mask, float("-inf"))
        top = z.topk(2, dim=1).values
        gap = (top[:, 0] - top[:, 1]) * float(qnet.tau)
        gap = gap[torch.isfinite(gap)]
        m.update(loss=loss.item(), grad_norm=grad_norm.item(), v=float(v.mean()),
                 action_gap=float(gap.mean()) if len(gap) else None)
    return m


# --- the fixed HELDOUT subsample and the policy change rate ----------------------------------------------------

def heldout_subsample(paths, n: int = POLICY_N, seed: int = 0) -> list[tuple[str, int]]:
    """(path, decision) of n decisions drawn without replacement (default_rng(seed)) from the setting-B decisions of
    the game files whose intended action is a command (not a wait; the "non-wait" decisions), listed in path then
    decision order; every candidate when there are fewer than n."""
    cands = []
    for p in sorted(map(str, paths)):
        with np.load(p) as z:
            intended = z["intended_B"]
        cands.extend((p, int(k)) for k in np.flatnonzero((intended >= 0) & (intended < WAIT_1)))
    if len(cands) <= n:
        return cands
    pick = np.random.default_rng(seed).choice(len(cands), size=n, replace=False)
    return [cands[j] for j in sorted(pick)]


@torch.no_grad()
def scan(model, subsample, flood: bool, mask_cache: str | None = None, device="cpu", want_sets: bool = False,
         batch: int = 64):
    """(masked argmax of model's logits per subsample decision [n], and with want_sets the equivalent_set of each
    argmax, else None). model is a StrokeNet (or anything returning "logits")."""
    device = torch.device(device)
    amp = device.type == "cuda"
    by_path: dict[str, list[int]] = {}
    for p, k in subsample:
        by_path.setdefault(p, []).append(k)
    args, sets, pend = [], [] if want_sets else None, []

    def flush():
        if not pend:
            return
        planes = torch.from_numpy(np.stack([x[0] for x in pend])).to(device)
        glob = torch.from_numpy(np.stack([x[1] for x in pend])).to(device)
        mask = torch.from_numpy(np.stack([x[2] for x in pend])).to(device)
        with torch.autocast(device_type=device.type, dtype=torch.float16, enabled=amp):
            logits = model(planes, glob)["logits"].float()
        a = logits.masked_fill(~mask, float("-inf")).argmax(dim=1).cpu().numpy()
        for (_, _, m, frame), ai in zip(pend, a):
            args.append(int(ai))
            if want_sets:
                sets.append(equivalent_set(frame, int(ai), mask=m))
        pend.clear()

    for p, ks in by_path.items():
        game = bc._load_game(p, "B", mask_cache)
        for k in ks:
            fi = int(game.gf.decisions["B"][k, 0])
            frame = game.gf.frame(fi)
            m = legal_mask(frame, "B") if game.masks is None else game.masks.mask(fi, frame, "B")
            planes, glob = encode(frame, game.prevs[k], flood)
            pend.append((planes, glob, m, frame if want_sets else None))
            if len(pend) == batch:
                flush()
    flush()
    return np.asarray(args, dtype=np.int64), sets


def policy_change_rate(argmax, ref_sets) -> float | None:
    """The share of decisions whose argmax is not in its reference set (equivalent_set of the reference model's
    argmax); None for no decisions."""
    argmax = list(argmax)
    if len(argmax) != len(ref_sets):
        raise ValueError(f"{len(argmax)} argmaxes for {len(ref_sets)} reference sets")
    if not argmax:
        return None
    return float(np.mean([int(a) not in set(np.asarray(s).tolist()) for a, s in zip(argmax, ref_sets)]))


# --- refusals ---------------------------------------------------------------------------------------------------

def _index(sources, what: str) -> list:
    try:
        refs = bc.index_games(bc.list_games(sources), "B")
    except (ValueError, FileNotFoundError) as e:
        raise SystemExit(f"{what}: {e}") from None
    if not refs:
        raise SystemExit(f"{what}: no game files")
    return refs


def check_waves(refs, what: str) -> None:
    """SystemExit for files in a dagger-* or pilot-panel-* wave folder (no DAgger wave and no panel enters a pilot
    pool)."""
    bad = sorted({bc.wave_of(r.path) for r in refs if bc.wave_of(r.path).startswith(REFUSED_WAVES)})
    if bad:
        raise SystemExit(f"{what}: files of the waves {bad} (dagger-* and pilot-panel-* waves never train here)")


def check_pool_kinds(refs, what: str, allowed: tuple[str, ...]) -> None:
    bad = sorted({r.kind for r in refs if r.kind not in allowed})
    if bad:
        raise SystemExit(f"{what}: files of kind {', '.join(bad)} (this pool takes kind "
                         f"{' / '.join(allowed)} only; e.g. kind online is exploration data, never labelled)")


def explore_model_shas(refs) -> dict[str, list[int]]:
    """{model_sha256 of the collecting model: seeds} over the explore files' meta."""
    out: dict[str, list[int]] = {}
    for r in refs:
        with np.load(r.path) as z:
            meta = json.loads(z["meta"].tobytes().decode("utf-8"))
        out.setdefault(str(meta.get("model_sha256")), []).append(r.seed)
    return out


def check_args(args) -> None:
    if args.mode == "q":
        if args.td_weight is None:
            raise SystemExit("--mode q needs --td-weight W (1 <= W <= 10: the probe's lambda_TD)")
        if not TD_WEIGHT_MIN <= args.td_weight <= TD_WEIGHT_MAX:
            raise SystemExit(f"--td-weight {args.td_weight} is outside [{TD_WEIGHT_MIN:g}, {TD_WEIGHT_MAX:g}]")
        if not args.explore and not args.no_explore:
            raise SystemExit("--mode q needs --explore (the exploration pool X), or --no-explore for P-nox")
        if args.explore and args.no_explore:
            raise SystemExit("--explore and --no-explore exclude each other")
        if args.batch < 2:
            raise SystemExit("--mode q needs --batch >= 2 (half from each pool)")
    else:
        given = [f for f, v in (("--explore", args.explore), ("--steps-a", args.steps_a),
                                ("--td-weight", args.td_weight), ("--no-explore", args.no_explore or None))
                 if v is not None]
        if given:
            raise SystemExit(f"{', '.join(given)}: only with --mode q")
    if args.steps_b < 0 or (args.steps_a or 0) < 0:
        raise SystemExit("--steps-a and --steps-b must be >= 0")
    if args.monitor_every < 1:
        raise SystemExit("--monitor-every must be >= 1")


def resume_problems(config: dict, git: str, dirty: bool, enc: str) -> list[str]:
    """Why resuming config's run on this code crosses a code change (never overridable here)."""
    last = config["resumes"][-1] if config.get("resumes") else config
    problems = []
    if config.get("version") != STROKEQ_VERSION:
        problems.append(f"the run is STROKEQ_VERSION {config.get('version')!r}, this code is {STROKEQ_VERSION!r}")
    if config.get("rl_targets_version") != RL_TARGETS_VERSION:
        problems.append(f"the run is RL_TARGETS_VERSION {config.get('rl_targets_version')!r}, this code is "
                        f"{RL_TARGETS_VERSION!r}")
    if git != last.get("git"):
        problems.append(f"git HEAD {git[:12] or '?'} is not the run's {str(last.get('git'))[:12]}")
    if dirty:
        problems.append("strokeq/ has uncommitted changes")
    if enc != last.get("encoder_hash", config.get("encoder_hash")):
        problems.append(f"encoder_hash {enc[:12]}.. is not the run's {str(config.get('encoder_hash'))[:12]}")
    return problems


# --- main -------------------------------------------------------------------------------------------------------

def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m strokeq.train_q", description=__doc__.split("\n\n")[0])
    p.add_argument("--mode", choices=("q", "bc"), required=True)
    p.add_argument("--init-from", required=True, help="W's model.pt (a train_bc model)")
    p.add_argument("--labelled", nargs="+", required=True, help="labelled pool L: wave folders and/or game files")
    p.add_argument("--explore", nargs="+", default=None, help="exploration pool X (--mode q): kind online waves")
    p.add_argument("--no-explore", action="store_true",
                   help="--mode q without X (the descriptive P-nox arm): every batch from L, TD on L only, no CQL")
    p.add_argument("--steps-a", type=int, default=None, help=f"phase A steps (--mode q; default {DEFAULT_STEPS_A})")
    p.add_argument("--steps-b", type=int, required=True, help="phase B steps (--mode q) or BC steps (--mode bc)")
    p.add_argument("--td-weight", type=float, default=None, help="lambda_TD (--mode q, required; 1 <= W <= 10)")
    p.add_argument("--batch", type=int, default=64)
    p.add_argument("--workers", type=int, default=8)
    p.add_argument("--setting", choices=("B",), default="B")
    p.add_argument("--flood", type=int, choices=(0, 1), default=1)
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--mask-cache", default=None, help="sidecar mask cache root (strokeq.maskcache)")
    p.add_argument("--eval-heldout", default=None, help="HELDOUT wave for the policy change monitor")
    p.add_argument("--log-every", type=int, default=200)
    p.add_argument("--ckpt-every", type=int, default=2000)
    p.add_argument("--out", required=True)
    p.add_argument("--resume", action="store_true")
    p.add_argument("--device", default="cuda" if torch.cuda.is_available() else "cpu")
    p.add_argument("--max-nonfinite-windows", type=int, default=3)
    p.add_argument("--allow-legacy", action="store_true", help="let --init-from load an older model version")
    p.add_argument("--allow-smoke", action="store_true", help=argparse.SUPPRESS)  # tests: SMOKE training files
    p.add_argument("--allow-nonheldout", action="store_true", help=argparse.SUPPRESS)  # tests: a SMOKE stand-in
    p.add_argument("--monitor-every", type=int, default=MONITOR_EVERY, help=argparse.SUPPRESS)  # the probe: 100
    return p


def _append(path: Path, row: dict) -> None:
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(row) + "\n")


def _mean(values) -> float | None:
    vals = [v for v in values if v is not None]
    return float(np.mean(vals)) if vals else None


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    check_args(args)
    q_mode = args.mode == "q"
    steps_a = (args.steps_a if args.steps_a is not None else DEFAULT_STEPS_A) if q_mode else 0
    total = steps_a + args.steps_b
    run_args = {k: v for k, v in vars(args).items() if k not in NOT_RUN_ARGS}
    out = Path(args.out)
    config_path, ckpt_path, metrics_path = out / "config.json", out / "ckpt.pt", out / "metrics.jsonl"
    device = torch.device(args.device)
    amp = device.type == "cuda"
    flood = bool(args.flood)

    l_refs = _index(args.labelled, "--labelled")
    check_waves(l_refs, "--labelled")
    check_pool_kinds(l_refs, "--labelled", LABELLED_KINDS)
    bc.check_training_seeds(l_refs, args.allow_smoke)
    bc.check_perturb_scheme(l_refs)
    x_refs, held_back = [], []
    if q_mode and not args.no_explore:
        x_all = _index(args.explore, "--explore")
        check_waves(x_all, "--explore")
        check_pool_kinds(x_all, "--explore", (EXPLORE_KIND,))
        bc.check_training_seeds(x_all, args.allow_smoke)
        held_back = sorted(r.seed for r in x_all if r.point_tool_frames > 0)  # R33
        x_refs = [r for r in x_all if r.point_tool_frames == 0]
        if not x_refs:
            raise SystemExit(f"--explore: every one of the {len(x_all)} games has point_tool_frames > 0 (R33)")
    heldout = None
    if args.eval_heldout:
        try:
            heldout = bc.index_games(bc.list_games([bc._wave(args.eval_heldout)]), "B")
        except (ValueError, FileNotFoundError) as e:
            raise SystemExit(f"--eval-heldout: {e}") from None
        bc.check_kinds(heldout, "--eval-heldout")
        bc.check_heldout(heldout, args.allow_nonheldout)
        bc.check_perturb_scheme(heldout)
        shared = sorted({r.seed for r in heldout} & {r.seed for r in l_refs + x_refs})
        if shared:
            raise SystemExit(f"held-out seeds also in the training files: {shared[:10]}")
    if args.mask_cache:
        bc.check_mask_cache(args.mask_cache, [r.path for r in l_refs + x_refs + (heldout or [])])

    arch = {"in_ch": len(CHANNELS), "n_glob": len(GLOBALS_IN), "width": 32, "levels": 4}
    init_state, init_from = bc.load_init(args.init_from, arch, args.allow_legacy,
                                         [r.seed for r in heldout] if heldout else [])
    if q_mode:
        shas = explore_model_shas(x_refs)
        wrong = {s: seeds for s, seeds in shas.items() if s != init_from["sha256"]}
        if wrong:
            sha, seeds_ = next(iter(wrong.items()))
            raise SystemExit(f"--init-from sha256 {init_from['sha256'][:12]}.. is not the collecting model's "
                             f"model_sha256 {sha[:12]}.. of {len(seeds_)} explore games (seeds {seeds_[:5]})")

    l_items, x_items = bc.select(l_refs), bc.select(x_refs)
    git, dirty = _git()
    enc = encoder_hash()
    if config_path.exists():
        if not args.resume:
            raise SystemExit(f"{out} already holds a run; pass --resume to continue it")
        config = json.loads(config_path.read_text(encoding="utf-8"))
        parser = _parser()
        changed = sorted(k for k in config["args"].keys() | run_args.keys() if k not in RESUME_MAY_CHANGE
                         and config["args"].get(k, parser.get_default(k)) != run_args.get(k, parser.get_default(k)))
        if changed:
            raise SystemExit(f"--resume with other settings than {config_path}: {changed}")
        for key, refs in (("labelled_seeds", l_refs), ("explore_seeds", x_refs)):
            if sorted(config.get(key) or []) != sorted(r.seed for r in refs):
                raise SystemExit(f"--resume: the {key.split('_')[0]} files now index other seeds than the run's")
        if config.get("init_from") != init_from:
            raise SystemExit(f"--resume: init_from {init_from} is not the run's {config.get('init_from')}")
        problems = resume_problems(config, git, dirty, enc)
        if problems:
            raise SystemExit(f"--resume refused, the code changed since the run last ran: {'; '.join(problems)}")
    elif args.resume:
        raise SystemExit(f"nothing to resume in {out}")
    else:
        out.mkdir(parents=True, exist_ok=True)
        config = {"version": STROKEQ_VERSION, "rl_targets_version": RL_TARGETS_VERSION, "args": run_args,
                  "arch": ARCH, "net_arch": arch, "seeds": [r.seed for r in l_refs + x_refs],
                  "labelled_seeds": [r.seed for r in l_refs], "explore_seeds": [r.seed for r in x_refs],
                  "held_back_point_tools": held_back, "kinds": sorted({r.kind for r in l_refs + x_refs}),
                  "decisions": {"L": sum(len(ks) for _, ks in l_items), "X": sum(len(ks) for _, ks in x_items)},
                  "steps_a": steps_a, "heldout_seeds": [r.seed for r in heldout] if heldout else None, "git": git,
                  "git_dirty": dirty, "encoder_hash": enc, "init_from": init_from, "resumes": []}
        write_json(config_path, config)

    torch.manual_seed(args.seed)
    base = StrokeNet(**arch)
    base.load_state_dict(init_state)
    qnet = QNet(base).to(device)
    target = make_target(qnet) if q_mode else None

    def phase_of(step: int) -> str:
        return "C" if not q_mode else ("A" if step <= steps_a else "B")

    scaler = torch.amp.GradScaler("cuda", enabled=amp)
    start, skipped, seen = 0, dict.fromkeys(SKIPS, 0), {}
    opt_phase = phase_of(1)
    ckpt = None
    if args.resume and ckpt_path.exists():
        ckpt = torch.load(ckpt_path, map_location=device, weights_only=True)
        qnet.load_state_dict(ckpt["qnet"])
        if target is not None:
            target.load_state_dict(ckpt["target"])
        start = int(ckpt["step"])
        opt_phase = ckpt["opt_phase"]
        skipped = {w: ckpt["skipped"].get(w, 0) for w in SKIPS}
        seen = dict(ckpt.get("seen", {}))
    opt = make_optimizer(qnet, opt_phase)
    if ckpt is not None:
        opt.load_state_dict(ckpt["optimizer"])
        scaler.load_state_dict(ckpt["scaler"])
    if args.resume:
        bc._drop_rows_after(metrics_path, start)
        config["resumes"].append({"step": start, "git": git, "git_dirty": dirty, "encoder_hash": enc})
        write_json(config_path, config)

    def checkpoint(step: int) -> None:
        bc._save({"qnet": qnet.state_dict(), "target": target.state_dict() if target is not None else None,
                  "optimizer": opt.state_dict(), "opt_phase": opt_phase, "scaler": scaler.state_dict(),
                  "step": step, "skipped": skipped, "seen": seen}, ckpt_path)

    monitor = None
    if heldout:
        sub = heldout_subsample([r.path for r in heldout])
        ref = load_model(args.init_from, device=device, allow_legacy=args.allow_legacy)
        _, ref_sets = scan(ref, sub, flood, args.mask_cache, device, want_sets=True)
        del ref
        monitor = (sub, ref_sets)
    fixed = rho_batch(l_items, x_items, flood, args.mask_cache) if q_mode and args.steps_b else None

    n_l = args.batch // 2 if q_mode and not args.no_explore else args.batch
    n_x = args.batch - n_l if q_mode else 0
    qnet.train()
    if start < total:
        batches = iter(make_loader(l_items, x_items, n_l, n_x, flood, args.workers, args.seed + start,
                                   args.mask_cache, pin=amp, td=q_mode))
        window, waited, t_window, counts = [], 0.0, time.perf_counter(), {}
        skipped_window = dict.fromkeys(SKIPS, 0)
        bad_windows = 0
        for step in range(start + 1, total + 1):
            phase = phase_of(step)
            if phase != opt_phase:
                opt_phase = phase
                opt = make_optimizer(qnet, phase)
            step_b = step - steps_a
            w = weights_for(phase, step_b, args.steps_b, args.td_weight or 1.0)
            t0 = time.perf_counter()
            batch = next(batches)
            waited += time.perf_counter() - t0
            for why in SKIPS:
                skipped[why] += batch["skip_" + why]
                skipped_window[why] += batch["skip_" + why]
            part = {"samples_L": sum(p == "L" for p in batch["pool"]), "samples_X": sum(p == "X" for p in batch["pool"]),
                    "bc_samples": int((batch["bc_weight"] > 0).sum()), "explored_X": int(batch["explore"].sum()),
                    "td_samples": int(batch["td_ok"].sum()), "bootstrap_samples": len(batch["next_pos"]),
                    "sent_illegal": batch["sent_illegal"], "mask_cached": batch["mask_cached"]}
            for k, val in part.items():
                counts[k] = counts.get(k, 0) + val
                seen[k] = seen.get(k, 0) + val
            lr = opt.param_groups[0]["lr"]
            window.append(_train_step(qnet, target, opt, scaler, batch, device, amp, phase, w))
            if target is not None:
                polyak(target, qnet)
            log_now = step % args.log_every == 0 or step == total
            mon_now = step % args.monitor_every == 0 or step == total
            row = None
            if log_now:
                elapsed = time.perf_counter() - t_window
                norms = [m["grad_norm"] for m in window if np.isfinite(m["grad_norm"])]
                bc_w = sum(m.get("bc_weight_sum", 0.0) for m in window if "bc" in m)
                tds = [m["td"] for m in window if "td" in m]
                td_n = sum(m.get("td_n", 0) for m in window)
                row = {"kind": "train", "step": step, "phase": phase, "lr": lr, "time": time.time(),
                       "loss": float(np.mean([m["loss"] for m in window])),
                       "td_loss_window_mean": float(np.mean(tds)) if tds else None, "td_steps": len(tds),
                       "bc": float(sum(m["bc"] * m["bc_weight_sum"] for m in window if "bc" in m) / bc_w)
                       if bc_w else None,
                       "margin": _mean(m.get("margin") for m in window), "cql": _mean(m.get("cql") for m in window),
                       "hazard": _mean(m.get("hazard") for m in window),
                       "q_data_mean": sum(m.get("q_sum", 0.0) for m in window) / td_n if td_n else None,
                       "target_mean": sum(m.get("y_sum", 0.0) for m in window) / td_n if td_n else None,
                       "v_mean": _mean(m.get("v") for m in window) if q_mode else None,
                       "action_gap": _mean(m.get("action_gap") for m in window),
                       "lambda_td": w.get("td") if phase == "B" else (1.0 if phase == "A" else None),
                       "lambda_bc": w.get("bc"), "lambda_e": w.get("margin"), "lambda_c": w.get("cql"),
                       "grad_norm": float(np.mean(norms)) if norms else None,
                       "nonfinite_steps": len(window) - len(norms), "steps_per_s": len(window) / elapsed,
                       "samples_per_s": len(window) * args.batch / elapsed, "data_wait": waited / elapsed,
                       "skipped_illegal": sum(skipped.values()), "skipped_label": skipped_window["label"],
                       **counts, "seen": dict(seen)}
                if amp:
                    row["gpu_mem_gb"] = torch.cuda.max_memory_allocated(device) / 1024 ** 3
            if mon_now:
                t_mon = time.perf_counter()
                mon = {}
                if monitor is not None:
                    cur, _ = scan(qnet.base, monitor[0], flood, args.mask_cache, device)
                    mon["policy_change"] = policy_change_rate(cur, monitor[1])
                    mon["policy_n"] = len(cur)
                if fixed is not None and phase == "B" and (step_b % args.monitor_every == 0 or step == total):
                    mon["rho"], mon["rho_raw"] = rho_on_batch(qnet, target, fixed, device, w["td"], w["bc"])
                if mon:
                    mon["monitor_s"] = time.perf_counter() - t_mon
                    if row is not None:
                        row.update(mon)
                    else:
                        _append(metrics_path, {"kind": "monitor", "step": step, "phase": phase, **mon})
            if row is not None:
                _append(metrics_path, row)
                print(json.dumps({k: v for k, v in row.items() if k != "seen"}), flush=True)
                bad_windows = bad_windows + 1 if row["nonfinite_steps"] == len(window) else 0
                if args.max_nonfinite_windows and bad_windows >= args.max_nonfinite_windows:
                    msg = (f"aborted at step {step}: {bad_windows} log windows in a row with no finite step (loss or "
                           "gradients NaN/inf); ckpt.pt keeps the last checkpoint before this window and no model.pt "
                           "is written")
                    _append(metrics_path, {"kind": "abort", "step": step, "reason": "nonfinite", "message": msg})
                    print(msg, file=sys.stderr, flush=True)
                    return EXIT_NONFINITE
                window, waited, t_window, counts = [], 0.0, time.perf_counter(), {}
                skipped_window = dict.fromkeys(SKIPS, 0)
            if step % args.ckpt_every == 0 or step == total:
                checkpoint(step)
        del batches
    export(qnet, out, config)
    return 0


def _cli() -> int:
    """main for the command line: a refusal (SystemExit with a message) prints it and exits EXIT_REFUSED."""
    try:
        return main()
    except SystemExit as e:
        if isinstance(e.code, str):
            print(e.code, file=sys.stderr, flush=True)
            return EXIT_REFUSED
        raise


if __name__ == "__main__":
    sys.exit(_cli())
