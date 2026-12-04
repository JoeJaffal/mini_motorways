"""Evaluation only: the G0 metrics (train_bc.g0_report) of a saved model on game files, without training.

    python -m strokeq.eval_bc --model output/strokeq/models/<name>/model.pt --games heldout --out <report.json>
                              [--batch 64] [--workers 4] [--device cuda] [--allow-legacy]
                              [--mask-cache output/strokeq/maskcache]

The wait setting and the flood flag come from the model folder's config.json. Refused: game files whose seeds the
model was trained on (config.json seeds), files from seeds.FINAL, and a model whose encoder_hash differs from this
code's; a model saved before encoder hashes, or stamped with an older version listed in
version.LEGACY_MODEL_VERSIONS (sq1-v3), loads only with --allow-legacy, with a warning (model.load_model). The
report (the g0_report fields plus the model, files, setting, flood, batch and git head) goes to --out, never into the
model folder. --mask-cache takes the masks from the sidecar mask cache (strokeq.maskcache; identical masks), and
is refused when any file's cache is missing or stale. Exit codes: 0 done, 2 refused.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import torch

from strokeq import seeds
from strokeq.model import load_model
from strokeq.runlog import git_state
from strokeq.train_bc import _wave, check_mask_cache, g0_report, index_games, list_games


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m strokeq.eval_bc", description=__doc__.split("\n\n")[0])
    p.add_argument("--model", required=True, type=Path, help="model.pt of a train_bc run")
    p.add_argument("--games", nargs="+", required=True, help="wave folders (or names under output/strokeq/games)"
                                                             " and/or game files")
    p.add_argument("--out", required=True, type=Path, help="the report's JSON path")
    p.add_argument("--batch", type=int, default=64)
    p.add_argument("--workers", type=int, default=4)
    p.add_argument("--device", default="cuda" if torch.cuda.is_available() else "cpu")
    p.add_argument("--allow-legacy", action="store_true",
                   help="load a model.pt saved before encoder hashes or of a version in LEGACY_MODEL_VERSIONS")
    p.add_argument("--mask-cache", default=None, help="sidecar mask cache root (strokeq.maskcache); default off")
    args = p.parse_args(argv)

    config = json.loads(args.model.with_name("config.json").read_text(encoding="utf-8"))
    setting, flood = str(config["args"]["setting"]), bool(config["args"]["flood"])
    files = [_wave(g) for g in args.games]
    try:
        refs = index_games(list_games(files), setting)
        model = load_model(args.model, args.device, allow_legacy=args.allow_legacy)
    except (ValueError, FileNotFoundError) as e:
        print(f"refused: {e}", file=sys.stderr)
        return 2
    trained = sorted({r.seed for r in refs} & set(config.get("seeds", [])))
    final = sorted(r.seed for r in refs if r.seed in seeds.FINAL)
    if not refs or trained or final:
        why = "no game files" if not refs else (f"seeds the model was trained on: {trained[:10]}" if trained
                                                 else f"seeds.FINAL seeds: {final[:10]}")
        print(f"refused: {why}", file=sys.stderr)
        return 2
    if args.mask_cache:
        try:
            check_mask_cache(args.mask_cache, [r.path for r in refs])
        except SystemExit as e:
            print(f"refused: {e.code}", file=sys.stderr)
            return 2
    report = g0_report(model, [r.path for r in refs], setting, flood=flood, batch=args.batch, workers=args.workers,
                       mask_cache=args.mask_cache)
    report.update(model=str(args.model), games=[str(f) for f in files], n_files=len(refs), setting=setting,
                  flood=flood, batch=args.batch, workers=args.workers, device=args.device,
                  allow_legacy=args.allow_legacy, mask_cache=args.mask_cache, git=git_state()[0])
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=1), encoding="utf-8")
    print(json.dumps(report), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
