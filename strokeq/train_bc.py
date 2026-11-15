"""Behaviour cloning of the teacher's decisions (StrokeNet, set-valued BC loss plus hazard heads) and the G0 metrics.

    python -m strokeq.train_bc --games output/strokeq/games/<waves or .npz files...> --setting B --flood 1
                               --out output/strokeq/models/<name> --steps N --batch 64 [--overfit 2000]
                               [--eval-heldout <wave>] [--workers 4] [--ckpt-every 1000] [--resume]

Each (game file, decision) under the wait setting is one sample: the encoded planes and globals of the decision's
stored frame with the PrevAction rebuilt along the game's decision list from the moves sent (ruling R4); the
frame's legal mask; the target set, equivalent_set of the teacher's intended action (never the random move a
perturbed decision sent); the burst set; and the hazard labels. Masks and target sets are computed in the DataLoader
workers (torch threads 1 per worker). A decision whose intended action is illegal under its frame's mask is skipped
and counted (ruling R12; expected only for perturbed decisions).

Each worker streams its own share of the game files: it loads POOL files at a time, shuffles all their decisions
and yields them, so a file is read once per pass. Training is AdamW at LR with a cosine schedule over --steps, grad
clip GRAD_CLIP and AMP on CUDA. --overfit N trains on the first N decisions of the files (in path order) only.

The --out folder gets config.json (STROKEQ_VERSION, args, model arch, training seeds, git hash), metrics.jsonl (a
"train" row every --log-every steps, then "g0_overfit" / "g0_heldout" rows), ckpt.pt (model, optimiser,
scheduler and scaler state every --ckpt-every steps and at the end), model.pt (the final weights, load_model) and
g0.json. --resume continues from ckpt.pt with the same settings (only RESUME_MAY_CHANGE may differ); rows past the
checkpoint are dropped, and the data stream is reseeded with the step, so a resumed run sees a new order, not a
replay of the old one.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import torch
from torch.utils.data import DataLoader, IterableDataset, get_worker_info

from strokeq import seeds
from strokeq.actions import GLOBALS, OFF_GLOBAL, decode
from strokeq.encode import CHANNELS, GLOBALS_IN, encode
from strokeq.env import PREV0, prev_after
from strokeq.gamefile import read_game
from strokeq.labels import burst_set, equivalent_set, hazard_labels, hazard_maps
from strokeq.mask import legal_mask
from strokeq.model import StrokeNet, pad_sets, total_loss
from strokeq.version import STROKEQ_VERSION

GAMES_DIR = Path("output") / "strokeq" / "games"
LR = 3e-4
GRAD_CLIP = 1.0
POOL = 16  # game files a training worker holds and shuffles together
TOPK = 5
UPGRADES = (OFF_GLOBAL + GLOBALS.index("UPGRADE_0"), OFF_GLOBAL + GLOBALS.index("UPGRADE_1"))
WAIT_1 = OFF_GLOBAL + GLOBALS.index("WAIT_1")  # the waits are the last GLOBALS
# Seed blocks no training file may come from (the smoke block is allowed, for tests).
NOT_FOR_TRAINING = (seeds.HELDOUT, seeds.DEV, seeds.FINAL) + seeds.AVOID
RESUME_MAY_CHANGE = ("workers", "log_every", "ckpt_every")  # run-time knobs a resumed run may change
_REPO = Path(__file__).resolve().parents[1]
_HAZARD_KEYS = ("gameover", "gameover_mask", "trips60", "trips60_mask")


# --- the game index -------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class GameRef:
    path: str
    seed: int
    kind: str
    n: int  # decisions under the setting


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
    file of another STROKEQ_VERSION."""
    refs = []
    for p in paths:
        with np.load(p) as z:
            meta = json.loads(z["meta"].tobytes().decode("utf-8"))
            if meta.get("version") != STROKEQ_VERSION:
                raise ValueError(f"{p}: game file version {meta.get('version')!r}, this code is {STROKEQ_VERSION!r}")
            refs.append(GameRef(str(p), int(meta["seed"]), str(meta["kind"]), len(z[f"decisions_{setting}"])))
    return refs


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
    """One loaded game file and the per-game parts of its samples: hazard labels and the PrevAction before each
    decision (rebuilt from the moves sent, as StrokeEnv sees them)."""

    def __init__(self, path: str, setting: str):
        self.gf = read_game(path)
        self.hz = hazard_labels(self.gf, setting)
        prevs = [PREV0]
        for a in self.gf.decisions[setting][:-1, 1]:
            prevs.append(prev_after(prevs[-1], decode(int(a))))
        self.prevs = prevs


