"""The one-shot FINAL panel (Plan 2 Task 18; B7 and ruling R50): plays the pre-registered arms on 61000-61399.

    python -m strokeq.final --prereg strokeq/prereg/final-panel.json --arm headline|partner [--rehearsal]
                            [--resume-aborted] [--out output/strokeq/runs]

The prereg (final-panel.json, written and committed by Task 19 Step 1) names every arm by model path and sha256 and
holds the claims as structured arm pairs; load_prereg checks its schema and B7's matched-pair rule from its "pair"
record (never from the free-text rule trace):

- branch A, DAgger headline p2-r_d: pair.depth == d, p2-r_d and p2-c_d healthy, partner p2-c_d, C2 = headline -
  partner; branch B, a headline p2-c_d with a healthy DAgger-Markov pair at depth d: partner p2-r_d, C2 = partner -
  headline; depth is 1 whenever trigger_6b is set; no DAgger headline (p2-r_*) without such a pair;
- a control headline with no healthy pair (depth null; any branch, branch C always): partner t13-main, C2 =
  headline - partner;
- partner null only with H = t13-main or u6_declined: true, and then C2 is null; C1 is always headline - cma1;
- allow_legacy is true only for t13-main (a sq1-v4 model); seeds is the FINAL block, cap_s 3600, order [C2, C1],
  alpha 0.05, tost_margin 50.

The panel plays exactly seeds.FINAL into <out>/final-<arm> with play.py's Worker (workers 6, setting B, the model's
flood flag, which must be on, cap 3600 s, verify sample 10); config.json records the prereg sha256, its commit and
the model sha256. --rehearsal plays seeds.SMOKE (60500-60599) into <out>/rehearsal-<arm> the same way and never
touches a FINAL seed.

Refusals (exit 2, before any run folder is made or any game is played): a prereg that fails load_prereg; one that is
untracked, staged or changed in the working tree, or that has a commit on any ref that is not an ancestor of HEAD;
--arm partner with a null partner; a model whose sha256 is not the prereg's; a legacy model without its arm's
allow_legacy (or allow_legacy on a current model); a flood-off model; an existing run of another prereg, model or
arm; an existing run in which every seed has an ok row; a run holding an ABORTED file without --resume-aborted (or
--resume-aborted on a run without one); a failed host preflight. There is no seed option: the seeds are the block.

Host preflight: before any seed is played (on a resume and in a rehearsal too), one host is started, sent "observe"
(no scenario is reset, no seed is played), and must report simulator SIMULATOR (2026-11-10.f34); it is closed again.
A host that does not start or reply, or reports another version, is a refusal, and nothing is written to the run.

Failure breaker: if FAILURE_STREAK (3) finished rows in a row are failures (any status but ok) in one invocation (the
first 3 rows of a run included), the pool is stopped, the run folder gets an ABORTED file (JSON: reason, aborted_at,
the row count) and the exit code is 3. A later run of that folder is refused unless --resume-aborted is given; then
ABORTED is renamed ABORTED.<n>, and failed rows finished before the newest aborted_at of any ABORTED.<n> file do not
count as attempts (ok rows always count). Every row final.py writes carries finished_at (Unix time) for this.

Resume (R50 only): an existing run is resumed when its config holds the same prereg and model sha256. Only seeds with
no ok row are played, and each seed gets at most two attempts in all (the first play and one retry), counted from the
failed rows in games.jsonl, so a seed that already failed twice is not replayed: it is dropped from all three arms by
compare --final --intersect. A failed game is retried at once, in the same invocation.

Exit code: 0 when every seed of the block has an ok row and every verified replay passed, 1 otherwise, 2 refused,
3 stopped by the failure breaker.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
import time
from pathlib import Path

from strokeq import seeds as seed_blocks
from strokeq.runlog import git_state, repair_jsonl, write_json

RUNS_DIR = Path("output") / "strokeq" / "runs"
WORKERS = 6
CAP_S = 3600
SETTING = "B"
VERIFY_SAMPLE = 10
ATTEMPTS = 2  # the first play and one retry (R50 (1))
HOST_FACTORY = None  # None: evolved_rules.host.Host (tests replace it with a stand-in host)
SIMULATOR = "2026-11-10.f34"  # the simulator commit the panel must run on (test_guards.test_simulator_version)
FAILURE_STREAK = 3
EXIT_ABORTED = 3

ARM_NAMES = ("headline", "partner")
CLAIM_ARMS = ("headline", "partner", "cma1")
LEGACY_ARMS = frozenset({"t13-main"})  # the only arm a prereg may play with allow_legacy (a sq1-v4 model)
T13 = "t13-main"
_DAGGER = re.compile(r"p2-r([12])")
_CONTROL = re.compile(r"p2-c([12])")
_SHA = re.compile(r"[0-9a-f]{64}")
REQUIRED = ("branch", "rule_trace", "pair", "arms", "seeds", "cap_s", "cma1", "claims", "order", "alpha",
            "tost_margin")


class Refused(ValueError):
    """A prereg, model or run the FINAL panel will not play (the CLI exits 2)."""


def block_spec(block: range) -> str:
    """A seed block as the plan writes it, inclusive: range(61000, 61400) -> "61000-61399"."""
    return f"{block.start}-{block.stop - 1}"


def sha256_file(path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _arm(spec, where: str, *, nullable: bool) -> dict | None:
    if spec is None:
        if nullable:
            return None
        raise Refused(f"{where}: missing")
    if not isinstance(spec, dict) or set(spec) != {"name", "model", "sha256", "allow_legacy"}:
        raise Refused(f"{where}: must be {{name, model, sha256, allow_legacy}}, not {spec!r}")
    if not isinstance(spec["name"], str) or not spec["name"] or not isinstance(spec["model"], str):
        raise Refused(f"{where}: name and model must be strings")
    if not isinstance(spec["sha256"], str) or not _SHA.fullmatch(spec["sha256"]):
        raise Refused(f"{where}: sha256 must be 64 lowercase hex digits")
    if not isinstance(spec["allow_legacy"], bool):
        raise Refused(f"{where}: allow_legacy must be true or false")
    if spec["allow_legacy"] and spec["name"] not in LEGACY_ARMS:
        raise Refused(f"{where}: allow_legacy is true only for {', '.join(sorted(LEGACY_ARMS))}, not {spec['name']}")
    return spec


def _check_pair(p: dict) -> None:
    """B7's matched-pair rule, from the structured pair record and the arm names only."""
    branch, pair, u6 = p["branch"], p["pair"], p.get("u6_declined", False)
    if not isinstance(pair, dict) or set(pair) != {"depth", "trigger_6b", "health"}:
        raise Refused(f"pair must be {{depth, trigger_6b, health}}, not {pair!r}")
    depth, health = pair["depth"], pair["health"]
    if depth not in (1, 2, None) or isinstance(depth, bool):
        raise Refused(f"pair.depth must be 1, 2 or null, not {depth!r}")
    if not isinstance(pair["trigger_6b"], bool):
        raise Refused("pair.trigger_6b must be true or false")
    if not isinstance(health, dict) or not all(isinstance(v, bool) for v in health.values()):
        raise Refused("pair.health must map model names to true / false")
    if not isinstance(u6, bool):
        raise Refused("u6_declined must be true or false")
    if pair["trigger_6b"] and depth not in (1, None):
        raise Refused(f"trigger 6(b) fired: the matched pair's depth is 1, not {depth}")
    head, part = p["arms"]["headline"], p["arms"]["partner"]
    h, q = head["name"], (part["name"] if part else None)
    if q == h:
        raise Refused(f"headline and partner are both {h}")
    if part is None:
        if not (h == T13 or u6):
            raise Refused(f"partner is null: allowed only with headline {T13} or u6_declined: true, not headline {h}")
    elif h == T13:
        raise Refused(f"headline {T13} has no partner (got {q})")
    elif u6:
        raise Refused(f"u6_declined: true but a partner ({q}) is named")
    if depth is not None:
        r, c = f"p2-r{depth}", f"p2-c{depth}"
        if branch == "C":
            raise Refused("branch C has no DAgger arm: pair.depth must be null")
        sick = [m for m in (r, c) if health.get(m) is not True]
        if sick:
            raise Refused(f"matched pair at depth {depth}: {', '.join(sick)} not recorded healthy in pair.health")
        want_h, want_p = (r, c) if branch == "A" else (c, r)
        if h != want_h:
            raise Refused(f"branch {branch} with a healthy pair at depth {depth}: the headline is {want_h}, not {h}")
        if part is not None and q != want_p:
            raise Refused(f"branch {branch} headline {h}: the matched partner is {want_p}, not {q}")
    else:
        if _DAGGER.fullmatch(h):
            raise Refused(f"DAgger-chain headline {h} needs a healthy matched pair (pair.depth is null)")
        if part is not None and q != T13:
            raise Refused(f"control headline {h} with no healthy matched pair: the partner is {T13}, not {q}")


