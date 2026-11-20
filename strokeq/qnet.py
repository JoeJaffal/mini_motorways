"""The pilot's max-dueling Q head on a StrokeNet (Plan 2 Task 14; the pilot design R49).

    Q(s, a) = V(s) + tau * (logits(s, a) - max over legal a' of logits(s, a'))

V = value_head(pooled), a Linear(128 -> 1) on the 128-d pooled features of the trunk, captured by a forward hook
on base.pool_mlp (model.py is not edited); tau is a fixed buffer, 1.0. So max over legal moves of Q is V (the
bootstrap max-of-noise bias cannot enter the values), argmax Q is the masked argmax of the logits, and a Q gap of
m trips is m logits.

export writes a folder the existing tools read: model.pt in train_bc's format (version, arch, state_dict,
encoder_hash; a plain StrokeNet, so model.load_model, play and explore load it as it is), q_extra.pt (the value
head's state_dict, tau, arch "strokeq-q1", version) and config.json (the trainer's config with version,
encoder_hash and arch "strokeq-q1"; the StrokeNet arch dict goes under net_arch; args must hold setting "B" and
flood, which play.model_settings reads). load_q rebuilds the QNet from such a folder.
"""
from __future__ import annotations

import os
from pathlib import Path

import torch
from torch import nn

from strokeq.model import StrokeNet, encoder_hash, load_model
from strokeq.runlog import write_json
from strokeq.version import STROKEQ_VERSION

ARCH = "strokeq-q1"
TAU = 1.0
POOLED = 128


def net_arch(base: StrokeNet) -> dict:
    """The StrokeNet constructor arguments of base (train_bc's arch dict)."""
    first = base.down[0].a.conv
    return {"in_ch": int(first.in_channels), "n_glob": int(base.glob_mlp[0].in_features),
            "width": int(first.out_channels), "levels": len(base.down)}


class QNet(nn.Module):
    """base (a StrokeNet) plus value_head and the fixed tau. forward returns base's outputs plus "pooled" (the
    captured features) and "v" [B] (float32)."""

    def __init__(self, base: StrokeNet, tau: float = TAU):
        super().__init__()
        self.base = base
        self.value_head = nn.Linear(POOLED, 1)
        self.register_buffer("tau", torch.tensor(float(tau)))
        self._pooled = None
        # A bound method: a QNet built around another StrokeNet (the target net) captures its own trunk only.
        self._hook = base.pool_mlp.register_forward_hook(self._capture)

    def _capture(self, _module, _inputs, output) -> None:
        self._pooled = output

    def features(self, planes: torch.Tensor, glob: torch.Tensor) -> dict:
        """base's outputs plus "pooled", without the value head."""
        self._pooled = None
        out = dict(self.base(planes, glob))
        out["pooled"], self._pooled = self._pooled, None
        return out

    def value(self, pooled: torch.Tensor) -> torch.Tensor:
        """V [B] in float32 from pooled features."""
        return self.value_head(pooled.float()).squeeze(1)

    def forward(self, planes: torch.Tensor, glob: torch.Tensor) -> dict:
        out = self.features(planes, glob)
        out["v"] = self.value(out["pooled"])
        return out


def max_legal(logits: torch.Tensor, mask: torch.Tensor) -> torch.Tensor:
    """max over the legal moves of each row of logits (float32)."""
    return logits.float().masked_fill(~mask, float("-inf")).max(dim=1).values


def q_taken(v: torch.Tensor, logits: torch.Tensor, mask: torch.Tensor, actions: torch.Tensor,
            tau) -> torch.Tensor:
    """Q(s, a) [B] in float32 for one action per row (actions [B] int64, each legal)."""
    picked = logits.float().gather(1, actions.clamp(min=0)[:, None]).squeeze(1)
    return v.float() + float(tau) * (picked - max_legal(logits, mask))


def q_values(qnet: QNet, planes: torch.Tensor, glob: torch.Tensor, mask: torch.Tensor):
    """(q, out): q [B, N] float64 = V + tau * (logits - max legal logit), -inf at illegal moves; out is the forward
    output (logits, v, ...). float64 keeps argmax q equal to the masked argmax of the logits even where V is large
    next to a logit gap."""
    out = qnet(planes, glob)
    logits = out["logits"].double()
    best = logits.masked_fill(~mask, float("-inf")).max(dim=1, keepdim=True).values
    q = out["v"].double()[:, None] + float(qnet.tau) * (logits - best)
    return q.masked_fill(~mask, float("-inf")), out


def _save(obj, path: Path) -> None:
    tmp = path.with_name(path.name + ".tmp")
    torch.save(obj, tmp)
    os.replace(tmp, path)


def export(qnet: QNet, out_dir, config: dict) -> None:
    """Write model.pt (a plain StrokeNet in train_bc's format), q_extra.pt and config.json to out_dir (module doc).
    ValueError unless config["args"] has setting "B" and a flood value."""
    args = dict(config.get("args") or {})
    if args.get("setting") != "B" or "flood" not in args:
        raise ValueError(f"qnet.export: config args must hold setting 'B' and flood (got setting "
                         f"{args.get('setting')!r}, flood {args.get('flood')!r})")
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    arch, enc = net_arch(qnet.base), encoder_hash()
    state = {k: v.detach().cpu() for k, v in qnet.base.state_dict().items()}
    _save({"version": STROKEQ_VERSION, "arch": arch, "state_dict": state, "encoder_hash": enc}, out / "model.pt")
    _save({"version": STROKEQ_VERSION, "arch": ARCH, "tau": float(qnet.tau),
           "value_head": {k: v.detach().cpu() for k, v in qnet.value_head.state_dict().items()}},
          out / "q_extra.pt")
    write_json(out / "config.json", {**config, "version": STROKEQ_VERSION, "encoder_hash": enc, "arch": ARCH,
                                     "net_arch": arch})


def load_q(out_dir, device="cpu", allow_legacy: bool = False) -> QNet:
    """The QNet of an export folder, in eval mode (model.load_model's version and encoder checks on model.pt)."""
    out = Path(out_dir)
    base = load_model(out / "model.pt", device=device, allow_legacy=allow_legacy)
    extra = torch.load(out / "q_extra.pt", map_location=device, weights_only=True)
    if extra.get("arch") != ARCH:
        raise ValueError(f"{out / 'q_extra.pt'}: arch {extra.get('arch')!r} is not {ARCH!r}")
    q = QNet(base, tau=float(extra["tau"])).to(device)
    q.value_head.load_state_dict(extra["value_head"])
    return q.eval()
