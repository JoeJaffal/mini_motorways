"""The pilot's Q / BC-continue trainer (strokeq.train_q, Plan 2 Task 15): TD overfit to the Monte Carlo return, the
refusals, a CPU smoke run per mode, phase A freezing the policy, resume refusals, the window-mean TD loss, the
non-finite exit 5 and the --init-from / explore-meta sha256 check.

strokeq.train_q is imported inside each test, so a missing module fails every test. Online games are played here on
SMOKE 60500-60503 by a random-init model (it dies within about 150 s); labelled games are copies of the SMOKE
teacher games in output/strokeq/games/smoke-m1id (skipped when absent). Plan 2 departure: the plan's overfit test
names 2 TRAIN games; this session plays SMOKE only. Every write goes under tmp_path."""
import hashlib
import json

import numpy as np
import pytest

torch = pytest.importorskip("torch")

from strokeq.tests.helpers import WORKTREE  # noqa: E402
from strokeq.version import STROKEQ_VERSION  # noqa: E402

SMOKE_GAMES = WORKTREE / "output" / "strokeq" / "games" / "smoke-m1id"
ARCH = {"in_ch": 70, "n_glob": 30, "width": 32, "levels": 4}


def _tq(monkeypatch=None):
    from strokeq import train_q
    if monkeypatch is not None:
        head = train_q.git_state()[0]
        monkeypatch.setattr(train_q, "_git", lambda: (head, False))
    return train_q


def _source_model(folder, seed=123, width=32, pool_scale=1.0):
    """A train_bc-style model folder (model.pt + config.json): W for these tests. The overfit test uses width 8 (a
    fast net for its direct loop, which does not go through the CLI's fixed width-32 architecture) and pool_scale 10:
    pool_mlp's Linear scaled by 10 scales the pooled features by exactly 10 (ReLU), so the value head's least-squares
    weights are 10x smaller and Adam at phase A's 1e-3 reaches them in a test-sized number of steps (the random
    trunk's raw pooled features average about 0.08)."""
    from strokeq.model import StrokeNet, encoder_hash
    folder.mkdir(parents=True, exist_ok=True)
    arch = {**ARCH, "width": width}
    torch.manual_seed(seed)
    net = StrokeNet(**arch)
    with torch.no_grad():
        net.pool_mlp[0].weight.mul_(pool_scale)
        net.pool_mlp[0].bias.mul_(pool_scale)
    torch.save({"version": STROKEQ_VERSION, "arch": arch, "state_dict": net.state_dict(),
                "encoder_hash": encoder_hash()}, folder / "model.pt")
    (folder / "config.json").write_text(json.dumps({"version": STROKEQ_VERSION, "args": {"setting": "B", "flood": 1},
                                                    "arch": arch, "seeds": [50000], "encoder_hash": encoder_hash()}))
    return folder / "model.pt"


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _online(host, model_path, folder, seeds, eps):
    """Online games of the model at model_path (ExploringStudent) on seeds, written like explore.collect_job."""
    from strokeq import gamefile
    from strokeq.explore import ExploringStudent
    from strokeq.model import load_model
    from strokeq.rollout import rollout_game
    folder.mkdir(parents=True, exist_ok=True)
    model = load_model(model_path)
    for seed in seeds:
        student = ExploringStudent(model, seed=seed, eps=eps)
        _, _, dg = rollout_game(host, seed, student, None, cap_s=600.0)
        meta = {"seed": seed, "kind": "online", "round": None, "model": str(model_path),
                "model_sha256": _sha(model_path), "labeller": "none", "beta": 0.0, "mode": "explore",
                "exploration": student.exploration_meta()}
        gamefile.write_dagger_game(folder / f"{seed}.npz", dg, meta)
    return sorted(folder.glob("*.npz"))


def _patched(src, dst, meta=None):
    """A copy of game file src with meta keys replaced."""
    z = dict(np.load(src))
    m = json.loads(z["meta"].tobytes().decode("utf-8"))
    m.update(meta or {})
    z["meta"] = np.frombuffer(json.dumps(m).encode("utf-8"), dtype=np.uint8)
    dst.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(dst, **z)
    return dst