def _check_claims(p: dict) -> None:
    claims, part = p["claims"], p["arms"]["partner"]
    if not isinstance(claims, dict) or set(claims) != {"C2", "C1"}:
        raise Refused("claims must hold exactly C2 and C1")
    c1 = claims["C1"]
    if not (isinstance(c1, dict) and c1.get("a") == "headline" and c1.get("b") == "cma1"
            and set(c1) <= {"a", "b", "label"}):
        raise Refused(f"claims.C1 must be {{a: headline, b: cma1}}, not {c1!r}")
    c2 = claims["C2"]
    if part is None:
        if c2 is not None:
            raise Refused("claims.C2 must be null when there is no partner arm")
        return
    if not isinstance(c2, dict) or set(c2) != {"a", "b", "label"} or not isinstance(c2["label"], str):
        raise Refused(f"claims.C2 must be {{a, b, label}}, not {c2!r}")
    if c2["a"] not in CLAIM_ARMS or c2["b"] not in CLAIM_ARMS:
        raise Refused(f"claims.C2 arms must be among {', '.join(CLAIM_ARMS)}, not {c2['a']!r} / {c2['b']!r}")
    a_b = (c2["a"], c2["b"])
    want = ("partner", "headline") if p["branch"] == "B" and p["pair"]["depth"] is not None else (
        "headline", "partner")
    if a_b != want:
        raise Refused(f"claims.C2 must be a = {want[0]}, b = {want[1]} for this prereg (B7), not {a_b}")


