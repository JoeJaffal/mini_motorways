"""BC trainer (strokeq.train_bc): a CPU smoke run whose loss falls and whose model.pt reloads, an interrupted run
that resumes from its checkpoint, and the G0 metrics on an oracle and on an always-wait model."""
import json
import math

import numpy as np
import pytest

torch = pytest.importorskip("torch")

from evolved_rules.evaluate import make_policy  # noqa: E402
from strokeq import train_bc  # noqa: E402
from strokeq.actions import GLOBALS, N_ACTIONS, OFF_GLOBAL  # noqa: E402
from strokeq.gamefile import read_game, write_game  # noqa: E402
from strokeq.teacher import play_teacher_game  # noqa: E402
from strokeq.tests.helpers import WORKTREE  # noqa: E402
from strokeq.version import STROKEQ_VERSION  # noqa: E402

POLICY = "tree:" + str(WORKTREE / "evolved_rules" / "seeds" / "gp7" / "cma1_3tree.txt")
SEEDS = (60566, 60567)  # smoke block
UPGRADES = (OFF_GLOBAL + GLOBALS.index("UPGRADE_0"), OFF_GLOBAL + GLOBALS.index("UPGRADE_1"))
WAIT_1 = OFF_GLOBAL + GLOBALS.index("WAIT_1")


@pytest.fixture(scope="module")
def games(host, tmp_path_factory):
    """Two tiny gated teacher games, 150 s each: long enough for the first weekly upgrade (at 140 s)."""
    folder = tmp_path_factory.mktemp("games")
    teacher = make_policy(POLICY)
    paths = []
    for seed in SEEDS:
        path = folder / f"{seed}.npz"
        write_game(path, play_teacher_game(host, seed, teacher, cap_s=150.0),
                   {"seed": seed, "policy": POLICY, "kind": "clean"})
        paths.append(path)
    return paths


def _argv(games, out, steps, *extra):
    return ["--games", *map(str, games), "--setting", "B", "--flood", "1", "--out", str(out), "--steps", str(steps),
            "--batch", "8", "--overfit", "40", "--device", "cpu", "--workers", "0", "--log-every", "1", "--allow-smoke", *extra]


def _rows(out, kind):
    return [r for r in map(json.loads, (out / "metrics.jsonl").read_text().splitlines()) if r["kind"] == kind]


def test_train_smoke(games, tmp_path):
    out = tmp_path / "model"
    assert train_bc.main(_argv(games, out, 30)) == 0

    train = _rows(out, "train")
    assert [r["step"] for r in train] == list(range(1, 31))
    loss = [r["loss"] for r in train]
    assert all(math.isfinite(v) for v in loss)
    assert np.mean(loss[-5:]) < np.mean(loss[:5]), loss
    assert train[-1]["skipped_illegal"] == 0

    config = json.loads((out / "config.json").read_text())
    assert config["version"] == STROKEQ_VERSION
    assert config["seeds"] == list(SEEDS)
    assert len(config["git"]) == 40
    assert config["args"]["steps"] == 30 and config["args"]["overfit"] == 40

    overfit = _rows(out, "g0_overfit")
    assert len(overfit) == 1 and overfit[0]["n"] == 40 and overfit[0]["illegal_argmax"] == 0.0

    # model.pt reloads to the trained weights: the same outputs as the final checkpoint's weights.
    model = train_bc.load_model(out / "model.pt")
    trained = train_bc.StrokeNet(**config["arch"])
    trained.load_state_dict(torch.load(out / "ckpt.pt", weights_only=True)["model"])
    trained.eval()
    planes = torch.randn(2, config["arch"]["in_ch"], 30, 50)
    glob = torch.randn(2, config["arch"]["n_glob"])
    with torch.no_grad():
        assert torch.equal(model(planes, glob)["logits"], trained(planes, glob)["logits"])


