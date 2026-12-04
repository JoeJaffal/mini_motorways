"""One-shot FINAL panel (strokeq.final): the prereg schema and B7's matched-pair rule, the committed-prereg guard,
the model sha256 guard, R50's resume rule (same prereg and model, seeds without an ok row only, one retry each), the
legacy flag and the SMOKE rehearsal path.

No game is played here: every test swaps the worker for a stand-in (final._make_worker) with workers 1, the
preflight's host is a stand-in that answers only "observe", and the stand-in worker refuses any seed of the real
FINAL block 61000-61399. test_final_preflight_real_host starts one real host and sends it only "observe". Tests that run the FINAL
path monkeypatch seeds.FINAL to a short SMOKE range first.
"""
import copy
import hashlib
import json
import subprocess

import pytest

pytest.importorskip("torch")  # strokeq.final imports torch

REAL_FINAL = range(61000, 61400)
FAKE_FINAL = range(60590, 60594)  # a SMOKE sub-range standing in for FINAL
SHA_CMA1 = "4e946a5dd5149802d2978949f8e0201ef369af3b4bfc34192f97e3c981fa7c38"


def _final():
    from strokeq import final  # imported here so a missing module fails each test, not the collection
    return final


def _spec(block: range) -> str:
    return f"{block.start}-{block.stop - 1}"


def prereg_dict(*, branch="A", headline=("p2-r2", "a" * 64), partner=("p2-c2", "c" * 64), depth=2,
                trigger_6b=False, health=None, c2="auto", seeds=None, legacy=(False, False), extra=None):
    """A final-panel.json as Task 19 Step 1 writes it. headline / partner are (name, sha256), or (name, sha256,
    model path); partner may be None. c2 "auto" writes B7's direction for the branch."""
    def arm(spec, allow_legacy):
        if spec is None:
            return None
        name, sha = spec[0], spec[1]
        model = spec[2] if len(spec) > 2 else f"output/strokeq/models/{name}/model.pt"
        return {"name": name, "model": str(model), "sha256": sha, "allow_legacy": allow_legacy}

    if health is None:
        health = {headline[0]: True} | ({partner[0]: True} if partner else {})
    if c2 == "auto":
        if partner is None:
            c2 = None
        elif branch == "B" and depth is not None:
            c2 = {"a": "partner", "b": "headline", "label": "DAgger-Markov - matched control"}
        elif depth is not None:
            c2 = {"a": "headline", "b": "partner", "label": "DAgger - matched control"}
        else:
            c2 = {"a": "headline", "b": "partner", "label": "R40 + steps effect"}
    seeds = seeds or _spec(REAL_FINAL)
    out = {
        "branch": branch, "rule_trace": ["trigger 6(b) not fired", f"{headline[0]} healthy"],
        "pair": {"depth": depth, "trigger_6b": trigger_6b, "health": health},
        "arms": {"headline": arm(headline, legacy[0]), "partner": arm(partner, legacy[1])},
        "seeds": seeds, "cap_s": 3600,
        "cma1": {"command": "$SQPY -m evolved_rules.evaluate --policy tree:evolved_rules/seeds/gp7/cma1_3tree.txt "
                            f"--seeds {seeds} --workers 6 --cap 3600 --run final-cma1",
                 "policy": "tree:evolved_rules/seeds/gp7/cma1_3tree.txt", "policy_sha256": SHA_CMA1,
                 "run_dir": "output/evolved_rules/runs/final-cma1",
                 "rerun_dir": "output/evolved_rules/runs/final-cma1-r2"},
        "claims": {"C2": c2, "C1": {"a": "headline", "b": "cma1"}},
        "order": ["C2", "C1"], "alpha": 0.05, "tost_margin": 50,
    }
    out.update(extra or {})
    return out


def _git(repo, *args):
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                    "-c", "commit.gpgsign=false", *args], check=True, capture_output=True, text=True)


def _repo(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    (repo / "README").write_text("x\n")
    _git(repo, "add", "README")
    _git(repo, "commit", "-q", "-m", "init")
    return repo


def _commit_prereg(repo, prereg: dict, message="prereg"):
    path = repo / "final-panel.json"
    path.write_text(json.dumps(prereg, indent=1))
    _git(repo, "add", path.name)
    _git(repo, "commit", "-q", "-m", message)
    return path


def _model(folder, version="sq1-v5", flood=1, payload=b"weights"):
    """A model folder: model.pt (arbitrary bytes; the stand-in worker never loads it) next to config.json."""
    from strokeq.model import encoder_hash
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "model.pt").write_bytes(payload)
    (folder / "config.json").write_text(json.dumps({"version": version, "args": {"setting": "B", "flood": flood},
                                                    "encoder_hash": encoder_hash()}))
    return folder / "model.pt", hashlib.sha256(payload).hexdigest()


