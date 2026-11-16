"""StrokeNet: a U-Net over the encoder's planes with FiLM from the globals, its heads, and the training losses.

The trunk has `levels` resolutions, 30x50 -> 15x25 -> 8x13 -> 4x7 at the default 4 (stride-2 3x3 convolutions
with padding 1 give ceil(n / 2)), with width * 2**l channels at level l. Every level, down and up, is two
conv-GroupNorm-FiLM-ReLU layers; FiLM scales and shifts each channel from an MLP embedding of the globals. The
decoder upsamples to the skip's exact size and concatenates it.

Heads, all at full resolution except the pooled ones:

    draw_head     1x1 conv to 8 * MAXLEN channels, channel d * MAXLEN + (L - 1), viewed as [B, H, W, 8, MAXLEN] and
                  flattened, so position ((y * W + x) * 8 + d) * MAXLEN + (L - 1) is actions.encode's draw index
    point_head    1x1 conv to 3 channels (light, roundabout, remove), each flattened as y * W + x
    global_head   the 6 GLOBALS logits (upgrade 0/1, waits) from pooled trunk features and the globals embedding
    hazard_head   1x1 conv to len(HORIZONS) logits per cell (labels.hazard_maps)
    gameover, trips60  from the same pooled vector; trips60 predicts trips in the next 60 s / TRIPS_SCALE
"""
from __future__ import annotations

import functools
import hashlib
import json
import sys
from pathlib import Path

import torch
import torch.nn.functional as F
from torch import nn

from strokeq.actions import GLOBALS, MAXLEN, N_ACTIONS, N_DRAW
from strokeq.frames import H, W
from strokeq.labels import HORIZONS
from strokeq.version import LEGACY_MODEL_VERSIONS, STROKEQ_VERSION

HAZARD_WEIGHT = 0.25  # total = bc + HAZARD_WEIGHT * hazard
TRIPS_SCALE = 50.0  # the encoder's trips_60s scale
ILLEGAL_LOGIT = -1e9
GLOB_EMBED = 64
ENCODE_PY = Path(__file__).with_name("encode.py")


def _groups(ch: int) -> int:
    return min(8, ch)


class _FiLMConv(nn.Module):
    """conv 3x3 -> GroupNorm -> FiLM(globals) -> ReLU."""

    def __init__(self, cin: int, cout: int, stride: int = 1):
        super().__init__()
        self.conv = nn.Conv2d(cin, cout, 3, stride=stride, padding=1, bias=False)
        self.norm = nn.GroupNorm(_groups(cout), cout)
        self.film = nn.Linear(GLOB_EMBED, 2 * cout)
        nn.init.zeros_(self.film.weight)  # starts as the identity modulation
        nn.init.zeros_(self.film.bias)

    def forward(self, x: torch.Tensor, g: torch.Tensor) -> torch.Tensor:
        gamma, beta = self.film(g)[:, :, None, None].chunk(2, dim=1)
        return F.relu(self.norm(self.conv(x)) * (1 + gamma) + beta)


class _Level(nn.Module):
    def __init__(self, cin: int, cout: int, stride: int = 1):
        super().__init__()
        self.a = _FiLMConv(cin, cout, stride)
        self.b = _FiLMConv(cout, cout)

    def forward(self, x: torch.Tensor, g: torch.Tensor) -> torch.Tensor:
        return self.b(self.a(x, g), g)


