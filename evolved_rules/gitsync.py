"""gp8.2: share an Engine's games between machines through a GitHub repository (no network link between them).

The master (the machine running evolve7) publishes each batch of uncached games as a "round" on the branch
`<prefix>-jobs`; every worker plays its assigned share and pushes its results to its own branch `<prefix>-res-<name>`.
Each branch has exactly one writer, so pushes never conflict and are always fast-forwards. Games are deterministic
per (text, map, cap) under keyed randomness, so where a game is played does not change its result; the master checks
every result's simulator, city and seed as for local games (engine.check_simulator) and its text hash.

Master (in evolve7, via --git-sync CONFIG): GitEngine.play() plays its own share on local workers, then collects the
others' results from GitHub. A machine that has pushed nothing for the round within `absent_s`, or that is still
missing games `grace_s` after the master's own share is done and has delivered nothing for `grace_s`, has failed
the round. gp82-fix: the failed machines'
missing games go out once more as a rescue round (rounds/<id>-r1) dealt to the master and to every worker that has
started the round and not failed it, by their shares; workers need no change for this, since they play any open round.
A worker's rescue part is queued behind its own share, so it is never "absent"; it is late `grace_s` after
both the master's own part of the rescue and the worker's own share are done, and then the master plays it. Also gp82-fix:
  - at start the master closes (writes .done for) every round still open on the jobs branch: a restarted master
    never collects an earlier process's round, so workers must stop playing it; a round whose id is already taken
    is published as <id>-2, -3, ... with the current shares (the old master could publish its next round in the same
    second it was stopped, and the new one used to adopt that file while keeping its own, different, assignment);
  - the shares are read again from the config file at every round, so they change without a restart;
  - `worker_commit` (optional): the commit put in each round for the workers' check, when the master runs a later
    commit that differs from it only in master-side files (MASTER_ONLY); the master refuses to start otherwise.

Worker:
  PY -m evolved_rules.gitsync worker --config SYNC.json --name rig --workers 30

Config JSON: {"url": "https://github.com/OWNER/REPO.git", "prefix": "gp82", "master": "m4",
              "shares": {"m4": 0.25, "rig": 0.6, "lab": 0.15}, "poll_s": 30, "absent_s": 900, "grace_s": 900,
              "worker_commit": "<sha>" (optional)}

Files on the jobs branch: rounds/<id>.json {"round", "cache_version", "commit", "cap_s", "texts": {hash: text},
"jobs": [[i, hash, seed], ...], "assign": {name: [i, ...]}, "master_commit"} and rounds/<id>.done once the master has
every result (or has closed it at a restart).
On a result branch: results/<id>.jsonl, one {"i", "hash", "seed", "result"} per line.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REF_NS = "refs/gp82"
# gp82-fix: files that only the master runs (never imported by a worker's games); see `worker_commit`
MASTER_PUSH_TRIES = 10  # gp82-fix: the master waits out a network outage of about 7 minutes before it gives up
MASTER_ONLY = ("evolved_rules/gitsync.py", "evolved_rules/evolve7.py", "evolved_rules/tests/", "evolved_rules/seeds/gp82/")


# --- git plumbing ------------------------------------------------------------------------------------------------

class Git:
    """Plumbing on a repository's object store: commits files to a private ref without touching any worktree."""

    def __init__(self, repo: str | Path, url: str):
        self.repo, self.url = str(repo), url
        self.env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never"}

    def run(self, *args: str, input: bytes | None = None, env: dict | None = None, check: bool = True) -> str:
        r = subprocess.run(["git", "-C", self.repo, *args], input=input, capture_output=True,
                           env=env or self.env, timeout=300)
        if check and r.returncode != 0:
            raise RuntimeError(f"git {' '.join(args)} failed: {r.stderr.decode(errors='replace').strip()}")
        return r.stdout.decode("utf-8", errors="replace").strip() if r.returncode == 0 else ""

    def rev(self, ref: str) -> str:
        return self.run("rev-parse", "--verify", "-q", ref + "^{commit}", check=False)

    def fetch(self, branch: str) -> str:
        """Fetch <branch> from the URL into refs/gp82/remote/<branch>; its commit, or '' when it does not exist."""
        local = f"{REF_NS}/remote/{branch}"
        r = subprocess.run(["git", "-C", self.repo, "fetch", "-q", "--no-tags", self.url,
                            f"+refs/heads/{branch}:{local}"], capture_output=True, env=self.env, timeout=300)
        if r.returncode != 0:
            err = r.stderr.decode(errors="replace")
            if "couldn't find remote ref" in err or "could not find remote ref" in err:
                return ""
            raise RuntimeError(f"git fetch {branch} failed: {err.strip()}")
        return self.rev(local)

    def show(self, ref: str, path: str) -> bytes | None:
        r = subprocess.run(["git", "-C", self.repo, "show", f"{ref}:{path}"], capture_output=True, env=self.env,
                           timeout=300)
        return r.stdout if r.returncode == 0 else None

    def ls(self, ref: str, path: str) -> list[str]:
        out = self.run("ls-tree", "--name-only", f"{ref}:{path}", check=False) if self.rev(ref) else ""
        return [x for x in out.splitlines() if x]

    def commit(self, ref: str, files: dict[str, bytes], message: str) -> str:
        """A new commit on `ref` (parent: its current commit) with `files` added or replaced; returns its id."""
        parent = self.rev(ref)
        with tempfile.TemporaryDirectory() as td:
            env = {**self.env, "GIT_INDEX_FILE": str(Path(td) / "index")}
            if parent:
                self.run("read-tree", parent, env=env)
            for path, data in files.items():
                blob = self.run("hash-object", "-w", "--stdin", input=data, env=env)
                self.run("update-index", "--add", "--cacheinfo", f"100644,{blob},{path}", env=env)
            tree = self.run("write-tree", env=env)
        args = ["commit-tree", tree, "-m", message] + (["-p", parent] if parent else [])
        commit = self.run(*args)
        self.run("update-ref", ref, commit, *( [parent] if parent else [] ))
        return commit

    def push(self, ref: str, branch: str, tries: int = 5) -> None:
        last = ""
        for k in range(tries):
            try:
                r = subprocess.run(["git", "-C", self.repo, "push", "-q", self.url, f"{ref}:refs/heads/{branch}"],
                                   capture_output=True, env=self.env, timeout=300)
            except subprocess.TimeoutExpired:
                last = "timed out after 300 s"
            else:
                if r.returncode == 0:
                    return
                last = r.stderr.decode(errors="replace").strip()
            time.sleep(min(60, 5 * 2 ** k))
        raise RuntimeError(f"git push {branch} failed {tries} times: {last}")

    def adopt(self, own: str, branch: str) -> None:
        """Start the writable ref `own` from the published branch (after a restart or on another clone)."""
        remote = self.fetch(branch)
        mine = self.rev(own)
        if remote and not mine:
            self.run("update-ref", own, remote)
        elif remote and mine and remote != mine:
            base = self.run("merge-base", own, f"{REF_NS}/remote/{branch}", check=False)
            if base == mine:  # the published branch is ahead of ours: take it
                self.run("update-ref", own, remote)
            elif base != remote:
                raise RuntimeError(f"{own} and the published {branch} diverged; this branch has one writer")