class FakeWorker:
    """Stands in for play.Worker: plays nothing, returns a row per seed; seeds listed in fail fail once each."""
    played: list = []
    fail: dict = {}

    def __init__(self, config, run_dir, verify, host_factory=None):
        self.config, self.verify = config, verify

    def play(self, seed):
        assert seed not in REAL_FINAL, f"a FINAL seed reached the worker: {seed}"
        FakeWorker.played.append(seed)
        if FakeWorker.fail.get(seed, 0) > 0:
            FakeWorker.fail[seed] -= 1
            return {"seed": seed, "status": "failed", "error": "stand-in", "wall_s": 0.0}
        row = {"seed": seed, "status": "ok", "trips": 500 + seed % 7, "seconds": 3600.0, "decisions": 10,
               "steps": 10, "commands": 8, "rejected": 0, "noop_draws": 0, "kinds": {"draw": 8, "wait": 2},
               "terminated": False, "replay": "x", "wall_s": 0.0}
        if seed in self.verify:
            row["verified"] = True
        return row

    def close(self):
        pass


class FakeHost:
    """The preflight's host: answers "observe" with a simulator version and refuses every other command."""
    version = "2026-11-10.f34"
    started = 0

    def __init__(self):
        FakeHost.started += 1
        self.simulator_version = None

    def call(self, **request):
        assert request == {"command": "observe"}, f"a test host was sent {request}"
        self.simulator_version = FakeHost.version
        return {"accepted": True}

    def close(self):
        pass


@pytest.fixture(autouse=True)
def no_games(monkeypatch):
    """No test plays a game: the worker is the stand-in, the preflight host answers only "observe", workers is 1."""
    FakeWorker.played, FakeWorker.fail = [], {}
    FakeHost.version, FakeHost.started = "2026-11-10.f34", 0
    try:
        from strokeq import final as mod
    except ImportError:
        yield
        return

    monkeypatch.setattr(mod, "_make_worker", FakeWorker)
    monkeypatch.setattr(mod, "WORKERS", 1)
    monkeypatch.setattr(mod, "HOST_FACTORY", FakeHost)  # the preflight's host; the stand-in worker needs none
    yield


@pytest.fixture
def fake_final(monkeypatch):
    from strokeq import seeds
    monkeypatch.setattr(seeds, "FINAL", FAKE_FINAL)
    return FAKE_FINAL


def _setup(tmp_path, *, legacy=(False, False), partner_version="sq1-v5", **kw):
    """A committed prereg (seeds = the patched FINAL block) whose two arms point at real model files."""
    from strokeq import seeds
    h_model, h_sha = _model(tmp_path / "models" / "p2-r2", payload=b"headline")
    p_model, p_sha = _model(tmp_path / "models" / "p2-c2", version=partner_version, payload=b"partner")
    kw.setdefault("headline", ("p2-r2", h_sha, h_model))
    kw.setdefault("partner", ("p2-c2", p_sha, p_model))
    repo = _repo(tmp_path)
    path = _commit_prereg(repo, prereg_dict(seeds=_spec(seeds.FINAL), legacy=legacy, **kw))
    return path, tmp_path / "runs"


def _run(prereg, out, arm="headline", *extra):
    return _final().main(["--prereg", str(prereg), "--arm", arm, "--out", str(out), *extra])


def _games(run):
    return [json.loads(x) for x in (run / "games.jsonl").read_text().splitlines()]


# --- model and seed guards ----------------------------------------------------------------------------------------