class StrokeNet(nn.Module):
    def __init__(self, in_ch: int, n_glob: int, width: int = 32, levels: int = 4):
        super().__init__()
        ch = [width * 2 ** level for level in range(levels)]
        self.glob_mlp = nn.Sequential(nn.Linear(n_glob, GLOB_EMBED), nn.ReLU(), nn.Linear(GLOB_EMBED, GLOB_EMBED),
                                      nn.ReLU())
        self.down = nn.ModuleList([_Level(in_ch, ch[0])]
                                  + [_Level(ch[level - 1], ch[level], stride=2) for level in range(1, levels)])
        self.up = nn.ModuleList([_Level(ch[level + 1] + ch[level], ch[level]) for level in range(levels - 1)])
        self.draw_head = nn.Conv2d(ch[0], 8 * MAXLEN, 1)
        self.point_head = nn.Conv2d(ch[0], 3, 1)
        self.hazard_head = nn.Conv2d(ch[0], len(HORIZONS), 1)
        pooled = ch[-1] + ch[0] + GLOB_EMBED
        self.pool_mlp = nn.Sequential(nn.Linear(pooled, 128), nn.ReLU())
        self.global_head = nn.Linear(128, len(GLOBALS))
        self.gameover_head = nn.Linear(128, 1)
        self.trips_head = nn.Linear(128, 1)

    def forward(self, planes: torch.Tensor, glob: torch.Tensor) -> dict[str, torch.Tensor]:
        """planes [B, in_ch, H, W], glob [B, n_glob] -> logits [B, N_ACTIONS], hazard_map [B, len(HORIZONS), H, W]
        (logits), gameover [B] (logit), trips60 [B]."""
        b = planes.shape[0]
        g = self.glob_mlp(glob.float())
        x = planes.float()
        skips = []
        for level in self.down:
            x = level(x, g)
            skips.append(x)
        bottom = x
        for level in reversed(range(len(self.up))):
            skip = skips[level]
            x = F.interpolate(x, size=skip.shape[-2:], mode="nearest")
            x = self.up[level](torch.cat([x, skip], dim=1), g)

        draw = self.draw_head(x).view(b, 8, MAXLEN, H, W).permute(0, 3, 4, 1, 2)  # [B, H, W, 8, MAXLEN]
        points = self.point_head(x).reshape(b, 3 * H * W)
        pooled = self.pool_mlp(torch.cat([bottom.mean(dim=(2, 3)), x.mean(dim=(2, 3)), g], dim=1))
        logits = torch.cat([draw.reshape(b, N_DRAW), points, self.global_head(pooled)], dim=1)
        return {"logits": logits, "hazard_map": self.hazard_head(x),
                "gameover": self.gameover_head(pooled).squeeze(1), "trips60": self.trips_head(pooled).squeeze(1)}


