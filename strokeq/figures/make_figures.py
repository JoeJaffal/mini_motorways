"""Builds the two write-up figures as plain SVG (no plotting library) from the committed result JSONs.

    python strokeq/figures/make_figures.py   (from the repo root; reads output/strokeq/runs)

fig-survival.svg: share of games still running at 300-1,500 s (FINAL from final-compare.json's aggregated alive_at;
PANEL2 from the R73/R74 compares). fig-forest.svg: every DAgger - control contrast with its 95% BCa CI (PANEL3 from panel3-P1/S1.json).
"""
import json
from pathlib import Path

RUNS = Path("output/strokeq/runs")
OUT = Path(__file__).resolve().parent
INK, INK2, GRID, SURF = "#0b0b0b", "#52514e", "#e4e3df", "#fcfcfb"
C = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100"]
T = [300, 600, 900, 1200, 1500]
FONT = "font-family='Helvetica, Arial, sans-serif'"


def j(name):
    return json.loads((RUNS / name).read_text())


def survival():
    fin = j("final-compare.json")["claims"]
    c2, c1 = fin["C2"]["result"], fin["C1"]["result"]
    p2 = j("desc-p2-R2-C2_panel2.json")
    p2s = j("desc-p2-R2s1-C2s1_panel2.json")
    panels = [("FINAL 61000-61399 (n 400 per model)",
               [("cma-1 (teacher)", c1["b"]["alive_at"], C[2], "8 4"), ("p2-r2 (DAgger)", c2["a"]["alive_at"], C[0], ""),
                ("p2-c2 (control)", c2["b"]["alive_at"], C[1], "")]),
              ("PANEL2 65000-65999 (n 1,000 per model)",
               [("p2-r2, seed 0", p2["a"]["alive_at"], C[0], ""), ("p2-c2, seed 0", p2["b"]["alive_at"], C[1], ""),
                ("p2-r2-s1, seed 1", p2s["a"]["alive_at"], C[0], "6 4"),
                ("p2-c2-s1, seed 1", p2s["b"]["alive_at"], C[1], "6 4")])]
    W, H, pw, ph, ml, mt = 960, 430, 360, 260, 70, 60
    s = [f"<svg xmlns='http://www.w3.org/2000/svg' width='{W}' height='{H}' viewBox='0 0 {W} {H}' {FONT}>",
         f"<rect width='{W}' height='{H}' fill='{SURF}'/>",
         f"<text x='{ml}' y='28' font-size='17' fill='{INK}' font-weight='bold'>Share of games still running, by game time</text>"]
    for i, (title, series) in enumerate(panels):
        x0 = ml + i * (pw + 120)
        X = lambda t: x0 + (t - 300) / 1200 * pw  # noqa: E731
        Y = lambda v: mt + 20 + (1 - v) * ph  # noqa: E731
        s.append(f"<text x='{x0}' y='{mt + 6}' font-size='13' fill='{INK}'>{title}</text>")
        for v in (0, .25, .5, .75, 1):
            s.append(f"<line x1='{x0}' x2='{x0 + pw}' y1='{Y(v)}' y2='{Y(v)}' stroke='{GRID}'/>")
            s.append(f"<text x='{x0 - 8}' y='{Y(v) + 4}' font-size='11' fill='{INK2}' text-anchor='end'>{v:.2f}</text>")
        for t in T:
            s.append(f"<text x='{X(t)}' y='{Y(0) + 18}' font-size='11' fill='{INK2}' text-anchor='middle'>{t} s</text>")
        for k, (name, al, col, dash) in enumerate(series):
            pts = " ".join(f"{X(t):.1f},{Y(al[str(t)]):.1f}" for t in T)
            s.append(f"<polyline points='{pts}' fill='none' stroke='{col}' stroke-width='2' stroke-dasharray='{dash}'/>")
            for t in T:
                s.append(f"<circle cx='{X(t):.1f}' cy='{Y(al[str(t)]):.1f}' r='4' fill='{col}' stroke='{SURF}' stroke-width='2'>"
                         f"<title>{name}, {t} s: {al[str(t)]:.3f}</title></circle>")
            ly = Y(0) + 40 + k * 0  # legend row under each panel
            lx = x0 + (k % 2) * 185
            ly = Y(0) + 38 + (k // 2) * 18
            s.append(f"<line x1='{lx}' x2='{lx + 26}' y1='{ly - 4}' y2='{ly - 4}' stroke='{col}' stroke-width='2' stroke-dasharray='{dash}'/>")
            s.append(f"<text x='{lx + 32}' y='{ly}' font-size='12' fill='{INK}'>{name}</text>")
    s.append("</svg>")
    (OUT / "fig-survival.svg").write_text("\n".join(s))


def forest():
    rows = [("G2 gate, DEV, seed 0, round 2 (n 200)", j("g2.json")["diff"], "clean"),
            ("FINAL C2, seed 0, round 2 (n 400)", j("final-compare.json")["claims"]["C2"]["result"]["diff"], "clean"),
            ("PANEL2, seed 0, round 2 (n 1,000)", j("desc-p2-R2-C2_panel2.json")["diff"], "clean"),
            ("PANEL2, seed 1, round 2 (n 1,000)", j("desc-p2-R2s1-C2s1_panel2.json")["diff"], "clean"),
            ("PANEL2, seed 0, round 3 (n 1,000)", j("desc-p2-R3-C3_panel2.json")["diff"], "clean"),
            ("PANEL3 P1 (primary), seeds 2+3 averaged (n 1,000)", j("panel3-P1.json")["pooled"]["diff"], "primary"),
            ("PANEL3 S1, seeds 0-3 averaged (n 1,000)", j("panel3-S1.json")["pooled"]["diff"], "clean"),
            *[(f"PANEL3 S3, seed {k} (n 1,000)", j("panel3-S1.json")["per_pair"][k]["diff"], "clean") for k in range(4)],
            ("TRAIN panel, seed 0, round 2 (n 1,000)", j("desc-R2-W_pow.json")["diff"], "in-sample"),
            ("TRAIN panel, seed 1, round 2 (n 1,000)", j("desc-R2s1-C2s1_pow.json")["diff"], "in-sample")]
    W, rh, ml, mt, pw = 960, 34, 330, 86, 540
    H = mt + rh * len(rows) + 80
    lo, hi = -40, 120
    X = lambda v: ml + (v - lo) / (hi - lo) * pw  # noqa: E731
    s = [f"<svg xmlns='http://www.w3.org/2000/svg' width='{W}' height='{H}' viewBox='0 0 {W} {H}' {FONT}>",
         f"<rect width='{W}' height='{H}' fill='{SURF}'/>",
         f"<text x='20' y='28' font-size='17' fill='{INK}' font-weight='bold'>DAgger − matched control, trips (mean difference, 95% BCa CI)</text>",
         f"<text x='20' y='48' font-size='12' fill='{INK2}'>Filled: maps no compared model trained on. Hollow: TRAIN panel, in-sample for the DAgger arm.</text>",
         f"<text x='20' y='64' font-size='12' fill='{INK2}'>Large: PANEL3 P1, the only pre-registered accept/reject test here; other PANEL3 rows are descriptive.</text>"]
    yb = mt + rh * len(rows)
    for v in range(lo, hi + 1, 20):
        s.append(f"<line x1='{X(v)}' x2='{X(v)}' y1='{mt - 8}' y2='{yb}' stroke='{GRID if v else INK2}'/>")
        s.append(f"<text x='{X(v)}' y='{yb + 18}' font-size='11' fill='{INK2}' text-anchor='middle'>{v:+d}</text>")
    for i, (name, d, kind) in enumerate(rows):
        y = mt + rh * i + rh / 2
        a, b = d["ci"]
        s.append(f"<text x='{ml - 14}' y='{y + 4}' font-size='12' fill='{INK}' text-anchor='end'>{name}</text>")
        s.append(f"<line x1='{X(a):.1f}' x2='{X(b):.1f}' y1='{y}' y2='{y}' stroke='{C[0]}' stroke-width='2'/>")
        fill = C[0] if kind in ("clean", "primary") else SURF
        r = 7 if kind == "primary" else 5
        s.append(f"<circle cx='{X(d['mean']):.1f}' cy='{y}' r='{r}' fill='{fill}' stroke='{C[0]}' stroke-width='2'>"
                 f"<title>{name}: {d['mean']:+.1f} [{a:+.1f}, {b:+.1f}]</title></circle>")
        s.append(f"<text x='{X(hi) + 12}' y='{y + 4}' font-size='12' fill='{INK2}'>{d['mean']:+.1f} [{a:+.1f}, {b:+.1f}]</text>")
    s.append("</svg>")
    (OUT / "fig-forest.svg").write_text("\n".join(s))


if __name__ == "__main__":
    survival()
    forest()
