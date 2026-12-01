#!/usr/bin/env bash
# Merge fully populated shards, freeze candidates, and run the preregistered final comparison.
set -euo pipefail
cd "$(dirname "$0")/../.."
export PYTHONHASHSEED=0 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
py=${PYTHON:-python}
out=${CONTROL_DIR:?set CONTROL_DIR}
workers=${W:-32}
mkdir -p "$out"
if [[ ! -s "$out/frozen.json" ]]; then
    "$py" -m evolved_rules.online_gp.table merge "$@" --out "$out/merged.json"
    echo '[{"cond":["Leaf","time",">",360],"min_minute":3,"entry":"prio_gp3"}]' > "$out/check-rules.json"
    "$py" -m evolved_rules.online_gp.live check --table "$out/merged.json" --rules "$out/check-rules.json" --maps 8 --workers 8
    "$py" -m evolved_rules.online_gp.search --table "$out/merged.json" --out "$out/frozen.json"
fi
gate=$("$py" - "$out/frozen.json" <<'PY'
import json
import sys
data = json.load(open(sys.argv[1]))
if not data["full_search_selection"]:
    raise SystemExit("incomplete search/selection maps")
print("pass" if data["validation_gate_passed"] else "stop")
PY
)
if [[ "$gate" == stop ]]; then
    echo "Pilot complete at the headroom gate. Frozen search results: $out/frozen.json"
    exit 0
fi
v="$out/validation"
"$py" -m evolved_rules.ops.s01 play --policy f0=evolved_rules/final/gp8/challengers/cstar.txt \
    --cities LosAngeles,Tokyo,DarEsSalaam,Beijing --seeds 450-499 \
    --snap-minutes 0,3,5,7,9,11,13,15,17,19,21 --out "$v/pool" --workers "$workers" --resume
"$py" -m evolved_rules.ops.s0twin series --base "$v/pool" --out "$v/series" --workers "$workers" --resume
"$py" -m evolved_rules.online_gp.validate run --rules "$out/frozen.json" --pool "$v/pool" \
    --series "$v/series" --out "$v/results" --workers "$workers"
"$py" -m evolved_rules.online_gp.validate report --results "$v/results" --pool "$v/pool" --out "$out/report.json"
"$py" - "$out/report.json" <<'PY'
import json
import sys
report = json.load(open(sys.argv[1]))
if not report["complete"]:
    raise SystemExit("incomplete validation report")
print("Full validation complete. State-triggering claim:", report["state_triggering_helps"])
PY
