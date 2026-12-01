"""Plot parcels as logical places and highlight the two approaches of one example."""
from pathlib import Path
import json
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D

root = Path(__file__).resolve().parent
graph = json.loads((root/"harare.json").read_text())
result = json.loads((root/"result.json").read_text())
nodes = {n["id"]: n["xy"] for n in graph["nodes"]}
fig, ax = plt.subplots(figsize=(9, 7))
for edge in graph["edges"]:
    used = edge["id"] in result["actions"]
    color = "#007b78" if used else "#374151" if edge["existing"] else "#c9ced4"
    coords = [nodes[edge["u"]], nodes[edge["v"]]]
    ax.plot(*zip(*coords), color=color, lw=2.4 if used or edge["existing"] else 1)
for place in graph["places"]:
    x,y = place["centroid"]
    ax.plot(x,y,".",color="#425268",ms=5)
# Show the marker and entrances for one initially landlocked parcel.
initial = {e[k] for e in graph["edges"] if e["existing"] for k in ("u","v")}
place = next(p for p in graph["places"] if not initial.intersection(p["nodes"]))
x,y = place["centroid"]
ax.scatter(x,y,marker="s",c="#ad4e12",zorder=4)
for n in result["entrances"][place["id"]]:
    ax.scatter(*nodes[n],facecolor="white",edgecolor="#ad4e12",s=65,linewidth=2,zorder=5)
ax.legend(handles=[Line2D([],[],color=c,label=t) for c,t in
                   [("#374151","Existing road"),("#007b78","GP-8 addition"),("#c9ced4","Unused boundary")]]
          + [Line2D([],[],marker="s",ls="",color="#ad4e12",label="Example parcel"),
             Line2D([],[],marker="o",ls="",mfc="white",color="#ad4e12",label="Its two entrances")],
          loc="upper center",bbox_to_anchor=(.5,-.03),ncol=3,frameon=False)
ax.set_aspect("equal")
ax.set_axis_off()
ax.set_title("Epworth, Harare  |  GP-8 construction plan")
fig.tight_layout()
fig.savefig(root/"harare-plan.png",dpi=165,bbox_inches="tight")