def test_train_resume(games, tmp_path, monkeypatch):
    out = tmp_path / "model"
    argv = _argv(games, out, 20, "--ckpt-every", "5")
    real_step = train_bc._train_step
    calls = []

    def crash_at_13(*args, **kwargs):
        calls.append(1)
        if len(calls) == 13:
            raise RuntimeError("simulated crash")
        return real_step(*args, **kwargs)

    monkeypatch.setattr(train_bc, "_train_step", crash_at_13)
    with pytest.raises(RuntimeError, match="simulated crash"):
        train_bc.main(argv)
    assert torch.load(out / "ckpt.pt", weights_only=True)["step"] == 10
    assert not (out / "model.pt").exists()
    monkeypatch.setattr(train_bc, "_train_step", real_step)

    with pytest.raises(SystemExit):
        train_bc.main(argv)  # an existing run is not overwritten without --resume
    assert train_bc.main(argv + ["--resume"]) == 0

    train = _rows(out, "train")
    assert [r["step"] for r in train] == list(range(1, 21))  # rows past the checkpoint were dropped
    for r in train:  # the lr each step used: the cosine schedule continues where it stopped
        assert r["lr"] == pytest.approx(3e-4 * 0.5 * (1 + math.cos(math.pi * (r["step"] - 1) / 20)), abs=1e-12)
    ckpt = torch.load(out / "ckpt.pt", weights_only=True)
    assert ckpt["step"] == 20
    assert all(int(s["step"]) == 20 for s in ckpt["optimizer"]["state"].values())
    assert (out / "model.pt").exists()
    with pytest.raises(SystemExit):
        train_bc.main(_argv(games, out, 40, "--ckpt-every", "5", "--resume"))  # a resumed run keeps its settings


class _Fixed(torch.nn.Module):
    """A stub that puts all its mass on the given action of each decision, in g0_report's order."""

    def __init__(self, actions):
        super().__init__()
        self.actions = list(actions)
        self.pos = 0

    def forward(self, planes, glob):
        b = planes.shape[0]
        logits = torch.zeros(b, N_ACTIONS)
        logits[torch.arange(b), torch.as_tensor(self.actions[self.pos:self.pos + b])] = 50.0
        self.pos += b
        return {"logits": logits}


def test_g0_metrics_on_oracle(games):
    intended = np.concatenate([read_game(p).intended["B"] for p in games])
    assert np.isin(intended, UPGRADES).sum() >= 2 and (intended >= WAIT_1).any() and (intended < OFF_GLOBAL).any()

    oracle = _Fixed(intended)
    rep = train_bc.g0_report(oracle, games, "B", batch=16, workers=0)
    assert oracle.pos == len(intended) == rep["n"]
    assert rep["skipped_illegal"] == 0
    assert rep["top1"] == rep["top5_nonwait"] == rep["upgrade_acc"] == rep["wait_acc"] == 1.0
    assert rep["illegal_argmax"] == 0.0
    assert rep["n_upgrade"] == np.isin(intended, UPGRADES).sum()

    # The oracle with every upgrade choice swapped and every wait label changed (WAIT_1 -> WAIT_3, longer -> WAIT_1;
    # all are legal outside offers): right on the draws only.
    wait_3 = OFF_GLOBAL + GLOBALS.index("WAIT_3")
    wrong = np.where(np.isin(intended, UPGRADES), UPGRADES[0] + UPGRADES[1] - intended,
                     np.where(intended == WAIT_1, wait_3, np.where(intended > WAIT_1, WAIT_1, intended)))
    rep = train_bc.g0_report(_Fixed(wrong), games, "B", batch=16, workers=0)
    assert rep["top1"] == pytest.approx(np.mean(intended < OFF_GLOBAL))
    assert rep["upgrade_acc"] == rep["wait_acc"] == 0.0
    assert rep["illegal_argmax"] == 0.0


# --- data guards (final review items 1, 4, 5; rulings R17-R19) ---------------------------------------------------

class _StubGF:
    def __init__(self, kind, intended):
        self.meta = {"kind": kind}
        self.intended = {"B": np.asarray(intended)}
        self.decisions = {"B": np.zeros((len(intended), 4), dtype=np.int32)}
        self.perturbed = {"B": np.zeros(len(intended), dtype=bool)}

    def frame(self, i):
        raise AssertionError("an eps wait decision is skipped before its frame is read")


class _StubGame:
    def __init__(self, kind, intended):
        self.gf = _StubGF(kind, intended)


def test_make_sample_skips_eps_waits():
    """Ruling R18: every decision of an eps game whose intended move is a wait is skipped and counted as eps_wait,
    before any frame is read; waits of clean games are not."""
    for wait in (WAIT_1, OFF_GLOBAL + GLOBALS.index("WAIT_30")):
        assert train_bc.make_sample(_StubGame("eps", [wait]), 0, "B", True) == (None, "eps_wait")
    with pytest.raises(AssertionError, match="frame is read"):
        train_bc.make_sample(_StubGame("clean", [WAIT_1]), 0, "B", True)
    with pytest.raises(AssertionError, match="frame is read"):
        train_bc.make_sample(_StubGame("eps", [5]), 0, "B", True)  # eps command decisions are kept


