"""StrokeNet: output shapes, the logit layout matches actions.encode, set-valued BC loss, the hazard loss weights
footprint cells by the censor mask, and the parameter budget."""
import math

import pytest

torch = pytest.importorskip("torch")

from strokeq.actions import MAXLEN, N_ACTIONS, Action, encode  # noqa: E402
from strokeq.encode import CHANNELS, GLOBALS_IN  # noqa: E402
from strokeq.frames import H, W  # noqa: E402
from strokeq.model import (HAZARD_WEIGHT, StrokeNet, bc_loss, encoder_hash, hazard_loss, load_model,  # noqa: E402
                           pad_sets, total_loss)
from strokeq.version import STROKEQ_VERSION  # noqa: E402


def _net() -> StrokeNet:
    torch.manual_seed(0)
    return StrokeNet(len(CHANNELS), len(GLOBALS_IN)).eval()


def _inputs(batch=1):
    torch.manual_seed(1)
    return torch.randn(batch, len(CHANNELS), H, W), torch.randn(batch, len(GLOBALS_IN))


def test_logit_layout():
    net = _net()
    y, x, d, length = 2, 3, 4, 5

    def spike(_module, _inputs, out):
        # The draw head's channels are d * MAXLEN + (length - 1); viewed as [B, H, W, 8, MAXLEN] this is
        # [0, y, x, d, length - 1].
        out = out.clone()
        out[0, d * MAXLEN + length - 1, y, x] = 1e4
        return out

    handle = net.draw_head.register_forward_hook(spike)
    with torch.no_grad():
        out = net(*_inputs(2))
    handle.remove()
    assert out["logits"].shape == (2, N_ACTIONS)
    assert out["hazard_map"].shape == (2, 3, H, W)
    assert out["gameover"].shape == out["trips60"].shape == (2,)
    assert int(out["logits"][0].argmax()) == encode(Action("draw", x, y, d, length))
    assert int(out["logits"][1].argmax()) != encode(Action("draw", x, y, d, length))


def test_bc_loss_set_valued():
    # Two equivalent targets with equal mass, against one target holding their combined probability (the other
    # action masked out, so the partition function is the same).
    logits = torch.tensor([[0.0, 0.0, 1.0, 2.0], [math.log(2.0), 5.0, 1.0, 2.0]])
    mask = torch.tensor([[True, True, True, True], [True, False, True, True]])
    sets = pad_sets([[0, 1], [0]])
    assert sets.tolist() == [[0, 1], [0, -1]]
    per = bc_loss(logits, mask, sets, reduction="none")
    expected = -math.log(2.0 / (2.0 + math.e + math.e ** 2))
    assert per[0].item() == pytest.approx(expected, rel=1e-6)
    assert per[1].item() == pytest.approx(expected, rel=1e-6)
    assert bc_loss(logits, mask, sets).item() == pytest.approx(expected, rel=1e-6)


def test_hazard_loss_footprint_and_censor():
    out = {"hazard_map": torch.zeros(1, 3, H, W), "gameover": torch.zeros(1), "trips60": torch.zeros(1)}
    target = torch.zeros(1, 3, H, W)
    weight = torch.zeros(1, 3, H, W)
    target[0, 0, 0, 0:2] = 1.0
    weight[0, 0, 0, 0:2] = 0.5  # one observed shop with a two-cell footprint
    weight[0, 1, 5, 5] = 0.0  # a censored shop contributes nothing
    tgt = {"hazard": target, "hazard_w": weight, "gameover": torch.ones(1), "gameover_mask": torch.zeros(1),
           "trips60": torch.full((1,), 50.0), "trips60_mask": torch.zeros(1)}
    # Logit 0 gives BCE log 2 per cell; the footprint mean over one observed (shop, horizon) is log 2. Masked
    # game-over and trips terms add nothing.
    assert hazard_loss(out, tgt).item() == pytest.approx(math.log(2.0), rel=1e-6)
    tgt["gameover_mask"] = torch.ones(1)
    assert hazard_loss(out, tgt).item() == pytest.approx(2 * math.log(2.0), rel=1e-6)

    logits = torch.zeros(1, N_ACTIONS)
    mask = torch.zeros(1, N_ACTIONS, dtype=torch.bool)
    mask[0, :4] = True
    out["logits"] = logits
    total, parts = total_loss(out, mask, pad_sets([[0]]), tgt)
    assert parts["bc"].item() == pytest.approx(math.log(4.0), rel=1e-6)
    assert total.item() == pytest.approx(parts["bc"].item() + HAZARD_WEIGHT * parts["hazard"].item(), rel=1e-6)
    assert HAZARD_WEIGHT == 0.25


