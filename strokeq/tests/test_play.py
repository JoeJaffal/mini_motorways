"""Student play (strokeq.play): greedy masked-argmax play with no planner in the process (ruling R16), resume, and
replay-verified games. Every host-backed game here runs on the smoke block with a short cap."""
import json
import subprocess
import sys
import types

import numpy as np
import pytest

torch = pytest.importorskip("torch")

from strokeq import play  # noqa: E402
from strokeq.actions import N_ACTIONS  # noqa: E402
from strokeq.encode import CHANNELS, GLOBALS_IN  # noqa: E402
from strokeq.model import encoder_hash  # noqa: E402
from strokeq.tests.conftest import skip_without_host_dll  # noqa: E402
from strokeq.tests.helpers import WORKTREE  # noqa: E402
from strokeq.version import STROKEQ_VERSION  # noqa: E402

ARCH = {"in_ch": len(CHANNELS), "n_glob": len(GLOBALS_IN), "width": 8, "levels": 4}  # small: fast on CPU
ROW_KEYS = {"seed", "status", "trips", "seconds", "decisions", "steps", "commands", "rejected", "noop_draws",
            "kinds", "terminated", "replay", "wall_s"}

# Ruling R16 (1): no decision-making module may be loaded in a play process (R16 also names evolved_rules.power;
# see ALLOWED_EVOLVED_RULES for why it is allowed).
DECISION_MODULES = ("strokeq.teacher", "evolved_rules.agent", "evolved_rules.executor", "evolved_rules.placement",
                    "evolved_rules.rules", "evolved_rules.gp", "evolved_rules.engine", "evolved_rules.evaluate",
                    "evolved_rules.tune_cmaes", "evolved_rules.evolve")
# Modules that would make the teacher importable or hold training-only code.
TEACHER_SIDE = ("strokeq.gamefile", "strokeq.generate", "strokeq.train_bc", "strokeq.foresee")
# Every evolved_rules module a play process may hold. features and candidates come in only through
# evolved_rules.session (GameSession's passive GameMemory, R16 (2)). power comes in through evolved_rules.host,
# which imports power.suspend_excess for its suspend-aware reply deadlines; power.py holds only keep-awake and
# suspend-time helpers (R16 names it, but Host cannot be loaded without it; see the Task 14 report).
ALLOWED_EVOLVED_RULES = {"evolved_rules", "evolved_rules.host", "evolved_rules.power", "evolved_rules.session",
                         "evolved_rules.state", "evolved_rules.features", "evolved_rules.candidates",
                         "evolved_rules.verify"}
PASSIVE_MEMORY = {("DemandTracker", "__init__"), ("DemandTracker", "update"), ("GameMemory", "__init__"),
                  ("GameMemory", "observe")}  # all GameSession calls: GameMemory() and memory.observe(state)
MUST_GUARD = {"candidates.unserved_targets", "candidates.route_candidates", "candidates.coverage_targets",
              "candidates.removal_candidates", "features.candidate_features", "features.global_features",
              "features.offer_features", "features.placement_features", "features.removal_features",
              "features.GameMemory.analysis"}


def _save_student(folder, setting: str = "B", flood: int = 1, seed: int = 0):
    """A random-init StrokeNet in train_bc's model folder format (model.pt next to config.json)."""
    from strokeq.model import StrokeNet
    folder.mkdir(parents=True, exist_ok=True)
    torch.manual_seed(seed)
    model = StrokeNet(**ARCH)
    torch.save({"version": STROKEQ_VERSION, "arch": ARCH, "state_dict": model.state_dict(),
                "encoder_hash": encoder_hash()}, folder / "model.pt")
    config = {"version": STROKEQ_VERSION, "args": {"setting": setting, "flood": flood}, "arch": ARCH,
              "encoder_hash": encoder_hash()}
    (folder / "config.json").write_text(json.dumps(config), encoding="utf-8")
    return folder / "model.pt"


@pytest.fixture(scope="module")
def student(tmp_path_factory):
    return _save_student(tmp_path_factory.mktemp("student"))


def _argv(model, out, seeds: str, *extra) -> list[str]:
    return ["--model", str(model), "--seeds", seeds, "--run", "t", "--out", str(out), *extra]


def _rows(run_dir) -> list[dict]:
    return [json.loads(line) for line in (run_dir / "games.jsonl").read_text(encoding="utf-8").splitlines()]