# --- config ------------------------------------------------------------------------------------------------------

def load_config(path: str | Path) -> dict:
    cfg = json.loads(Path(path).read_text(encoding="utf-8"))
    cfg["path"] = str(Path(path).resolve())  # gp82-fix: the master re-reads its shares from here at every round
    cfg.setdefault("prefix", "gp82")
    cfg.setdefault("poll_s", 30)
    cfg.setdefault("absent_s", 900)
    cfg.setdefault("grace_s", 900)
    if cfg["master"] not in cfg["shares"]:
        raise ValueError("the master must have a share (it plays its own games)")
    if any(v < 0 for v in cfg["shares"].values()) or sum(cfg["shares"].values()) <= 0:
        raise ValueError("shares must be >= 0 and not all 0")
    return cfg


def check_worker_commit(git: "Git", head: str, worker_commit: str | None) -> str:
    """The commit the workers must run (gp82-fix): head, or worker_commit if head differs from it only in
    MASTER_ONLY files; ValueError otherwise."""
    if not worker_commit:
        return head
    full = git.run("rev-parse", "--verify", f"{worker_commit}^{{commit}}", check=False)
    if not full:
        raise ValueError(f"worker_commit {worker_commit} is not a commit in this repository")
    changed = [f for f in git.run("diff", "--name-only", full, head).splitlines() if f]
    bad = [f for f in changed if not any(f == m or (m.endswith("/") and f.startswith(m)) for m in MASTER_ONLY)]
    if bad:
        raise ValueError(f"commit {head[:8]} differs from worker_commit {full[:8]} outside the master-only files: {bad}")
    return full


