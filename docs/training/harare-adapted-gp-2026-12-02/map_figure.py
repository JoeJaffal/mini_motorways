"""Render the Harare plans from archived geometry and ordered evaluations."""
import argparse
import json
from pathlib import Path

import matplotlib.pyplot as plt
from matplotlib.collections import LineCollection
from matplotlib.lines import Line2D
import numpy as np


def render(source, target):
    layout="Epworth_Demo"
    geometry=json.loads((source/f"topology-{layout}.json").read_text())
    xy=np.array(geometry["xy"])
    edges=xy[np.array(geometry["edges"])]
    outer=set(geometry["initial_roads"])
    methods=[("cstar","Adapted C*"),
             ("hs","HS-MC reconstruction · seed 0"),("gnn","Local DRL-GNN · seed 0")]
    results=[json.loads((source/f"{m}-{layout}-0.json").read_text()) for m,_ in methods]
    reference={a["edge"] for a in results[0]["actions"]}
    fig,axes=plt.subplots(1,3,figsize=(12,4.8))
    fig.subplots_adjust(left=.04,right=.97,bottom=.10,top=.78,wspace=.12,hspace=.34)
    fig.text(.06,.935,"Where three planners built in Harare",size=18,weight="bold",color="#172d39")
    fig.text(.06,.88,"Each plan adds 33 segments to the same initial streets. Colours compare the final roads with adapted C*.",size=10)
    for ax,(_,title),r in zip(axes.flat,methods,results):
        built={a["edge"] for a in r["actions"]}
        def draw(indices,color,width,style="solid"):
            ax.add_collection(LineCollection(edges[sorted(indices)],colors=color,linewidths=width,
                                            linestyles=style,capstyle="round"))
        draw(set(range(len(edges))),"#deded9",.8)
        draw(outer,"#405560",2.2)
        draw(reference-built,"#a34839",1.6,"dashed")
        draw(built & reference,"#13756a",2.7)
        draw(built-reference,"#cb750b",3.)
        ax.autoscale()
        ax.set_aspect("equal")
        ax.axis("off")
        ax.set_title(title,loc="left",fontsize=12,fontweight="bold",pad=7,color="#172d39")
        ax.text(.0,-.055,f"AD {r['ad']:.3f}    ·    Cost {r['cost']:.2f}    ·    {len(built & reference)}/33 shared with C*",
                transform=ax.transAxes,fontsize=9)
    legend=[Line2D([0],[0],color=c,linewidth=2.6,linestyle=s,label=t) for c,s,t in
            [("#405560","-","Initial street"),("#13756a","-","Built by C* and this plan"),
             ("#cb750b","-","Only this plan"),("#a34839","--","Only C*")]]
    fig.legend(handles=legend,ncol=4,loc="lower center",bbox_to_anchor=(.5,.018),frameon=False,fontsize=9)
    fig.savefig(target,dpi=175,facecolor="white")
    plt.close(fig)


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("source",type=Path)
    p.add_argument("target",type=Path)
    a=p.parse_args()
    render(a.source,a.target)
