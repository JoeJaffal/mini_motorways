"""Summarize one equally weighted outer-fold result per pair of seeds."""
import json
from pathlib import Path
from statistics import mean

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

HERE = Path(__file__).resolve().parent


def summarize(records):
    folds = []
    for fold in range(8):
        group = [r for r in records if r["fold"]==fold]
        raw = [row for r in group for row in r["rows"]]
        assert len({(x["city"], x["seed"]) for x in raw}) == 8
        folds.append({k:mean(v[k] for v in raw) for k in ("vs_base","vs_static","vs_timed")})
    out = {k:mean(v[k] for v in folds) for k in folds[0]}
    out.update(fits=len(records),positive_folds=sum(v["vs_base"]>0 for v in folds),
               fold_vs_base=[v["vs_base"] for v in folds])
    if "gate_passed" in records[0]:
        out["gate_passes"] = sum(v["gate_passed"] for v in records)
        out["gain_if_using_gate"] = mean(row["vs_base"] if r["gate_passed"] else 0
                                         for r in records for row in r["rows"])
        out["selection_gain"] = mean(r["inner_selection_gain"] for r in records)
    else:
        out["training_gain"] = mean(r["training_gain"] for r in records)
    return out


def contrast(a,b):
    changes = [v-u for u,v in zip(a["fold_vs_base"],b["fold_vs_base"])]
    return dict(mean=mean(changes),improved_folds=sum(v>0 for v in changes),
                tied_folds=sum(v==0 for v in changes),fold_changes=changes)


fits = json.loads((HERE/"fits.json").read_text())
selected = json.loads((HERE/"selection-fits.json").read_text())
gp = {f"{size}/{gens}":summarize([r for r in fits if len(r["train_seeds"])*4==size and r["generations"]==gens])
      for size,gens in ((16,40),(32,40),(48,40),(56,40),(56,160))}
nested = {str(size):summarize([r for r in selected if len(r["train_seeds"])*4==size]) for size in (16,32,44)}
changes = dict(more_learning_maps=contrast(gp["16/40"],gp["56/40"]),
               more_generations=contrast(gp["56/40"],gp["56/160"]),
               more_learning_maps_with_selection=contrast(nested["16"],nested["44"]))
(HERE/"summary.json").write_text(json.dumps(dict(gp=gp,with_selection=nested,paired_changes=changes),indent=2)+"\n")

fig, axes = plt.subplots(1,2,figsize=(9,4.35),sharey=True)
fig.subplots_adjust(left=.10,right=.97,top=.74,bottom=.20,wspace=.13)
for ax, sizes, rows, inner, title in [
    (axes[0],[16,32,48,56],[gp[f"{s}/40"] for s in (16,32,48,56)],"training_gain","Winner on the learning maps"),
    (axes[1],[16,32,44],[nested[str(s)] for s in (16,32,44)],"selection_gain","Winner on 12 separate selection maps")]:
    ax.axhline(0,color="#364b58",linewidth=1)
    ax.plot(sizes,[r[inner] for r in rows],color="#9a9fa1",marker="o",linestyle="--",label="Score used to choose the rule")
    ax.plot(sizes,[r["vs_base"] for r in rows],color="#00655e",marker="o",linewidth=2.5,label="Held-out score")
    for x,r in zip(sizes,rows):
        ax.annotate(f"{r['vs_base']:+.0f}",(x,r['vs_base']),xytext=(0,-15),textcoords="offset points",ha="center",color="#005a52")
    ax.set_title(title,fontsize=11,pad=10)
    ax.set_xticks(sizes)
    ax.set_xlabel("Learning maps per fit")
    ax.spines[["top","right"]].set_visible(False)
    ax.margins(x=.12,y=.24)
axes[0].set_ylabel("Mean trips per map above or below C*")
fig.text(.06,.93,"How additional learning maps affected held-out scores",fontsize=17,weight="bold")
fig.legend(*axes[0].get_legend_handles_labels(),loc="lower center",ncol=2,frameon=False,fontsize=9)
fig.savefig(HERE/"learning-curve.png",dpi=170,facecolor="white")
for key, rows in [("GP",gp),("selected",nested)]:
    for k,r in rows.items():
        print(key,k,r["vs_base"],r["vs_timed"],r["vs_static"],r["positive_folds"],r.get("gate_passes"),r.get("gain_if_using_gate"),r.get("selection_gain"))
print(changes)
