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
            "--batch", "8", "--overfit", "40", "--device", "cpu", "--workers", "0", "--log-every", "1", *extra]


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
