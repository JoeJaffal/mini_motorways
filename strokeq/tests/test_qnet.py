"""The pilot's max-dueling Q wrapper (strokeq.qnet, Plan 2 Task 14): argmax Q equals the masked argmax of the logits,
the export is a plain StrokeNet that load_model and play.model_settings accept, and the step-0 export plays exactly
like W.

strokeq.qnet is imported inside each test, so a missing module fails every test without starting a host. Frames come
from the SMOKE 60500-60503 teacher games in output/strokeq/games/smoke-m1id (Plan 2 departure: the plan names 1,000
HELDOUT frames; this session plays and reads no HELDOUT game); W is output/strokeq/models/p2-c2. Both skip when
absent. Every write goes under tmp_path."""
import hashlib
import json

import numpy as np
import pytest

torch = pytest.importorskip("torch")

from strokeq.tests.helpers import WORKTREE  # noqa: E402

W = WORKTREE / "output" / "strokeq" / "models" / "p2-c2" / "model.pt"
SMOKE_GAMES = WORKTREE / "output" / "strokeq" / "games" / "smoke-m1id"
SMOKE_SEEDS = (60500, 60501, 60502, 60503)


def _qnet():
    from strokeq import qnet
    return qnet


def _w():
    if not W.exists():
        pytest.skip(f"W (p2-c2) is not here ({W})")
    from strokeq.model import load_model
    return load_model(W)


def _smoke_files():
    files = [SMOKE_GAMES / f"{s}.npz" for s in SMOKE_SEEDS]
    if not all(f.exists() for f in files):
        pytest.skip(f"the SMOKE teacher games are not here ({SMOKE_GAMES})")
    return files


def _frames(files, n, seed=0):
    """n (planes, glob, mask) of decisions drawn without replacement (rng seed) from the files' setting-B decisions,
    with the PrevAction rebuilt along each game (train_bc's _Game)."""
    from strokeq.encode import encode
    from strokeq.mask import legal_mask
    from strokeq.train_bc import _load_game
    games = [_load_game(str(f), "B") for f in files]
    pairs = [(g, k) for g, game in enumerate(games) for k in range(len(game.gf.decisions["B"]))]
    pick = np.random.default_rng(seed).choice(len(pairs), size=n, replace=False)
    out = []
    for j in sorted(pick):
        g, k = pairs[j]
        game = games[g]
        frame = game.gf.frame(int(game.gf.decisions["B"][k, 0]))
        planes, glob = encode(frame, game.prevs[k], True)
        out.append((planes, glob, legal_mask(frame, "B")))
    return out


def test_argmax_q_equals_argmax_logits():
    qnet = _qnet()
    base = _w()
    frames = _frames(_smoke_files(), 1000)
    q = qnet.QNet(base).eval()
    torch.manual_seed(0)
    with torch.no_grad():  # a value head far from 0, so V's shift is large next to the logit gaps
        q.value_head.weight.normal_(0.0, 1.0)
        q.value_head.bias.fill_(150.0)
    assert float(q.tau) == 1.0
    hits = 0
    for start in range(0, len(frames), 50):
        part = frames[start:start + 50]
        planes = torch.from_numpy(np.stack([p for p, _, _ in part]))
        glob = torch.from_numpy(np.stack([g for _, g, _ in part]))
        mask = torch.from_numpy(np.stack([m for _, _, m in part]))
        with torch.no_grad():
            values, out = qnet.q_values(q, planes, glob, mask)
        logits = out["logits"].float()
        want = logits.masked_fill(~mask, float("-inf")).argmax(1)
        got = values.argmax(1)
        hits += int((got == want).sum())
        assert torch.all(torch.isinf(values[~mask])) and torch.all(values[~mask] < 0)
        # max over legal moves of Q is V (the max-dueling head)
        assert torch.allclose(values.max(1).values, out["v"].double(), atol=1e-9, rtol=0)
    assert hits == len(frames) == 1000