def make_sample(game: _Game, k: int, setting: str, flood: bool) -> tuple[dict | None, str]:
    """Decision k of game as a sample, or (None, reason) when its intended action is illegal under the frame's
    mask; reason is "perturbed" or "other"."""
    gf = game.gf
    frame = gf.frame(gf.decisions[setting][k, 0])
    mask = legal_mask(frame, setting)
    intended = int(gf.intended[setting][k])
    if not mask[intended]:
        return None, "perturbed" if gf.perturbed[setting][k] else "other"
    planes, glob = encode(frame, game.prevs[k], flood)
    hazard, hazard_w = hazard_maps(game.hz, k)
    sample = {"planes": planes, "glob": glob, "mask": mask, "target": equivalent_set(frame, intended, mask=mask),
              "burst": burst_set(gf, setting, k), "intended": intended, "hazard": hazard, "hazard_w": hazard_w}
    for key in _HAZARD_KEYS:
        sample[key] = float(game.hz[key][k])
    return sample, ""


def _shard(items: list[tuple[str, np.ndarray]], wid: int, nw: int) -> list[tuple[str, np.ndarray]]:
    """A worker's share: whole files when there are at least as many files as workers, else every nw-th decision."""
    if len(items) >= nw:
        return items[wid::nw]
    return [(p, ks[wid::nw]) for p, ks in items if len(ks[wid::nw])]


class DecisionStream(IterableDataset):
    """Samples of the given decisions. train: endless, reshuffled each pass (per worker: POOL files at a time, their
    decisions shuffled together); otherwise one pass in file and decision order. Each sample carries the number of
    decisions this worker skipped since its previous sample (skip_perturbed, skip_other)."""

    def __init__(self, items, setting: str, flood: bool, seed: int = 0, train: bool = True):
        self.items, self.setting, self.flood, self.seed, self.train = items, setting, flood, seed, train

    def __iter__(self):
        info = get_worker_info()
        wid, nw = (info.id, info.num_workers) if info is not None else (0, 1)
        mine = _shard(self.items, wid, nw)
        if not mine:
            return
        skipped = {"perturbed": 0, "other": 0}
        epoch = 0
        while True:
            rng = np.random.default_rng([self.seed, wid, epoch])
            order = rng.permutation(len(mine)) if self.train else np.arange(len(mine))
            pool = POOL if self.train else 1
            yielded = 0
            for start in range(0, len(order), pool):
                group = [mine[j] for j in order[start:start + pool]]
                games = [_Game(p, self.setting) for p, _ in group]
                pairs = [(g, int(k)) for g, (_, ks) in enumerate(group) for k in ks]
                if self.train:
                    pairs = [pairs[j] for j in rng.permutation(len(pairs))]
                for g, k in pairs:
                    sample, why = make_sample(games[g], k, self.setting, self.flood)
                    if sample is None:
                        skipped[why] += 1
                        continue
                    sample["skip_perturbed"], sample["skip_other"] = skipped["perturbed"], skipped["other"]
                    skipped = {"perturbed": 0, "other": 0}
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
    out["skip_perturbed"] = sum(s["skip_perturbed"] for s in samples)
    out["skip_other"] = sum(s["skip_other"] for s in samples)
    return out