@pytest.fixture(scope="module")
def data(host, tmp_path_factory):
    """W (a random-init source model), X = its online games on 60500 (greedy quarter) and 60501 (eps 0.1) in a
    smoke-x wave, L = copies of the SMOKE teacher games 60500-60501, H = the SMOKE teacher game 60502 (a stand-in
    held-out set, --allow-nonheldout)."""
    src = [SMOKE_GAMES / f"{s}.npz" for s in (60500, 60501, 60502)]
    if not all(p.exists() for p in src):
        pytest.skip(f"the SMOKE teacher games are not here ({SMOKE_GAMES})")
    root = tmp_path_factory.mktemp("q")
    w = _source_model(root / "w")
    x = _online(host, w, root / "smoke-x", (60500, 60501), 0.1)
    labelled = root / "smoke-l"
    for p in src[:2]:
        _patched(p, labelled / p.name)
    held = root / "smoke-h"
    _patched(src[2], held / src[2].name)
    return {"root": root, "w": w, "x": root / "smoke-x", "x_files": x, "l": labelled, "h": held}


def _argv(d, out, mode="q", steps_a=2, steps_b=4, *extra, td="2", heldout=True):
    argv = ["--mode", mode, "--init-from", str(d["w"]), "--labelled", str(d["l"]), "--steps-b", str(steps_b),
            "--batch", "8", "--workers", "0", "--setting", "B", "--flood", "1", "--log-every", "2",
            "--ckpt-every", "2", "--out", str(out), "--device", "cpu", "--allow-smoke"]
    if mode == "q":
        argv += ["--explore", str(d["x"]), "--steps-a", str(steps_a), "--td-weight", td]
    if heldout:
        argv += ["--eval-heldout", str(d["h"]), "--allow-nonheldout"]
    return argv + list(extra)


def _rows(out, kind="train"):
    return [r for r in map(json.loads, (out / "metrics.jsonl").read_text().splitlines()) if r["kind"] == kind]


# --- TD overfit -------------------------------------------------------------------------------------------------

def test_td_overfit_two_games(host, tmp_path):
    """Two greedy online games (eps 0, so every sent move is the argmax and Q(s, a_data) = V(s)) with the n-step
    window covering the whole game: phase-A TD steps fit V to the Monte Carlo discounted return within 1 trip at every
    decision (the games die, so every window ends in done and its target is exactly realised_return)."""
    tq = _tq()
    from strokeq import qnet as Q
    from strokeq.model import load_model
    from strokeq.rl_targets import realised_return
    w = _source_model(tmp_path / "w", seed=7, width=8, pool_scale=10.0)
    files = _online(host, w, tmp_path / "smoke-o", (60502, 60503), 0.0)
    cover = {"seconds": 1e9, "max_decisions": 10 ** 9}
    games = [tq.load_q_game(str(p), nstep=cover) for p in files]
    assert all(g.gf.meta["terminated"] for g in games)
    assert all(g.targets["done"].all() and (g.targets["next_idx"] == -1).all() for g in games)
    samples, mc = [], []
    for g in games:
        G = realised_return(g.gf, "B")
        assert np.allclose(g.targets["ret"], G, atol=1e-9)
        for k in range(len(G)):
            s, why = tq.make_q_sample(g, k, flood=True, pool="X")
            assert s is not None, why
            samples.append(s)
            mc.append(G[k])
    mc = np.asarray(mc)
    assert np.ptp(mc) > 1.0  # the returns differ by more than the tolerance

    torch.manual_seed(0)
    q = Q.QNet(load_model(w)).train()
    target = tq.make_target(q)
    opt = tq.make_optimizer(q, "A")
    scaler = torch.amp.GradScaler("cuda", enabled=False)
    rng = np.random.default_rng(0)
    before = {k: v.clone() for k, v in q.base.state_dict().items()}
    for _ in range(2500):
        pick = rng.choice(len(samples), size=8, replace=False)
        batch = tq.collate_q([samples[j] for j in pick])
        m = tq._train_step(q, target, opt, scaler, batch, torch.device("cpu"), False, "A", tq.weights_for("A"))
        assert np.isfinite(m["td"])
        tq.polyak(target, q)
    for k, v in q.base.state_dict().items():
        assert torch.equal(v, before[k]), k
    with torch.no_grad():
        full = tq.collate_q(samples)
        out = q(full["planes"], full["glob"])
        qa = Q.q_taken(out["v"], out["logits"], full["mask"], full["action"], q.tau)
    assert torch.allclose(qa, out["v"], atol=1e-5)  # greedy: Q(s, a_data) = V(s)
    err = np.abs(out["v"].numpy() - mc)
    assert err.max() <= 1.0, (err.max(), err.mean())


# --- refusals ---------------------------------------------------------------------------------------------------