def test_param_count():
    n = sum(p.numel() for p in _net().parameters())
    assert 1_000_000 <= n <= 2_500_000


def test_bc_loss_weighted():
    """Per-sample bc_weight (pre-Task-13 hardening item 1): the weighted mean over the weighted samples; weight-0
    samples add nothing, not even NaN from an empty or illegal target set; an all-zero batch gives 0 and zero
    gradients."""
    logits = torch.tensor([[0.0, 0.0, 1.0, 2.0], [math.log(2.0), 5.0, 1.0, 2.0], [1.0, 2.0, 3.0, 4.0]],
                          requires_grad=True)
    mask = torch.tensor([[True, True, True, True], [True, False, True, True], [True, True, False, False]])
    sets = pad_sets([[0, 1], [0], [3]])  # the third target is illegal: a 1e9 loss if it counted
    per = bc_loss(logits, mask, sets, reduction="none")
    assert per[2].item() > 1e8
    assert math.isinf(bc_loss(logits, mask, pad_sets([[0], [0], []]), reduction="none")[2].item())  # empty set
    weighted = bc_loss(logits, mask, sets, weight=torch.tensor([1.0, 1.0, 0.0]))
    assert weighted.item() == pytest.approx(per[:2].mean().item(), rel=1e-6)
    weighted.backward()
    assert torch.isfinite(logits.grad).all() and torch.equal(logits.grad[2], torch.zeros(4))
    assert bc_loss(logits, mask, sets, weight=torch.tensor([2.0, 0.0, 0.0])).item() == pytest.approx(per[0].item())
    logits.grad = None
    zero = bc_loss(logits, mask, pad_sets([[], [], [3]]), weight=torch.zeros(3))
    assert zero.item() == 0.0
    zero.backward()
    assert torch.equal(logits.grad, torch.zeros_like(logits))
    assert torch.equal(bc_loss(logits, mask, sets, weight=torch.zeros(3), reduction="none"), per)



def test_encoder_hash_and_load_model(tmp_path, monkeypatch, capsys):
    """encoder_hash covers CHANNELS, GLOBALS_IN and encode.py with line endings normalised; load_model refuses a
    model.pt with another hash, and one without a hash (legacy) unless allow_legacy, which warns."""
    from strokeq import model as model_mod
    h = encoder_hash()
    assert len(h) == 64 and h == encoder_hash()
    src = model_mod.ENCODE_PY.read_bytes().replace(b"\r\n", b"\n")
    for variant, same in ((src.replace(b"\n", b"\r\n"), True), (src + b"# x\n", False)):
        alt = tmp_path / "encode.py"
        alt.write_bytes(variant)
        monkeypatch.setattr(model_mod, "ENCODE_PY", alt)
        model_mod.encoder_hash.cache_clear()
        assert (model_mod.encoder_hash() == h) == same
    monkeypatch.undo()
    model_mod.encoder_hash.cache_clear()
    assert encoder_hash() == h

    net = StrokeNet(len(CHANNELS), len(GLOBALS_IN), width=8)
    base = {"version": STROKEQ_VERSION, "arch": {"in_ch": len(CHANNELS), "n_glob": len(GLOBALS_IN), "width": 8},
            "state_dict": net.state_dict()}
    torch.save({**base, "encoder_hash": h}, tmp_path / "ok.pt")
    torch.save(base, tmp_path / "legacy.pt")
    torch.save({**base, "encoder_hash": "0" * 64}, tmp_path / "other.pt")
    assert not load_model(tmp_path / "ok.pt").training
    with pytest.raises(ValueError, match="legacy"):
        load_model(tmp_path / "legacy.pt")
    load_model(tmp_path / "legacy.pt", allow_legacy=True)
    assert "warning" in capsys.readouterr().err
    for allow in (False, True):
        with pytest.raises(ValueError, match="encoder_hash"):
            load_model(tmp_path / "other.pt", allow_legacy=allow)
