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


HEAD = train_bc.git_state()[0]


@pytest.fixture(autouse=True)
def _same_code(monkeypatch):
    """Every run here sees the same, clean code (the HEAD of this checkout), so --resume works while strokeq/ has
    uncommitted edits; test_resume_refuses_code_change patches _git itself."""
    monkeypatch.setattr(train_bc, "_git", lambda: (HEAD, False))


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
    assert config["encoder_hash"] == train_bc.encoder_hash()
    assert torch.load(out / "model.pt", weights_only=True)["encoder_hash"] == train_bc.encoder_hash()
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


# --- data guards and bc_weight (final review items 1, 4, 5; rulings R17-R19, R32) ------------------------------

def _with_kind(src, dst, kind):
    """A copy of game file src whose meta says kind (eps copies get the current perturb_scheme)."""
    z = dict(np.load(src))
    meta = json.loads(z["meta"].tobytes().decode("utf-8"))
    meta["kind"] = kind
    if kind == "eps":
        meta["perturb_scheme"] = train_bc.PERTURB_SCHEME
    z["meta"] = np.frombuffer(json.dumps(meta).encode("utf-8"), dtype=np.uint8)
    np.savez_compressed(dst, **z)
    return dst


def test_bc_weight_per_kind(games, tmp_path):
    """bc_weight 0 for every decision of a weak game and for an eps game's intended waits (rulings R18, R19, R32),
    1 otherwise; no decision is skipped for its kind, and every sample keeps its hazard labels."""
    intended = read_game(games[0]).intended["B"]
    for kind in ("clean", "weak", "eps"):
        game = train_bc._Game(str(_with_kind(games[0], tmp_path / f"{kind}.npz", kind)), "B")
        weights, reasons = [], []
        for k in range(len(intended)):
            sample, why = train_bc.make_sample(game, k, "B", True)
            assert sample is not None, (kind, k, why)
            assert sample["kind"] == kind and "hazard" in sample and "gameover" in sample
            weights.append(sample["bc_weight"])
            reasons.append(sample["bc0"])
        is_wait = intended >= WAIT_1
        expected = {"clean": np.ones(len(intended)), "weak": np.zeros(len(intended)),
                    "eps": np.where(is_wait, 0.0, 1.0)}[kind]
        assert np.array_equal(weights, expected), kind
        assert set(reasons) == {"clean": {""}, "weak": {"weak"}, "eps": {"", "eps_wait"}}[kind], kind
    assert train_bc.bc0_reason("clean", WAIT_1) == "" and train_bc.bc0_reason("eps", WAIT_1 - 1) == ""


def test_train_with_weak_and_eps_games(games, tmp_path):
    """A run on a clean, a weak and an eps file (ruling R32: weak waves are accepted, at bc_weight 0): finite losses,
    per-kind sample counts and the wait-label histogram in each train row, and a held-out report that scores only the
    bc-weighted decisions."""
    folder = tmp_path / "wave"
    folder.mkdir()
    files = [_with_kind(games[0], folder / "a.npz", "clean"), _with_kind(games[1], folder / "b.npz", "weak"),
             _with_kind(games[0], folder / "c.npz", "eps")]
    out = tmp_path / "model"
    argv = ["--games", str(folder), "--setting", "B", "--flood", "1", "--out", str(out), "--steps", "6",
            "--batch", "64", "--device", "cpu", "--workers", "0", "--log-every", "2", "--allow-smoke"]
    assert train_bc.main(argv) == 0
    config = json.loads((out / "config.json").read_text())
    assert config["kinds"] == ["clean", "eps", "weak"]
    train = _rows(out, "train")
    assert len(train) == 3
    for r in train:
        assert math.isfinite(r["loss"]) and math.isfinite(r["hazard"]) and r["bc"] is not None
        assert sum(r["samples_by_kind"].values()) == 2 * 64
        assert r["bc_samples"] + r["bc0_weak"] + r["bc0_eps_wait"] == 2 * 64
        assert r["bc0_weak"] == r["samples_by_kind"].get("weak", 0)
        assert list(r["wait_hist"]) == list(train_bc.WAITS)
        assert sum(r["wait_hist"].values()) <= r["bc_samples"]
    assert train[-1]["bc_samples_total"] == sum(r["bc_samples"] for r in train)
    assert {k for r in train for k in r["samples_by_kind"]} == {"clean", "eps", "weak"}

    intended = read_game(files[0]).intended["B"]
    rep = train_bc.g0_report(_Fixed(np.concatenate([intended, read_game(files[1]).intended["B"], intended])),
                             [folder], "B", batch=16, workers=0)
    n_wait = int((intended >= WAIT_1).sum())
    assert rep["n"] == len(intended) + (len(intended) - n_wait)  # clean all, eps commands only, weak none
    assert rep["skipped_weak"] == len(read_game(files[1]).intended["B"]) and rep["skipped_eps_wait"] == n_wait
    assert rep["top1"] == 1.0


