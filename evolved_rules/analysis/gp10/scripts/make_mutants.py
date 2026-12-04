"""A2: random GP mutations of C*'s trees, the kind of edit an in-game growth rule would make.
For mutant k (seed 1000+k): one tree drawn uniformly from priority / hold / upgrade (the trees the twin tool can
edit), one mutation kind drawn uniformly from the GP's own operators (uniform subtree, node replacement, ephemeral;
same fallbacks as evolved_rules.gp.mutate), applied with that tree's primitive set (v7 sets, since C* has a planner
line). C*'s trees exceed the GP's depth limit of 6 (they were decoded from CMA-ES weights), so the limit is not
applied; new subtrees grow 0-2 levels as in the GP. A mutant that leaves the text unchanged is redrawn.
Writes gp10-night/mutants/mutK.txt (one line "<tree>: <expr>", the twin tool's --edit-from donor) and index.json."""
import hashlib, json, random, sys
from pathlib import Path

sys.path.insert(0, "mm-gp10-s01")
from deap import gp as dgp
from evolved_rules import gp as G

N = int(sys.argv[1]) if len(sys.argv) > 1 else 10
text = open("mm-gp10-s01/evolved_rules/final/gp8/challengers/cstar.txt", encoding="utf-8").read()
names = ("priority", "hold", "upgrade")
out = Path("gp10-night/mutants"); out.mkdir(parents=True, exist_ok=True)
index = []
for k in range(N):
    random.seed(1000 + k)
    while True:
        ind = G.individual_from_text(text)
        v7 = ind.planner is not None
        i = random.randrange(3)
        pset = G._pset(i, v7)
        tree = ind[i]
        before = str(tree)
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
        after = str(tree)
        if after != before:
            break
    G.individual_from_text(G.individual_text(ind))  # the mutated formula must parse
    line = f"{names[i]}: {after}\n"
    p = out / f"mut{k}.txt"
    p.write_text(line, encoding="utf-8", newline="\n")
    index.append({"mutant": k, "tree": names[i], "kind": kind, "nodes_before": len(before.split("(")),
                  "nodes_after": len(after.split("(")), "md5": hashlib.md5(line.encode()).hexdigest()})
    print(k, names[i], kind, index[-1]["md5"][:8], after[:110] if names[i] != "priority" else "")
json.dump(index, open(out / "index.json", "w"), indent=1)
