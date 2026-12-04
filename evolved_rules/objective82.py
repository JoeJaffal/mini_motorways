"""gp8.2: the network objective. Each game is scored against the baseline policy's game on the same map.

Per game (end-of-game fields of agent.GameResult):
  ad    = houses_connected_end / (road_tiles_end + bridge_tiles_end)      higher is better
  cost  = road_tiles_end + bridge_cost * bridge_tiles_end                  lower is better
  roads = roads_drawn                                                      lower is better
  trips = trips                                                            higher is better

Per map, ratios r_m = m / m_baseline (1 when both are 0, capped to [0, RATIO_CAP]). The game's score is
  w_ad * r_ad + w_cost * (2 - r_cost) + w_roads * (2 - r_roads) + w_trips * r_trips,
so the baseline scores exactly sum(weights) = 1 on every map. A candidate's objective is the mean score over its maps;
its trips ratio is the mean r_trips. A candidate whose trips ratio is below `trips_floor` is infeasible and ranks behind
every feasible candidate (it would otherwise win by building almost nothing and ending early).
"""
from __future__ import annotations

import json
import statistics
from dataclasses import asdict, dataclass, field
from pathlib import Path

RATIO_CAP = 3.0
METRICS = ("ad", "cost", "roads", "trips")


@dataclass(frozen=True)
class Objective:
    baseline: str  # path of the baseline policy text (C*), relative to the repo root
    w_ad: float = 0.35
    w_cost: float = 0.25
    w_roads: float = 0.20
    w_trips: float = 0.20
    bridge_cost: float = 3.0
    trips_floor: float = 0.85
    extra: dict = field(default_factory=dict)

    def __post_init__(self):
        ws = (self.w_ad, self.w_cost, self.w_roads, self.w_trips)
        if any(w < 0 for w in ws) or abs(sum(ws) - 1.0) > 1e-9:
            raise ValueError(f"weights must be >= 0 and sum to 1, got {ws}")
        if self.bridge_cost < 0 or not 0 <= self.trips_floor <= 1:
            raise ValueError("bridge_cost must be >= 0 and trips_floor in [0, 1]")

    @classmethod
    def from_json(cls, d: dict) -> "Objective":
        return cls(**d)

    @classmethod
    def load(cls, path: str | Path) -> "Objective":
        return cls.from_json(json.loads(Path(path).read_text(encoding="utf-8")))

    def to_json(self) -> dict:
        return asdict(self)

    def baseline_text(self) -> str:
        return Path(self.baseline).read_text(encoding="utf-8")

    # --- per game ------------------------------------------------------------------------------------------

    def raw(self, g: dict) -> dict:
        for k in ("houses_connected_end", "road_tiles_end", "bridge_tiles_end", "roads_drawn", "trips"):
            if k not in g:
                raise ValueError(f"game result lacks {k!r}: played by code older than gp82-v1?")
        tiles = g["road_tiles_end"] + g["bridge_tiles_end"]
        return {"ad": g["houses_connected_end"] / tiles if tiles > 0 else 0.0,
                "cost": g["road_tiles_end"] + self.bridge_cost * g["bridge_tiles_end"],
                "roads": float(g["roads_drawn"]), "trips": float(g["trips"])}

    def ratios(self, g: dict, base: dict) -> dict:
        a, b = self.raw(g), self.raw(base)
        return {m: _ratio(a[m], b[m]) for m in METRICS}

    def score(self, g: dict, base: dict) -> float:
        r = self.ratios(g, base)
        return (self.w_ad * r["ad"] + self.w_cost * (2 - r["cost"]) + self.w_roads * (2 - r["roads"])
                + self.w_trips * r["trips"])

    # --- per candidate -------------------------------------------------------------------------------------

    def candidate(self, games: list[dict], bases: list[dict]) -> dict:
        """Mean score and mean ratios over paired (game, baseline game) lists; 'feasible' per trips_floor."""
        if not games or len(games) != len(bases):
            raise ValueError("need one baseline game per game")
        rs = [self.ratios(g, b) for g, b in zip(games, bases)]
        out = {"objective": statistics.fmean(self.score(g, b) for g, b in zip(games, bases))}
        out.update({f"r_{m}": statistics.fmean(r[m] for r in rs) for m in METRICS})
        out["feasible"] = out["r_trips"] >= self.trips_floor
        return out


def _ratio(x: float, base: float) -> float:
    if base <= 0:
        return 1.0 if x <= 0 else RATIO_CAP
    return min(max(x / base, 0.0), RATIO_CAP)