@functools.lru_cache(maxsize=1)
def encoder_hash() -> str:
    """sha256 of the encoder a model is trained on: encode.CHANNELS, encode.GLOBALS_IN and the source of encode.py
    with its line endings normalised to LF (a CRLF and an LF checkout of the same commit agree). Stored in model.pt
    and config.json by train_bc and checked by load_model, so a model never meets an encoder whose code changed
    while the planes kept their shapes."""
    from strokeq.encode import CHANNELS, GLOBALS_IN
    h = hashlib.sha256()
    h.update(json.dumps({"channels": list(CHANNELS), "globals_in": list(GLOBALS_IN)}).encode("utf-8"))
    h.update(b"\0")
    h.update(ENCODE_PY.read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()


def check_encoder_hash(saved_hash: str | None, where, allow_legacy: bool = False) -> None:
    """ValueError when saved_hash (a model's or run's encoder_hash) is not this code's encoder_hash(); a missing
    hash (a legacy model, saved before the hash existed) passes only with allow_legacy, and then with a warning."""
    if saved_hash is None:
        if not allow_legacy:
            raise ValueError(f"{where}: no encoder_hash (a legacy model saved before encoder hashes); pass "
                             "allow_legacy / --allow-legacy to load it anyway")
        print(f"warning: {where} has no encoder_hash (legacy); loading it on the say-so of --allow-legacy, "
              "without proof that its encoder equals this code's", file=sys.stderr, flush=True)
    elif saved_hash != encoder_hash():
        raise ValueError(f"{where}: encoder_hash {saved_hash[:12]}.. differs from this code's {encoder_hash()[:12]}.. "
                         "(encode.py, CHANNELS or GLOBALS_IN changed since it was trained)")


def check_model_version(version, where, allow_legacy: bool = False) -> None:
    """ValueError unless version (a model.pt's or its config.json's) is this STROKEQ_VERSION, or one of
    version.LEGACY_MODEL_VERSIONS with allow_legacy, which then warns with the version. Any other version is refused
    even with allow_legacy."""
    if version == STROKEQ_VERSION:
        return
    if version in LEGACY_MODEL_VERSIONS:
        if not allow_legacy:
            raise ValueError(f"{where}: model version {version!r}, this code is {STROKEQ_VERSION!r}; pass "
                             "allow_legacy / --allow-legacy to load a model of this older version anyway")
        print(f"warning: {where} is a {version!r} model (this code is {STROKEQ_VERSION!r}); loading it on the say-so "
              "of --allow-legacy", file=sys.stderr, flush=True)
        return
    raise ValueError(f"{where}: model version {version!r}, this code is {STROKEQ_VERSION!r}")


def load_model(path, device="cpu", allow_legacy: bool = False) -> StrokeNet:
    """The StrokeNet saved in a model.pt (strokeq.train_bc), in eval mode; ValueError if its version is not this
    STROKEQ_VERSION (an older version listed in version.LEGACY_MODEL_VERSIONS loads only with allow_legacy, with a
    warning; check_model_version), or if its encoder_hash differs from this code's (check_encoder_hash; a model.pt
    without one loads only with allow_legacy, with a warning)."""
    saved = torch.load(path, map_location=device, weights_only=True)
    check_model_version(saved["version"], path, allow_legacy)
    check_encoder_hash(saved.get("encoder_hash"), path, allow_legacy)
    model = StrokeNet(**saved["arch"]).to(device)
    model.load_state_dict(saved["state_dict"])
    return model.eval()


def pad_sets(sets) -> torch.Tensor:
    """Target sets (sequences of action indices) -> [B, K] int64, padded with -1."""
    k = max(1, max((len(s) for s in sets), default=1))
    out = torch.full((len(sets), k), -1, dtype=torch.int64)
    for row, s in enumerate(sets):
        out[row, :len(s)] = torch.as_tensor(list(s), dtype=torch.int64)
    return out


def bc_loss(logits: torch.Tensor, mask: torch.Tensor, target_sets: torch.Tensor, reduction: str = "mean",
            weight: torch.Tensor | None = None) -> torch.Tensor:
    """-log of the masked-softmax mass on each target set. logits [B, N], mask [B, N] bool (illegal logits are set
    to ILLEGAL_LOGIT before the softmax), target_sets [B, K] int64 padded with -1 (pad_sets). Computed in float32.

    weight [B] (the per-sample bc_weight, >= 0): "mean" is then the weight-normalised mean sum(w * per) / sum(w),
    and 0 (with zero gradients, never NaN) when every weight is 0; a weight-0 sample's target set is replaced by a
    dummy one-action set (its first legal action) so that an empty or illegal set cannot put inf * 0 into the sum
    or its gradient. "none" ignores weight and returns each sample's loss on its own target set."""
    if weight is not None and reduction == "mean":
        weight = weight.to(device=logits.device, dtype=torch.float32)
        dummy = mask.float().argmax(dim=1, keepdim=True)  # the first legal action (0 when none is legal)
        dummy_sets = torch.cat([dummy, dummy.new_full((len(dummy), target_sets.shape[1] - 1), -1)], dim=1)
        target_sets = torch.where((weight > 0)[:, None], target_sets, dummy_sets)
    logp = torch.log_softmax(logits.float().masked_fill(~mask, ILLEGAL_LOGIT), dim=-1)
    picked = logp.gather(1, target_sets.clamp(min=0)).masked_fill(target_sets < 0, float("-inf"))
    per = -torch.logsumexp(picked, dim=1)
    if reduction != "mean":
        return per
    if weight is None:
        return per.mean()
    return (per * weight).sum() / weight.sum().clamp(min=torch.finfo(torch.float32).tiny)


def _masked_mean(values: torch.Tensor, mask: torch.Tensor) -> torch.Tensor:
    return (values * mask).sum() / mask.sum().clamp(min=1.0)


def hazard_loss(out: dict[str, torch.Tensor], tgt: dict[str, torch.Tensor]) -> torch.Tensor:
    """BCE of hazard_map against tgt["hazard"], weighted by tgt["hazard_w"] (labels.hazard_maps: censor / footprint
    area, so each observed (shop, horizon) contributes its footprint-mean BCE) and averaged over the observed
    (shop, horizon) pairs; plus BCE of gameover masked by gameover_mask; plus Huber of trips60 against
    trips60 / TRIPS_SCALE masked by trips60_mask."""
    weight = tgt["hazard_w"].float()
    cell = F.binary_cross_entropy_with_logits(out["hazard_map"].float(), tgt["hazard"].float(), reduction="none")
    hazard = (cell * weight).sum() / weight.sum().clamp(min=1.0)
    gameover = _masked_mean(F.binary_cross_entropy_with_logits(
        out["gameover"].float(), tgt["gameover"].float(), reduction="none"), tgt["gameover_mask"].float())
    trips = _masked_mean(F.huber_loss(out["trips60"].float(), tgt["trips60"].float() / TRIPS_SCALE,
                                      reduction="none"), tgt["trips60_mask"].float())
    return hazard + gameover + trips


def total_loss(out: dict[str, torch.Tensor], mask: torch.Tensor, target_sets: torch.Tensor,
               tgt: dict[str, torch.Tensor]) -> tuple[torch.Tensor, dict[str, torch.Tensor]]:
    """bc + HAZARD_WEIGHT * hazard, and the parts: bc, hazard and bc_weight_sum. bc is weighted by tgt["bc_weight"]
    when tgt has it (bc_loss; 0 for a batch with no BC weight at all), else a plain mean; the hazard and auxiliary
    terms always use every sample."""
    weight = tgt.get("bc_weight")
    bc = bc_loss(out["logits"], mask, target_sets, weight=weight)
    hz = hazard_loss(out, tgt)
    weight_sum = weight.float().sum() if weight is not None else torch.tensor(float(len(mask)))
    return bc + HAZARD_WEIGHT * hz, {"bc": bc.detach(), "hazard": hz.detach(), "bc_weight_sum": weight_sum.detach()}