def validate_prereg(p) -> dict:
    """p, checked as load_prereg does (Refused, a ValueError, on the first problem)."""
    if not isinstance(p, dict):
        raise Refused("the prereg must be a JSON object")
    missing = [k for k in REQUIRED if k not in p]
    if missing:
        raise Refused(f"prereg misses {', '.join(missing)}")
    if p["branch"] not in ("A", "B", "C"):
        raise Refused(f"branch must be A, B or C, not {p['branch']!r}")
    if not isinstance(p["rule_trace"], list) or not p["rule_trace"] or not all(
            isinstance(x, str) for x in p["rule_trace"]):
        raise Refused("rule_trace must be a non-empty list of strings")
    arms = p["arms"]
    if not isinstance(arms, dict) or set(arms) != set(ARM_NAMES):
        raise Refused("arms must hold exactly headline and partner")
    _arm(arms["headline"], "arms.headline", nullable=False)
    _arm(arms["partner"], "arms.partner", nullable=True)
    final = block_spec(seed_blocks.FINAL)
    if p["seeds"] != final:
        raise Refused(f"seeds must be the FINAL block {final}, not {p['seeds']!r}")
    if p["cap_s"] != CAP_S or isinstance(p["cap_s"], bool):
        raise Refused(f"cap_s must be {CAP_S}, not {p['cap_s']!r}")
    cma1 = p["cma1"]
    keys = {"command", "policy", "policy_sha256", "run_dir", "rerun_dir"}
    if not isinstance(cma1, dict) or set(cma1) != keys or not all(isinstance(cma1[k], str) for k in keys):
        raise Refused(f"cma1 must be {{{', '.join(sorted(keys))}}}, all strings")
    if not _SHA.fullmatch(cma1["policy_sha256"]):
        raise Refused("cma1.policy_sha256 must be 64 lowercase hex digits")
    if f"--seeds {final}" not in cma1["command"]:
        raise Refused(f"cma1.command must play --seeds {final}")
    if cma1["run_dir"] == cma1["rerun_dir"]:
        raise Refused("cma1.run_dir and cma1.rerun_dir must differ")
    if p["order"] != ["C2", "C1"]:
        raise Refused(f"order must be [\"C2\", \"C1\"], not {p['order']!r}")
    if p["alpha"] != 0.05:
        raise Refused(f"alpha must be 0.05, not {p['alpha']!r}")
    if p["tost_margin"] != 50:
        raise Refused(f"tost_margin must be 50, not {p['tost_margin']!r}")
    _check_pair(p)
    _check_claims(p)
    return p