def test_train_q_refusals(data, tmp_path, monkeypatch, capsys):
    tq = _tq(monkeypatch)
    d = data

    def refused(argv, match):
        with pytest.raises(SystemExit) as e:
            tq.main(argv)
        assert match in str(e.value.code), (match, e.value.code)

    out = tmp_path / "o"
    # --td-weight: required with --mode q, 1 <= W <= 10
    argv = _argv(d, out)
    i = argv.index("--td-weight")
    refused(argv[:i] + argv[i + 2:], "--td-weight")
    for bad in ("0.5", "10.5"):
        refused(_argv(d, out, td=bad), "--td-weight")
    # --steps-a, --explore and --td-weight only with --mode q; --explore required with it
    refused(_argv(d, out, "bc") + ["--td-weight", "2"], "--mode q")
    refused(_argv(d, out, "bc") + ["--explore", str(d["x"])], "--mode q")
    refused(_argv(d, out, "bc") + ["--steps-a", "3"], "--mode q")
    argv = _argv(d, out)
    i = argv.index("--explore")
    refused(argv[:i] + argv[i + 2:], "--explore")
    # --no-explore: only with --mode q, and never together with --explore
    refused(_argv(d, out, "bc") + ["--no-explore"], "--mode q")
    refused(_argv(d, out) + ["--no-explore"], "exclude")
    # --setting B only
    with pytest.raises(SystemExit):
        tq.main([a if a != "B" else "A" for a in _argv(d, out)])
    # SMOKE files without --allow-smoke; DEV, FINAL and HELDOUT seeds as training files
    refused([a for a in _argv(d, out) if a != "--allow-smoke"], "SMOKE")
    src = next(d["l"].glob("*.npz"))
    for seed, name in ((60100, "DEV"), (61100, "FINAL"), (59950, "HELDOUT")):
        bad = _patched(src, tmp_path / f"seed{seed}" / "w9" / f"{seed}.npz", {"seed": seed})
        refused(_argv(d, out) + ["--labelled", str(bad.parent)], name)
    # dagger-* and pilot-panel-* waves anywhere; kind online in --labelled; kind other than online in --explore
    for wave in ("dagger-r1", "pilot-panel-P"):
        bad = _patched(src, tmp_path / wave / wave / "50001.npz", {"seed": 50001})
        refused(_argv(d, out) + ["--labelled", str(bad.parent)], wave)
        xbad = _patched(d["x_files"][1], tmp_path / f"x-{wave}" / wave / "50002.npz", {"seed": 50002})
        argv = _argv(d, out)
        argv[argv.index("--explore") + 1] = str(xbad.parent)
        refused(argv, wave)
    refused(_argv(d, out) + ["--labelled", str(d["x"])], "online")
    argv = _argv(d, out)
    argv[argv.index("--explore") + 1] = str(d["l"])
    refused(argv, "online")
    # --eval-heldout outside HELDOUT without --allow-nonheldout
    refused([a for a in _argv(d, out) if a != "--allow-nonheldout"], "HELDOUT")
    assert not out.exists()  # nothing written by any refusal
    # the command line: exit 2 (EXIT_REFUSED)
    monkeypatch.setattr("sys.argv", ["train_q"] + [a for a in _argv(d, out) if a != "--allow-smoke"])
    assert tq._cli() == tq.EXIT_REFUSED == 2
    assert "SMOKE" in capsys.readouterr().err


def test_train_q_refuses_other_init(data, tmp_path, monkeypatch):
    """With --explore, an --init-from whose sha256 is not the explore games' collecting model's: exit 2."""
    tq = _tq(monkeypatch)
    other = _source_model(tmp_path / "other", seed=99)
    argv = _argv(data, tmp_path / "o")
    argv[argv.index("--init-from") + 1] = str(other)
    with pytest.raises(SystemExit, match="sha256"):
        tq.main(argv)
    monkeypatch.setattr("sys.argv", ["train_q"] + argv)
    assert tq._cli() == 2
    assert not (tmp_path / "o").exists()


# --- smoke runs -------------------------------------------------------------------------------------------------