def test_all_zero_bc_weight_batch_is_finite(games):
    """A batch in which every sample has bc_weight 0 gives bc 0, a finite total and finite gradients."""
    game = train_bc._Game(str(games[0]), "B")
    samples = [train_bc.make_sample(game, k, "B", True)[0] for k in range(8)]
    for s_ in samples:
        s_.update(skip_perturbed=0, skip_other=0, bc_weight=0.0, bc0="weak", kind="weak")
    batch = train_bc.collate(samples)
    model = train_bc.StrokeNet(**{"in_ch": batch["planes"].shape[1], "n_glob": batch["glob"].shape[1],
                                  "width": 8, "levels": 4})
    out = model(batch["planes"], batch["glob"])
    loss, parts = train_bc.total_loss(out, batch["mask"], batch["target"], batch)
    assert parts["bc"].item() == 0.0 and parts["bc_weight_sum"].item() == 0.0 and math.isfinite(loss.item())
    loss.backward()
    assert all(torch.isfinite(p.grad).all() for p in model.parameters() if p.grad is not None)
    assert train_bc.batch_counts(batch)["bc0_weak"] == 8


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
    assert "illegal_argmax_raw" in rep and rep["skipped_eps_wait"] == rep["skipped_weak"] == 0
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



# --- encoder hash and code-change refusal on --resume (pre-Task-13 hardening item 3) ------------------------------

def test_resume_refuses_code_change(games, tmp_path, monkeypatch, capsys):
    """--resume is refused on another git HEAD, a dirty strokeq/ or another encoder hash, unless --allow-code-change
    is given; the override is recorded in config.json and the next resume compares against the code it recorded."""
    out = tmp_path / "model"
    argv = _argv(games, out, 2)
    assert train_bc.main(argv) == 0
    for state, match in ((("0" * 40, False), "git HEAD"), ((HEAD, True), "uncommitted")):
        monkeypatch.setattr(train_bc, "_git", lambda state=state: state)
        with pytest.raises(SystemExit, match=match):
            train_bc.main(argv + ["--resume"])
    monkeypatch.setattr(train_bc, "_git", lambda: (HEAD, False))
    monkeypatch.setattr(train_bc, "encoder_hash", lambda: "f" * 64)
    with pytest.raises(SystemExit, match="encoder_hash"):
        train_bc.main(argv + ["--resume"])
    assert json.loads((out / "config.json").read_text())["resumes"] == []

    monkeypatch.setattr(train_bc, "_git", lambda: ("1" * 40, False))
    assert train_bc.main(argv + ["--resume", "--allow-code-change"]) == 0  # the override is not a run setting
    assert "code change" in capsys.readouterr().err
    (resume,) = json.loads((out / "config.json").read_text())["resumes"]
    assert resume["allow_code_change"] is True and resume["git"] == "1" * 40 and resume["encoder_hash"] == "f" * 64
    assert len(resume["code_changes"]) == 2
    assert train_bc.main(argv + ["--resume"]) == 0  # same code as the last resume: no override needed
    resumes = json.loads((out / "config.json").read_text())["resumes"]
    assert resumes[-1]["allow_code_change"] is False and resumes[-1]["code_changes"] == []


