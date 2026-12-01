"""Render mean paired trip differences from the three prospective broad checks."""
import json
from pathlib import Path
from statistics import mean

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import FuncFormatter

folder = Path(__file__).resolve().parent
source = folder.parent / "gp10-priority-readout-2026-11-30/results/rolling"
checks = [412, 416, 420]
controls = [("vs_base", "C* · existing rule", "#204d69"),
            ("vs_timed", "Timed switch", "#277967"),
            ("vs_static", "Static rule", "#986326")]
fig, ax = plt.subplots(figsize=(10, 5.8))
fig.subplots_adjust(left=.21, right=.93, top=.76, bottom=.20)
for i, (field, label, color) in enumerate(controls):
    for j, seed in enumerate(checks):
        data = json.loads((source / f"full{seed}.json").read_text())
        maps = data["maps"]
        assert len({(r["city"], r["seed"]) for r in maps}) == 16
        score = mean(r[field] for r in maps)
        assert score == data["means"][field]
        y = (2-j)*1.26 + (1-i)*.28
        ax.barh(y, score, height=.21, color=color, label=label if j==0 else None, zorder=3)
        if score == 0:
            ax.scatter([0], [y], color=color, s=25, zorder=4)
        ax.annotate(f"{score:+.1f}" if score else "0", (score, y),
                    xytext=(5 if score >= 0 else -5, 0), textcoords="offset points",
                    ha="left" if score >= 0 else "right", va="center", color=color, fontsize=11, weight="bold")
ax.set(yticks=[2.52,1.26,0], yticklabels=["Check 1\nSeeds 412–415","Check 2\nSeeds 416–419","Check 3\nSeeds 420–423"],
       xlim=(-249,70), ylim=(-.54,3.03), xticks=[-200,-150,-100,-50,0,50])
ax.xaxis.set_major_formatter(FuncFormatter(lambda x, _: f"{x:+.0f}" if x else "0"))
ax.set_axisbelow(True)
ax.grid(axis="x",color="#e0e6e8")
ax.axvline(0,color="#3b4548",lw=1.15)
for spine in ax.spines.values():
    spine.set_visible(False)
ax.tick_params(length=0,pad=8, labelsize=10)
ax.set_xlabel("Mean difference in trips per map  (candidate minus comparison)", labelpad=12)
fig.text(.055,.92,"The existing rule led on all three checkpoints",fontsize=20,weight="bold",color="#173849")
fig.text(.055,.855,"Each checkpoint tested a newly fitted candidate on 16 different learning maps.",fontsize=12)
handles, labels = ax.get_legend_handles_labels()
fig.legend(handles,labels,loc="lower center",bbox_to_anchor=(.5,.02),ncol=3,frameon=False,fontsize=11)
fig.savefig(folder / "checkpoint-performance.png",dpi=165,facecolor="white")
