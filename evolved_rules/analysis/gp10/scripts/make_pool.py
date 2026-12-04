"""Judge redo: a pool of N random GP mutations of C* (seeds BASE..BASE+N-1), the same operators as make_mutants.py.
Run from the gp10-s01 worktree: python make_pool.py N BASE OUTDIR. Writes OUTDIR/m<seed>.txt and OUTDIR/index.json."""
import hashlib, json, random, sys
from pathlib import Path
sys.path.insert(0, ".")
from deap import gp as dgp
from evolved_rules import gp as G
N, BASE, out = int(sys.argv[1]), int(sys.argv[2]), Path(sys.argv[3])
text = open("evolved_rules/final/gp8/challengers/cstar.txt", encoding="utf-8").read()
names = ("priority", "hold", "upgrade")
out.mkdir(parents=True, exist_ok=True)
index = []
for k in range(BASE, BASE + N):
    random.seed(k)
    while True:
        ind = G.individual_from_text(text)
        i = random.randrange(3)
        pset = G._pset(i, ind.planner is not None)
        tree = ind[i]; before = str(tree)
        kind = random.choice(G.MUTATIONS)
        if kind == "ephemeral" and not any(isinstance(type(n), dgp.MetaEphemeral) for n in tree):
            kind = "node"
        if kind == "node" and len(tree) < 2:
            kind = "uniform"
        if kind == "uniform":
            (tree,) = dgp.mutUniform(tree, expr=G._subtree, pset=pset)
        elif kind == "node":
            (tree,) = dgp.mutNodeReplacement(tree, pset=pset)
        else:
            (tree,) = dgp.mutEphemeral(tree, "one")
        ind[i] = tree
        if str(tree) != before:
            break
    G.individual_from_text(G.individual_text(ind))
    line = f"{names[i]}: {tree}\n"
    (out / f"m{k}.txt").write_text(line, encoding="utf-8", newline="\n")
    index.append({"seed": k, "tree": names[i], "kind": kind, "md5": hashlib.md5(line.encode()).hexdigest()})
json.dump(index, open(out / "index.json", "w"), indent=0)
allmd5 = hashlib.md5("".join(d["md5"] for d in index).encode()).hexdigest()
print(len(index), "mutants;", {t: sum(d["tree"] == t for d in index) for t in names},
      {k: sum(d["kind"] == k for d in index) for k in ("uniform", "node", "ephemeral")}, "pool md5", allmd5)
