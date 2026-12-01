from pathlib import Path
import sys, pickle, hashlib
ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent/'generalization/upstream/topology-2232a3da3cfa7bbe3f4e5eb48049baac6e67f662'))
import my_graph
from benchmark import write
source = Path(sys.argv[1])
expected = hashlib.sha256(source.read_bytes()).hexdigest()
with source.open('rb') as f: graph = pickle.load(f)
nodes = sorted(graph.G.nodes(), key=lambda n: tuple(n.loc))
node_ids = {n: f'n{i:03d}' for i,n in enumerate(nodes)}
source_edges = list(graph.G.edges(data=True))
ordered_edges = sorted(enumerate(source_edges), key=lambda x: tuple(sorted((node_ids[x[1][0]], node_ids[x[1][1]]))))
edges = []
coordinate_edges = {}
for i, (source_index, (u,v,d)) in enumerate(ordered_edges):
    e = d['myedge']
    row = {'id':f'e{i:03d}', 'u':node_ids[u], 'v':node_ids[v], 'cost':float(d['weight']), 'geometric_length':float(e.length), 'existing':bool(e.road), 'barrier':bool(e.barrier), 'source_edge_index':source_index}
    edges.append(row)
    coordinate_edges[tuple(sorted((tuple(u.loc),tuple(v.loc))))] = row['id']
faces = sorted(graph.inner_facelist, key=lambda f: tuple(sorted(node_ids[n] for n in f.nodes)))
places = [{'id':f'p{i:03d}', 'nodes':sorted(node_ids[n] for n in f.nodes), 'centroid':[float(f.centroid.x),float(f.centroid.y)]} for i,f in enumerate(faces)]
count = sum(not e['existing'] for e in edges)
scenario = {'schema_version':1, 'id':f'kdd-{source.stem}-v1',
    'provenance':{'input_sha256':expected, 'kdd_revision':'a3d86fbb201545415ddc1e09ea997b20089effd1', 'source':'https://github.com/tsinghua-fib-lab/road-planning-for-slums', 'source_file':f'data/{source.name}'},
    'protocol':{'name':'released-code-half-budget-v1', 'max_added_segments':int(count*0.5)+1, 'candidate_segments':count, 'build_ratio':0.5, 'cost_units':'source weights; not assumed meters', 'distance':'minimum weighted road distance between parcel boundary road nodes', 'action_mask':'connected-road endpoint; prioritize endpoints incident to inaccessible places when available', 'paper_equivalence':'unverified; compare anchor before making claims'},
    'nodes':[{'id':node_ids[n], 'xy':[float(n.x),float(n.y)]} for n in nodes], 'edges':edges, 'places':places}
write(Path(sys.argv[2]), scenario)