def test_resume_problems_of_a_legacy_run():
    """A run from before encoder hashes (no encoder_hash in config.json) cannot be resumed without the override."""
    config = {"version": STROKEQ_VERSION, "git": HEAD, "resumes": []}
    assert train_bc.resume_code_problems(config, HEAD, False, "e" * 64) == ["encoder_hash eeeeeeeeeeee.. is not the "
                                                                             "run's None"]
    assert train_bc.resume_code_problems({**config, "encoder_hash": "e" * 64}, HEAD, False, "e" * 64) == []


def test_eval_bc(games, tmp_path):
    """strokeq.eval_bc scores a saved model on unseen files; files of its training seeds are refused, and a legacy
    model.pt (no encoder_hash) needs --allow-legacy."""
    from strokeq import eval_bc
    out = tmp_path / "model"
    assert train_bc.main([a for a in _argv(games[:1], out, 2) if a != "--overfit" and a != "40"]) == 0
    argv = ["--model", str(out / "model.pt"), "--batch", "16", "--workers", "0", "--device", "cpu"]
    assert eval_bc.main(argv + ["--games", str(games[1]), "--out", str(tmp_path / "r.json")]) == 0
    rep = json.loads((tmp_path / "r.json").read_text())
    assert rep["n"] == len(read_game(games[1]).intended["B"]) and rep["allow_legacy"] is False
    assert eval_bc.main(argv + ["--games", str(games[0]), "--out", str(tmp_path / "x.json")]) == 2
    saved = torch.load(out / "model.pt", weights_only=True)
    del saved["encoder_hash"]
    torch.save(saved, out / "model.pt")
    assert eval_bc.main(argv + ["--games", str(games[1]), "--out", str(tmp_path / "y.json")]) == 2
    assert eval_bc.main(argv + ["--games", str(games[1]), "--out", str(tmp_path / "z.json"), "--allow-legacy"]) == 0
    assert json.loads((tmp_path / "z.json").read_text())["top1"] == rep["top1"]


# --- sq1-v5 DAgger files, censored wait sets and --init-from (Plan 2 Task 6) ---------------------------------------

WAIT = {k: OFF_GLOBAL + GLOBALS.index(f"WAIT_{k}") for k in (1, 3, 10, 30)}


@pytest.fixture(scope="module")
def dagger_wave(host, tmp_path_factory):
    """Two short SMOKE DAgger files (Deviator student, markov labeller) in a wave folder named smoke-*; at least one
    of them holds a censored and a complete wait label."""
    from strokeq.tests.helpers import write_dagger_file
    folder = tmp_path_factory.mktemp("d") / "smoke-test"
    folder.mkdir()
    paths = [write_dagger_file(host, seed, folder / f"{seed}.npz", cap_s=45.0)[0] for seed in (60534, 60535)]
    censored = np.concatenate([read_game(p).wait_censored["B"] for p in paths])
    intended = np.concatenate([read_game(p).intended["B"] for p in paths])
    assert censored.any() and not censored[intended >= WAIT_1].all()
    return paths


def _patched(src, dst, meta=None, **arrays):
    """A copy of game file src with meta keys and arrays replaced."""
    z = dict(np.load(src))
    m = json.loads(z["meta"].tobytes().decode("utf-8"))
    m.update(meta or {})
    z["meta"] = np.frombuffer(json.dumps(m).encode("utf-8"), dtype=np.uint8)
    z.update(arrays)
    dst.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(dst, **z)
    return dst


def _dagger_argv(files, out, steps, *extra):
    return ["--games", *map(str, files), "--setting", "B", "--flood", "1", "--out", str(out), "--steps", str(steps),
            "--batch", "16", "--device", "cpu", "--workers", "0", "--log-every", "1", "--allow-smoke", *extra]