def _ref(seed, kind="clean", scheme=None):
    return train_bc.GameRef(f"{seed}.npz", seed, kind, 10, scheme)


def test_eps_files_need_scheme():
    """Ruling R17: eps files without perturb_scheme (or with another scheme) are refused; clean files need none."""
    train_bc.check_perturb_scheme([_ref(50000), _ref(51600, "eps", "per-decision-v1")])
    with pytest.raises(SystemExit, match="perturb_scheme"):
        train_bc.check_perturb_scheme([_ref(50000), _ref(51600, "eps")])
    with pytest.raises(SystemExit, match="perturb_scheme"):
        train_bc.check_perturb_scheme([_ref(51600, "eps", "per-step-v0")])


def test_heldout_guard():
    """An empty held-out index is refused; held-out seeds outside seeds.HELDOUT are refused unless allowed."""
    with pytest.raises(SystemExit, match="no held-out"):
        train_bc.check_heldout([], allow_nonheldout=False)
    train_bc.check_heldout([_ref(59900), _ref(59999)], allow_nonheldout=False)  # a subset is accepted
    with pytest.raises(SystemExit, match="HELDOUT"):
        train_bc.check_heldout([_ref(59900), _ref(60530)], allow_nonheldout=False)
    train_bc.check_heldout([_ref(60530)], allow_nonheldout=True)
    with pytest.raises(SystemExit, match="no held-out"):
        train_bc.check_heldout([], allow_nonheldout=True)


def test_resume_refuses_other_seeds():
    config = {"seeds": [50000, 50001]}
    train_bc.check_resume_seeds(config, [_ref(50000), _ref(50001)])
    with pytest.raises(SystemExit, match="seeds"):
        train_bc.check_resume_seeds(config, [_ref(50000), _ref(50001), _ref(50002)])
    with pytest.raises(SystemExit, match="seeds"):
        train_bc.check_resume_seeds(config, [_ref(50000)])


def test_resume_with_more_files_refused(games, tmp_path):
    """--resume re-indexes --games: a folder that gained a file since launch is refused, not silently trained on."""
    folder = tmp_path / "wave"
    folder.mkdir()
    (folder / games[0].name).write_bytes(games[0].read_bytes())
    out = tmp_path / "model"
    argv = ["--games", str(folder), "--setting", "B", "--flood", "1", "--out", str(out), "--steps", "2",
            "--batch", "8", "--overfit", "20", "--device", "cpu", "--workers", "0", "--log-every", "1", "--allow-smoke"]
    assert train_bc.main(argv) == 0
    (folder / games[1].name).write_bytes(games[1].read_bytes())
    with pytest.raises(SystemExit, match="seeds"):
        train_bc.main(argv + ["--resume"])


def test_eval_heldout_empty_folder_refused(games, tmp_path):
    empty = tmp_path / "heldout"
    empty.mkdir()
    with pytest.raises(SystemExit, match="no held-out"):
        train_bc.main(_argv(games, tmp_path / "model", 2, "--eval-heldout", str(empty)))
    assert not (tmp_path / "model" / "config.json").exists()


def test_g0_top5_without_upgrades(games):
    """Ruling R19: top5_nonwait_noupgrade scores the non-wait, non-upgrade decisions only (upgrades always hit the
    masked top-5 while an offer is pending), and equals the formula from the other fields."""
    intended = np.concatenate([read_game(p).intended["B"] for p in games])
    rep = train_bc.g0_report(_Fixed(intended), games, "B", batch=16, workers=0)
    n_draw = int(((intended < WAIT_1) & ~np.isin(intended, UPGRADES)).sum())
    assert rep["n_nonwait_noupgrade"] == n_draw == rep["n_nonwait"] - rep["n_upgrade"]
    assert rep["top5_nonwait_noupgrade"] == 1.0
    assert "illegal_argmax_raw" in rep and rep["skipped_eps_wait"] == 0
    always_wait = _Fixed(np.full(len(intended), WAIT_1))
    rep = train_bc.g0_report(always_wait, games, "B", batch=16, workers=0)
    expected = (rep["top5_nonwait"] * rep["n_nonwait"] - rep["n_upgrade"]) / (rep["n_nonwait"] - rep["n_upgrade"])
    assert rep["top5_nonwait_noupgrade"] == pytest.approx(expected)


# --- training seed whitelist (pre-Task-13 hardening, item 6) -------------------------------------------------------