def load_prereg(path) -> dict:
    """The prereg at path, checked (schema, fixed values, B7's matched-pair rule, the claims); Refused otherwise."""
    path = Path(path)
    try:
        p = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise Refused(f"{path}: cannot read the prereg ({e})") from None
    try:
        return validate_prereg(p)
    except Refused as e:
        raise Refused(f"{path}: {e}") from None


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, timeout=60)


def check_committed(path) -> str:
    """The commit the prereg at path was last committed in; Refused when it is untracked, staged or changed in the
    working tree, or when a commit of it on any ref is not an ancestor of HEAD, so its last commit is (git runs in
    the file's own repository)."""
    path = Path(path).resolve()
    where, name = path.parent, path.name
    try:
        if _git(where, "rev-parse", "--show-toplevel").returncode != 0:
            raise Refused(f"{path}: not in a git repository; the prereg must be committed")
        if _git(where, "ls-files", "--error-unmatch", "--", name).returncode != 0:
            raise Refused(f"{path}: not tracked by git; commit the prereg first")
        status = _git(where, "status", "--porcelain", "--", name)
        if status.returncode != 0 or status.stdout.strip():
            raise Refused(f"{path}: uncommitted changes ({status.stdout.strip() or status.stderr.strip()})")
        last = _git(where, "log", "-1", "--format=%H", "HEAD", "--", name).stdout.strip()
        if not last:
            raise Refused(f"{path}: no commit holds the prereg")
        # Every commit of the file on any ref must be in HEAD's history: the newest one is then an ancestor of HEAD
        # whatever the commit dates say.
        elsewhere = _git(where, "rev-list", "--all", "--not", "HEAD", "--", name)
        if elsewhere.returncode != 0 or elsewhere.stdout.strip():
            first = (elsewhere.stdout.split() or ["?"])[0]
            raise Refused(f"{path}: its last commit {first[:12]} is not an ancestor of HEAD")
    except (OSError, subprocess.SubprocessError) as e:
        raise Refused(f"{path}: git failed ({e})") from None
    return last


def preflight(host_factory=None) -> str:
    """Starts one host, asks it to observe (no reset: no seed is played), closes it, and returns the simulator
    version it reported; Refused unless that is SIMULATOR."""
    if host_factory is None:
        from evolved_rules.host import Host
        host_factory = Host
    host = None
    try:
        host = host_factory()
        host.call(command="observe")
        version = host.simulator_version
    except Exception as e:  # noqa: BLE001 - any failure to start or talk to the host is a refusal
        raise Refused(f"host preflight failed: {type(e).__name__}: {str(e)[-500:]}") from None
    finally:
        if host is not None:
            host.close()
    if version != SIMULATOR:
        raise Refused(f"host preflight: the simulator reports {version!r}, the panel runs on {SIMULATOR!r}")
    return version