def test_train_q_smoke_cpu(data, tmp_path, monkeypatch):
    """30 steps per mode on CPU: finite losses, the monitors logged, the export written and loadable."""
    tq = _tq(monkeypatch)
    from strokeq import play, qnet
    from strokeq.model import load_model
    for mode, a, b in (("q", 10, 20), ("bc", 0, 30)):
        out = tmp_path / mode
        assert tq.main(_argv(data, out, mode, a, b, "--log-every", "10", "--ckpt-every", "10",
                             "--monitor-every", "10")) == 0
        rows = _rows(out)
        assert [r["step"] for r in rows] == [10, 20, 30]
        for r in rows:
            for k in ("loss", "bc", "hazard", "td_loss_window_mean", "grad_norm"):
                assert r[k] is None or np.isfinite(r[k]), (mode, k, r[k])
            assert r["nonfinite_steps"] == 0
        cfg = json.loads((out / "config.json").read_text())
        assert cfg["arch"] == "strokeq-q1" and cfg["version"] == STROKEQ_VERSION
        assert cfg["args"]["setting"] == "B" and cfg["args"]["flood"] == 1 and cfg["args"]["mode"] == mode
        assert cfg["rl_targets_version"] == "rl1"
        assert play.model_settings(out / "model.pt") == {"flood": True, "setting": "B"}
        load_model(out / "model.pt")
        q = qnet.load_q(out)
        assert float(q.tau) == 1.0
        pc = [r for r in rows if r.get("policy_change") is not None]
        assert [r["step"] for r in pc] == [10, 20, 30] and all(0.0 <= r["policy_change"] <= 1.0 for r in pc)
        if mode == "q":
            assert [r["phase"] for r in rows] == ["A", "B", "B"]
            assert all(np.isfinite(r["td_loss_window_mean"]) for r in rows)
            for r in rows:
                for k in ("q_data_mean", "target_mean", "v_mean", "action_gap"):
                    assert np.isfinite(r[k]), (k, r)
            rho = [r for r in rows if r.get("rho") is not None]
            assert [r["step"] for r in rho] == [20, 30]  # phase-B steps 10 and 20
            assert all(r["rho"] > 0 and r["rho_raw"] > 0 for r in rho)
            assert rows[0]["lambda_bc"] is None and rows[0]["lambda_td"] == 1.0
            assert rows[1]["lambda_bc"] == pytest.approx(1.0 - 0.7 * 9 / 19) == rows[1]["lambda_e"]
            assert rows[-1]["lambda_bc"] == pytest.approx(0.3) and rows[-1]["lambda_c"] == 0.1
            assert rows[0]["lr"] == 1e-3 and rows[-1]["lr"] == 1e-4 and rows[-1]["lambda_td"] == 2.0
            ck = torch.load(out / "ckpt.pt", weights_only=True)
            assert "target" in ck and ck["step"] == 30
        else:
            assert all(r["phase"] == "C" and r["lr"] == 1e-4 and r["lambda_bc"] == 1.0 for r in rows)
            assert all(r.get("rho") is None for r in rows)


def test_phase_a_freezes_policy(data, tmp_path, monkeypatch):
    """Phase A trains the value head only: after it every StrokeNet weight is the init model's (so argmax logits is
    unchanged), while V and the Polyak target's value head moved."""
    tq = _tq(monkeypatch)
    from strokeq import qnet
    out = tmp_path / "a"
    assert tq.main(_argv(data, out, "q", 12, 0, "--log-every", "4")) == 0
    init = torch.load(data["w"], weights_only=True)["state_dict"]
    got = torch.load(out / "model.pt", weights_only=True)["state_dict"]
    assert set(got) == set(init)
    for k in init:
        assert torch.equal(got[k], init[k]), k
    ck = torch.load(out / "ckpt.pt", weights_only=True)
    q = qnet.load_q(out)
    tv = {k[len("value_head."):]: v for k, v in ck["target"].items() if k.startswith("value_head.")}
    # the target net starts as a copy of the online net and lags it (Polyak), so a difference means V moved
    assert not torch.equal(tv["weight"], q.value_head.weight) and not torch.equal(tv["bias"], q.value_head.bias)
    assert len(_rows(out)) == 3 and all(r["phase"] == "A" for r in _rows(out))
    for k in init:
        assert torch.equal(ck["target"]["base." + k], init[k]), k


# --- resume, window means, non-finite -------------------------------------------------------------------------

def test_train_q_resume_refuses_version_change(data, tmp_path, monkeypatch):
    tq = _tq(monkeypatch)
    out = tmp_path / "r"
    argv = _argv(data, out, "q", 2, 2, heldout=False)
    assert tq.main(argv) == 0
    with pytest.raises(SystemExit, match="already holds a run"):
        tq.main(argv)
    head = tq.git_state()[0]
    for patch, match in ((("RL_TARGETS_VERSION", "rl2"), "RL_TARGETS_VERSION"),
                         (("STROKEQ_VERSION", "sq1-v9"), "STROKEQ_VERSION"),
                         (("_git", lambda: ("0" * 40, False)), "git HEAD"),
                         (("_git", lambda: (head, True)), "uncommitted"),
                         (("encoder_hash", lambda: "f" * 64), "encoder_hash")):
        with monkeypatch.context() as m:
            m.setattr(tq, *patch)
            with pytest.raises(SystemExit, match=match):
                tq.main(argv + ["--resume"])
    assert json.loads((out / "config.json").read_text())["resumes"] == []
    # the same code resumes (nothing left to train; the export is rewritten)
    assert tq.main(argv + ["--resume", "--workers", "0"]) == 0
    (resume,) = json.loads((out / "config.json").read_text())["resumes"]
    assert resume["step"] == 4
    # a resume may not change a run setting
    with pytest.raises(SystemExit, match="other settings"):
        tq.main(_argv(data, out, "q", 2, 6, heldout=False) + ["--resume"])
    # a resume that finds no ckpt.pt starts again from the init weights (train.ps1 adds --resume on config.json)
    (out / "ckpt.pt").unlink()
    (out / "metrics.jsonl").unlink()
    assert tq.main(argv + ["--resume"]) == 0
    assert [r["step"] for r in _rows(out)] == [2, 4]


