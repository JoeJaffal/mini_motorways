"""Draw the README result figure from the committed f35 run records (no plotting library needed).

Writes docs/figures/f35-comparison.svg: mean trips per game with bootstrap 95% CIs on 100 unseen
LA maps, on C*'s own simulator (2026-11-21.f35). Run from the repository root:
    python tools/make_figure.py
"""
import json
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
RUNS = ROOT / "evolved_rules" / "final" / "runs-f35"
OUT = ROOT / "docs" / "figures" / "f35-comparison.svg"


def games(*names):
    out = {}
    for n in names:
        for line in (RUNS / n / "games.jsonl").read_text().splitlines():
            g = json.loads(line)
            out[int(g.get("scenario_seed", g.get("seed")))] = float(g["trips"])
    return out


def ppo(mode):
    out = {}
    for f in sorted((RUNS / "ppo-9000-stream").glob(f"ppo-{mode}-stream-*.json")):
        for g in json.loads(f.read_text())["results"]:
            out[int(g["scenario_seed"])] = float(g["trips"])
    return out


PANELS = [
    ("LA maps 7000-7099, keyed randomness (C*'s training setting)", [
        ("C* (ours)", games("cstar-7000-keyed"), True),
        ("CMA-ES rule", games("cma-7000-keyed"), False),
        ("GP rule (gp-3)", games("gp3-7000-keyed-a", "gp3-7000-keyed-b"), False),
        ("Separated baseline", games("separated-7000-keyed"), False),
        ("Hand-coded game baseline", games("hand-7000-keyed"), False),
    ]),
    ("LA maps 9000-9099, stream randomness (matched to the PPO evaluator)", [
        ("C* (ours)", games("cstar-9000-stream-a", "cstar-9000-stream-b"), True),
        ("MaskablePPO, sampled", ppo("sampled"), False),
        ("MaskablePPO, deterministic", ppo("deterministic"), False),
    ]),
]


def ci(values, rng):
    a = np.array(values)
    boot = a[rng.integers(0, a.size, size=(10000, a.size))].mean(axis=1)
    return a.mean(), *np.percentile(boot, [2.5, 97.5]), a.size


def main():
    rng = np.random.default_rng(12345)
    W, left, right, bar_h, gap = 760, 210, 70, 18, 10
    xmax = 1600.0
    sx = lambda v: left + (W - left - right) * v / xmax
    parts, y = [], 56
    for title, rows in PANELS:
        parts.append(f'<text x="{left - 200}" y="{y}" class="h">{title}</text>')
        y += 14
        for label, data, ours in rows:
            m, lo, hi, n = ci(list(data.values()), rng)
            cls = "ours" if ours else "base"
            x0 = sx(0)
            parts.append(f'<text x="{left - 10}" y="{y + bar_h - 5}" class="lab" text-anchor="end">{label}</text>')
            parts.append(f'<rect x="{x0}" y="{y}" width="{sx(m) - x0:.1f}" height="{bar_h}" rx="4" class="{cls}">'
                         f'<title>{label}: mean {m:.1f} trips, 95% CI [{lo:.1f}, {hi:.1f}], n = {n}</title></rect>')
            parts.append(f'<line x1="{sx(lo):.1f}" x2="{sx(hi):.1f}" y1="{y + bar_h / 2}" y2="{y + bar_h / 2}" class="err"/>')
            for v in (lo, hi):
                parts.append(f'<line x1="{sx(v):.1f}" x2="{sx(v):.1f}" y1="{y + 4}" y2="{y + bar_h - 4}" class="err"/>')
            parts.append(f'<text x="{sx(hi) + 6:.1f}" y="{y + bar_h - 5}" class="val">{m:.0f}</text>')
            y += bar_h + gap
        y += 22
    axis_y = y - 18
    ticks = []
    for v in range(0, int(xmax) + 1, 400):
        ticks.append(f'<line x1="{sx(v):.1f}" x2="{sx(v):.1f}" y1="40" y2="{axis_y}" class="grid"/>'
                     f'<text x="{sx(v):.1f}" y="{axis_y + 16}" class="tick" text-anchor="middle">{v}</text>')
    H = axis_y + 44
    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" role="img" aria-labelledby="t d">
<title id="t">Mean trips per game on C*'s simulator (f35), 100 unseen Los Angeles maps per row</title>
<desc id="d">Horizontal bars with bootstrap 95% confidence intervals. C* scores highest in both panels.</desc>
<style>
  svg {{ --bg:#ffffff; --ink:#191919; --ink2:#666666; --ours:#257de0; --base:#8a8a8a; --grid:#e6e6e6; }}
  @media (prefers-color-scheme: dark) {{ svg {{ --bg:#191919; --ink:#efefef; --ink2:#9c9c9c; --ours:#338ced; --base:#7a7a7a; --grid:#333333; }} }}
  .bg {{ fill:var(--bg); }} .h {{ font:600 13px sans-serif; fill:var(--ink); }}
  .lab {{ font:12px sans-serif; fill:var(--ink); }} .val {{ font:12px sans-serif; fill:var(--ink2); }}
  .tick {{ font:11px sans-serif; fill:var(--ink2); }} .ours {{ fill:var(--ours); }} .base {{ fill:var(--base); }}
  .err {{ stroke:var(--ink); stroke-width:1.5; }} .grid {{ stroke:var(--grid); stroke-width:1; }}
</style>
<rect class="bg" width="{W}" height="{H}"/>
<text x="10" y="24" class="h">Mean trips per game on C*'s simulator (f35), bootstrap 95% CI, n = 100 maps per row</text>
{"".join(ticks)}
{"".join(parts)}
<text x="{sx(xmax / 2):.1f}" y="{H - 8}" class="tick" text-anchor="middle">trips per game (higher is better)</text>
</svg>
'''
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(svg, encoding="utf-8")
    print(f"wrote {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