def test_export_loads_with_load_model(tmp_path):
    qnet = _qnet()
    from strokeq import play
    from strokeq.model import StrokeNet, encoder_hash, load_model
    from strokeq.version import STROKEQ_VERSION
    arch = {"in_ch": 70, "n_glob": 30, "width": 32, "levels": 4}
    torch.manual_seed(1)
    q = qnet.QNet(StrokeNet(**arch))
    with torch.no_grad():
        q.value_head.bias.fill_(3.5)
    out = tmp_path / "exp"
    config = {"args": {"setting": "B", "flood": 1, "mode": "q"}, "seeds": [50000]}
    qnet.export(q, out, config)
    assert {p.name for p in out.iterdir()} >= {"model.pt", "q_extra.pt", "config.json"}

    saved = torch.load(out / "model.pt", weights_only=True)
    assert saved["version"] == STROKEQ_VERSION and saved["encoder_hash"] == encoder_hash()
    assert dict(saved["arch"]) == arch
    assert set(saved["state_dict"]) == set(StrokeNet(**arch).state_dict())  # plain StrokeNet keys only
    base = load_model(out / "model.pt")
    for k, v in q.base.state_dict().items():
        assert torch.equal(base.state_dict()[k], v), k

    cfg = json.loads((out / "config.json").read_text())
    assert cfg["arch"] == "strokeq-q1" and cfg["version"] == STROKEQ_VERSION and cfg["encoder_hash"] == encoder_hash()
    assert cfg["args"]["setting"] == "B" and cfg["args"]["flood"] == 1 and cfg["seeds"] == [50000]
    assert play.model_settings(out / "model.pt") == {"flood": True, "setting": "B"}

    back = qnet.load_q(out)
    assert float(back.tau) == 1.0
    assert torch.equal(back.value_head.bias, q.value_head.bias)
    assert torch.equal(back.value_head.weight, q.value_head.weight)
    x, g = torch.randn(3, 70, 30, 50), torch.randn(3, 30)
    with torch.no_grad():
        a, b = q.eval()(x, g), back(x, g)
    assert torch.allclose(a["v"], b["v"]) and torch.allclose(a["logits"], b["logits"])

    # two QNets never share the hooked features: each net's V comes from its own trunk
    other = qnet.QNet(StrokeNet(**arch))
    other.load_state_dict(q.state_dict())
    with torch.no_grad():
        other.value_head.bias.fill_(-7.0)
        va, vo = q(x, g)["v"], other(x, g)["v"]
    assert torch.allclose(va - vo, torch.full_like(va, 10.5), atol=1e-4)

    with pytest.raises(ValueError, match="setting"):
        qnet.export(q, tmp_path / "bad", {"args": {"setting": "A", "flood": 1}})


def _replay_shas(run_dir):
    return {int(p.stem): hashlib.sha256(p.read_bytes()).hexdigest() for p in (run_dir / "replays").glob("*.json")}


def _trips(run_dir):
    rows = [json.loads(x) for x in (run_dir / "games.jsonl").read_text().splitlines() if x.strip()]
    return {r["seed"]: r["trips"] for r in rows if r["status"] == "ok"}


def test_step0_export_plays_like_w(tmp_path):
    qnet = _qnet()
    from strokeq.tests.conftest import skip_without_host_dll
    skip_without_host_dll()
    from strokeq import play
    base = _w()
    w_config = json.loads(W.with_name("config.json").read_text(encoding="utf-8"))
    out = tmp_path / "step0"
    qnet.export(qnet.QNet(base), out, {"args": w_config["args"], "seeds": w_config.get("seeds")})
    runs = tmp_path / "runs"
    common = ["--seeds", "60500-60503", "--workers", "2", "--cap-s", "300", "--out", str(runs)]
    assert play.main(["--model", str(W), "--run", "w", *common]) == 0
    assert play.main(["--model", str(out / "model.pt"), "--run", "q0", *common]) == 0
    assert _trips(runs / "w") == _trips(runs / "q0") and len(_trips(runs / "w")) == 4
    assert _replay_shas(runs / "w") == _replay_shas(runs / "q0") and len(_replay_shas(runs / "w")) == 4
