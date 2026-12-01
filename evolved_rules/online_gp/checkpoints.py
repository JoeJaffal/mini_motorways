"""Play outstanding table cells in groups sharing one verified host checkpoint."""
import argparse
import json
import os
import pickle
import platform
import time
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
from pathlib import Path

from evolved_rules import evaluate
from evolved_rules.host import HostError, default_host_dll, simulator_version
from evolved_rules.ops import s01, s0twin

from .library import BASE, ENTRIES, entry_text
from .table import VERSION, build, digest, file_digest, outcome, save
from .trigger import GRID


def branch_group(pool, cap, city, seed, minute, entries, policy="f0"):
    started = time.monotonic()
    text = BASE.read_text()
    job = dict(policy=policy, city=city, seed=seed, minute=minute, base=str(pool),
               cap=cap, text=text, variant="edit")
    host = s01._host()
    session, tracker, snap, mismatch = s0twin._restored(job, host)
    if mismatch is not None:
        raise ValueError(f"{city}/{seed}/{minute} prefix mismatch: {mismatch}")
    expected_digest = snap["session"].recorder.digests[-1]
    cached = len(entries) > 1
    fallback = None
    if cached:
        try:
            host.call(command="checkpoint")
        except HostError as exc:
            if "Unsupported checkpoint type" not in str(exc) and "Unsupported reference array" not in str(exc):
                raise
            # An unfamiliar managed type takes the verified Stage 0 refeed path.
            cached = False
            fallback = str(exc)
    if cached:
        snapshot = (pool/"snaps"/(s01.key_of(policy, city, seed, minute)+".pkl")).read_bytes()
    prefix_seconds = time.monotonic() - started
    results = {}
    for index, name in enumerate(entries):
        if index and cached:
            obs = host.call(command="restoreCheckpoint")["observation"]
            if s01.obs_digest(obs) != expected_digest:
                raise ValueError(f"{city}/{seed}/{minute} restored observation differs")
            snap = pickle.loads(snapshot)
            session, tracker = s01._restore(snap, host, obs)
        job["edit_text"] = entry_text(text, ENTRIES[name])
        restored = (session, tracker, snap, None) if index == 0 or cached else None
        row = s0twin._twin(job, restored=restored)
        results[name] = {k: row[k] for k in (*s01.FIELDS, "wall")}
    return dict(city=city, seed=seed, minute=minute, results=results,
                prefix_seconds=prefix_seconds, seconds=time.monotonic()-started, fallback=fallback)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", required=True, type=Path)
    p.add_argument("--tag", required=True)
    p.add_argument("--workers", type=int, required=True)
    p.add_argument("--seeds", help="Compute only these learning seeds and leave final assembly to the coordinator")
    args = p.parse_args()
    owned = set(s01._seeds(args.seeds)) if args.seeds is not None else None
    if owned is not None and (not owned or not owned <= set(range(400, 438))):
        p.error("sharded runs require learning seeds 400–437")
    if args.workers < 1:
        p.error("workers must be positive")
    pool = args.root/"pool"
    meta = s01.load_meta(pool)
    if (meta["machine"] != platform.node() or simulator_version() != VERSION
            or os.environ.get("PYTHONHASHSEED") != "0"):
        p.error("requires local f35 base pool and hash seed 0")
    os.environ[s01.RANDOMNESS_ENV] = "keyed"
    # Import original donor outputs through the same provenance checks as table build.
    sources = {e: args.root/f"twin-{e}" for e in ENTRIES if (args.root/f"twin-{e}/meta.json").exists()}
    t = build(args.tag, pool, args.root/"series", sources)
    if t.excluded:
        raise ValueError(f"{len(t.excluded)} excluded source rows require review")
    folder = args.root/"checkpoint-groups"
    folder.mkdir(exist_ok=True)
    signature = dict(host_sha256=file_digest(default_host_dll()), cap=t.cap, simulator=VERSION, base=digest(BASE.read_text()),
                     edits={e.name: digest(entry_text(BASE.read_text(), e)) for e in ENTRIES.values()})
    manifest = folder/"manifest.json"
    if manifest.exists() and json.loads(manifest.read_text()) != signature:
        raise ValueError(f"checkpoint source configuration differs: {manifest}")
    s01._write_atomic(manifest, json.dumps(signature).encode())
    policy, = meta["policies"]
    jobs = {}
    maps = t.maps
    if owned is not None:
        maps = [k for k in t.maps if int(k.rsplit("|", 1)[1]) in owned]
        if {int(k.rsplit("|", 1)[1]) for k in maps} != owned:
            p.error("requested seeds are missing from this pool")
    for k in maps:
        _, city, seed = k.split("|")
        for m in GRID:
            if m > t.ended[k]:
                continue
            path = folder/(s01.key_of(policy, city, int(seed), m)+".json")
            if path.exists():
                record = json.loads(path.read_text())
                if (record["city"], record["seed"], record["minute"], record["base_chain"]) != (
                        city, int(seed), m, t.chains[k]):
                    raise ValueError(f"stale checkpoint group {path}")
                for name, row in record["results"].items():
                    t.diff[k, m, name] = row["trips"] - t.base[k]
                    t.chains[f"{k}|{m}|{name}"] = row["chain"]
            missing = [e for e in ENTRIES if (k, m, e) not in t.diff]
            if missing:
                jobs[path] = (k, city, int(seed), m, missing)
    print(f"{len(jobs)} checkpoint groups, {sum(len(j[-1]) for j in jobs.values())} remaining cells", flush=True)
    with ProcessPoolExecutor(args.workers, mp_context=evaluate.MP_CONTEXT, initializer=evaluate._init_worker) as ex:
        pending = {}
        todo = iter(jobs.items())
        completed = 0
        while True:
            while len(pending) < 2 * args.workers:
                item = next(todo, None)
                if item is None:
                    break
                path, (k, city, seed, m, entries) = item
                future = ex.submit(branch_group, pool, t.cap, city, seed, m, entries, policy)
                pending[future] = (path, k)
            if not pending:
                break
            finished, _ = wait(pending, return_when=FIRST_COMPLETED)
            for future in finished:
                path, k = pending.pop(future)
                record = future.result()
                m = record["minute"]
                record["base_chain"] = t.chains[k]
                if path.exists():
                    record["results"].update(json.loads(path.read_text())["results"])
                s01._write_atomic(path, json.dumps(record).encode())
                for e, row in record["results"].items():
                    t.diff[k, m, e] = row["trips"] - t.base[k]
                    t.chains[f"{k}|{m}|{e}"] = row["chain"]
                completed += 1
                print(f"[{completed}/{len(jobs)}] {path.stem} {len(record['results'])} cells", flush=True)
    if owned is not None:
        print("Assigned learning seeds complete", sorted(owned), flush=True)
        return
    for k in t.maps:
        for m in GRID:
            for e in ENTRIES:
                outcome(t, k, m, e)
    save(t, args.root/"table.json")
    print(f"{len(t.maps)} maps, {len(t.diff)} verified cells", flush=True)


if __name__ == "__main__":
    main()