def test_train_dagger_smoke(games, dagger_wave, tmp_path):
    n = sum(len(read_game(p).intended["B"]) for p in dagger_wave)
    out = tmp_path / "model"
    assert train_bc.main(_dagger_argv([*dagger_wave, games[0]], out, 30, "--overfit", str(n + 40))) == 0
    train = _rows(out, "train")
    loss = [r["loss"] for r in train]
    assert all(math.isfinite(v) for v in loss) and np.mean(loss[-5:]) < np.mean(loss[:5]), loss
    assert set(train[-1]["samples_by_kind_total"]) == {"dagger", "clean"}
    for r in train:
        for key in ("skipped_label", "skipped_label_total", "dagger_censored_wait", "dagger_censored_wait_total",
                    "dagger_label_differs_share"):
            assert key in r, key
    assert train[-1]["dagger_censored_wait_total"] > 0
    assert train[-1]["dagger_censored_wait_total"] == sum(r["dagger_censored_wait"] for r in train)
    assert train[-1]["skipped_label_total"] == sum(r["skipped_label"] for r in train)
    assert json.loads((out / "config.json").read_text())["kinds"] == ["clean", "dagger"]


def _wait_decision(path):
    """A decision of a DAgger file whose label is a wait and whose frame allows every wait."""
    game = train_bc._Game(str(path), "B")
    intended = game.gf.intended["B"]
    for k in np.flatnonzero(intended >= WAIT_1):
        sample, _ = train_bc.make_sample(game, int(k), "B", True)
        if sample is not None and all(sample["mask"][w] for w in WAIT.values()):
            return int(k)
    raise AssertionError("no wait decision with every wait legal")


def test_dagger_wait_target_set(dagger_wave, tmp_path):
    """Review focus 3: a complete run trains exactly {WAIT_k}; a censored run every legal WAIT_j with j >= k."""
    from strokeq import gamefile
    src = dagger_wave[0]
    k = _wait_decision(src)
    gf = read_game(src)
    for labels_wait, student_cmd, want in (([1] * 12 + [0], [0] * 13, {WAIT[10]}),
                                           ([1] * 5, [0, 0, 0, 0, 1], {WAIT[3], WAIT[10], WAIT[30]})):
        (wk, censored), = gamefile.dagger_wait_targets(np.asarray(labels_wait, bool), np.asarray(student_cmd, bool),
                                                        [0])
        intended, cens = gf.intended["B"].copy(), gf.wait_censored["B"].copy()
        intended[k], cens[k] = WAIT[wk], censored
        path = _patched(src, tmp_path / "smoke-x" / f"{wk}.npz", intended_B=intended, wait_censored_B=cens)
        sample, why = train_bc.make_sample(train_bc._Game(str(path), "B"), k, "B", True)
        assert why == "" and set(sample["target"].tolist()) == want, (wk, censored)
        assert sample["bc_weight"] == 1.0 and sample["kind"] == "dagger"
        assert sample["wait_censored"] is censored


def test_dagger_illegal_label_skipped(dagger_wave, tmp_path):
    """A DAgger label the frame's mask forbids, or one outside the action index (-1), is skipped under "label"."""
    src = dagger_wave[0]
    game = train_bc._Game(str(src), "B")
    k = _wait_decision(src)
    mask = train_bc.make_sample(game, k, "B", True)[0]["mask"]
    illegal = int(np.flatnonzero(~mask[:OFF_GLOBAL])[0])
    intended = read_game(src).intended["B"].copy()
    intended[k], intended[k + 1] = illegal, -1
    path = _patched(src, tmp_path / "smoke-x" / "bad.npz", intended_B=intended,
                    wait_censored_B=np.zeros(len(intended), bool))
    game = train_bc._Game(str(path), "B")
    assert train_bc.make_sample(game, k, "B", True) == (None, "label")
    assert train_bc.make_sample(game, k + 1, "B", True) == (None, "label")
    assert "label" in train_bc.SKIPS
    stream = train_bc.DecisionStream([(str(path), np.arange(len(intended)))], "B", True, train=False)
    skipped = sum(s["skip_label"] for s in stream)
    assert skipped >= 2