def test_td_loss_window_mean(data, tmp_path, monkeypatch):
    """Each train row's td_loss_window_mean is the mean of the per-step TD losses of every step of its window (not
    the last batch's): here windows of 5 steps (the pilot logs every 200)."""
    tq = _tq(monkeypatch)
    real, seen = tq._train_step, []

    def spy(*args, **kwargs):
        m = real(*args, **kwargs)
        seen.append(m["td"])
        return m

    monkeypatch.setattr(tq, "_train_step", spy)
    out = tmp_path / "w"
    assert tq.main(_argv(data, out, "q", 5, 10, "--log-every", "5", "--ckpt-every", "100", heldout=False)) == 0
    rows = _rows(out)
    assert [r["step"] for r in rows] == [5, 10, 15] and len(seen) == 15
    for j, r in enumerate(rows):
        window = seen[5 * j:5 * j + 5]
        assert r["td_loss_window_mean"] == pytest.approx(float(np.mean(window)), rel=1e-12, abs=0)
        assert r["td_steps"] == 5
    assert len(set(seen)) > 3  # the per-step losses differ, so a single-batch snapshot would not match


def test_train_q_nonfinite_exit_5(data, tmp_path, monkeypatch, capsys):
    """K log windows in a row with no finite step: exit 5 (train_bc's EXIT_NONFINITE), an abort row, no model.pt."""
    tq = _tq(monkeypatch)
    nan = float("nan")
    calls = []

    def bad_step(*_args, **_kwargs):
        calls.append(1)
        return {k: nan for k in ("loss", "td", "bc", "margin", "cql", "hazard", "grad_norm", "q_data", "target",
                                 "v", "action_gap")} | {"td_n": 1, "bc_weight_sum": 1.0}

    monkeypatch.setattr(tq, "_train_step", bad_step)
    out = tmp_path / "n"
    argv = _argv(data, out, "bc", 0, 8, "--log-every", "1", "--ckpt-every", "1", heldout=False)
    assert tq.main(argv) == tq.EXIT_NONFINITE == 5
    assert len(calls) == 3
    assert not (out / "model.pt").exists()
    rows = [json.loads(x) for x in (out / "metrics.jsonl").read_text().splitlines()]
    assert rows[-1]["kind"] == "abort" and rows[-1]["step"] == 3
    monkeypatch.setattr("sys.argv", ["train_q"] + argv + ["--resume"])
    calls.clear()
    assert tq._cli() == 5


def test_train_q_no_explore_smoke_cpu(data, tmp_path, monkeypatch):
    """P-nox (--mode q --no-explore): 30 steps on L only; TD and rho logged and finite, no X in the config."""
    tq = _tq(monkeypatch)
    out = tmp_path / "nox"
    argv = _argv(data, out, "q", 10, 20, "--log-every", "10", "--ckpt-every", "10", "--monitor-every", "10")
    i = argv.index("--explore")
    argv = argv[:i] + argv[i + 2:] + ["--no-explore"]
    assert tq.main(argv) == 0
    rows = _rows(out)
    assert [r["step"] for r in rows] == [10, 20, 30] and [r["phase"] for r in rows] == ["A", "B", "B"]
    assert all(np.isfinite(r["td_loss_window_mean"]) and r["nonfinite_steps"] == 0 for r in rows)
    assert all(r["explored_X"] == 0 for r in rows if "explored_X" in r)
    rho = [r for r in rows if r.get("rho") is not None]
    assert [r["step"] for r in rho] == [20, 30] and all(r["rho"] > 0 for r in rho)
    cfg = json.loads((out / "config.json").read_text())
    assert cfg["explore_seeds"] == [] and cfg["decisions"]["X"] == 0 and cfg["args"]["no_explore"] is True