def _abort_cutoff(run_dir: Path) -> float | None:
    """The newest aborted_at of the run's renamed ABORTED.<n> files (None when it has none)."""
    times = []
    for f in run_dir.glob("ABORTED.*"):
        try:
            times.append(float(json.loads(f.read_text(encoding="utf-8"))["aborted_at"]))
        except (OSError, ValueError, KeyError, TypeError):
            raise Refused(f"{f}: unreadable abort record") from None
    return max(times, default=None)


def _make_worker(config: dict, run_dir: Path, verify: set[int], host_factory=None):
    """play.Worker (tests replace this with a stand-in)."""
    from strokeq import play
    return play.Worker(config, run_dir, verify, *([host_factory] if host_factory is not None else []))


def _play_all(todo: list[int], config: dict, run_dir: Path, verify: set[int], workers: int, record) -> bool:
    """Plays todo (each seed once) on play.py's Worker, in process for one worker, else in a spawn pool; record
    gets each row as it comes and returns False to stop (the pool's pending games are cancelled and its worker
    processes, and with them their hosts, ended). Returns False when stopped."""
    if workers == 1:
        worker = _make_worker(config, run_dir, verify, HOST_FACTORY)
        try:
            for seed in todo:
                if not record(worker.play(seed)):
                    return False
        finally:
            worker.close()
        return True
    from concurrent.futures import ProcessPoolExecutor, as_completed

    from evolved_rules.host import Host
    from strokeq import play
    host_factory = HOST_FACTORY or Host
    executor = ProcessPoolExecutor(max_workers=min(workers, len(todo)), mp_context=play.MP_CONTEXT,
                                   initializer=play._init_worker,
                                   initargs=(config, str(run_dir), verify, host_factory))
    stopped = False
    try:
        for future in as_completed([executor.submit(play._play, s) for s in todo]):
            if not record(future.result()):
                stopped = True
                break
    finally:
        if stopped:
            procs = list((getattr(executor, "_processes", None) or {}).values())
            executor.shutdown(wait=False, cancel_futures=True)
            for proc in procs:  # a running game is not waited for: its seed has no row and stays to play
                proc.terminate()
            for proc in procs:
                proc.join(timeout=30)
        else:
            executor.shutdown(wait=True, cancel_futures=True)
    return not stopped


