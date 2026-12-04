"""The pilot's Q calibration monitor and policy change rate (Plan 2 Task 16; B6's R_bin and Delta).

    python -m strokeq.eval_q --q DIR --games WAVE [...] --out JSON [--mask-cache ROOT] [--device cuda]
    python -m strokeq.eval_q --q DIR --games heldout --policy-change --ref MODEL --out JSON [--mask-cache ROOT]

--q is a train_q export folder (qnet.load_q). Without --policy-change, every setting-B decision k of every game file
of --games whose sent move is legal gives (t_k, Q(s_k, a_k), G_k): t_k the decision's game time, a_k the move sent,
G_k rl_targets.realised_return (the realised discounted return to the game's end with the fixed shaping, Phi frozen
at death; the reward Q is trained on). Per 100-s bin of 200-1400 s (12 bins, [lo, lo + 100)):

    r_bin     mean Q / mean G over the bin's decisions (pooled over games)
    ci        the game-level bootstrap 95% percentile interval of r_bin (10,000 resamples of the games, seed 0; one
              index matrix shared by every bin; a game without a decision in the bin adds nothing to it)
    abs_diff  |mean Q - mean G|
    counted   the bin has decisions of >= 20 games (only counted bins enter B6's verdict rows)

plus counted_bins, r_bin_min / r_bin_max over the counted bins and max_mean_g (the largest counted per-bin mean
realised return: verdict row 1(c)'s yardstick), and the action gap distribution (top-1 minus top-2 legal Q per
decision: mean and the 5/25/50/75/95 percentiles).

With --policy-change --ref MODEL (W's model.pt) it reports only Delta: the share of the fixed HELDOUT non-wait
subsample (train_q.heldout_subsample: 2,000 decisions, seed 0; the one train_q logs) whose masked argmax under the
Q net's policy is not in equivalent_set(the reference model's argmax).

Refused (exit 2): game files from DEV, FINAL, an avoided block or no block (TRAIN, HELDOUT and SMOKE are read);
--policy-change without --ref, or on game files outside HELDOUT (tests: --allow-nonheldout); a missing or stale mask
cache.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import torch

from strokeq import maskcache
from strokeq import seeds as seed_blocks
from strokeq import train_bc as bc  # read only (R45a)
from strokeq.encode import encode
from strokeq.mask import legal_mask
from strokeq.model import load_model
from strokeq.qnet import load_q, q_taken
from strokeq.rl_targets import realised_return
from strokeq.runlog import write_json
from strokeq.train_q import heldout_subsample, policy_change_rate, scan  # noqa: F401 (re-exported)

BIN_LO, BIN_HI, BIN_W = 200.0, 1400.0, 100.0
MIN_GAMES = 20
N_BOOT = 10_000
GAP_PERCENTILES = (5, 25, 50, 75, 95)
EXIT_REFUSED = 2


def rbin_table(games, lo: float = BIN_LO, hi: float = BIN_HI, width: float = BIN_W, min_games: int = MIN_GAMES,
               n_boot: int = N_BOOT, seed: int = 0) -> dict:
    """R_bin per bin from games = [{"t": [n], "q": [n], "g": [n]}, ...] (module doc)."""
    starts = np.arange(lo, hi, width)
    nb, ng = len(starts), len(games)
    sq, sg = np.zeros((ng, nb)), np.zeros((ng, nb))
    cnt = np.zeros((ng, nb), dtype=np.int64)
    for i, gm in enumerate(games):
        t = np.asarray(gm["t"], dtype=np.float64)
        keep = (t >= lo) & (t < hi)
        b = np.floor((t[keep] - lo) / width).astype(np.int64)
        np.add.at(sq[i], b, np.asarray(gm["q"], dtype=np.float64)[keep])
        np.add.at(sg[i], b, np.asarray(gm["g"], dtype=np.float64)[keep])
        np.add.at(cnt[i], b, 1)
    idx = np.random.default_rng(seed).integers(0, ng, size=(n_boot, ng)) if ng and n_boot else None
    bins = []
    for j, start in enumerate(starts):
        n_games, n_dec = int((cnt[:, j] > 0).sum()), int(cnt[:, j].sum())
        row = {"lo": int(start), "hi": int(start + width), "games": n_games, "decisions": n_dec,
               "counted": n_games >= min_games, "mean_q": None, "mean_g": None, "r_bin": None, "ci": [None, None],
               "abs_diff": None}
        if n_dec:
            mq, mg = sq[:, j].sum() / n_dec, sg[:, j].sum() / n_dec
            row.update(mean_q=float(mq), mean_g=float(mg), abs_diff=float(abs(mq - mg)),
                       r_bin=float(sq[:, j].sum() / sg[:, j].sum()) if sg[:, j].sum() != 0 else None)
            if idx is not None:
                with np.errstate(divide="ignore", invalid="ignore"):
                    ratios = sq[idx, j].sum(axis=1) / sg[idx, j].sum(axis=1)
                ratios = ratios[np.isfinite(ratios)]
                if len(ratios):
                    row["ci"] = [float(np.percentile(ratios, 2.5)), float(np.percentile(ratios, 97.5))]
        bins.append(row)
    counted = [b for b in bins if b["counted"] and b["r_bin"] is not None]
    return {"bins": bins, "counted_bins": [b["lo"] for b in counted],
            "r_bin_min": min(b["r_bin"] for b in counted) if counted else None,
            "r_bin_max": max(b["r_bin"] for b in counted) if counted else None,
            "max_mean_g": max(b["mean_g"] for b in counted) if counted else None,
            "min_games": min_games, "n_boot": n_boot, "seed": seed, "lo": lo, "hi": hi, "width": width}


def gap_stats(gaps) -> dict:
    gaps = np.asarray(gaps, dtype=np.float64)
    gaps = gaps[np.isfinite(gaps)]
    if not len(gaps):
        return {"n": 0, "mean": None, **{f"p{p}": None for p in GAP_PERCENTILES}}
    return {"n": int(len(gaps)), "mean": float(gaps.mean()),
            **{f"p{p}": float(np.percentile(gaps, p)) for p in GAP_PERCENTILES}}


@torch.no_grad()
def game_records(q, paths, flood: bool, mask_cache: str | None = None, device="cpu", batch: int = 64):
    """([{"seed", "t", "q", "g"} per game], gaps): Q(s_k, a_sent) and G_k of every decision whose sent move is legal,
    and the action gap of every decision."""
    device = torch.device(device)
    amp = device.type == "cuda"
    q.eval()
    games, gaps = [], []
    for p in paths:
        game = bc._load_game(str(p), "B", mask_cache)
        gf = game.gf
        dec = gf.decisions["B"]
        g_all = realised_return(gf, "B")
        t_all = np.asarray(gf.per_second["time"], dtype=np.float64)[np.asarray(gf.frame_step)[dec[:, 0]]]
        ts, qs, gs, pend = [], [], [], []

        def flush():
            if not pend:
                return
            planes = torch.from_numpy(np.stack([x[1] for x in pend])).to(device)
            glob = torch.from_numpy(np.stack([x[2] for x in pend])).to(device)
            mask = torch.from_numpy(np.stack([x[3] for x in pend])).to(device)
            act = torch.as_tensor([x[4] for x in pend], dtype=torch.int64, device=device)
            with torch.autocast(device_type=device.type, dtype=torch.float16, enabled=amp):
                out = q(planes, glob)
            logits = out["logits"].float()
            qa = q_taken(out["v"], logits, mask, act, q.tau).cpu().numpy()
            top = logits.masked_fill(~mask, float("-inf")).topk(2, dim=1).values
            gaps.extend(((top[:, 0] - top[:, 1]) * float(q.tau)).cpu().numpy().tolist())
            for (k, _, _, m, a, legal), qv in zip(pend, qa):
                if legal:
                    ts.append(t_all[k])
                    qs.append(float(qv))
                    gs.append(float(g_all[k]))
            pend.clear()

        for k in range(len(dec)):
            fi = int(dec[k, 0])
            frame = gf.frame(fi)
            m = legal_mask(frame, "B") if game.masks is None else game.masks.mask(fi, frame, "B")
            a = int(dec[k, 1])
            legal = 0 <= a < len(m) and bool(m[a])
            planes, glob = encode(frame, game.prevs[k], flood)
            pend.append((k, planes, glob, m, a if legal else 0, legal))
            if len(pend) == batch:
                flush()
        flush()
        games.append({"seed": int(gf.meta["seed"]), "t": np.asarray(ts), "q": np.asarray(qs), "g": np.asarray(gs)})
    return games, gaps


def _seed_refusal(seed: int) -> str | None:
    for name in ("DEV", "FINAL"):
        if seed in getattr(seed_blocks, name):
            return name
    if any(seed in r for r in seed_blocks.AVOID):
        return "AVOID"
    if not any(seed in r for r in (seed_blocks.TRAIN, seed_blocks.HELDOUT, seed_blocks.SMOKE)):
        return "in no seed block"
    return None


def _refuse(msg: str) -> int:
    print(f"refused: {msg}", file=sys.stderr, flush=True)
    return EXIT_REFUSED


def _sha256(path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m strokeq.eval_q", description=__doc__.split("\n\n")[0])
    p.add_argument("--q", required=True, help="train_q export folder (model.pt, q_extra.pt, config.json)")
    p.add_argument("--games", nargs="+", required=True, help="wave folders and/or game files")
    p.add_argument("--out", required=True, help="JSON report")
    p.add_argument("--mask-cache", default=None)
    p.add_argument("--device", default="cuda" if torch.cuda.is_available() else "cpu")
    p.add_argument("--batch", type=int, default=64)
    p.add_argument("--policy-change", action="store_true", help="Delta on the fixed HELDOUT subsample only")
    p.add_argument("--ref", default=None, help="the reference model.pt for --policy-change (W)")
    p.add_argument("--allow-legacy", action="store_true")
    p.add_argument("--allow-nonheldout", action="store_true", help=argparse.SUPPRESS)
    args = p.parse_args(argv)
    try:
        refs = bc.index_games(bc.list_games([bc._wave(g) for g in args.games]), "B")
    except (ValueError, FileNotFoundError) as e:
        return _refuse(f"--games: {e}")
    if not refs:
        return _refuse("--games: no game files")
    bad = [(r.seed, why) for r in refs if (why := _seed_refusal(r.seed))]
    if bad:
        return _refuse(f"--games: seeds that are never read here: {bad[:5]}")
    paths = [r.path for r in refs]
    if args.mask_cache:
        missing = maskcache.check_all(args.mask_cache, paths)
        if missing:
            return _refuse(f"--mask-cache {args.mask_cache}: {len(missing)} files have no valid cache")
    q_dir = Path(args.q)
    config = json.loads((q_dir / "config.json").read_text(encoding="utf-8"))
    flood = bool(config["args"]["flood"])
    report = {"q": str(q_dir), "q_sha256": _sha256(q_dir / "model.pt"), "games": args.games,
              "n_games": len(paths), "flood": flood}
    if args.policy_change:
        if not args.ref:
            return _refuse("--policy-change needs --ref MODEL (W's model.pt)")
        outside = sorted(r.seed for r in refs if r.seed not in seed_blocks.HELDOUT)
        if outside and not args.allow_nonheldout:
            return _refuse(f"--policy-change reads the fixed HELDOUT subsample; seeds outside HELDOUT: {outside[:5]}")
        sub = heldout_subsample(paths)
        ref = load_model(args.ref, device=args.device, allow_legacy=args.allow_legacy)
        _, ref_sets = scan(ref, sub, flood, args.mask_cache, args.device, want_sets=True)
        q = load_q(q_dir, device=args.device, allow_legacy=args.allow_legacy)
        cur, _ = scan(q.base, sub, flood, args.mask_cache, args.device)
        report.update(policy_change=policy_change_rate(cur, ref_sets), n=len(sub), ref=str(args.ref),
                      ref_sha256=_sha256(args.ref))
    else:
        q = load_q(q_dir, device=args.device, allow_legacy=args.allow_legacy)
        games, gaps = game_records(q, paths, flood, args.mask_cache, args.device, args.batch)
        report.update(n_decisions=int(sum(len(g["t"]) for g in games)), rbin=rbin_table(games),
                      action_gap=gap_stats(gaps))
    write_json(Path(args.out), report)
    print(json.dumps({k: v for k, v in report.items() if k != "rbin"}), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
