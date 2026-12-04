"""Build the locally measured result and seed tables from raw trajectory files."""
import argparse
import json
from pathlib import Path
from statistics import mean

LAYOUTS={"Epworth_Demo":"Harare","CapeTown1":"Cape Town A","CapeTown2":"Cape Town B","india":"Mumbai"}
METHODS={"cstar":"Adapted C*","hs":"HS-MC reconstruction","gnn":"DRL-GNN reproduction","greedy":"Cheapest legal (control)"}


def summarize(source, target):
    tables=["# Local measurements","",
            "Access is the number of seeds achieving universal access. AD is mean final official travel distance. Cost is mean total new road weight. First access is the mean build at which every parcel became reachable. A failed run contributes infinite AD. Distances and cost are in the released layout units.","",
            "| Map | Method | Access | AD | Cost | Builds | First access |",
            "|---|---|---:|---:|---:|---:|---:|"]
    seeds=["## Individual trajectories","","| Map | Method | Seed | All parcels | AD | Cost | Builds | First access |","|---|---|---:|---|---:|---:|---:|---:|"]
    ties=["## How often C* determined the first segment","",
          "C* tie diagnostics use its archived visited states. A top tie counts when different first segments share the maximum within 1e−12. A tie between complete routes can be harmless if they start with the same segment.","",
          "| Map | States | Tied best routes | Tied first segments | Tie rate | States offering every legal first segment |",
          "|---|---:|---:|---:|---:|---:|"]
    gnn=["## Local training budget per seed","","Sampler wall time includes optimization and excludes initial graph loading, final inference and abandoned sizing runs. Each row used 100 updates and four optimization epochs. Seeds trained concurrently on a single local rig.","",
         "| Map | Seed | Completed episodes | Transitions | Sampler + optimizer minutes |","|---|---:|---:|---:|---:|"]
    mode=["## Heuristic decisions","","Counts are pooled across the three seeds. Fallback selects the cheapest legal segment when no usable proposed path remains.","",
          "| Map | Deepest-class access | Detour bisection | Fallback |","|---|---:|---:|---:|"]
    for layout,place in LAYOUTS.items():
        for method,label in METHODS.items():
            runs=[]
            for s in (range(3) if method in ("gnn","hs") else [0]):
                name=f"{method}-{layout}-{s}.json"
                r=json.loads((source/name).read_text())
                runs.append(r)
                ad=r["ad"] if r["connected"] else float("inf")
                seeds.append(f"| {place} | [{label}](measurements/{name}) | {s} | {'Yes' if r['connected'] else 'No'} | {ad:.6f} | {r['cost']:.6f} | {r['segments']} | {r['first_access'] or 'F'} |")
                if method=="gnn":
                    j=r["training"]
                    gnn.append(f"| {place} | {s} | {sum(v['episodes'] for v in j)} | {sum(v['steps'] for v in j):,} | {sum(v['seconds'] for v in j)/60:.2f} |")
            uc=sum(r["connected"] for r in runs)
            n=len(runs)
            distance=mean(r["ad"] for r in runs) if uc==n else float("inf")
            cost=mean(r["cost"] for r in runs)
            first=f"{mean(r['first_access'] for r in runs):.2f}" if uc==n else "F"
            tables.append(f"| {place} | {label} | {uc}/{n} | {distance:.6f} | {cost:.4f} | {runs[0]['segments']} | {first} |")
            actions=[a for r in runs for a in r["actions"]]
            if method=="cstar":
                m=len(actions)
                t=sum(a["top_first"]>1 for a in actions)
                ties.append(f"| {place} | {m} | {sum(a['top_routes']>1 for a in actions)} | {t} | {t/m:.1%} | {sum(a['candidate_first']==a['legal_first'] for a in actions)} |")
            if method=="hs":
                counts=[sum(a["mode"]==mode_name for a in actions) for mode_name in ("deepest","bisect","cheapest-fallback")]
                mode.append(f"| {place} | {counts[0]} | {counts[1]} | {counts[2]} |")
    target.write_text("\n".join(tables+[""]+ties+[""]+mode+[""]+gnn+[""]+seeds)+"\n")


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("source",type=Path)
    p.add_argument("target",type=Path)
    a=p.parse_args()
    summarize(a.source,a.target)