def _check_row(row: dict, cap_s: float) -> None:
    assert ROW_KEYS <= row.keys(), row
    assert row["status"] == "ok", row
    assert row["seconds"] >= cap_s or row["terminated"]
    assert row["decisions"] == sum(row["kinds"].values()) > 0
    assert row["commands"] == row["decisions"] - row["kinds"].get("wait", 0)
    assert 0 <= row["rejected"] <= row["commands"]
    assert 0 <= row["noop_draws"] <= row["kinds"].get("draw", 0)
    assert row["steps"] >= row["decisions"]


# --- teacher-free play (ruling R16) -------------------------------------------------------------------------------

def _guard_planners() -> tuple[list[str], list[str]]:
    """Patch every planning or scoring entry point of evolved_rules.candidates and evolved_rules.features to record
    the call and raise: all their own module-level functions (including the candidates helpers features imports
    by name) and every method of their classes except the passive GameMemory/DemandTracker calls GameSession makes.
    Returns (patched names, calls made)."""
    from evolved_rules import candidates, features
    patched, calls = [], []

    def tripwire(name):
        def raising(*_args, **_kwargs):
            calls.append(name)
            raise AssertionError(f"planner code called at play time: {name}")
        return raising

    planner_modules = (candidates.__name__, features.__name__)
    for mod in (candidates, features):
        short = mod.__name__.rsplit(".", 1)[1]
        for name, value in list(vars(mod).items()):
            if isinstance(value, types.FunctionType) and value.__module__ in planner_modules:
                setattr(mod, name, tripwire(f"{short}.{name}"))
                patched.append(f"{short}.{name}")
            elif isinstance(value, type) and value.__module__ == mod.__name__:
                for attr, member in list(vars(value).items()):
                    if isinstance(member, types.FunctionType) and (name, attr) not in PASSIVE_MEMORY:
                        setattr(value, attr, tripwire(f"{short}.{name}.{attr}"))
                        patched.append(f"{short}.{name}.{attr}")
    return patched, calls


def _teacher_free_child(model: str, out: str) -> None:
    """Runs in a fresh interpreter: plays one guarded game in-process (the worker's code path, --workers 1), then
    prints a JSON report of the modules loaded and the planner calls made."""
    from evolved_rules import candidates
    patched, calls = _guard_planners()
    try:  # the guard is live: a planner entry point raises
        candidates.unserved_targets(None)
        guard_live = False
    except AssertionError:
        guard_live = True
    calls.clear()
    code = play.main(["--model", model, "--seeds", "60500", "--workers", "1", "--run", "tf", "--out", out,
                      "--cap-s", "120"])
    loaded = sorted(m for m in sys.modules if m.startswith(("evolved_rules", "strokeq")))
    planner_refs = sorted(  # strokeq globals that refer to features/candidates code
        f"{m}.{name}" for m in loaded if m.startswith("strokeq") and not m.startswith("strokeq.tests")
        for name, value in vars(sys.modules[m]).items()
        if getattr(value, "__module__", None) in ("evolved_rules.features", "evolved_rules.candidates")
        or getattr(value, "__name__", None) in ("evolved_rules.features", "evolved_rules.candidates"))
    from evolved_rules import features, session
    print(json.dumps({"code": code, "loaded": loaded, "patched": patched, "calls": calls, "guard_live": guard_live,
                      "planner_refs": planner_refs,
                      "memory_from_session": session.GameMemory is features.GameMemory}))


def test_play_is_teacher_free(student, tmp_path):
    skip_without_host_dll()
    child = (f"from strokeq.tests.test_play import _teacher_free_child; "
             f"_teacher_free_child({str(student)!r}, {str(tmp_path)!r})")
    proc = subprocess.run([sys.executable, "-c", child], cwd=WORKTREE, capture_output=True, text=True, timeout=900)
    assert proc.returncode == 0, proc.stderr[-4000:]
    report = json.loads(proc.stdout.strip().splitlines()[-1])

    assert report["code"] == 0, proc.stdout[-4000:]
    loaded = set(report["loaded"])
    assert "strokeq.play" in loaded and "strokeq.env" in loaded and "strokeq.model" in loaded
    assert not loaded & set(DECISION_MODULES), sorted(loaded & set(DECISION_MODULES))
    assert not loaded & set(TEACHER_SIDE), sorted(loaded & set(TEACHER_SIDE))
    assert {m for m in loaded if m.startswith("evolved_rules")} <= ALLOWED_EVOLVED_RULES, loaded
    # features and candidates only through GameSession's GameMemory: no strokeq module refers to their code.
    assert report["memory_from_session"] and report["planner_refs"] == [], report["planner_refs"]
    # The behavioural guard covered the planning and scoring entry points, was live, and was never hit.
    assert MUST_GUARD <= set(report["patched"]), sorted(MUST_GUARD - set(report["patched"]))
    assert report["guard_live"] and report["calls"] == []

    (row,) = _rows(tmp_path / "tf")
    assert row["seed"] == 60500
    _check_row(row, 120.0)