def run_arm(prereg_path, arm: str, *, rehearsal: bool = False, out: Path = RUNS_DIR,
            resume_aborted: bool = False) -> int:
    """Plays one arm of the prereg (see the module docstring). Returns the exit code."""
    from strokeq import play
    from strokeq.model import encoder_hash
    from strokeq.version import STROKEQ_VERSION

    prereg_path = Path(prereg_path)
    prereg = load_prereg(prereg_path)
    commit = check_committed(prereg_path)
    prereg_sha = sha256_file(prereg_path)
    spec = prereg["arms"][arm]
    if spec is None:
        raise Refused(f"{prereg_path}: the prereg has no {arm} arm")
    model_path = Path(spec["model"])
    if not model_path.is_absolute():
        model_path = (Path.cwd() / model_path)
    model_path = model_path.resolve()
    if not model_path.is_file():
        raise Refused(f"{arm} model {model_path} does not exist")
    model_sha = sha256_file(model_path)
    if model_sha != spec["sha256"]:
        raise Refused(f"{arm} model {model_path}: sha256 {model_sha[:12]}.. is not the prereg's "
                      f"{spec['sha256'][:12]}..")
    try:
        settings = play.model_settings(model_path, spec["allow_legacy"])
    except ValueError as e:
        raise Refused(str(e)) from None
    model_version = json.loads(model_path.with_name("config.json").read_text(encoding="utf-8")).get("version")
    if spec["allow_legacy"] and model_version == STROKEQ_VERSION:
        raise Refused(f"{arm} model {model_path} is a {STROKEQ_VERSION} model: allow_legacy is for a legacy model only")
    if not settings["flood"]:
        raise Refused(f"{arm} model {model_path} was trained with flood off; the FINAL panel plays flood on")

    block = seed_blocks.SMOKE if rehearsal else seed_blocks.FINAL
    seeds = list(block)
    if not rehearsal:
        assert block_spec(block) == prereg["seeds"]  # load_prereg checked it
    elif any(s in seed_blocks.FINAL for s in seeds):
        raise Refused("the rehearsal block overlaps FINAL")
    run_dir = Path(out) / f"{'rehearsal' if rehearsal else 'final'}-{arm}"
    config = {"version": STROKEQ_VERSION, "arm": arm, "name": spec["name"], "rehearsal": rehearsal,
              "prereg": str(prereg_path.resolve()), "prereg_sha256": prereg_sha, "prereg_commit": commit,
              "model": str(model_path), "model_sha256": model_sha, "seeds": block_spec(block),
              "setting": SETTING, "model_setting": settings["setting"], "flood": settings["flood"], "cap_s": CAP_S,
              "workers": WORKERS, "verify_sample": VERIFY_SAMPLE, "allow_legacy": spec["allow_legacy"]}
    config_path = run_dir / "config.json"
    games_path = run_dir / "games.jsonl"
    git, dirty = git_state(("strokeq",))
    enc = encoder_hash()
    continues: list[dict] = []
    first: dict = {}
    aborted = run_dir / "ABORTED"
    if aborted.exists() and not resume_aborted:
        raise Refused(f"{run_dir} was stopped by the failure breaker ({aborted.read_text(encoding='utf-8')[:300]}); "
                      "find the cause, then pass --resume-aborted")
    if resume_aborted and not aborted.exists():
        raise Refused(f"--resume-aborted: {run_dir} holds no ABORTED file")
    if run_dir.exists():
        if not config_path.exists():
            raise Refused(f"{run_dir} exists without config.json: not a run of this prereg")
        first = json.loads(config_path.read_text(encoding="utf-8"))
        bound = ("prereg_sha256", "model_sha256", "arm", "name", "rehearsal", "seeds", "setting", "flood", "cap_s")
        other = {k: (first.get(k), config[k]) for k in bound if first.get(k) != config[k]}
        if other:
            raise Refused(f"{run_dir} is a run of another prereg, model or arm (R50 resumes only its own): "
                          + "; ".join(f"{k} {old!r} != {new!r}" for k, (old, new) in other.items()))
        rows = repair_jsonl(games_path)
        if {r["seed"] for r in rows if r.get("status") == "ok"} >= set(seeds):
            raise Refused(f"{run_dir}: all {len(seeds)} seeds have an ok row; the panel is played once")
        continues = list(first.get("continues", [])) + [{"git": git, "git_dirty": dirty, "encoder_hash": enc}]
    else:
        rows = []
    ok = {r["seed"] for r in rows if r.get("status") == "ok"}
    cutoff = _abort_cutoff(run_dir) if run_dir.exists() else None
    if resume_aborted:
        cutoff = max(cutoff or 0.0, float(json.loads(aborted.read_text(encoding="utf-8"))["aborted_at"]))
    failed: dict[int, int] = {}
    for r in rows:  # failed rows count as attempts, except those finished before the last abort
        if r.get("status") != "ok" and (cutoff is None or float(r.get("finished_at", 0.0)) > cutoff):
            failed[r["seed"]] = failed.get(r["seed"], 0) + 1
    exhausted = sorted(s for s in seeds if s not in ok and failed.get(s, 0) >= ATTEMPTS)
    todo = [s for s in seeds if s not in ok and failed.get(s, 0) < ATTEMPTS]

    print(f"host preflight: simulator {preflight(HOST_FACTORY)}", flush=True)  # before anything is written
    if resume_aborted:
        n = 1 + sum(1 for _ in run_dir.glob("ABORTED.*"))
        aborted.rename(run_dir / f"ABORTED.{n}")
    (run_dir / "replays").mkdir(parents=True, exist_ok=True)
    write_json(config_path, {**config, "git": first.get("git", git), "git_dirty": first.get("git_dirty", dirty),
                             "encoder_hash": first.get("encoder_hash", enc), "continues": continues})
    for stale in (run_dir / "replays").glob("*.tmp"):
        stale.unlink()
    verify = play.verify_sample(seeds, VERIFY_SAMPLE)
    label = f"{'rehearsal' if rehearsal else 'FINAL'} {arm} ({spec['name']})"
    print(f"{label}: {len(ok)} of {len(seeds)} seeds ok, {len(todo)} to play"
          + (f", {len(exhausted)} already failed {ATTEMPTS} times (dropped): {exhausted}" if exhausted else "")
          + f"; prereg {prereg_sha[:12]} ({commit[:12]}), model {model_sha[:12]}", flush=True)

    start = time.monotonic()
    new_rows: list[dict] = []
    streak = [0]
    stop: list[str] = []
    with open(games_path, "a", encoding="utf-8") as games:
        def record(row: dict) -> bool:
            row = {**row, "finished_at": round(time.time(), 3)}
            new_rows.append(row)
            games.write(json.dumps(row) + "\n")
            games.flush()
            print(f"{row['seed']} {row['status']} trips={row.get('trips')} seconds={row.get('seconds')} "
                  f"wall={row.get('wall_s')}s" + (f" verified={row['verified']}" if "verified" in row else "")
                  + (f" error={row['error'][-200:]!r}" if "error" in row else ""), flush=True)
            streak[0] = streak[0] + 1 if row["status"] != "ok" else 0
            if streak[0] >= FAILURE_STREAK:
                which = (f"the first {FAILURE_STREAK} finished rows" if len(new_rows) == FAILURE_STREAK
                         else f"{FAILURE_STREAK} finished rows in a row")
                stop.append(f"{which} failed (last: seed {row['seed']} "
                            f"{row['status']}: {str(row.get('error', ''))[-300:]})")
                return False
            return True

        batch = todo
        while batch and not stop:  # the first play of every seed, then each failure once more until spent
            before = len(new_rows)
            _play_all(batch, config, run_dir, verify, WORKERS, record)
            for r in new_rows[before:]:
                if r["status"] != "ok":
                    failed[r["seed"]] = failed.get(r["seed"], 0) + 1
                else:
                    ok.add(r["seed"])
            batch = [s for s in batch if s not in ok and failed.get(s, 0) < ATTEMPTS]
    if stop:
        write_json(aborted, {"reason": stop[0], "aborted_at": round(time.time(), 3),
                             "aborted_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                             "rows": len(play._rows(games_path))})
        print(f"{label}: ABORTED by the failure breaker: {stop[0]}", file=sys.stderr, flush=True)

    summary = play.summarize(play._rows(games_path))
    write_json(run_dir / "summary.json", summary)
    print(f"{label}: {len(new_rows)} games in {(time.monotonic() - start) / 60:.1f} min; {summary['games']} of "
          f"{len(seeds)} ok" + (f", failed {summary['failed_seeds']}" if summary["failed_seeds"] else "")
          + (f"; mean {summary['mean']:.1f} / median {summary['median']:.1f} / best {summary['best']}"
             if summary["games"] else ""), flush=True)
    complete = summary["games"] == len(seeds)
    bad_verify = [r for r in new_rows if r["status"] == "ok" and r.get("verified", True) is not True]
    if stop:
        return EXIT_ABORTED
    return 0 if complete and not bad_verify else 1


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m strokeq.final", description=__doc__.split("\n\n")[0])
    p.add_argument("--prereg", required=True, type=Path, help="the committed final-panel.json")
    p.add_argument("--arm", required=True, choices=ARM_NAMES)
    p.add_argument("--rehearsal", action="store_true", help="play SMOKE 60500-60599 into rehearsal-<arm> instead")
    p.add_argument("--resume-aborted", action="store_true",
                   help="resume a run the failure breaker stopped (failed rows before the abort are not attempts)")
    p.add_argument("--out", type=Path, default=RUNS_DIR, help="folder of the runs")
    return p


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        return run_arm(args.prereg, args.arm, rehearsal=args.rehearsal, out=args.out,
                       resume_aborted=args.resume_aborted)
    except Refused as e:
        print(f"refused: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
