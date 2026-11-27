#!/bin/bash
# Mac-side watcher for the laptop's model hand-back and the rollout-day mask caches (Plan 2 Task 1, open item 3).
# Run it detached, one instance, from the main worktree (or a run checkout):
#   nohup caffeinate -i bash strokeq/mac-watch.sh > output/strokeq/logs/mac-watch.out 2>&1 &
#   bash strokeq/mac-watch.sh --once [--dry-run]     # one pass; --dry-run prints what it would do and writes nothing
#
# Every SQ_WATCH_INTERVAL seconds (default 300):
#  (a) for each $SQ_SHARE/models/<NAME>/ that holds <NAME>.sha256 (the night queue writes it last, so its presence
#      means the copy is complete) and is not yet handled: check the sha256 file (LF only, lines
#      "<64 lowercase hex>  <bare file name>", model.pt listed), verify the files against it, copy the listed files
#      and then the sha256 file to $SQ_OUTPUT/models/<NAME>/, verify the copy, append to logs/mac-watch.log, and start
#      the waiting job logs/watch-jobs/<NAME>.sh (written on the Mac beforehand) if it exists, detached under
#      caffeinate, its output in logs/watch-job-<NAME>.log and its pid in logs/watch-job-<NAME>.pid. A model is
#      handled once per sha256-file content (logs/mac-watch.handled). A model that fails verification is refused and
#      logged once per sha256-file content (logs/mac-watch.refused) and re-checked every pass. A destination file that
#      exists with other bytes refuses the copy: nothing is ever overwritten.
#  (b) while logs/watch-maskcache.on exists (one wave folder name per line; '#' comments), every
#      SQ_MASKCACHE_INTERVAL seconds (default 1800; at once with --once) run
#      $SQPY -m strokeq.maskcache build --games $SQ_OUTPUT/games/<wave> --out $SQ_OUTPUT/maskcache --workers 1
#      for each listed wave folder that exists, in the foreground, output appended to logs/mac-watch-maskcache.log.
# It never deletes anything, never writes to the share and never edits a staged set.
#
# One instance: the pid is kept in logs/mac-watch.pid; a second start exits 1 while the recorded pid is alive and
# is a mac-watch process (a stale pid file is taken over). --dry-run neither checks nor writes the pid file.
# Paths (env, for tests and other checkouts): SQ_ROOT (repo root; default the parent of this script's folder),
# SQ_SHARE (default ~/sq-share), SQ_OUTPUT (default $SQ_ROOT/output/strokeq), SQPY (default
# $SQ_ROOT/.venv/bin/python). Logs live in $SQ_OUTPUT/logs. bash 3.2 compatible (macOS /bin/bash).
set -u

ONCE=0
DRY=0
for arg in "$@"; do
    case "$arg" in
        --once) ONCE=1 ;;
        --dry-run) DRY=1 ;;
        -h|--help) sed -n '2,30p' "$0"; exit 0 ;;
        *) echo "mac-watch: unknown argument $arg" >&2; exit 2 ;;
    esac
done

HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=${SQ_ROOT:-$(dirname "$HERE")}
SHARE=${SQ_SHARE:-$HOME/sq-share}
OUT=${SQ_OUTPUT:-$ROOT/output/strokeq}
PY=${SQPY:-$ROOT/.venv/bin/python}
INTERVAL=${SQ_WATCH_INTERVAL:-300}
MC_INTERVAL=${SQ_MASKCACHE_INTERVAL:-1800}
LOGS=$OUT/logs
LOG=$LOGS/mac-watch.log
PIDFILE=$LOGS/mac-watch.pid
HANDLED=$LOGS/mac-watch.handled
REFUSED=$LOGS/mac-watch.refused
MC_ON=$LOGS/watch-maskcache.on
NAME_RE='^[A-Za-z0-9._-]+$'

log() {
    local line
    line="$(date '+%Y-%m-%dT%H:%M:%S%z') $*"
    if [ "$DRY" = 1 ]; then
        echo "[dry-run] $line"
    else
        echo "$line"
        echo "$line" >> "$LOG"
    fi
}

sha_of() { shasum -a 256 "$1" | cut -d' ' -f1; }

# Exit status 0 when the sha256 file in dir is well formed and every listed file matches; prints the reason if not.
verify_dir() {
    local dir=$1 sumfile=$2 line
    if [ ! -s "$dir/$sumfile" ]; then echo "empty sha256 file"; return 1; fi
    if LC_ALL=C grep -q $'\r' "$dir/$sumfile"; then echo "sha256 file has CR line ends"; return 1; fi
    while IFS= read -r line || [ -n "$line" ]; do
        if ! echo "$line" | LC_ALL=C grep -Eq '^[0-9a-f]{64}  [A-Za-z0-9._-]+$'; then
            echo "malformed sha256 line: $line"; return 1
        fi
    done < "$dir/$sumfile"
    if ! LC_ALL=C grep -Eq '^[0-9a-f]{64}  model\.pt$' "$dir/$sumfile"; then echo "model.pt not listed"; return 1; fi
    if ! (cd "$dir" && shasum -a 256 -c "$sumfile" > /dev/null 2>&1); then
        echo "sha256 mismatch: $(cd "$dir" && shasum -a 256 -c "$sumfile" 2>&1 | grep -v ': OK$' | tr '\n' ' ')"
        return 1
    fi
    return 0
}