# --- greedy action choice -------------------------------------------------------------------------------------

class _FixedLogits(torch.nn.Module):
    def __init__(self, logits):
        super().__init__()
        self.logits = logits

    def forward(self, planes, glob):
        assert planes.shape == (1, len(CHANNELS), 30, 50) and glob.shape == (1, len(GLOBALS_IN))
        return {"logits": self.logits[None]}


def test_greedy_is_masked_argmax(monkeypatch):
    """Student.act encodes the observation with the model's flood flag and returns the argmax of the masked logits."""
    seen = []

    def fake_encode(frame, prev, flood):
        seen.append((frame, prev, flood))
        return np.zeros((len(CHANNELS), 30, 50), np.float16), np.zeros(len(GLOBALS_IN), np.float32)

    monkeypatch.setattr(play, "encode", fake_encode)
    logits = torch.zeros(N_ACTIONS)
    logits[7], logits[11], logits[3] = 9.0, 5.0, 4.0
    mask = np.zeros(N_ACTIONS, dtype=bool)
    mask[[3, 11, 20]] = True
    obs = types.SimpleNamespace(frame="frame", prev="prev")
    assert play.Student(_FixedLogits(logits), flood=False).act(obs, mask) == 11  # 7 is higher but illegal
    assert seen == [("frame", "prev", False)]
    mask[11] = False
    assert play.Student(_FixedLogits(logits), flood=True).act(obs, mask) == 3
    assert seen[-1] == ("frame", "prev", True)


# --- resume and verification ------------------------------------------------------------------------------------

