#!/bin/bash
# StrokeQ on Google Colab: set up from Google Drive once per Colab session, then train with
# strokeq.train_bc and resume from the run's ckpt.pt after a crash or a new session. --out lives on Drive, so a
# disconnect loses at most one checkpoint interval (--ckpt-every 2000).
#
# In a Colab cell (GPU runtime):
#   from google.colab import drive; drive.mount('/content/drive')
#   !bash /content/drive/MyDrive/mini_motorways/StrokeQ/colab_run.sh [RUN] [STEPS] [WORKERS]
#
# Drive folder D holds: sq-code.bundle + sq-code.commit (git bundle of branch strokeq and its expected HEAD),
# sq-games.tar, sq-games-w2clean.tar, sq-maskcache.tar and SHA256SUMS. Each tar is checked against SHA256SUMS
# before it is unpacked. The default run reproduces t13-main (Task 13 in strokeq/EXPERIMENTS.md) under models/<RUN> on Drive.
# Exit codes: train_bc's own (0 done, 2 refused, 5 non-finite), or 3 for a failed setup check.
set -u
D=${SQ_DRIVE:-/content/drive/MyDrive/mini_motorways/StrokeQ}
RUN=${1:-t13-main-colab}; STEPS=${2:-300000}; WORKERS=${3:-$(nproc)}
L=/content/sq; R=$L/mm-strokeq; O=$R/output/strokeq; OUT=$D/models/$RUN
mkdir -p "$L" "$OUT"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$OUT/colab.log"; }

if [ ! -f "$L/setup.ok" ]; then
  log "setup: copying from Drive"
  want=$(tr -d '[:space:]' < "$D/sq-code.commit")
  rm -rf "$R"; git clone -q -b strokeq "$D/sq-code.bundle" "$R" || { log "setup: git clone failed"; exit 3; }
  [ "$(git -C "$R" rev-parse HEAD)" = "$want" ] || { log "setup: HEAD $(git -C "$R" rev-parse HEAD) is not $want"; exit 3; }
  mkdir -p "$O"
  for f in sq-games.tar sq-games-w2clean.tar sq-maskcache.tar; do
    cp "$D/$f" "$L/$f" || { log "setup: copy $f failed"; exit 3; }
    ( cd "$L" && grep " $f\$" "$D/SHA256SUMS" | tr -d '\r' | sha256sum -c - ) >> "$OUT/colab.log" 2>&1 \
      || { log "setup: sha256 of $f failed"; exit 3; }
    tar -xf "$L/$f" -C "$O" && rm -f "$L/$f" || { log "setup: untar $f failed"; exit 3; }
  done
  pip -q install deap==1.4.4 cma==4.5.0 >> "$OUT/colab.log" 2>&1
  touch "$L/setup.ok"; log "setup ok: HEAD $want, games $(ls "$O/games")"
fi

cd "$R" || exit 3
export PYTHONPATH=. PYTHONUNBUFFERED=1
# Never two writers on one --out (the VM can outlive a browser disconnect), and never a CPU run: --device is fixed
# in config.json, so a run started on CPU could not resume on a GPU.
pgrep -f "strokeq.train_bc" >/dev/null && { log "train_bc is already running on this VM; not starting another"; exit 3; }
python -c 'import sys,torch;sys.exit(0 if torch.cuda.is_available() else 1)' \
  || { log "no CUDA GPU on this runtime (Runtime > Change runtime type > T4 GPU); not starting"; exit 3; }
log "$(nvidia-smi --query-gpu=name,memory.total --format=csv,noheader 2>/dev/null || echo 'no GPU') | nproc $(nproc) | $(python -c 'import torch,numpy,sys;print("python",sys.version.split()[0],"torch",torch.__version__,"numpy",numpy.__version__,"cuda",torch.cuda.is_available())')"
for try in $(seq 1 20); do
  RES=(); [ -f "$OUT/config.json" ] && RES=(--resume)  # train_bc resumes from config.json (step 0 if no ckpt yet)
  log "train $RUN try $try ${RES[*]:-} (workers $WORKERS)"
  python -m strokeq.train_bc --games output/strokeq/games/w1-clean output/strokeq/games/w2-clean \
    output/strokeq/games/w1-weak-hand output/strokeq/games/w1-weak-separated --setting B --flood 1 \
    --steps "$STEPS" --batch 64 --workers "$WORKERS" --mask-cache output/strokeq/maskcache --eval-heldout heldout \
    --log-every 200 --ckpt-every 2000 --device cuda --out "$OUT" "${RES[@]}" 2>&1 | tee -a "$OUT/train.log"
  code=${PIPESTATUS[0]}; log "train exit $code"
  [ "$code" -eq 0 ] && { log "done"; exit 0; }
  [ "$code" -eq 2 ] || [ "$code" -eq 5 ] && exit "$code"
  sleep 30
done
log "gave up after 20 tries"; exit 1
