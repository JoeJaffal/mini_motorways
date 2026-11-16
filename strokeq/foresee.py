"""Gate G0b (foreseeability): does the hazard head foresee a shop's overflow 120-300 s ahead better than a
logistic-regression baseline on the visible time, timers and demand?

    python -m strokeq.foresee --model output/strokeq/models/<name>/model.pt --heldout heldout --out <g0b.json>
                              [--train <wave folders or files...>] [--setting B] [--flood 1] [--boot 2000]

Rows are (decision, shop) pairs under the wait setting, with the labels of strokeq.labels.hazard_labels: overflow
within h s, kept only where censor is 1. The model's score of a row is its hazard_map logit for h averaged over the
shop's footprint cells (the same cells and mean as labels.hazard_maps); a shop with no footprint cell on the grid
is dropped. The baseline is one logistic regression per horizon on baseline_features (standardised, torch LBFGS,
an L2 penalty of L2 on the weights), fit on the training files (wave 1 by default) and scored on the held-out files.

Per horizon (120, 300) and per BIN_S-s bin of decision time, g0b reports the rank AUC of the model and of the
baseline, their difference, and a 95% percentile CI of the difference from N_BOOT resamples of the held-out games
(each resample draws games with replacement and weights every row by its game's count). The gate rule is applied
by the reader, not here (rulings R14 and R20).

main refuses, before loading the model, held-out files whose seeds are among the model's training seeds
(config.json "seeds" next to model.pt), and a model folder without config.json.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np
import torch
import torch.nn.functional as F

from strokeq.encode import encode
from strokeq.frames import B_COLS, G_COLS, H, W, Frame
from strokeq.labels import HORIZONS
from strokeq.train_bc import GAMES_DIR, NOT_FOR_TRAINING, _Game, _wave, index_games, list_games, load_model
from strokeq.version import STROKEQ_VERSION

G0B_HORIZONS = (120, 300)  # game-seconds, a subset of labels.HORIZONS
BIN_S = 100
N_BOOT = 2000
L2 = 1e-3
WAVE1 = ("w1-clean", "w1-eps", "w1-weak-hand", "w1-weak-separated")  # folders under GAMES_DIR
FEATURES = ("time", "overcrowded_for", "max_overcrowded_for", "demand_per_capacity")
_CHUNK_CELLS = 4_000_000  # resamples x rows held at once by the bootstrap

_B = {name: i for i, name in enumerate(B_COLS)}
_TIME = G_COLS.index("time")


# --- AUC and the game-level bootstrap -----------------------------------------------------------------------------

def _auc_weighted(scores: np.ndarray, labels: np.ndarray, weights: np.ndarray) -> np.ndarray:
    """Mann-Whitney AUC with row weights [..., n] (ties count one half) -> [...]; nan where a class has no weight."""
    order = np.argsort(scores, kind="stable")
    s, y, w = scores[order], labels[order], weights[..., order]
    starts = np.flatnonzero(np.r_[True, s[1:] != s[:-1]])  # first row of each run of tied scores
    pos = np.add.reduceat(np.where(y, w, 0.0), starts, axis=-1)
    neg = np.add.reduceat(np.where(y, 0.0, w), starts, axis=-1)
    below = np.cumsum(neg, axis=-1) - neg
    num = (pos * (below + 0.5 * neg)).sum(axis=-1)
    den = pos.sum(axis=-1) * neg.sum(axis=-1)
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(den > 0, num / den, np.nan)


def auc(scores, labels) -> float:
    """The rank-based (Mann-Whitney) AUC of scores for binary labels; nan when either class is empty."""
    s = np.asarray(scores, dtype=np.float64)
    y = np.asarray(labels).astype(bool)
    if not (y.any() and (~y).any()):
        return float("nan")
    return float(_auc_weighted(s, y, np.ones(len(s))))


def _num(v: float) -> float | None:
    return None if not np.isfinite(v) else float(v)


def delta_auc_ci(model_scores, base_scores, labels, game_ids, n_boot: int = N_BOOT, seed: int = 0) -> dict:
    """AUC of model_scores and of base_scores on the same rows, their difference (model - baseline), and its 95%
    percentile CI over n_boot game-level resamples: each draws the rows' distinct games with replacement and weights
    every row by its game's count. Resamples left without a positive or a negative row are dropped (boot_valid
    counts the rest). AUCs and CI bounds are None when undefined."""
    m = np.asarray(model_scores, dtype=np.float64)
    b = np.asarray(base_scores, dtype=np.float64)
    y = np.asarray(labels).astype(bool)
    games, inv = np.unique(np.asarray(game_ids), return_inverse=True)
    out = {"n": int(len(y)), "n_pos": int(y.sum()), "n_games": int(len(games)),
           "n_pos_games": int(len(np.unique(inv[y]))), "model_auc": None, "baseline_auc": None, "delta": None,
           "lo": None, "hi": None, "boot_valid": 0}
    if not (y.any() and (~y).any()):
        return out
    ma, ba = auc(m, y), auc(b, y)
    out.update(model_auc=ma, baseline_auc=ba, delta=ma - ba)
    rng = np.random.default_rng(seed)
    counts = rng.multinomial(len(games), np.full(len(games), 1.0 / len(games)), size=n_boot)
    step = max(1, _CHUNK_CELLS // len(y))
    deltas = []
    for c in range(0, n_boot, step):
        w = counts[c:c + step][:, inv].astype(np.float64)
        deltas.append(_auc_weighted(m, y, w) - _auc_weighted(b, y, w))
    deltas = np.concatenate(deltas)
    deltas = deltas[np.isfinite(deltas)]
    out["boot_valid"] = int(len(deltas))
    if len(deltas):
        lo, hi = np.percentile(deltas, [2.5, 97.5])
        out.update(lo=float(lo), hi=float(hi))
    return out


# --- the baseline ---------------------------------------------------------------------------------------------------

def baseline_features(frame: Frame, shop: int) -> np.ndarray:
    """FEATURES of the shop with building id `shop` in frame, float32: the frame's time, the shop's
    overcrowded_for, the largest overcrowded_for over all shops, and the shop's demand / capacity (capacity floored
    at 1). KeyError when the frame has no such shop."""
    b = frame.buildings
    shops = b[b[:, _B["is_house"]] == 0]
    row = shops[shops[:, _B["id"]] == shop]
    if len(row) != 1:
        raise KeyError(f"no shop with id {shop} in this frame")
    row = row[0]
    oc = _B["overcrowded_for"]
    return np.asarray([frame.glob[_TIME], row[oc], shops[:, oc].max(),
                       row[_B["demand"]] / max(float(row[_B["capacity"]]), 1.0)], dtype=np.float32)


def _features(game: _Game, setting: str) -> np.ndarray:
    """baseline_features of every hazard-label row of game, [n_rows, len(FEATURES)]."""
    hz, gf = game.hz, game.gf
    x = np.empty((len(hz["shop_id"]), len(FEATURES)), dtype=np.float32)
    for k, f in enumerate(gf.decisions[setting][:, 0]):
        lo, hi = hz["off"][k], hz["off"][k + 1]
        if hi > lo:
            frame = gf.frame(f)
            for r in range(lo, hi):
                x[r] = baseline_features(frame, int(hz["shop_id"][r]))
    return x


def fit_baseline(x: np.ndarray, y: np.ndarray, l2: float = L2) -> dict:
    """Logistic regression of labels y on features x (standardised by their mean and std): mean BCE plus
    l2 * |weight|^2, full-batch LBFGS. Returns mean, std, weight (on the standardised features) and bias."""
    x = np.asarray(x, dtype=np.float32)
    mean, std = x.mean(axis=0), x.std(axis=0)
    std = np.where(std > 0, std, 1.0).astype(np.float32)
    z = torch.from_numpy((x - mean) / std)
    t = torch.from_numpy(np.asarray(y, dtype=np.float32))
    w = torch.zeros(x.shape[1], requires_grad=True)
    b = torch.zeros((), requires_grad=True)
    opt = torch.optim.LBFGS([w, b], lr=1.0, max_iter=200, tolerance_grad=1e-7, tolerance_change=1e-10,
                            line_search_fn="strong_wolfe")

    def closure():
        opt.zero_grad()
        loss = F.binary_cross_entropy_with_logits(z @ w + b, t) + l2 * (w * w).sum()
        loss.backward()
        return loss

    opt.step(closure)
    return {"mean": mean.tolist(), "std": std.tolist(), "weight": w.detach().tolist(), "bias": float(b.detach())}


def baseline_score(fit: dict, x: np.ndarray) -> np.ndarray:
    """The fitted baseline's logit of each row of x."""
    z = (np.asarray(x, dtype=np.float64) - np.asarray(fit["mean"])) / np.asarray(fit["std"])
    return z @ np.asarray(fit["weight"]) + fit["bias"]