def test_training_seed_whitelist():
    """Only seeds.TRAIN (50000-59899) trains by default: the fill 51600-52199, the weak waves 52200-52499 and the
    wave-2 extras 56500-57499 included; SMOKE only with allow_smoke; HELDOUT, DEV, FINAL, avoided blocks and seeds
    in no block never."""
    allowed = [50000, 50040, 51599, 51600, 52199, 52200, 52349, 52350, 52499, 56500, 57000, 57499, 59899]
    for seed in allowed:
        assert train_bc.training_seed_refusal(seed) is None, seed
        assert train_bc.training_seed_refusal(seed, allow_smoke=True) is None, seed
    train_bc.check_training_seeds([_ref(s) for s in allowed])
    train_bc.check_training_seeds([_ref(52200, "weak"), _ref(52499, "weak")])  # weak waves (R32)
    for seed in (60500, 60566, 60599):
        assert "SMOKE" in train_bc.training_seed_refusal(seed)
        assert train_bc.training_seed_refusal(seed, allow_smoke=True) is None
    never = {59900: "HELDOUT", 59999: "HELDOUT", 60000: "DEV", 60199: "DEV", 61000: "FINAL", 61399: "FINAL",
             49999: "AVOID", 7000: "AVOID", 100000: "AVOID", 60200: "in no seed block", 60499: "in no seed block",
             60600: "in no seed block", 61400: "in no seed block"}
    for seed, why in never.items():
        for allow_smoke in (False, True):
            assert train_bc.training_seed_refusal(seed, allow_smoke) == why, (seed, allow_smoke)
    with pytest.raises(SystemExit, match=r"59950 \(HELDOUT\)"):
        train_bc.check_training_seeds([_ref(50000), _ref(59950)], allow_smoke=True)
    with pytest.raises(SystemExit, match=r"60530 \(SMOKE"):
        train_bc.check_training_seeds([_ref(50000), _ref(60530)])


def test_smoke_training_needs_flag(games, tmp_path):
    """The CLI refuses smoke-block training files without --allow-smoke, before anything is written."""
    argv = [a for a in _argv(games, tmp_path / "model", 2) if a != "--allow-smoke"]
    with pytest.raises(SystemExit, match="SMOKE"):
        train_bc.main(argv)
    assert not (tmp_path / "model").exists()


# --- non-finite abort and exit codes (pre-Task-13 hardening items 4-5) --------------------------------------------

def test_nonfinite_windows_abort(games, tmp_path, monkeypatch):
    """K log windows in a row with no finite step stop the run with EXIT_NONFINITE before that step's checkpoint; a
    finite window resets the count; --max-nonfinite-windows 0 never stops."""
    nan = float("nan")
    finite = {"loss": 1.0, "bc": 1.0, "hazard": 1.0, "grad_norm": 1.0}
    bad = {"loss": nan, "bc": nan, "hazard": nan, "grad_norm": nan}
    plan = [bad, bad, finite, bad, bad, bad, finite, finite]
    calls = []

    def fake_step(*_args, **_kwargs):
        calls.append(1)
        return dict(plan[len(calls) - 1])

    monkeypatch.setattr(train_bc, "_train_step", fake_step)
    out = tmp_path / "model"
    assert train_bc.main(_argv(games, out, 8, "--ckpt-every", "1")) == train_bc.EXIT_NONFINITE
    assert len(calls) == 6
    assert torch.load(out / "ckpt.pt", weights_only=True)["step"] == 5
    assert not (out / "model.pt").exists()
    rows = [json.loads(line) for line in (out / "metrics.jsonl").read_text().splitlines()]
    assert [r["nonfinite_steps"] for r in rows if r["kind"] == "train"] == [1, 1, 0, 1, 1, 1]
    assert rows[-1]["kind"] == "abort" and rows[-1]["step"] == 6

    calls.clear()
    out2 = tmp_path / "model2"
    assert train_bc.main(_argv(games, out2, 8, "--max-nonfinite-windows", "0")) == 0
    assert len(calls) == 8 and (out2 / "model.pt").exists()


def test_cli_refusal_exit_code(games, tmp_path, monkeypatch, capsys):
    """python -m strokeq.train_bc exits EXIT_REFUSED (not 1, a crash) on a refused run."""
    monkeypatch.setattr("sys.argv", ["train_bc"] + [a for a in _argv(games, tmp_path / "m", 2) if a != "--allow-smoke"])
    assert train_bc._cli() == train_bc.EXIT_REFUSED
    assert "SMOKE" in capsys.readouterr().err