def _worker_init(_worker_id: int) -> None:
    torch.set_num_threads(1)


def make_loader(items, setting: str, flood: bool, batch: int, workers: int, seed: int, train: bool,
                pin: bool = False) -> DataLoader:
    extra = {"worker_init_fn": _worker_init, "prefetch_factor": 4} if workers else {}
    return DataLoader(DecisionStream(items, setting, flood, seed, train), batch_size=batch, collate_fn=collate,
                      num_workers=workers, pin_memory=pin, **extra)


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
            "grad_norm": grad_norm.item()}


def _save(obj, path: Path) -> None:
    tmp = path.with_name(path.name + ".tmp")
    torch.save(obj, tmp)
    os.replace(tmp, path)


def load_model(path, device="cpu") -> StrokeNet:
    """The StrokeNet saved in model.pt, in eval mode; ValueError if another STROKEQ_VERSION saved it."""
    saved = torch.load(path, map_location=device, weights_only=True)
    if saved["version"] != STROKEQ_VERSION:
        raise ValueError(f"{path}: model version {saved['version']!r}, this code is {STROKEQ_VERSION!r}")
    model = StrokeNet(**saved["arch"]).to(device)
    model.load_state_dict(saved["state_dict"])
    return model.eval()


def _git() -> tuple[str, bool]:
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=_REPO, capture_output=True, text=True, timeout=30)
    dirty = subprocess.run(["git", "status", "--porcelain", "--", "strokeq"], cwd=_REPO, capture_output=True,
                           text=True, timeout=30)
    return head.stdout.strip(), bool(dirty.stdout.strip())


def _wave(name: str) -> Path:
    p = Path(name)
    return p if p.exists() else GAMES_DIR / name


def _append(path: Path, row: dict) -> None:
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(row) + "\n")


