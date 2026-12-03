"""gp8.2: share an Engine's games between machines through a GitHub repository (no network link between them).

The master (the machine running evolve7) publishes each batch of uncached games as a "round" on the branch
`<prefix>-jobs`; every worker plays its assigned share and pushes its results to its own branch `<prefix>-res-<name>`.
Each branch has exactly one writer, so pushes never conflict and are always fast-forwards. Games are deterministic
per (text, map, cap) under keyed randomness, so where a game is played does not change its result; the master checks
every result's simulator, city and seed as for local games (engine.check_simulator) and its text hash.

Master (in evolve7, via --git-sync CONFIG): GitEngine.play() plays its own share on local workers, then collects the
others' results from GitHub. A machine that has pushed nothing for the round within `absent_s`, or that is still
missing games `grace_s` after the master's own share is done, has its missing games played by the master ("stolen").

Worker:
  PY -m evolved_rules.gitsync worker --config SYNC.json --name rig --workers 30

Config JSON: {"url": "https://github.com/OWNER/REPO.git", "prefix": "gp82", "master": "m4",
              "shares": {"m4": 0.25, "rig": 0.6, "lab": 0.15}, "poll_s": 30, "absent_s": 900, "grace_s": 900}

Files on the jobs branch: rounds/<id>.json {"round", "cache_version", "commit", "cap_s", "texts": {hash: text},
"jobs": [[i, hash, seed], ...], "assign": {name: [i, ...]}} and rounds/<id>.done once the master has every result.
On a result branch: results/<id>.jsonl, one {"i", "hash", "seed", "result"} per line.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REF_NS = "refs/gp82"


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
            r = subprocess.run(["git", "-C", self.repo, "push", "-q", self.url, f"{ref}:refs/heads/{branch}"],
                               capture_output=True, env=self.env, timeout=300)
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
    cfg.setdefault("prefix", "gp82")
    cfg.setdefault("poll_s", 30)
    cfg.setdefault("absent_s", 900)
    cfg.setdefault("grace_s", 900)
    if cfg["master"] not in cfg["shares"]:
        raise ValueError("the master must have a share (it plays its own games)")
    if any(v < 0 for v in cfg["shares"].values()) or sum(cfg["shares"].values()) <= 0:
        raise ValueError("shares must be >= 0 and not all 0")
    return cfg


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
        self.remote_games = self.stolen_games = 0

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
        from .engine import _play_job, cache_version, check_simulator
        from .remote import _commit
        texts = {text_hash(k[1]): k[1] for k in todo}
        jobs = [[i, text_hash(k[1]), k[2]] for i, k in enumerate(todo)]
        rid = hashlib.sha256(json.dumps([[j[1], j[2], todo[0][3]] for j in jobs]).encode()).hexdigest()[:16]
        shares = {m: s for m, s in self.sync["shares"].items() if s > 0}
        plan = assign(len(todo), shares)
        doc = {"round": rid, "cache_version": cache_version(), "commit": _commit(), "cap_s": todo[0][3],
               "texts": texts, "jobs": jobs, "assign": plan, "created": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
        path = f"rounds/{rid}.json"
        published = self._wall()
        if self.git.show(self.own, path) is None:
            self.git.commit(self.own, {path: json.dumps(doc, indent=0).encode()}, f"round {rid}: {len(todo)} games")
        self.git.push(self.own, self.jobs_branch)
        self.log(f"gitsync: round {rid} published, {len(todo)} games: " +
                 ", ".join(f"{m} {len(v)}" for m, v in plan.items()))

        def take(m: str) -> tuple[bool, int]:
            """Store the results of worker m pushed so far: (has it started this round, the number new)."""
            branch = f"{self.sync['prefix']}-res-{m}"
            if not self.git.fetch(branch):
                return False, 0
            data = self.git.show(f"{REF_NS}/remote/{branch}", f"results/{rid}.jsonl")
            new = 0
            for line in (data or b"").decode("utf-8", errors="replace").splitlines():
                try:
                    r = json.loads(line)
                    i = int(r["i"])
                    key = todo[i]
                    if r["hash"] != text_hash(key[1]) or int(r["seed"]) != key[2] or key in self._cache:
                        continue
                    check_simulator(r["result"], f"seed {key[2]} from {m}", key[2])
                except (ValueError, KeyError, TypeError, IndexError):
                    continue
                self._store(key, r["result"])
                self.games_played += 1
                self.remote_games += 1
                new += 1
            return data is not None, new

        # 1. my own share, on local workers (results land in the cache through the normal path)
        mine = [todo[i] for i in plan.get(self.sync["master"], [])]
        if mine:
            def store(i: int, result: dict) -> None:
                self.games_played += 1
                check_simulator(result, f"seed {mine[i][2]}", mine[i][2])
                self._store(mine[i], result)
            self._run([(f"seed {k[2]}", _play_job, (k[1], k[2], k[3]), self.timeout_s) for k in mine], store)
        local_done = self._wall()
        # 2. the workers' shares, stolen per worker when it is absent or late
        waiting = {m for m in plan if m != self.sync["master"]}
        heard: set[str] = set()
        while waiting:
            for m in sorted(waiting):
                started, _ = take(m)
                if started:
                    heard.add(m)
                missing = [todo[i] for i in plan[m] if todo[i] not in self._cache]
                if not missing:
                    waiting.discard(m)
                    continue
                now = self._wall()
                absent = m not in heard and now - published > self.sync["absent_s"]
                late = now - local_done > self.sync["grace_s"]
                if absent or late:
                    self.log(f"gitsync: round {rid}: {m} {'absent' if absent else 'late'}, playing its "
                             f"{len(missing)} missing games here")
                    self.stolen_games += len(missing)

                    def store2(i: int, result: dict, ms=missing) -> None:
                        if ms[i] in self._cache:
                            return
                        self.games_played += 1
                        check_simulator(result, f"seed {ms[i][2]}", ms[i][2])
                        self._store(ms[i], result)
                    self._run([(f"seed {k[2]}", _play_job, (k[1], k[2], k[3]), self.timeout_s) for k in missing],
                              store2)
                    waiting.discard(m)
            if waiting:
                time.sleep(self.sync["poll_s"])
        self.git.commit(self.own, {f"rounds/{rid}.done": b"done\n"}, f"round {rid} done")
        self.git.push(self.own, self.jobs_branch)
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