def test_final_refuses_unregistered_model(tmp_path, fake_final):
    prereg, out = _setup(tmp_path)
    (tmp_path / "models" / "p2-r2" / "model.pt").write_bytes(b"retrained")  # no longer the registered sha256
    assert _run(prereg, out) == 2
    assert not (out / "final-headline").exists() and FakeWorker.played == []
    assert _run(prereg, out, "partner") == 0  # the partner's model is unchanged
    assert sorted(FakeWorker.played) == list(fake_final)
    config = json.loads((out / "final-partner" / "config.json").read_text())
    assert config["prereg_sha256"] == hashlib.sha256(prereg.read_bytes()).hexdigest()
    assert config["model_sha256"] == hashlib.sha256(b"partner").hexdigest()
    assert (config["setting"], config["flood"], config["cap_s"], config["verify_sample"]) == ("B", True, 3600, 10)
    assert config["workers"] == _final().WORKERS == 1  # 6 outside the tests (no game is played here)
    # Any seeds but the FINAL block are refused, in the prereg and on the command line.
    with pytest.raises(ValueError, match="seeds"):
        _final().load_prereg(_commit_prereg(prereg.parent, prereg_dict(seeds="60000-60199")))
    with pytest.raises(SystemExit):
        _run(prereg, out, "headline", "--seeds", "60000-60199")


# --- R50 resume ---------------------------------------------------------------------------------------------------

def test_final_refuses_finished_run(tmp_path, fake_final):
    prereg, out = _setup(tmp_path)
    assert _run(prereg, out) == 0
    assert len(_games(out / "final-headline")) == len(fake_final)
    FakeWorker.played = []
    assert _run(prereg, out) == 2  # every FINAL seed has an ok row: nothing is replayed
    assert FakeWorker.played == [] and len(_games(out / "final-headline")) == len(fake_final)


def test_final_resumes_same_prereg_failed_only(tmp_path, fake_final):
    prereg, out = _setup(tmp_path)
    s0, s1, s2, s3 = fake_final
    FakeWorker.fail = {s1: 2, s2: 1}
    assert _run(prereg, out) == 1  # s1 failed twice (one retry): the arm is incomplete
    rows = _games(out / "final-headline")
    assert [r["seed"] for r in rows if r["status"] == "failed"] == [s1, s2, s1]
    assert sorted(FakeWorker.played) == sorted([s0, s1, s1, s2, s2, s3])
    # An interrupted run: s3's ok row is lost, and s0 has one failed row left by a crash after it.
    run = out / "final-headline"
    kept = [r for r in rows if r["seed"] != s3 and r["seed"] != s0]
    (run / "games.jsonl").write_text("".join(json.dumps(r) + "\n" for r in kept + [
        {"seed": s0, "status": "failed", "error": "x"}]))
    FakeWorker.played, FakeWorker.fail = [], {s0: 5}
    assert _run(prereg, out) == 1
    # s1 had its retry already and is not replayed; s0 gets its one retry (and fails); s3 is played afresh.
    assert sorted(FakeWorker.played) == sorted([s0, s3])
    summary = json.loads((run / "summary.json").read_text())
    assert summary["games"] == 2 and summary["failed_seeds"] == [s0, s1]
    config = json.loads((run / "config.json").read_text())
    assert len(config["continues"]) == 1


def test_final_refuses_resume_other_prereg(tmp_path, fake_final):
    prereg, out = _setup(tmp_path)
    FakeWorker.fail = {fake_final[0]: 2}
    assert _run(prereg, out) == 1
    config_path = out / "final-headline" / "config.json"
    config = json.loads(config_path.read_text())
    for key in ("prereg_sha256", "model_sha256"):
        FakeWorker.played = []
        config_path.write_text(json.dumps({**config, key: "0" * 64}))
        assert _run(prereg, out) == 2, key
        assert FakeWorker.played == []
    # A new commit of another prereg (another rule trace) cannot resume the run either.
    config_path.write_text(json.dumps(config))
    other = json.loads(prereg.read_text())
    other["rule_trace"].append("edited")
    prereg = _commit_prereg(prereg.parent, other, "another prereg")
    assert _run(prereg, out) == 2 and FakeWorker.played == []


def test_final_refuses_uncommitted_prereg(tmp_path, fake_final):
    from strokeq import seeds
    prereg, out = _setup(tmp_path)
    repo = prereg.parent
    body = json.loads(prereg.read_text())
    # Untracked.
    loose = repo / "loose.json"
    loose.write_text(json.dumps(body))
    assert _run(loose, out) == 2
    # Staged but not committed.
    _git(repo, "add", loose.name)
    assert _run(loose, out) == 2
    # Committed, then changed in the working tree.
    prereg.write_text(json.dumps({**body, "rule_trace": body["rule_trace"] + ["x"]}))
    assert _run(prereg, out) == 2
    _git(repo, "checkout", "--", prereg.name)
    # Its last commit is on another branch, not an ancestor of HEAD.
    _git(repo, "checkout", "-q", "-b", "side")
    _commit_prereg(repo, {**body, "rule_trace": body["rule_trace"] + ["side"]}, "side prereg")
    _git(repo, "checkout", "-q", "main")
    assert _run(prereg, out) == 2
    # Outside any git repository.
    bare = tmp_path / "nogit"
    bare.mkdir()
    (bare / "p.json").write_text(json.dumps(prereg_dict(seeds=_spec(seeds.FINAL))))
    assert _run(bare / "p.json", out) == 2
    assert FakeWorker.played == [] and not out.exists()