handle_model() {
    local src=$1 name sumfile key reason dest f files
    name=$(basename "$src")
    sumfile=$name.sha256
    [ -f "$src/$sumfile" ] || return 0
    if ! echo "$name" | grep -Eq "$NAME_RE"; then log "skip $src: bad model name"; return 0; fi
    key="$name $(sha_of "$src/$sumfile")"
    if [ -f "$HANDLED" ] && grep -qxF "$key" "$HANDLED"; then return 0; fi

    if ! reason=$(verify_dir "$src" "$sumfile"); then
        if [ -f "$REFUSED" ] && grep -qxF "$key" "$REFUSED"; then return 0; fi
        log "REFUSED $name: $reason"
        [ "$DRY" = 1 ] || echo "$key" >> "$REFUSED"
        return 0
    fi

    dest=$OUT/models/$name
    files=$(cut -c67- "$src/$sumfile")
    for f in $files $sumfile; do
        if [ -e "$dest/$f" ] && ! cmp -s "$src/$f" "$dest/$f"; then
            if [ -f "$REFUSED" ] && grep -qxF "$key" "$REFUSED"; then return 0; fi
            log "REFUSED $name: $dest/$f exists with other bytes (nothing overwritten)"
            [ "$DRY" = 1 ] || echo "$key" >> "$REFUSED"
            return 0
        fi
    done

    if [ "$DRY" = 1 ]; then
        log "would copy $name ($(echo $files | wc -w | tr -d ' ') files + $sumfile) to $dest"
        [ -f "$LOGS/watch-jobs/$name.sh" ] && log "would start watch job $LOGS/watch-jobs/$name.sh"
        return 0
    fi
    mkdir -p "$dest"
    for f in $files $sumfile; do  # the sha256 file last, as on the share
        [ -e "$dest/$f" ] || cp -p "$src/$f" "$dest/$f" || { log "COPY FAILED $name: $f"; return 0; }
    done
    if ! reason=$(verify_dir "$dest" "$sumfile"); then
        log "COPY VERIFY FAILED $name at $dest: $reason"
        return 0
    fi
    echo "$key" >> "$HANDLED"
    log "copied $name to $dest (verified: $(echo $files | tr '\n' ' '))"

    local job=$LOGS/watch-jobs/$name.sh caff=""
    if [ -f "$job" ]; then
        command -v caffeinate > /dev/null 2>&1 && caff="caffeinate -i"
        (cd "$ROOT" || exit 1; nohup $caff bash "$job" > "$LOGS/watch-job-$name.log" 2>&1 < /dev/null &
         echo $! > "$LOGS/watch-job-$name.pid")
        log "started watch job $job (pid $(cat "$LOGS/watch-job-$name.pid"), log $LOGS/watch-job-$name.log)"
    fi
}

maskcache_pass() {
    local wave
    while IFS= read -r wave || [ -n "$wave" ]; do
        wave=$(echo "$wave" | sed 's/#.*//' | tr -d ' \t\r')
        [ -n "$wave" ] || continue
        if ! echo "$wave" | grep -Eq "$NAME_RE"; then log "maskcache: skip bad wave name $wave"; continue; fi
        if [ ! -d "$OUT/games/$wave" ]; then log "maskcache: no folder $OUT/games/$wave"; continue; fi
        if [ "$DRY" = 1 ]; then
            log "would run: $PY -m strokeq.maskcache build --games $OUT/games/$wave --out $OUT/maskcache --workers 1"
            continue
        fi
        log "maskcache build $wave"
        if (cd "$ROOT" && "$PY" -m strokeq.maskcache build --games "$OUT/games/$wave" --out "$OUT/maskcache" \
                --workers 1 >> "$LOGS/mac-watch-maskcache.log" 2>&1); then
            log "maskcache build $wave ok"
        else
            log "maskcache build $wave FAILED (exit $?; see mac-watch-maskcache.log)"
        fi
    done < "$MC_ON"
}

if [ "$DRY" = 0 ]; then
    mkdir -p "$LOGS"
    if [ -f "$PIDFILE" ]; then
        old=$(cat "$PIDFILE")
        if [ -n "$old" ] && [ "$old" != "$$" ] && kill -0 "$old" 2> /dev/null \
                && ps -p "$old" -o command= | grep -q 'mac-watch'; then
            echo "mac-watch: already running (pid $old)" >&2
            exit 1
        fi
    fi
    echo $$ > "$PIDFILE"
fi

log "mac-watch start (pid $$, share $SHARE, output $OUT$([ "$ONCE" = 1 ] && echo ', once'))"
last_mc=0
while :; do
    if [ -d "$SHARE/models" ]; then
        for d in "$SHARE"/models/*/; do
            [ -d "$d" ] && handle_model "${d%/}"
        done
    else
        log "share models folder $SHARE/models not reachable"
    fi
    now=$(date +%s)
    if [ -f "$MC_ON" ] && { [ "$ONCE" = 1 ] || [ $((now - last_mc)) -ge "$MC_INTERVAL" ]; }; then
        maskcache_pass
        last_mc=$now
    fi
    [ "$ONCE" = 1 ] && break
    sleep "$INTERVAL"
done
exit 0
