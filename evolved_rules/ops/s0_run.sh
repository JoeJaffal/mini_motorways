#!/bin/bash
# gp-10 lean Stage 0 after S0.1 (plan: evolved_rules/plans/2026-11-29-gp10-stage0-machines.md). Run on a machine
# whose own S0.1 base pool passed, from the root of a clean worktree of branch gp10-s01:
#
#   STEPS="..." evolved_rules/ops/s0_run.sh POOL OUT  # POOL = this machine's S0.1 base games, e.g. ../s0-out/s01-main/a
#
# Every twin branches from POOL's snapshots (minutes 5, 10, 15) on the same machine (plan rule 1). STEPS picks the
# steps (default: all, in this order):
#   inert   spot checks: 2 seeds x 4 cities at minute 10, must equal their base games
#   series  policy-free replays of every pool game: trips, game state and spawns at each minute
#   s04m5   S0.4 drift curve at minute 5:  a null nudge (null1) and the fixed edit (edit)
#   s04m10  S0.4 drift curve at minute 10 (s06 needs it on the same machine)
#   s04m15  S0.4 drift curve at minute 15
#   s05     S0.5 carryover: the edit undone after 5 minutes (undo5) at minute 10
#   s06     S0.6 replicate design: the edit plus an independent nudge (editnull1) at minute 10; with s04m10 and the
#           base game itself that is B1, B2, E1, E2 for every pool game
#   s07     S0.7 detectability: a second, weaker planted edit (the gp-7 champion's upgrade tree) at minute 10 on
#           the first 13 seeds of the pool; the first planted edit is the fixed edit from s04m10
# The fixed edit (plan doc): C*'s priority tree replaced by gp-3's priority tree (chosen on the laptop smoke games:
# it changes play inside a 5-minute window; the gp-7 trees did not). Resumable: re-run the same command.
# Pass rule: every "check" line in OUT/run.log reads "0 failures". W sets the worker count (default 10).
set -u
POOL=${1:?pool dir (S0.1 base games)}; OUT=${2:?out dir}
STEPS=${STEPS:-inert series s04m5 s04m10 s04m15 s05 s06 s07}
PY=${PY:-python3}
export PYTHONHASHSEED=0
unset EVOLVED_RULES_HOST_DLL
[ -z "$(git status --porcelain --untracked-files=no)" ] || { echo "worktree not clean"; exit 1; }
[ -f "$POOL/meta.json" ] || { echo "no S0.1 base games at $POOL"; exit 1; }
case " $STEPS " in *" s06 "*) case " $STEPS " in *" s04m10 "*) ;; *) [ -f "$OUT/s04m10/meta.json" ] || {
  echo "s06 needs s04m10 from the same machine and pool: add s04m10 to STEPS"; exit 1; } ;; esac ;; esac
T="$PY -m evolved_rules.ops.s0twin"
CSTAR=evolved_rules/final/gp8/challengers/cstar.txt
EDIT="--edit-tree priority --edit-from evolved_rules/final/gp3_final.txt"
EDIT2="--edit-tree upgrade --edit-from evolved_rules/final/gp7/challengers/gp7_final.txt"
W=${W:-10}
FIRST=$(grep -o '"seeds": "[0-9]*' "$POOL/meta.json" | grep -o '[0-9]*$' | head -1)
FIRST=${FIRST:-1}
mkdir -p "$OUT"
log() { echo "$(date '+%F %T') $*" | tee -a "$OUT/run.log"; }
run() { local d=$1; shift; [ -f "$OUT/$d/meta.json" ] && grep -q '"finished"' "$OUT/$d/meta.json" && return 0
        local r=""; [ -d "$OUT/$d" ] && r="--resume"; $T "$@" --out "$OUT/$d" --workers $W $r >> "$OUT/$d.log" 2>&1
        log "$d exit $?"; $T check "$POOL" "$OUT/$d" > "$OUT/check_$d.txt" 2>&1; log "check $d: $(tail -1 "$OUT/check_$d.txt")"; }

log "Stage 0 lean start on $(hostname), commit $(git rev-parse --short HEAD), pool $POOL, W=$W, steps: $STEPS"
for s in $STEPS; do
  case $s in
    inert)  run inert  twin --base "$POOL" --policy f0=$CSTAR --minutes 10 --variants inert --seeds $FIRST-$((FIRST + 1)) ;;
    series) run series series --base "$POOL" ;;
    s04m5)  run s04m5  twin --base "$POOL" --policy f0=$CSTAR --minutes 5  --variants null1,edit $EDIT ;;
    s04m10) run s04m10 twin --base "$POOL" --policy f0=$CSTAR --minutes 10 --variants null1,edit $EDIT ;;
    s04m15) run s04m15 twin --base "$POOL" --policy f0=$CSTAR --minutes 15 --variants null1,edit $EDIT ;;
    s05)    run s05    twin --base "$POOL" --policy f0=$CSTAR --minutes 10 --variants undo5 $EDIT ;;
    s06)    run s06    twin --base "$POOL" --policy f0=$CSTAR --minutes 10 --variants editnull1 $EDIT ;;
    s07)    run s07    twin --base "$POOL" --policy f0=$CSTAR --minutes 10 --variants edit $EDIT2 --seeds $FIRST-$((FIRST + 12)) ;;
    *)      log "unknown step $s"; exit 2 ;;
  esac
done
log "Stage 0 lean done ($STEPS): send back OUT (games.jsonl, meta.json, check_*.txt, run.log)"