# --- rehearsal ----------------------------------------------------------------------------------------------------

def test_final_rehearsal_uses_smoke(tmp_path, monkeypatch):
    """--rehearsal plays SMOKE into rehearsal-<arm>; the real FINAL block is in the prereg and is never played."""
    from strokeq import seeds
    monkeypatch.setattr(seeds, "SMOKE", range(60500, 60503))
    prereg, out = _setup(tmp_path)
    assert json.loads(prereg.read_text())["seeds"] == "61000-61399"
    assert _run(prereg, out, "headline", "--rehearsal") == 0
    assert sorted(FakeWorker.played) == [60500, 60501, 60502]
    assert not (out / "final-headline").exists()
    run = out / "rehearsal-headline"
    config = json.loads((run / "config.json").read_text())
    assert config["rehearsal"] is True and config["seeds"] == "60500-60502"
    assert {r["seed"] for r in _games(run)} == {60500, 60501, 60502}


# --- legacy flag --------------------------------------------------------------------------------------------------

def test_final_legacy_arm_needs_flag(tmp_path, fake_final):
    """A sq1-v4 model (t13-main) plays only when its arm has allow_legacy: true; only t13-main may carry the flag."""
    t13, t13_sha = _model(tmp_path / "models" / "t13-main", version="sq1-v4", payload=b"t13")
    h, h_sha = _model(tmp_path / "models" / "p2-c2", payload=b"control")
    kw = {"branch": "C", "headline": ("p2-c2", h_sha, h), "partner": ("t13-main", t13_sha, t13), "depth": None}
    repo = _repo(tmp_path)
    out = tmp_path / "runs"
    prereg = _commit_prereg(repo, prereg_dict(seeds=_spec(fake_final), legacy=(False, False), **kw))
    assert _run(prereg, out, "partner") == 2
    assert not (out / "final-partner").exists() and FakeWorker.played == []
    prereg = _commit_prereg(repo, prereg_dict(seeds=_spec(fake_final), legacy=(False, True), **kw), "legacy")
    assert _run(prereg, out, "partner") == 0
    assert sorted(FakeWorker.played) == list(fake_final)
    assert json.loads((out / "final-partner" / "config.json").read_text())["allow_legacy"] is True
    # The flag on any other arm is refused in the prereg itself.
    with pytest.raises(ValueError, match="allow_legacy"):
        _final().load_prereg(_commit_prereg(repo, prereg_dict(legacy=(True, False), **kw), "bad"))


# --- B7's matched-pair rule ---------------------------------------------------------------------------------------

