"""Use the same tree constructor on SteinLib B and C with the published optima."""
import json
import os
import re
import tarfile
from pathlib import Path

from steiner_eval import solve_graph

root = Path(os.environ["STEINLIB_ROOT"])
rows = []
for label,expected in [("B",18),("C",20)]:
    table = (root/f"{label}.html").read_text()
    optima = dict(re.findall(r'&nbsp;([bc]\d+)</td>[^\n]*?<b>(\d+)</b>', table))
    assert len(optima)==expected
    with tarfile.open(root/f"{label}.tgz") as data:
        for name, opt in sorted(optima.items()):
            source = data.extractfile(f"{label}/{name}.stp").read().decode()
            rows.append(solve_graph(name,int(opt),source))
Path(__file__).with_name("steinlib.json").write_text(json.dumps(rows,indent=1)+"\n")