def test_play_resume(student, tmp_path, monkeypatch):
    skip_without_host_dll()
    head = play.git_state()[0]
    monkeypatch.setattr(play, "_git", lambda: (head, False))  # the same, clean code throughout
    run = tmp_path / "t"
    assert play.main(_argv(student, tmp_path, "60501-60502", "--workers", "1", "--cap-s", "60")) == 0
    first = _rows(run)
    assert sorted(r["seed"] for r in first) == [60501, 60502]
    for row in first:
        _check_row(row, 60.0)
        assert (run / "replays" / f"{row['seed']}.json").is_file()
    config = json.loads((run / "config.json").read_text(encoding="utf-8"))
    assert config["version"] == STROKEQ_VERSION and config["setting"] == "B" and config["flood"] is True
    assert config["allow_block"] == []

    # A failed row is played again; ok seeds are skipped.
    with open(run / "games.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps({"seed": 60503, "status": "failed", "error": "stand-in"}) + "\n")
    assert play.main(_argv(student, tmp_path, "60501-60503", "--workers", "1", "--cap-s", "60")) == 0
    rows = _rows(run)
    assert [r["seed"] for r in rows[3:]] == [60503] and rows[3]["status"] == "ok"
    summary = json.loads((run / "summary.json").read_text(encoding="utf-8"))
    assert summary["games"] == 3 and summary["failed_seeds"] == []
    trips = sorted(r["trips"] for r in rows if r["status"] == "ok")
    assert summary["best"] == trips[-1] and summary["median"] == float(np.median(trips))
    assert summary["mean"] == pytest.approx(float(np.mean(trips)))

    # A resume with other settings is refused before any game is played.
    assert play.main(_argv(student, tmp_path, "60501-60504", "--workers", "1", "--cap-s", "90")) == 2
    assert len(_rows(run)) == 4

    # So is a continuation across a code change, unless --allow-code-change (recorded in config.json).
    monkeypatch.setattr(play, "_git", lambda: ("0" * 40, False))
    assert play.main(_argv(student, tmp_path, "60501-60503", "--workers", "1", "--cap-s", "60")) == 2
    monkeypatch.setattr(play, "_git", lambda: (head, True))
    assert play.main(_argv(student, tmp_path, "60501-60503", "--workers", "1", "--cap-s", "60")) == 2
    assert play.main(_argv(student, tmp_path, "60501-60503", "--workers", "1", "--cap-s", "60",
                           "--allow-code-change")) == 0  # every seed is done: nothing is played
    config = json.loads((run / "config.json").read_text(encoding="utf-8"))
    assert config["git"] == head and config["continues"][-1]["allow_code_change"] is True
    assert config["continues"][-1]["code_changes"] == ["strokeq/ has uncommitted changes"]
    assert len(_rows(run)) == 4


def test_play_two_games_verify(student, tmp_path):
    skip_without_host_dll()
    run = tmp_path / "t"
    assert play.main(_argv(student, tmp_path, "60505-60506", "--workers", "2", "--cap-s", "120",
                           "--verify-sample", "2")) == 0  # the spawn pool
    rows = _rows(run)
    assert sorted(r["seed"] for r in rows) == [60505, 60506]
    for row in rows:
        _check_row(row, 120.0)
        assert row["verified"] is True, row
        recording = json.loads((run / "replays" / f"{row['seed']}.json").read_text(encoding="utf-8"))
        assert recording["seed"] == row["seed"] and recording["score"] == row["trips"]
        assert len(recording["actions"]) == row["steps"]
        assert recording["source"] == f"strokeq {STROKEQ_VERSION}"
    summary = json.loads((run / "summary.json").read_text(encoding="utf-8"))
    assert summary["verified"] == 2 and summary["verify_failed"] == []


# --- seed block guard (pre-Task-13 hardening, item 7) -------------------------------------------------------------

def test_block_guard():
    """DEV and SMOKE by default; TRAIN and HELDOUT only behind --allow-block; FINAL, avoided blocks and seeds in no
    block never."""
    assert play.refused_seeds([60000, 60199, 60500, 60599]) == []
    assert play.refused_seeds([50000, 59899, 59900, 59999]) == [(50000, "train"), (59899, "train"),
                                                                 (59900, "heldout"), (59999, "heldout")]
    assert play.refused_seeds([50000, 59900], ["train"]) == [(59900, "heldout")]
    assert play.refused_seeds([50000, 59900], ["train", "heldout"]) == []
    for allow in ([], ["train", "heldout"], ["train", "heldout", "final"]):
        assert play.refused_seeds([61000, 61399, 7000, 60200, 60600], allow) == [
            (61000, "final"), (61399, "final"), (7000, "avoid"), (60200, None), (60600, None)]


def test_block_guard_cli(student, tmp_path, capsys):
    """Refused seeds give exit 2 before any model is loaded or run folder made; --allow-block final is no option.
    (test_play_resume checks that config.json records allow_block.)"""
    for seeds, extra in (("59950", ()), ("50000-50001", ()), ("61000", ()), ("50000", ("--allow-block", "heldout"))):
        assert play.main(_argv(tmp_path / "missing.pt", tmp_path, seeds, *extra)) == 2
        assert "refused" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        play.main(_argv(student, tmp_path, "61000", "--allow-block", "final"))
    assert not (tmp_path / "t").exists()



# --- encoder hash (pre-Task-13 hardening item 3) ------------------------------------------------------------------

def test_legacy_or_other_encoder_model_refused(tmp_path, capsys):
    """A model folder without an encoder_hash (saved before the hash existed) is refused unless --allow-legacy; one
    with another encoder_hash always is. The refusal comes before any run folder is made."""
    folder = _save_student(tmp_path / "legacy")
    config = json.loads((folder.parent / "config.json").read_text(encoding="utf-8"))
    del config["encoder_hash"]
    (folder.parent / "config.json").write_text(json.dumps(config), encoding="utf-8")
    assert play.main(_argv(folder, tmp_path, "60500")) == 2
    assert "legacy" in capsys.readouterr().err and not (tmp_path / "t").exists()
    assert play.model_settings(folder, allow_legacy=True)["setting"] == "B"
    assert "warning" in capsys.readouterr().err
    config["encoder_hash"] = "0" * 64
    (folder.parent / "config.json").write_text(json.dumps(config), encoding="utf-8")
    assert play.main(_argv(folder, tmp_path, "60500", "--allow-legacy")) == 2
    assert "encoder_hash" in capsys.readouterr().err