def test_final_refuses_missing_partner(tmp_path):
    final = _final()
    repo = _repo(tmp_path)

    def load(**kw):
        return final.load_prereg(_commit_prereg(repo, prereg_dict(**kw)))

    def refused(**kw):
        with pytest.raises(ValueError):
            load(**kw)

    # Branch A, DAgger headline p2-r_d: partner p2-c_d at depth d, both healthy.
    assert load()["arms"]["partner"]["name"] == "p2-c2"
    refused(partner=None)
    refused(partner=("p2-c1", "c" * 64))
    refused(partner=("t13-main", "c" * 64))
    refused(health={"p2-r2": True, "p2-c2": False})
    refused(depth=1)  # p2-r2 at depth 1
    refused(trigger_6b=True)  # depth must be 1 when trigger 6(b) fired
    assert load(headline=("p2-r1", "a" * 64), partner=("p2-c1", "c" * 64), depth=1, trigger_6b=True)
    refused(depth=None)  # a DAgger headline needs a healthy matched pair
    # Branch B: headline p2-c_d with a healthy DAgger-Markov pair needs partner p2-r_d, C2 = partner - headline.
    b = {"branch": "B", "headline": ("p2-c2", "c" * 64), "partner": ("p2-r2", "b" * 64)}
    assert load(**b)["claims"]["C2"] == {"a": "partner", "b": "headline", "label": "DAgger-Markov - matched control"}
    refused(**{**b, "partner": None})
    refused(**{**b, "partner": ("t13-main", "d" * 64)})
    refused(**{**b, "partner": ("p2-r1", "b" * 64)})
    refused(**b, c2={"a": "headline", "b": "partner", "label": "wrong way round"})
    # A control headline with no healthy pair: partner t13-main.
    ctl = {"headline": ("p2-c1", "c" * 64), "partner": ("t13-main", "d" * 64), "depth": None}
    assert load(**ctl)["arms"]["partner"]["name"] == "t13-main"
    refused(**{**ctl, "partner": None})
    # partner: null only with H = t13-main or u6_declined: true (C2 is then null).
    assert load(branch="C", headline=("t13-main", "d" * 64), partner=None, depth=None, legacy=(True, False))
    u6 = {"partner": None, "health": {"p2-r2": True, "p2-c2": True}, "extra": {"u6_declined": True}}
    assert load(**u6)["claims"]["C2"] is None  # the matched pair still decides the headline
    refused(**u6, c2={"a": "headline", "b": "partner", "label": "x"})
    refused(**{**u6, "health": {"p2-r2": True}})
    # Claims: arm names only, C1 fixed, the order fixed; the other fixed fields.
    refused(c2={"a": "headline", "b": "t13-main", "label": "x"})
    good = prereg_dict()
    for key, value in (("order", ["C1", "C2"]), ("alpha", 0.1), ("tost_margin", 25), ("cap_s", 1800),
                       ("claims", {**good["claims"], "C1": {"a": "partner", "b": "cma1"}})):
        with pytest.raises(ValueError):
            final.load_prereg(_commit_prereg(repo, {**copy.deepcopy(good), key: value}))
    for key in ("branch", "rule_trace", "pair", "cma1"):
        with pytest.raises(ValueError):
            final.load_prereg(_commit_prereg(repo, {k: v for k, v in good.items() if k != key}))


# --- flood and legacy-flag refusals -------------------------------------------------------------------------------

def test_final_refuses_flood_off_model(tmp_path, fake_final):
    model, sha = _model(tmp_path / "models" / "noflood" / "p2-r2", flood=0, payload=b"noflood")
    prereg, out = _setup(tmp_path, headline=("p2-r2", sha, model))
    assert _run(prereg, out) == 2
    assert not (out / "final-headline").exists() and FakeWorker.played == []


def test_final_refuses_legacy_flag_on_current_model(tmp_path, fake_final):
    """allow_legacy: true on t13-main whose model is a current-version (sq1-v5) model is refused."""
    t13, t13_sha = _model(tmp_path / "models" / "t13-main", version="sq1-v5", payload=b"t13-new")
    h, h_sha = _model(tmp_path / "models" / "p2-c2", payload=b"control")
    prereg = _commit_prereg(_repo(tmp_path), prereg_dict(
        branch="C", headline=("p2-c2", h_sha, h), partner=("t13-main", t13_sha, t13), depth=None,
        seeds=_spec(fake_final), legacy=(False, True)))
    out = tmp_path / "runs"
    assert _run(prereg, out, "partner") == 2
    assert not (out / "final-partner").exists() and FakeWorker.played == []


# --- host preflight -----------------------------------------------------------------------------------------------

def test_final_host_preflight(tmp_path, fake_final, monkeypatch):
    """One host is asked to observe before any seed is played, on a fresh run, a resume and a rehearsal; another
    simulator version or a host that does not start is refused with nothing written."""
    from strokeq import seeds
    monkeypatch.setattr(seeds, "SMOKE", range(60500, 60502))
    final = _final()
    prereg, out = _setup(tmp_path)
    FakeHost.version = "2026-11-08.1"
    assert _run(prereg, out) == 2
    assert FakeHost.started == 1 and FakeWorker.played == [] and not (out / "final-headline").exists()
    assert _run(prereg, out, "headline", "--rehearsal") == 2 and not (out / "rehearsal-headline").exists()

    def broken():
        raise OSError("dotnet not found")
    monkeypatch.setattr(final, "HOST_FACTORY", broken)
    assert _run(prereg, out) == 2 and not (out / "final-headline").exists()
    # A resume runs the preflight again; a failure leaves games.jsonl and config.json as they were.
    monkeypatch.setattr(final, "HOST_FACTORY", FakeHost)
    FakeHost.version = "2026-11-10.f34"
    FakeWorker.fail = {fake_final[0]: 2}
    assert _run(prereg, out) == 1
    run = out / "final-headline"
    before = ((run / "games.jsonl").read_bytes(), (run / "config.json").read_bytes())
    FakeHost.version, FakeWorker.played = "2026-11-10.f33", []
    assert _run(prereg, out) == 2
    assert ((run / "games.jsonl").read_bytes(), (run / "config.json").read_bytes()) == before
    assert FakeWorker.played == []