# --- the model's scores ---------------------------------------------------------------------------------------------

@torch.no_grad()
def hazard_scores(model, game: _Game, setting: str, flood: bool, batch: int = 64) -> np.ndarray:
    """[n_rows, len(HORIZONS)]: each hazard-label row's hazard_map logits averaged over its shop's footprint cells
    on the grid (nan when none is on the grid). The caller puts the model in eval mode."""
    param = next(model.parameters())
    device, amp = param.device, param.device.type == "cuda"
    gf, hz = game.gf, game.hz
    decs, off = gf.decisions[setting], hz["off"]
    out = np.full((len(hz["shop_id"]), len(HORIZONS)), np.nan, dtype=np.float32)
    ks = [k for k in range(len(decs)) if off[k + 1] > off[k]]
    for s in range(0, len(ks), batch):
        part = ks[s:s + batch]
        enc = [encode(gf.frame(decs[k, 0]), game.prevs[k], flood) for k in part]
        planes = torch.from_numpy(np.stack([e[0] for e in enc])).to(device)
        glob = torch.from_numpy(np.stack([e[1] for e in enc])).to(device)
        with torch.autocast(device_type=device.type, dtype=torch.float16, enabled=amp):
            maps = model(planes, glob)["hazard_map"].float().cpu().numpy()
        for j, k in enumerate(part):
            for r in range(off[k], off[k + 1]):
                x, y, w, h = (int(v) for v in hz["footprint"][r])
                y0, y1, x0, x1 = max(0, y), min(H, y + h), max(0, x), min(W, x + w)
                if y1 > y0 and x1 > x0:
                    out[r] = maps[j, :, y0:y1, x0:x1].mean(axis=(1, 2))
    return out


