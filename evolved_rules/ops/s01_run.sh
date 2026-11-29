#!/bin/bash
# gp-10 S0.1 determinism run (plan: evolved_rules/plans/2026-11-29-gp10-stage0-machines.md). Run from the root of a
# clean worktree of branch gp10-s01 (simulator 2026-11-21.f35, keyed randomness), on an otherwise idle machine.
#
#   evolved_rules/ops/s01_run.sh main OUT [POLICY]   # full design, run on ONE machine (the 32-worker machine)
#   evolved_rules/ops/s01_run.sh node OUT [POLICY]   # per-machine check, run on EVERY other machine (M4, M1, laptop)
#   evolved_rules/ops/s01_run.sh x    OUT [POLICY]   # cross-platform games only (100 games, no A/A)
#
# POLICY defaults to C* (evolved_rules/final/gp8/challengers/cstar.txt), the gp-10 start formula f0 since gp-9 was
# stopped on 2026-11-29. "m4" is kept as an alias of "main". Seeds are training seeds 1-75 only, never validation or
# test blocks. Every step resumes with the same command. Results: OUT/*/games.jsonl and OUT/cmp_*.json; the pass rule
# is "every compare exits 0". W sets the worker count (default 10).
set -u
MODE=${1:?main|node|x}; OUT=${2:?out dir}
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
mkdir -p "$OUT"
log() { echo "$(date '+%F %T') $*" | tee -a "$OUT/run.log"; }
cmp_() { local name=$1; shift; $S compare "$@" --out "$OUT/cmp_$name.json" > "$OUT/cmp_$name.txt" 2>&1; log "compare $name exit $? $(tail -1 "$OUT/cmp_$name.txt")"; }
play() { local d=$1; shift; [ -f "$OUT/$d/meta.json" ] && grep -q '"finished"' "$OUT/$d/meta.json" && return 0
         local r=""; [ -d "$OUT/$d" ] && r="--resume"; $S play "$@" --out "$OUT/$d" $r >> "$OUT/$d.log" 2>&1; log "play $d exit $?"; }
step() { local d=$1 kind=$2; shift 2; [ -f "$OUT/$d/meta.json" ] && grep -q '"finished"' "$OUT/$d/meta.json" && return 0
         local r=""; [ -d "$OUT/$d" ] && r="--resume"; $S $kind "$@" --out "$OUT/$d" $r >> "$OUT/$d.log" 2>&1; log "$kind $d exit $?"; }

[ "$MODE" = m4 ] && MODE=main
if [ "$MODE" = main ]; then
  log "S0.1 main start on $(hostname), commit $(git rev-parse --short HEAD), policy $POL, W=$W"
  # 1. base games at half load, with snapshots for the twins
  play a $P --cities $C --seeds 1-75 --workers $H --snap-minutes 6,12,18
  # 2. the same games under full load, in a different order on different worker hosts
  play b $P --cities $C --seeds 1-75 --workers $W --order shuffle
  cmp_ ab "$OUT/a" "$OUT/b"
  # 3. policy-free replay of every base game
  step rep replay --base "$OUT/a" --workers $W
  cmp_ rep --kind replay "$OUT/a" "$OUT/rep"
  # 4. refeed twins: 100 per minute (25 seeds x 4 cities each)
  step tr twin --base "$OUT/a" --mode refeed --minutes 6,12,18 --only "6:1-25;12:26-50;18:51-75" $P --workers $W
  cmp_ tr --kind twins "$OUT/a" "$OUT/tr"
  # 5. play-to-t twins: 100 at minute 12
  step tp twin --base "$OUT/a" --mode playto --minutes 12 --only "12:1-25" $P --workers $W
  cmp_ tp --kind twins "$OUT/a" "$OUT/tp"
  # 6. C* A/A and replay, only when the main policy is not C* itself
  if [ "$POL" != "$CSTAR" ]; then
    play sa $PS --cities $C --seeds 1-25 --workers $H
    play sb $PS --cities $C --seeds 1-25 --workers $W --order reverse
    cmp_ sab "$OUT/sa" "$OUT/sb"
    step srep replay --base "$OUT/sa" --workers $W
    cmp_ srep --kind replay "$OUT/sa" "$OUT/srep"
  fi
  log "S0.1 main done"
elif [ "$MODE" = node ]; then
  # Same-machine checks on a smaller set, so every machine that will make twins is tested on itself. Its base set
  # "a" is seeds 1-25, a subset of main's "a", so the cross-platform check is:  s01 compare --subset MAIN_OUT/a OUT/a
  NS=${NODE_SEEDS:-1-25}; NO=${NODE_ONLY:-6:1-8;12:9-16;18:17-25}
  log "S0.1 node start on $(hostname), commit $(git rev-parse --short HEAD), policy $POL, W=$W, seeds $NS"
  play a $P --cities $C --seeds $NS --workers $H --snap-minutes 6,12,18
  play b $P --cities $C --seeds $NS --workers $W --order shuffle
  cmp_ ab "$OUT/a" "$OUT/b"
  step rep replay --base "$OUT/a" --workers $W
  cmp_ rep --kind replay "$OUT/a" "$OUT/rep"
  step tr twin --base "$OUT/a" --mode refeed --minutes 6,12,18 --only "$NO" $P --workers $W
  cmp_ tr --kind twins "$OUT/a" "$OUT/tr"
  log "S0.1 node done: send OUT/a to the machine holding MAIN_OUT for the cross-platform compare"
elif [ "$MODE" = x ]; then
  log "S0.1 cross-platform start on $(hostname), commit $(git rev-parse --short HEAD), policy $POL, W=$W"
  play x $P --cities $C --seeds 1-25 --workers $W --order shuffle
  log "S0.1 cross-platform done: compare against main with  s01 compare --subset MAIN_OUT/a $OUT/x"
else
  echo "mode must be main, node or x"; exit 2
fi