def _source_model(folder, *, width=32, version=STROKEQ_VERSION, enc=None, seeds=(50000,), heldout=None, seed=123):
    """A train_bc-style model folder (model.pt + config.json) to start from."""
    folder.mkdir(parents=True)
    arch = {"in_ch": 70, "n_glob": 30, "width": width, "levels": 4}
    torch.manual_seed(seed)
    torch.save({"version": version, "arch": arch, "state_dict": train_bc.StrokeNet(**arch).state_dict(),
                "encoder_hash": enc or train_bc.encoder_hash()}, folder / "model.pt")
    (folder / "config.json").write_text(json.dumps({"version": version, "args": {"setting": "B", "flood": 1},
                                                    "arch": arch, "seeds": list(seeds), "heldout_seeds": heldout,
                                                    "encoder_hash": enc or train_bc.encoder_hash()}))
    return folder / "model.pt"


def test_init_from(games, tmp_path, monkeypatch):
    import hashlib
    src = _source_model(tmp_path / "src", heldout=[60567])
    want = torch.load(src, weights_only=True)["state_dict"]
    real_step = train_bc._train_step
    first = []

    def spy(model, opt, *args, **kwargs):
        if not first:
            first.append(({k: v.clone() for k, v in model.state_dict().items()}, len(opt.state),
                          opt.param_groups[0]["lr"]))
        return real_step(model, opt, *args, **kwargs)

    monkeypatch.setattr(train_bc, "_train_step", spy)
    heldout = tmp_path / "held"
    heldout.mkdir()
    (heldout / games[1].name).write_bytes(games[1].read_bytes())
    base = _argv(games[:1], tmp_path / "m", 2, "--eval-heldout", str(heldout), "--allow-nonheldout")
    out = tmp_path / "m"
    assert train_bc.main(base + ["--init-from", str(src)]) == 0
    weights, opt_state, lr = first[0]
    assert all(torch.equal(weights[k], want[k]) for k in want)  # step 0 = the source's weights
    assert opt_state == 0 and lr == pytest.approx(train_bc.LR)  # a fresh optimiser and schedule
    init = json.loads((out / "config.json").read_text())["init_from"]
    assert init == {"path": str(src), "sha256": hashlib.sha256(src.read_bytes()).hexdigest(),
                    "version": STROKEQ_VERSION}

    # resume: the checkpoint wins; a different --init-from is refused
    other = _source_model(tmp_path / "other", seed=7)
    with pytest.raises(SystemExit, match="init_from"):
        train_bc.main(base + ["--init-from", str(other), "--resume"])

    # a resume that finds no checkpoint starts again from the init weights, never from a random init
    out2 = tmp_path / "m2"
    argv2 = _argv(games[:1], out2, 4, "--init-from", str(src), "--ckpt-every", "100")
    calls = []

    def crash(*args, **kwargs):
        calls.append(1)
        raise RuntimeError("simulated crash")

    monkeypatch.setattr(train_bc, "_train_step", crash)
    with pytest.raises(RuntimeError):
        train_bc.main(argv2)
    assert not (out2 / "ckpt.pt").exists()
    first.clear()
    monkeypatch.setattr(train_bc, "_train_step", spy)
    assert train_bc.main(argv2 + ["--resume"]) == 0
    assert all(torch.equal(first[0][0][k], want[k]) for k in want)

    # refusals, before anything is written
    bad_enc = _source_model(tmp_path / "enc", enc="0" * 64)
    narrow = _source_model(tmp_path / "narrow", width=8)
    trained_on_heldout = _source_model(tmp_path / "leak", seeds=(50000, 60567))
    legacy = _source_model(tmp_path / "legacy", version="sq1-v4")
    for source, match in ((bad_enc, "encoder_hash"), (narrow, "architecture"), (trained_on_heldout, "60567"),
                          (legacy, "allow-legacy")):
        dst = tmp_path / f"r-{source.parent.name}"
        argv = _argv(games[:1], dst, 2, "--eval-heldout", str(heldout), "--allow-nonheldout", "--init-from",
                     str(source))
        with pytest.raises(SystemExit, match=match):
            train_bc.main(argv)
        assert not dst.exists()
    dst = tmp_path / "r-legacy-ok"
    assert train_bc.main(_argv(games[:1], dst, 1, "--init-from", str(legacy), "--allow-legacy")) == 0


