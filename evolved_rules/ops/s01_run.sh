#!/bin/bash
# gp-10 S0.1 determinism run, LEAN design (plan: evolved_rules/plans/2026-11-29-gp10-stage0-machines.md). Run from the
# root of a clean worktree of branch gp10-s01 (simulator 2026-11-21.f35, keyed randomness), on an otherwise idle
# machine.
#
#   evolved_rules/ops/s01_run.sh main OUT [POLICY]   # the 32-worker machine: ~400 runs; its base games are the
#                                                    # shared base pool for S0.4-S0.6 (snapshots at minutes 5, 10, 15)
#   evolved_rules/ops/s01_run.sh node OUT [POLICY]   # short check on any other machine that will play shards (~48 runs)
#   evolved_rules/ops/s01_run.sh full OUT [POLICY]   # the original, larger S0.1 design (not used in the lean plan)
#   evolved_rules/ops/s01_run.sh x    OUT [POLICY]   # cross-platform games only (100 games, no A/A)
#
# POLICY defaults to C* (evolved_rules/final/gp8/challengers/cstar.txt), the gp-10 start formula f0 since gp-9 was
# stopped on 2026-11-29. Seeds are training seeds only (never validation or test blocks). Every step resumes with the
# same command. Results: OUT/*/games.jsonl and OUT/cmp_*.json; the pass rule is "every compare exits 0". W sets the
# worker count (default 10).
set -u
MODE=${1:?main|node|full|x}; OUT=${2:?out dir}
CSTAR=evolved_rules/final/gp8/challengers/cstar.txt
POL=${3:-$CSTAR}
PY=${PY:-python3}
export PYTHONHASHSEED=0
unset EVOLVED_RULES_HOST_DLL
[ -f "$POL" ] || { echo "policy file not found: $POL"; exit 1; }
[ -z "$(git status --porcelain --untracked-files=no)" ] || { echo "worktree not clean"; exit 1; }
[ -f simulation/Headless/bin/Release/net8.0/TrafficHost.dll ] || dotnet build -c Release simulation/Headless/TrafficHost.csproj
S="$PY -m evolved_rules.ops.s01"
C=LosAngeles,Tokyo,DarEsSalaam,Beijing
P="--policy f0=$POL"
PS="--policy cstar=$CSTAR"
W=${W:-10}
H=$(( W > 1 ? W / 2 : 1 ))
SNAP=5,10,15
mkdir -p "$OUT"
log() { echo "$(date '+%F %T') $*" | tee -a "$OUT/run.log"; }
cmp_() { local name=$1; shift; $S compare "$@" --out "$OUT/cmp_$name.json" > "$OUT/cmp_$name.txt" 2>&1; log "compare $name exit $? $(tail -1 "$OUT/cmp_$name.txt")"; }
play() { local d=$1; shift; [ -f "$OUT/$d/meta.json" ] && grep -q '"finished"' "$OUT/$d/meta.json" && return 0
         local r=""; [ -d "$OUT/$d" ] && r="--resume"; $S play "$@" --out "$OUT/$d" $r >> "$OUT/$d.log" 2>&1; log "play $d exit $?"; }
step() { local d=$1 kind=$2; shift 2; [ -f "$OUT/$d/meta.json" ] && grep -q '"finished"' "$OUT/$d/meta.json" && return 0
         local r=""; [ -d "$OUT/$d" ] && r="--resume"; $S $kind "$@" --out "$OUT/$d" $r >> "$OUT/$d.log" 2>&1; log "$kind $d exit $?"; }

# Lean check shared by main and node: A/A (half load, then full load in shuffled order), policy-free replay, refeed
# twins spread over minutes 5, 10 and 15.
lean() {
  local seeds=$1 only=$2
  play a $P --cities $C --seeds $seeds --workers $H --snap-minutes $SNAP
  play b $P --cities $C --seeds $seeds --workers $W --order shuffle
  cmp_ ab "$OUT/a" "$OUT/b"
  step rep replay --base "$OUT/a" --workers $W
  cmp_ rep --kind replay "$OUT/a" "$OUT/rep"
  step tr twin --base "$OUT/a" --mode refeed --minutes $SNAP --only "$only" $P --workers $W
  cmp_ tr --kind twins "$OUT/a" "$OUT/tr"
}

[ "$MODE" = m4 ] && MODE=full
if [ "$MODE" = main ]; then
  log "S0.1 main (lean) start on $(hostname), commit $(git rev-parse --short HEAD), policy $POL, W=$W"
  lean "${MAIN_SEEDS:-1-25}" "${MAIN_ONLY:-5:1-8;10:9-16;15:17-25}"
  log "S0.1 main done. OUT/a is the shared base pool for S0.4-S0.6 (100 games, snapshots at minutes $SNAP)"
elif [ "$MODE" = node ]; then
  # Its base set is a subset of main's, so the cross-platform check is:  s01 compare --subset MAIN_OUT/a OUT/a
  log "S0.1 node start on $(hostname), commit $(git rev-parse --short HEAD), policy $POL, W=$W"
  lean "${NODE_SEEDS:-1-3}" "${NODE_ONLY:-5:1;10:2;15:3}"
  log "S0.1 node done: send OUT/a to the machine holding MAIN_OUT for the cross-platform compare"
elif [ "$MODE" = full ]; then
  log "S0.1 full start on $(hostname), commit $(git rev-parse --short HEAD), policy $POL, W=$W"
  play a $P --cities $C --seeds 1-75 --workers $H --snap-minutes 6,12,18
  play b $P --cities $C --seeds 1-75 --workers $W --order shuffle
  cmp_ ab "$OUT/a" "$OUT/b"
  step rep replay --base "$OUT/a" --workers $W
  cmp_ rep --kind replay "$OUT/a" "$OUT/rep"
  step tr twin --base "$OUT/a" --mode refeed --minutes 6,12,18 --only "6:1-25;12:26-50;18:51-75" $P --workers $W
  cmp_ tr --kind twins "$OUT/a" "$OUT/tr"
  step tp twin --base "$OUT/a" --mode playto --minutes 12 --only "12:1-25" $P --workers $W
  cmp_ tp --kind twins "$OUT/a" "$OUT/tp"
  if [ "$POL" != "$CSTAR" ]; then
    play sa $PS --cities $C --seeds 1-25 --workers $H
    play sb $PS --cities $C --seeds 1-25 --workers $W --order reverse
    cmp_ sab "$OUT/sa" "$OUT/sb"
    step srep replay --base "$OUT/sa" --workers $W
    cmp_ srep --kind replay "$OUT/sa" "$OUT/srep"
  fi
  log "S0.1 full done"
elif [ "$MODE" = x ]; then
  log "S0.1 cross-platform start on $(hostname), commit $(git rev-parse --short HEAD), policy $POL, W=$W"
  play x $P --cities $C --seeds 1-25 --workers $W --order shuffle
  log "S0.1 cross-platform done: compare against main with  s01 compare --subset MAIN_OUT/a $OUT/x"
else
  echo "mode must be main, node, full or x"; exit 2
fi