def test_final_preflight_real_host():
    """The real host reports the panel's simulator; only "observe" is sent (no reset, no seed)."""
    from evolved_rules.host import Host
    from strokeq.tests.conftest import skip_unless_strokeq_simulator
    skip_unless_strokeq_simulator()
    final = _final()
    assert final.preflight(Host) == final.SIMULATOR == "2026-11-10.f34"


# --- failure breaker ----------------------------------------------------------------------------------------------

def test_final_failure_breaker(tmp_path, monkeypatch):
    """3 failed rows in a row stop the run: no further seed is played, ABORTED holds the reason, exit 3."""
    from strokeq import seeds
    monkeypatch.setattr(seeds, "FINAL", range(60590, 60596))
    prereg, out = _setup(tmp_path)
    s = list(seeds.FINAL)
    FakeWorker.fail = {s[2]: 1, s[3]: 1, s[4]: 1}  # two ok rows, then three failures
    assert _run(prereg, out) == 3
    assert FakeWorker.played == s[:5]  # s[5] and the retries are never played
    run = out / "final-headline"
    record = json.loads((run / "ABORTED").read_text())
    assert "in a row" in record["reason"] and record["rows"] == 5
    assert [r["status"] for r in _games(run)] == ["ok", "ok", "failed", "failed", "failed"]
    assert all("finished_at" in r for r in _games(run))
    # Two failures in a row do not trip it.
    (tmp_path / "two").mkdir()
    prereg2, out2 = _setup(tmp_path / "two")
    FakeWorker.played, FakeWorker.fail = [], {s[1]: 1, s[2]: 1}
    assert _run(prereg2, out2) == 0 and not (out2 / "final-headline" / "ABORTED").exists()


def test_final_resume_aborted(tmp_path, fake_final):
    """A run stopped by its first 3 rows is refused until --resume-aborted; then ABORTED becomes ABORTED.1 and the
    failures before it are not attempts, in that resume and in every later one."""
    prereg, out = _setup(tmp_path)
    s0, s1, s2, s3 = fake_final
    run = out / "final-headline"
    assert _run(prereg, out, "headline", "--resume-aborted") == 2  # no ABORTED file to resume
    FakeWorker.fail = {s0: 1, s1: 1, s2: 1}
    assert _run(prereg, out) == 3
    assert "the first" in json.loads((run / "ABORTED").read_text())["reason"]
    assert FakeWorker.played == [s0, s1, s2]
    # Without the flag: refused, nothing played, nothing written.
    FakeWorker.played = []
    before = (run / "games.jsonl").read_bytes()
    assert _run(prereg, out) == 2
    assert FakeWorker.played == [] and (run / "games.jsonl").read_bytes() == before
    # A failed preflight leaves ABORTED in place.
    FakeHost.version = "x"
    assert _run(prereg, out, "headline", "--resume-aborted") == 2 and (run / "ABORTED").exists()
    FakeHost.version = "2026-11-10.f34"
    # With the flag: each seed has both attempts again; s0 fails twice more and is spent.
    FakeWorker.fail = {s0: 2}
    assert _run(prereg, out, "headline", "--resume-aborted") == 1
    assert sorted(FakeWorker.played) == sorted([s0, s0, s1, s2, s3])
    assert not (run / "ABORTED").exists() and (run / "ABORTED.1").exists()
    # The cutoff stays: drop s0's last failure (an interruption before its retry); a plain resume gives s0 its one
    # remaining attempt, since its pre-abort failure still does not count.
    rows = _games(run)
    last_s0 = max(i for i, r in enumerate(rows) if r["seed"] == s0)
    (run / "games.jsonl").write_text("".join(json.dumps(r) + "\n" for i, r in enumerate(rows) if i != last_s0))
    FakeWorker.played, FakeWorker.fail = [], {}
    assert _run(prereg, out) == 0
    assert FakeWorker.played == [s0]