# --- G0b ----------------------------------------------------------------------------------------------------------

def _row_time(hz: dict) -> np.ndarray:
    return np.repeat(hz["time"], np.diff(hz["off"]))


def g0b(model, heldout_files, *, train_files=None, setting: str = "B", flood: bool = True, n_boot: int = N_BOOT,
        seed: int = 0, batch: int = 64, log=None) -> dict:
    """The G0b report of model (a StrokeNet) on heldout_files, with the baseline fit on train_files (wave folders
    or game files; default the WAVE1 folders under GAMES_DIR). ValueError when a training file comes from a seed
    block no training may use (train_bc.NOT_FOR_TRAINING) or shares a seed with the held-out files. log, when given,
    is called with progress lines."""
    say = log or (lambda _msg: None)
    hi_of = {h: HORIZONS.index(h) for h in G0B_HORIZONS}
    seconds = {}

    t0 = time.perf_counter()
    train_paths = list_games(train_files if train_files is not None else [GAMES_DIR / w for w in WAVE1])
    held_paths = list_games(heldout_files)
    if not train_paths or not held_paths:
        raise ValueError(f"no game files: {len(train_paths)} training, {len(held_paths)} held-out")
    xs, labels, censors, train_seeds = [], [], [], []
    for i, p in enumerate(train_paths):
        game = _Game(str(p), setting)
        train_seeds.append(int(game.gf.meta["seed"]))
        xs.append(_features(game, setting))
        labels.append(game.hz["overflow"])
        censors.append(game.hz["censor"])
        if (i + 1) % 100 == 0:
            say(f"training rows: {i + 1}/{len(train_paths)} files")
    banned = sorted(s for s in train_seeds if any(s in block for block in NOT_FOR_TRAINING))
    if banned:
        raise ValueError(f"training files from seeds that must not be trained on: {banned[:10]}")
    x_train, y_train, c_train = np.concatenate(xs), np.concatenate(labels), np.concatenate(censors)
    del xs, labels, censors
    seconds["train_rows"] = time.perf_counter() - t0

    t0 = time.perf_counter()
    fits = {}
    for h, hi in hi_of.items():
        keep = c_train[:, hi] > 0
        fits[h] = fit_baseline(x_train[keep], y_train[keep, hi])
    seconds["fit"] = time.perf_counter() - t0
    say(f"baseline fit on {len(x_train)} rows of {len(train_paths)} files")

    t0 = time.perf_counter()
    was_training = model.training
    model.eval()
    parts = {key: [] for key in ("time", "game", "x", "overflow", "censor", "model")}
    held_seeds, n_decisions = [], 0
    try:
        for g, p in enumerate(held_paths):
            game = _Game(str(p), setting)
            held_seeds.append(int(game.gf.meta["seed"]))
            n_decisions += len(game.gf.decisions[setting])
            parts["time"].append(_row_time(game.hz))
            parts["game"].append(np.full(len(game.hz["shop_id"]), g, dtype=np.int64))
            parts["x"].append(_features(game, setting))
            parts["overflow"].append(game.hz["overflow"])
            parts["censor"].append(game.hz["censor"])
            parts["model"].append(hazard_scores(model, game, setting, flood, batch))
            if (g + 1) % 10 == 0:
                say(f"held-out scores: {g + 1}/{len(held_paths)} files")
    finally:
        model.train(was_training)
    shared = sorted(set(held_seeds) & set(train_seeds))
    if shared:
        raise ValueError(f"held-out seeds also in the training files: {shared[:10]}")
    held = {key: np.concatenate(v) for key, v in parts.items()}
    on_grid = np.isfinite(held["model"]).all(axis=1)
    seconds["heldout"] = time.perf_counter() - t0

    t0 = time.perf_counter()
    bins = {}
    t_bin = (held["time"] // BIN_S).astype(np.int64)
    for h, hi in hi_of.items():
        base = baseline_score(fits[h], held["x"])
        rows = []
        for b in np.unique(t_bin):
            keep = (t_bin == b) & (held["censor"][:, hi] > 0) & on_grid
            if not keep.any():
                continue
            ci = delta_auc_ci(held["model"][keep, hi], base[keep], held["overflow"][keep, hi], held["game"][keep],
                              n_boot=n_boot, seed=seed)
            rows.append({"t0": int(b) * BIN_S, "t1": (int(b) + 1) * BIN_S, **ci})
        bins[str(h)] = rows
    seconds["bootstrap"] = time.perf_counter() - t0

    return {
        "version": STROKEQ_VERSION, "setting": setting, "flood": flood, "n_boot": n_boot, "seed": seed, "l2": L2,
        "bin_s": BIN_S, "features": list(FEATURES),
        "train": {"files": len(train_paths), "rows": int(len(x_train)),
                  "observed": {str(h): int((c_train[:, hi] > 0).sum()) for h, hi in hi_of.items()},
                  "positives": {str(h): int(((c_train[:, hi] > 0) & (y_train[:, hi] > 0)).sum())
                                for h, hi in hi_of.items()}},
        "heldout": {"files": len(held_paths), "seeds": held_seeds, "decisions": n_decisions,
                    "rows": int(len(on_grid)), "rows_off_grid": int((~on_grid).sum())},
        "baseline": {str(h): fit for h, fit in fits.items()},
        "bins": bins,
        "seconds": {k: round(v, 1) for k, v in seconds.items()},
    }


def _fmt(v: float | None) -> str:
    return "  -  " if v is None else f"{v:.3f}"


def summary(report: dict) -> str:
    """The per-bin table of a g0b report."""
    lines = []
    for h, rows in report["bins"].items():
        lines.append(f"overflow within {h} s")
        lines.append("  bin s      rows  pos  games(pos)  model  base   dAUC   95% CI")
        for r in rows:
            ci = "" if r["lo"] is None else f"[{r['lo']:+.3f}, {r['hi']:+.3f}]"
            delta = "  -   " if r["delta"] is None else f"{r['delta']:+.3f}"
            lines.append(f"  {r['t0']:>4}-{r['t1']:<4} {r['n']:>7} {r['n_pos']:>4} "
                         f"{r['n_games']:>5}({r['n_pos_games']:>3})"
                         f"  {_fmt(r['model_auc'])}  {_fmt(r['baseline_auc'])}  {delta}  {ci}")
    return "\n".join(lines)


def check_unseen(model_path, heldout_files, setting: str) -> None:
    """SystemExit unless the run folder of model_path has a config.json and none of its training seeds
    (config["seeds"]) is among the held-out files' seeds. Reads only the files' meta."""
    config_path = Path(model_path).with_name("config.json")
    if not config_path.exists():
        raise SystemExit(f"{config_path} is missing: the held-out seeds cannot be checked against the model's "
                         "training seeds")
    trained = set(json.loads(config_path.read_text(encoding="utf-8"))["seeds"])
    shared = sorted({r.seed for r in index_games(list_games(heldout_files), setting)} & trained)
    if shared:
        raise SystemExit(f"held-out seeds the model was trained on ({config_path}): {shared[:10]}")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m strokeq.foresee", description=__doc__.split("\n\n")[0])
    p.add_argument("--model", required=True, help="model.pt of a train_bc run")
    p.add_argument("--heldout", nargs="+", required=True, help="wave folders (or names under output/strokeq/games)"
                                                                " and/or game files")
    p.add_argument("--train", nargs="+", default=list(WAVE1), help="the baseline's training waves / files")
    p.add_argument("--setting", choices=("A", "B"), default=None, help="default: the run's config.json, else B")
    p.add_argument("--flood", type=int, choices=(0, 1), default=None, help="default: the run's config.json, else 1")
    p.add_argument("--boot", type=int, default=N_BOOT)
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--batch", type=int, default=64)
    p.add_argument("--device", default="cuda" if torch.cuda.is_available() else "cpu")
    p.add_argument("--out", required=True, help="the report's JSON path")
    p.add_argument("--allow-legacy", action="store_true",
                   help="load a model.pt saved before encoder hashes or of a version in LEGACY_MODEL_VERSIONS "
                        "(model.load_model), with a warning")
    args = p.parse_args(argv)

    config_path = Path(args.model).with_name("config.json")
    run = json.loads(config_path.read_text(encoding="utf-8"))["args"] if config_path.exists() else {}
    setting = args.setting or run.get("setting", "B")
    flood = bool(args.flood if args.flood is not None else run.get("flood", 1))
    heldout = [_wave(h) for h in args.heldout]
    check_unseen(args.model, heldout, setting)
    model = load_model(args.model, args.device, allow_legacy=args.allow_legacy)
    report = g0b(model, heldout, train_files=[_wave(t) for t in args.train],
                 setting=setting, flood=flood, n_boot=args.boot, seed=args.seed, batch=args.batch,
                 log=lambda msg: print(msg, flush=True))
    report["model"] = str(args.model)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=1), encoding="utf-8")
    print(summary(report), flush=True)
    print(json.dumps(report["seconds"]), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