def text_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def assign(n: int, shares: dict[str, float]) -> dict[str, list[int]]:
    """Deal job indices 0..n-1 to machines in proportion to their shares (largest-remainder, interleaved)."""
    names = sorted(shares)
    total = sum(shares.values())
    out = {m: [] for m in names}
    credit = {m: 0.0 for m in names}
    for i in range(n):
        for m in names:
            credit[m] += shares[m] / total
        m = max(names, key=lambda x: (credit[x], -names.index(x)))
        credit[m] -= 1.0
        out[m].append(i)
    return out


# --- master ------------------------------------------------------------------------------------------------------

def _engine_base():
    from .engine import Engine
    return Engine


class GitEngine(_engine_base()):
    """An Engine whose uncached games are shared with the workers named in the sync config."""

    def __init__(self, *args, sync: dict, repo: str | Path = ".", log=print, clock=time.time, **kwargs):
        super().__init__(*args, **kwargs)
        self.sync, self.log, self._wall = sync, log, clock
        self.git = Git(repo, sync["url"])
        self.jobs_branch = f"{sync['prefix']}-jobs"
        self.own = f"{REF_NS}/own/{self.jobs_branch}"
        self.git.adopt(self.own, self.jobs_branch)
        self.remote_games = self.stolen_games = self.rescued_games = 0
        self.worker_commit = self._check_worker_commit()
        self._close_open_rounds()

    # --- gp82-fix helpers ---------------------------------------------------------------------------------------

    def _check_worker_commit(self) -> str:
        from .remote import _commit
        head = _commit()
        wc = check_worker_commit(self.git, head, self.sync.get("worker_commit"))
        if wc != head:
            self.log(f"gitsync: master at {head[:8]}, workers at {wc[:8]} (they differ only in master-only files)")
        return wc

    def _close_open_rounds(self) -> None:
        names = self.git.ls(self.own, "rounds")
        done = {n[:-5] for n in names if n.endswith(".done")}
        stale = sorted(n[:-5] for n in names if n.endswith(".json") and n[:-5] not in done)
        if stale:
            self.git.commit(self.own, {f"rounds/{r}.done": b"closed at a master restart\n" for r in stale},
                            f"close {len(stale)} rounds left open by an earlier master process")
            self.git.push(self.own, self.jobs_branch, tries=MASTER_PUSH_TRIES)
            self.log(f"gitsync: closed {len(stale)} round(s) left open by an earlier master: {', '.join(stale)}")

    def _shares(self) -> dict[str, float]:
        """The shares from the config file now (gp82-fix), or the last good ones if the file is unreadable."""
        path = self.sync.get("path")
        if path:
            try:
                fresh = load_config(path)
                if fresh["master"] != self.sync["master"] or fresh["url"] != self.sync["url"] or \
                        fresh["prefix"] != self.sync["prefix"]:
                    raise ValueError("master, url and prefix cannot change in a running master")
                if fresh["shares"] != self.sync["shares"]:
                    self.log(f"gitsync: shares now {fresh['shares']} (were {self.sync['shares']})")
                for k in ("shares", "poll_s", "absent_s", "grace_s"):
                    self.sync[k] = fresh[k]
            except (OSError, ValueError, KeyError) as e:
                self.log(f"gitsync: config {path} unreadable ({e}); keeping shares {self.sync['shares']}")
        return {m: s for m, s in self.sync["shares"].items() if s > 0}

    def _publish(self, base: str, keys: list[tuple], shares: dict[str, float], what: str) -> tuple[str, dict]:
        """Publish keys as a new round dealt by shares; returns (round id, assignment)."""
        from .engine import cache_version
        from .remote import _commit
        rid, k = base, 1
        taken = set(self.git.ls(self.own, "rounds"))
        while f"{rid}.json" in taken:
            k += 1
            rid = f"{base}-{k}"
        plan = assign(len(keys), shares)
        doc = {"round": rid, "cache_version": cache_version(), "commit": self.worker_commit,
               "master_commit": _commit(), "cap_s": keys[0][3], "texts": {text_hash(k_[1]): k_[1] for k_ in keys},
               "jobs": [[i, text_hash(k_[1]), k_[2]] for i, k_ in enumerate(keys)], "assign": plan,
               "created": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
        self.git.commit(self.own, {f"rounds/{rid}.json": json.dumps(doc, indent=0).encode()},
                        f"round {rid}: {len(keys)} games{what}")
        self.git.push(self.own, self.jobs_branch, tries=MASTER_PUSH_TRIES)
        self.log(f"gitsync: round {rid} published{what}, {len(keys)} games: " +
                 ", ".join(f"{m} {len(v)}" for m, v in plan.items()))
        return rid, plan

    def _play_local(self, keys: list[tuple], stolen: bool = False) -> None:
        from .engine import _play_job, check_simulator

        def store(i: int, result: dict) -> None:
            if keys[i] in self._cache:
                return
            self.games_played += 1
            check_simulator(result, f"seed {keys[i][2]}", keys[i][2])
            self._store(keys[i], result)
        todo = [k for k in keys if k not in self._cache]
        if stolen:
            self.stolen_games += len(todo)
        if todo:
            keys = todo
            self._run([(f"seed {k[2]}", _play_job, (k[1], k[2], k[3]), self.timeout_s) for k in keys], store)

    def _take(self, m: str, rounds: dict[str, list[tuple]], progress: dict | None = None) -> set[str]:
        """Store worker m's results for every round given; returns the rounds for which m has pushed a file.
        progress[(m, round)] is set to the time of any round that brought new results."""
        from .engine import check_simulator
        branch = f"{self.sync['prefix']}-res-{m}"
        heard: set[str] = set()
        try:
            if not self.git.fetch(branch):
                return heard
        except (RuntimeError, subprocess.SubprocessError) as e:  # a network blip: try again at the next poll
            self.log(f"gitsync: fetching {branch} failed, retrying at the next poll ({str(e).splitlines()[-1][:160]})")
            return heard
        for rid, keys in rounds.items():
            data = self.git.show(f"{REF_NS}/remote/{branch}", f"results/{rid}.jsonl")
            if data is None:
                continue
            heard.add(rid)
            for line in data.decode("utf-8", errors="replace").splitlines():
                try:
                    r = json.loads(line)
                    key = keys[int(r["i"])]
                    if r["hash"] != text_hash(key[1]) or int(r["seed"]) != key[2] or key in self._cache:
                        continue
                    check_simulator(r["result"], f"seed {key[2]} from {m}", key[2])
                except (ValueError, KeyError, TypeError, IndexError):
                    continue
                self._store(key, r["result"])
                self.games_played += 1
                self.remote_games += 1
                if progress is not None:
                    progress[(m, rid)] = self._wall()
        return heard

    def play(self, jobs) -> list[dict]:
        from .engine import cache_key, canonical_text
        keys = []
        for text, seed in jobs:
            if isinstance(seed, bool) or not isinstance(seed, int):
                raise ValueError(f"a seed is an int, got {seed!r}")
            keys.append(cache_key(canonical_text(text), seed, self.cap_s))
        todo = [k for k in dict.fromkeys(keys) if k not in self._cache]
        others = {m: s for m, s in self.sync["shares"].items() if m != self.sync["master"] and s > 0}
        if todo and others:
            self._play_round(todo)
            out = super().play(jobs)  # every job is cached now
            self.cache_hits -= len(todo)  # the round's games are counted in games_played, not as cache hits
            return out
        return super().play(jobs)

    def _play_round(self, todo: list[tuple]) -> None:
        master = self.sync["master"]
        base = hashlib.sha256(json.dumps([[text_hash(k[1]), k[2], todo[0][3]] for k in todo]).encode()).hexdigest()[:16]
        rid, plan = self._publish(base, todo, self._shares(), "")
        rounds = {rid: todo}  # every round of this batch: id -> its keys (results are taken from all of them)
        published = self._wall()
        self._play_local([todo[i] for i in plan.get(master, [])])
        # units still owed: (machine, round id, keys, published time, the master's own part done, rescue level)
        units = [(m, rid, [todo[i] for i in v], published, self._wall(), 0) for m, v in plan.items() if m != master]
        heard: set[tuple[str, str]] = set()
        free_at: dict[str, float] = {}  # when each worker was first seen with its whole first share delivered
        progress: dict[tuple[str, str], float] = {}  # (worker, round) -> when it last delivered (or started)
        while units:
            for m in sorted(set(plan) - {master}):  # a failed machine's late results still count
                for r in self._take(m, rounds, progress):
                    if (m, r) not in heard:
                        heard.add((m, r))
                        progress.setdefault((m, r), self._wall())
            now, failed, alive = self._wall(), [], []
            for m, v in plan.items():
                if m not in free_at and all(todo[i] in self._cache for i in v):
                    free_at[m] = now
            for u in units:
                m, r, keys, pub, local_done, level = u
                if all(k in self._cache for k in keys):
                    continue
                grace = self.sync["grace_s"]
                if level == 0:  # late: grace_s past the master's own share AND grace_s without a delivery
                    absent = (m, r) not in heard and now - pub > self.sync["absent_s"]
                    late = now - local_done > grace and now - progress.get((m, r), pub) > grace
                else:  # a rescue part is queued behind the worker's own share: its clock starts when that is done
                    absent = False
                    start = max(local_done, free_at.get(m, math.inf), progress.get((m, r), 0.0))
                    late = now - start > grace
                if absent or late:
                    self.log(f"gitsync: round {r}: {m} {'absent' if absent else 'late'}, "
                             f"{sum(k not in self._cache for k in keys)} games missing")
                    failed.append(u)
                else:
                    alive.append(u)
            units = alive
            if failed:
                first = list(dict.fromkeys(k for u in failed if u[5] == 0 for k in u[2] if k not in self._cache))
                again = [k for k in dict.fromkeys(k for u in failed if u[5] > 0 for k in u[2])
                         if k not in self._cache and k not in first]
                down = {u[0] for u in failed}  # a worker still busy with its own share gets its rescue part
                helpers = {m: s for m, s in self._shares().items()  # queued after it (round ids sort that way)
                           if m == master or (m in plan and m not in down and (m, rid) in heard)}
                mine = []
                if first and len(helpers) > 1:  # one rescue round per failure of the first assignment
                    rrid, rplan = self._publish(f"{rid}-r1", first, helpers, " (rescue)")
                    rounds[rrid] = first
                    self.rescued_games += len(first)
                    rpub = self._wall()
                    self._play_local([first[i] for i in rplan.get(master, [])])
                    units += [(m, rrid, [first[i] for i in v], rpub, self._wall(), 1)
                              for m, v in rplan.items() if m != master]
                else:
                    mine = first
                self._play_local(mine + again, stolen=True)  # a failed rescue is played here
                continue
            if units:
                time.sleep(self.sync["poll_s"])
        self.git.commit(self.own, {f"rounds/{r}.done": b"done\n" for r in rounds},
                        f"round {rid} done" + (f" (+{len(rounds) - 1} rescue)" if len(rounds) > 1 else ""))
        self.git.push(self.own, self.jobs_branch, tries=MASTER_PUSH_TRIES)
        self.log(f"gitsync: round {rid} done in {self._wall() - published:.0f} s")


# --- worker ------------------------------------------------------------------------------------------------------

def worker(cfg: dict, name: str, workers: int, repo: str | Path = ".", cache: str | Path | None = None,
           randomness: str = "keyed", once: bool = False, log=print) -> None:
    """Play this machine's share of every open round, pushing results as they finish; loops until killed."""
    from .engine import Engine, cache_version
    from .remote import _commit
    git = Git(repo, cfg["url"])
    jobs_branch, res_branch = f"{cfg['prefix']}-jobs", f"{cfg['prefix']}-res-{name}"
    own = f"{REF_NS}/own/{res_branch}"
    git.adopt(own, res_branch)
    engine = Engine(workers=workers, cap_s=3600.0, cache_path=cache, randomness=randomness)
    version, commit = cache_version(), _commit()
    chunk = max(1, 2 * workers)
    refused: set[str] = set()
    log(f"gitsync worker {name}: {workers} workers, {version}, commit {commit[:8]}")
    try:
        while True:
            jref = f"{REF_NS}/remote/{jobs_branch}"
            git.fetch(jobs_branch)
            names = git.ls(jref, "rounds")
            done = {n[:-5] for n in names if n.endswith(".done")}
            busy = False
            for n in sorted(names):
                if not n.endswith(".json") or n[:-5] in done or n[:-5] in refused:
                    continue
                rid = n[:-5]
                doc = json.loads(git.show(jref, f"rounds/{n}"))
                if doc["cache_version"] != version or doc["commit"] != commit:
                    log(f"round {rid}: refused (master {doc['cache_version']} {doc['commit'][:8]}, "
                        f"here {version} {commit[:8]})")
                    refused.add(rid)
                    continue
                path = f"results/{rid}.jsonl"
                have = git.show(own, path) or b""
                got = {json.loads(l)["i"] for l in have.decode().splitlines() if l.strip()}
                todo = [j for j in doc["jobs"] if j[0] in set(doc["assign"].get(name, [])) and j[0] not in got]
                if not todo:
                    continue
                busy = True
                log(f"round {rid}: {len(todo)} games to play")
                if git.show(own, path) is None:  # tell the master at once that this round is being played
                    git.commit(own, {path: b""}, f"{name}: round {rid} started")
                    git.push(own, res_branch)
                for s in range(0, len(todo), chunk):
                    part = todo[s:s + chunk]
                    res = engine.play([(doc["texts"][h], seed) for _, h, seed in part])
                    lines = b"".join(json.dumps({"i": i, "hash": h, "seed": seed, "result": r}).encode() + b"\n"
                                     for (i, h, seed), r in zip(part, res))
                    have = (git.show(own, path) or b"") + lines
                    git.commit(own, {path: have}, f"{name}: round {rid} +{len(part)}")
                    git.push(own, res_branch)
                    git.fetch(jobs_branch)
                    if git.show(jref, f"rounds/{rid}.done") is not None:
                        log(f"round {rid}: closed by the master")
                        break
                log(f"round {rid}: share pushed")
            if once:
                return
            if not busy:
                time.sleep(cfg["poll_s"])
    finally:
        engine.close()


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="python -m evolved_rules.gitsync")
    sub = p.add_subparsers(dest="cmd", required=True)
    w = sub.add_parser("worker")
    w.add_argument("--config", required=True)
    w.add_argument("--name", required=True)
    w.add_argument("--workers", type=int, required=True)
    w.add_argument("--repo", default=".")
    w.add_argument("--cache", help="local cache JSONL, so a restart does not replay finished games")
    w.add_argument("--randomness", default="keyed")
    a = p.parse_args(argv)
    cfg = load_config(a.config)
    if a.name == cfg["master"]:
        p.error("the master plays its share inside evolve7, not as a worker")
    worker(cfg, a.name, a.workers, a.repo, a.cache, a.randomness,
           log=lambda *x: print(time.strftime("%Y-%m-%d %H:%M:%S"), *x, flush=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