def _drop_rows_after(path: Path, step: int) -> None:
    """Keep only the train rows up to step (a resumed run re-logs everything after its checkpoint)."""
    if not path.exists():
        return
    rows = [r for r in map(json.loads, path.read_text(encoding="utf-8").splitlines())
            if r["kind"] == "train" and r["step"] <= step]
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")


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
    p.add_argument("--workers", type=int, default=4)
    p.add_argument("--device", default="cuda" if torch.cuda.is_available() else "cpu")
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--log-every", type=int, default=50)
    p.add_argument("--ckpt-every", type=int, default=1000)
    p.add_argument("--resume", action="store_true", help="continue the run in --out from its ckpt.pt")
    return p


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    run_args = {k: v for k, v in vars(args).items() if k != "resume"}
    out = Path(args.out)
    config_path, ckpt_path, metrics_path = out / "config.json", out / "ckpt.pt", out / "metrics.jsonl"
    device = torch.device(args.device)
    amp = device.type == "cuda"
    flood = bool(args.flood)

    refs = index_games(list_games(args.games), args.setting)
    if not refs:
        raise SystemExit("no game files")
    banned = sorted(r.seed for r in refs if any(r.seed in block for block in NOT_FOR_TRAINING))
    if banned:
        raise SystemExit(f"training files from seeds that must not be trained on: {banned[:10]}")
    items = select(refs, args.overfit)
    if not items:
        raise SystemExit("no decisions to train on")
    heldout = None
    if args.eval_heldout:
        heldout = index_games(list_games([_wave(args.eval_heldout)]), args.setting)
        shared = sorted({r.seed for r in heldout} & {r.seed for r in refs})
        if shared:
            raise SystemExit(f"held-out seeds also in the training files: {shared[:10]}")

    git, dirty = _git()
    arch = {"in_ch": len(CHANNELS), "n_glob": len(GLOBALS_IN), "width": 32, "levels": 4}
    if config_path.exists():
        if not args.resume:
            raise SystemExit(f"{out} already holds a run; pass --resume to continue it")
        config = json.loads(config_path.read_text(encoding="utf-8"))
        changed = sorted(k for k in config["args"].keys() | run_args.keys()
                         if k not in RESUME_MAY_CHANGE and config["args"].get(k) != run_args.get(k))
        if changed:
            raise SystemExit(f"--resume with other settings than {config_path}: {changed}")
    elif args.resume:
        raise SystemExit(f"nothing to resume in {out}")
    else:
        out.mkdir(parents=True, exist_ok=True)
        config = {"version": STROKEQ_VERSION, "args": run_args, "arch": arch, "seeds": [r.seed for r in refs],
                  "kinds": sorted({r.kind for r in refs}), "decisions": sum(len(ks) for _, ks in items),
                  "heldout_seeds": [r.seed for r in heldout] if heldout else None, "git": git, "git_dirty": dirty,
                  "resumes": []}
        config_path.write_text(json.dumps(config, indent=1), encoding="utf-8")

    torch.manual_seed(args.seed)
    model = StrokeNet(**arch).to(device)
    opt = torch.optim.AdamW(model.parameters(), lr=LR)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=args.steps)
    scaler = torch.amp.GradScaler("cuda", enabled=amp)
    start, skipped = 0, {"perturbed": 0, "other": 0}
    if args.resume:
        if ckpt_path.exists():
            ckpt = torch.load(ckpt_path, map_location=device, weights_only=True)
            model.load_state_dict(ckpt["model"])
            opt.load_state_dict(ckpt["optimizer"])
            sched.load_state_dict(ckpt["scheduler"])
            scaler.load_state_dict(ckpt["scaler"])
            start, skipped = ckpt["step"], dict(ckpt["skipped"])
        _drop_rows_after(metrics_path, start)
        config["resumes"].append({"step": start, "git": git, "git_dirty": dirty})
        config_path.write_text(json.dumps(config, indent=1), encoding="utf-8")

    def checkpoint(step: int) -> None:
        _save({"model": model.state_dict(), "optimizer": opt.state_dict(), "scheduler": sched.state_dict(),
               "scaler": scaler.state_dict(), "step": step, "skipped": skipped}, ckpt_path)

    model.train()
    if start < args.steps:
        batches = iter(make_loader(items, args.setting, flood, args.batch, args.workers, args.seed + start,
                                   train=True, pin=amp))
        window, waited, t_window = [], 0.0, time.perf_counter()
        for step in range(start + 1, args.steps + 1):
            t0 = time.perf_counter()
            batch = next(batches)
            waited += time.perf_counter() - t0
            skipped["perturbed"] += batch["skip_perturbed"]
            skipped["other"] += batch["skip_other"]
            lr = opt.param_groups[0]["lr"]
            window.append(_train_step(model, opt, sched, scaler, batch, device, amp))
            if step % args.log_every == 0 or step == args.steps:
                elapsed = time.perf_counter() - t_window
                # AMP skips the optimiser step when the scaled gradients overflow (a non-finite grad norm).
                norms = [m["grad_norm"] for m in window if np.isfinite(m["grad_norm"])]
                row = {"kind": "train", "step": step, "lr": lr,
                       **{k: float(np.mean([m[k] for m in window])) for k in ("loss", "bc", "hazard")},
                       "grad_norm": float(np.mean(norms)) if norms else None,
                       "nonfinite_steps": len(window) - len(norms),
                       "steps_per_s": len(window) / elapsed, "samples_per_s": len(window) * args.batch / elapsed,
                       "data_wait": waited / elapsed, "skipped_illegal": skipped["perturbed"] + skipped["other"],
                       "skipped_perturbed": skipped["perturbed"], "skipped_other": skipped["other"]}
                if amp:
                    row["gpu_mem_gb"] = torch.cuda.max_memory_allocated(device) / 1024 ** 3
                _append(metrics_path, row)
                print(json.dumps(row), flush=True)
                window, waited, t_window = [], 0.0, time.perf_counter()
            if step % args.ckpt_every == 0 or step == args.steps:
                checkpoint(step)
        del batches

    _save({"version": STROKEQ_VERSION, "arch": arch, "state_dict": model.state_dict()}, out / "model.pt")
    model.eval()
    reports = {}
    if args.overfit:
        reports["g0_overfit"] = g0_report(model, [r.path for r in refs], args.setting, flood=flood,
                                          limit=args.overfit, batch=args.batch, workers=args.workers)
    if heldout:
        reports["g0_heldout"] = g0_report(model, [r.path for r in heldout], args.setting, flood=flood,
                                          batch=args.batch, workers=args.workers)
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
              workers: int = 4) -> dict:
    """G0 metrics of model on the decisions of files (game files or wave folders; the first limit decisions in
    file order when limit is given), with the masked argmax / top-5 the student plays with:

        top1           argmax in the target set (equivalent_set of the teacher's intended action)
        top5_nonwait   decisions whose intended action is not a wait: any legal top-5 action in the target set or
                       the burst set
        upgrade_acc    intended UPGRADE_i: argmax == intended
        wait_acc       intended WAIT_k: argmax == intended (the same k)
        illegal_argmax share of argmaxes the mask forbids (must be 0)
        illegal_argmax_raw  the same for the argmax of the unmasked logits (diagnostic)

    Rates are None when no decision qualifies; n, n_nonwait, n_upgrade and n_wait count the decisions scored, and
    skipped_illegal (skipped_perturbed + skipped_other) those skipped as illegal targets (ruling R12)."""
    param = next(model.parameters(), None)
    device = param.device if param is not None else torch.device("cpu")
    amp = device.type == "cuda"
    items = select(index_games(list_games(files), setting), limit)
    loader = make_loader(items, setting, flood, batch, workers, seed=0, train=False, pin=amp)
    was_training = model.training
    model.eval()
    c = dict.fromkeys(("n", "top1", "n_nonwait", "top5_nonwait", "n_upgrade", "upgrade", "n_wait", "wait",
                       "illegal", "illegal_raw", "skip_perturbed", "skip_other"), 0)
    for b in loader:
        c["skip_perturbed"] += b["skip_perturbed"]
        c["skip_other"] += b["skip_other"]
        b = _to(b, device)
        with torch.autocast(device_type=device.type, dtype=torch.float16, enabled=amp):
            logits = model(b["planes"], b["glob"])["logits"].float()
        mask, intended = b["mask"], b["intended"]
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
        c["n_upgrade"] += int(is_upgrade.sum())
        c["upgrade"] += int((right & is_upgrade).sum())
        c["n_wait"] += int(is_wait.sum())
        c["wait"] += int((right & is_wait).sum())
        c["illegal"] += int((~top_legal[:, 0]).sum())
        c["illegal_raw"] += int((~mask.gather(1, logits.argmax(1, keepdim=True))).sum())
    model.train(was_training)
    return {"n": c["n"], "top1": _rate(c["top1"], c["n"]),
            "n_nonwait": c["n_nonwait"], "top5_nonwait": _rate(c["top5_nonwait"], c["n_nonwait"]),
            "n_upgrade": c["n_upgrade"], "upgrade_acc": _rate(c["upgrade"], c["n_upgrade"]),
            "n_wait": c["n_wait"], "wait_acc": _rate(c["wait"], c["n_wait"]),
            "illegal_argmax": _rate(c["illegal"], c["n"]), "illegal_argmax_raw": _rate(c["illegal_raw"], c["n"]),
            "skipped_illegal": c["skip_perturbed"] + c["skip_other"], "skipped_perturbed": c["skip_perturbed"],
            "skipped_other": c["skip_other"]}


if __name__ == "__main__":
    sys.exit(main())
