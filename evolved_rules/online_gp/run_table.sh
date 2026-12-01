#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
export PYTHONHASHSEED=0
py=${PYTHON:-python}
tag=${TAG:?set TAG}
seeds=${SEEDS:?set SEEDS}
cities=${CITIES:-LosAngeles,Tokyo,DarEsSalaam,Beijing}
workers=${W:-3}
out=${OUT:-../s0-out/g10-$tag}
grid=0,3,5,7,9,11,13,15,17,19,21
policy=f0=evolved_rules/final/gp8/challengers/cstar.txt
first=$("$py" - "$seeds" "$out" <<'PYTHON'
import platform
import sys
from pathlib import Path

from evolved_rules.online_gp.library import BASE, LIBRARY, entry_text
from evolved_rules.online_gp.table import VERSION, digest
from evolved_rules.online_gp.trigger import GRID
from evolved_rules.host import simulator_version
from evolved_rules.ops import s01

seeds = s01._seeds(sys.argv[1])
output = Path(sys.argv[2])
if not seeds or not set(seeds) <= set(range(400, 450)):
    raise SystemExit("table generation accepts search/selection seeds 400-449")
if simulator_version() != VERSION:
    raise SystemExit(f"expected host build {VERSION}")
pool = output / "pool"
if (pool / "meta.json").exists():
    meta = s01.load_meta(pool)
    if meta["machine"] != platform.node() or meta["snap_minutes"] != list(GRID):
        raise SystemExit("existing pool belongs to another machine or uses another grid")
for entry in LIBRARY:
    directory = output / ("twin-" + entry.name)
    if (directory / "meta.json").exists():
        meta = s01.load_meta(directory)
        if (meta.get("edit_sha") != digest(entry_text(BASE.read_text(), entry))
                or Path(meta["base"]).resolve() != pool.resolve()):
            raise SystemExit(f"existing {directory} uses another base or edit")
print(min(seeds))
PYTHON
)
"$py" -m evolved_rules.ops.s01 play --policy "$policy" --cities "$cities" --seeds "$seeds" --snap-minutes "$grid" --out "$out/pool" --workers "$workers" --resume
common=(--base "$out/pool" --workers "$workers" --resume)
twin=("$py" -m evolved_rules.ops.s0twin twin "${common[@]}" --policy "$policy")
"$py" -m evolved_rules.ops.s0twin series "${common[@]}" --out "$out/series"
"${twin[@]}" --seeds "$first" --minutes 5 --variants inert --out "$out/inert"
"$py" -m evolved_rules.ops.s0twin check "$out/pool" "$out/inert"
if [[ ${G10_CHECKPOINTS:-0} == 1 ]]; then
    exec "$py" -m evolved_rules.online_gp.checkpoints --root "$out" --tag "$tag" --workers "$workers"
fi
dirs=()
for donor in evolved_rules/online_gp/donors/*.txt; do
    entry=$(basename "$donor" .txt)
    tree=$(cut -d: -f1 "$donor")
    "${twin[@]}" --minutes "$grid" --variants edit --edit-tree "$tree" --edit-from "$donor" --out "$out/twin-$entry"
    dirs+=("$entry=$out/twin-$entry")
done
"$py" -m evolved_rules.online_gp.table build --tag "$tag" --pool "$out/pool" --series "$out/series" --twins "${dirs[@]}" --out "$out/table.json"
