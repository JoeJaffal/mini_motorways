#!/bin/bash
# gp-10 S0.1 determinism run (gp10-notes/2026-11-29-s0.1-setup.md). Run from the root of a clean worktree of branch
# gp10-s01 (simulator f35-keyed, gp-9 code ab4f135), AFTER gp-9's validation-B has finished on this machine.
#
#   evolved_rules/ops/s01_run.sh m4  OUT C9_FILE    # the main design (about 6.5 h on a free M4 at 10 slots)
#   evolved_rules/ops/s01_run.sh x   OUT C9_FILE    # cross-platform set: 100 C9 games (M1, laptop)
#
# Seeds are training seeds 1-75 only, never validation or test blocks. Every step can be resumed with the same
# command (s01 --resume). Results: OUT/*/games.jsonl and OUT/cmp_*.json; the pass rule is "every compare exits 0".
set -u
MODE=${1:?m4|x}; OUT=${2:?out dir}; C9=${3:?C9 policy text file}
PY=${PY:-python3}
export PYTHONHASHSEED=0
unset EVOLVED_RULES_HOST_DLL
[ -z "$(git status --porcelain --untracked-files=no)" ] || { echo "worktree not clean"; exit 1; }
[ -f simulation/Headless/bin/Release/net8.0/TrafficHost.dll ] || dotnet build -c Release simulation/Headless/TrafficHost.csproj
S="$PY -m evolved_rules.ops.s01"
C=LosAngeles,Tokyo,DarEsSalaam,Beijing
P9="--policy c9=$C9"
PS="--policy cstar=evolved_rules/final/gp8/challengers/cstar.txt"
W=${W:-10}
mkdir -p "$OUT"
log() { echo "$(date '+%F %T') $*" | tee -a "$OUT/run.log"; }
cmp_() { local name=$1; shift; $S compare "$@" --out "$OUT/cmp_$name.json" > "$OUT/cmp_$name.txt" 2>&1; log "compare $name exit $? $(tail -1 "$OUT/cmp_$name.txt")"; }
play() { local d=$1; shift; [ -f "$OUT/$d/meta.json" ] && grep -q '"finished"' "$OUT/$d/meta.json" && return 0
         local r=""; [ -d "$OUT/$d" ] && r="--resume"; $S play "$@" --out "$OUT/$d" $r >> "$OUT/$d.log" 2>&1; log "play $d exit $?"; }
step() { local d=$1 kind=$2; shift 2; [ -f "$OUT/$d/meta.json" ] && grep -q '"finished"' "$OUT/$d/meta.json" && return 0
         local r=""; [ -d "$OUT/$d" ] && r="--resume"; $S $kind "$@" --out "$OUT/$d" $r >> "$OUT/$d.log" 2>&1; log "$kind $d exit $?"; }

if [ "$MODE" = m4 ]; then
  log "S0.1 m4 start, commit $(git rev-parse --short HEAD), W=$W"
  # 1. C9 base games, half load (5 slots), snapshots for the twins
  play a $P9 --cities $C --seeds 1-75 --workers 5 --snap-minutes 6,12,18
  # 2. the same games under production load, in a different order on different worker hosts
  play b $P9 --cities $C --seeds 1-75 --workers $W --order shuffle
  cmp_ ab "$OUT/a" "$OUT/b"
  # 3. policy-free replay of every base game
  step rep replay --base "$OUT/a" --workers $W
  cmp_ rep --kind replay "$OUT/a" "$OUT/rep"
  # 4. refeed twins: 100 per minute (25 seeds x 4 cities each)
  step tr twin --base "$OUT/a" --mode refeed --minutes 6,12,18 --only "6:1-25;12:26-50;18:51-75" $P9 --workers $W
  cmp_ tr --kind twins "$OUT/a" "$OUT/tr"
  # 5. play-to-t twins: 100 at minute 12
  step tp twin --base "$OUT/a" --mode playto --minutes 12 --only "12:1-25" $P9 --workers $W
  cmp_ tp --kind twins "$OUT/a" "$OUT/tp"
  # 6. C* (gp-8 code paths; the policy the tools were built on): A/A and replay on 100 games
  play sa $PS --cities $C --seeds 1-25 --workers 5
  play sb $PS --cities $C --seeds 1-25 --workers $W --order reverse
  cmp_ sab "$OUT/sa" "$OUT/sb"
  step srep replay --base "$OUT/sa" --workers $W
  cmp_ srep --kind replay "$OUT/sa" "$OUT/srep"
  log "S0.1 m4 done"
elif [ "$MODE" = x ]; then
  log "S0.1 cross-platform start on $(hostname), commit $(git rev-parse --short HEAD), W=$W"
  play x $P9 --cities $C --seeds 1-25 --workers $W --order shuffle
  log "S0.1 cross-platform done: compare against the M4 with  s01 compare --subset M4_OUT/a $OUT/x"
else
  echo "mode must be m4 or x"; exit 2
fi