def test_train_dagger_setting_a_refused(dagger_wave, tmp_path):
    out = tmp_path / "model"
    argv = _dagger_argv(dagger_wave, out, 2)
    argv[argv.index("--setting") + 1] = "A"
    with pytest.raises(SystemExit, match="setting"):
        train_bc.main(argv)
    assert not out.exists()


def test_point_tool_files_refused(dagger_wave, tmp_path):
    path = _patched(dagger_wave[0], tmp_path / "smoke-pt" / "60534.npz", meta={"point_tool_frames": 3})
    out = tmp_path / "model"
    with pytest.raises(SystemExit, match="point_tool_frames"):
        train_bc.main(_dagger_argv([path], out, 2))
    assert not out.exists()
    refs = train_bc.index_games([path], "B")
    with pytest.raises(SystemExit, match="point_tool_frames"):
        train_bc.check_dagger_files(refs, allow_smoke=True)
    train_bc.check_dagger_files(refs, allow_smoke=True, allow_point_tools=True)


def test_train_refuses_online_kind(dagger_wave, tmp_path):
    path = _patched(dagger_wave[0], tmp_path / "smoke-on" / "60534.npz", meta={"kind": "online", "labeller": "none"})
    out = tmp_path / "model"
    with pytest.raises(SystemExit, match="online"):
        train_bc.main(_dagger_argv([path], out, 2))
    assert not out.exists()


def test_dagger_wave_seed_guard(dagger_wave, tmp_path):
    def ref(wave, seed):
        return train_bc.GameRef(f"output/strokeq/games/{wave}/{seed}.npz", seed, "dagger", 10)

    for wave, seed in (("dagger-r1", 57500), ("dagger-r1", 58699), ("dagger-r2", 58700), ("dagger-r1x", 52500),
                       ("dagger-r2x", 56099)):
        train_bc.check_dagger_files([ref(wave, seed)])
    for wave, seed in (("dagger-r1", 58700), ("dagger-r2", 57500), ("dagger-r1x", 54300), ("w2-clean", 52500),
                       ("other", 57500), ("smoke-pin", 57500)):
        with pytest.raises(SystemExit, match="dagger_wave_range|smoke"):
            train_bc.check_dagger_files([ref(wave, seed)], allow_smoke=True)
    with pytest.raises(SystemExit, match="allow-smoke"):
        train_bc.check_dagger_files([ref("smoke-pin", 60530)])
    train_bc.check_dagger_files([ref("smoke-pin", 60530)], allow_smoke=True)
    train_bc.check_dagger_files([train_bc.GameRef("x/other/50000.npz", 50000, "clean", 10)])  # teacher files: no guard
    # the CLI: a SMOKE DAgger file outside a smoke-* wave is refused before anything is written
    path = _patched(dagger_wave[0], tmp_path / "pilot" / "60534.npz")
    with pytest.raises(SystemExit, match="dagger_wave_range"):
        train_bc.main(_dagger_argv([path], tmp_path / "model", 2))
    assert not (tmp_path / "model").exists()


def test_make_sample_error_names_game_and_decision(tmp_path, monkeypatch):
    """An exception in make_sample is re-raised with the game file and the decision index, never skipped."""
    torch = pytest.importorskip("torch")  # noqa: F841
    from strokeq import train_bc

    monkeypatch.setattr(train_bc, "_Game", lambda path, setting, mask_cache=None: object())

    def broken(game, k, setting, flood):
        if k == 3:
            raise ValueError("bad frame")
        return None, "other"

    monkeypatch.setattr(train_bc, "make_sample", broken)
    stream = train_bc.DecisionStream([("games/50000.npz", __import__("numpy").arange(5))], "B", True, train=False)
    with pytest.raises(RuntimeError, match=r"games/50000\.npz decision k=3: ValueError\('bad frame'\)"):
        list(stream)

    def unreadable(path, setting, mask_cache=None):
        raise OSError("truncated npz")

    monkeypatch.setattr(train_bc, "_Game", unreadable)
    with pytest.raises(RuntimeError, match=r"could not load game file games/50000\.npz"):
        list(train_bc.DecisionStream([("games/50000.npz", __import__("numpy").arange(5))], "B", True, train=False))
