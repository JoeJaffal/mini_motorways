"""Find the minimum number of legal additions for universal Harare access."""
from functools import lru_cache

from benchmark import Episode, read, write
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def minimum_access(episode):
    bits = {node: 1 << index for index, node in enumerate(episode.nodes)}
    initial = sum(bits[node] for node in episode.road_nodes())
    places = [sum(bits[node] for node in episode.places[p]) for p in episode.unserved()]
    edges = [(bits[e["u"]] | bits[e["v"]], eid) for eid, e in episode.edges.items()
             if not e["existing"] and not e["barrier"]]

    @lru_cache(maxsize=None)
    def search(roads, remaining):
        missing = [parcel for parcel in places if not parcel & roads]
        if not missing:
            return ()
        if remaining == 0:
            return None
        interior = 0
        for parcel in missing:
            interior |= parcel
        # Links between two road nodes cannot change access and cannot touch
        # a missing parcel. Omitting them preserves the access-changing mask.
        choices = [(mask, eid) for mask, eid in edges if mask & roads and mask & ~roads]
        priority = [(mask, eid) for mask, eid in choices if mask & interior]
        for mask, eid in priority or choices:
            suffix = search(roads | mask, remaining - 1)
            if suffix is not None:
                return (eid,) + suffix
        return None

    for depth in range(episode.budget + 1):
        path = search(initial, depth)
        if path is not None:
            return path
    raise ValueError("Universal access is infeasible under the segment budget")


if __name__ == "__main__":
    episode = Episode(read(ROOT / "harare.json"))
    path = minimum_access(episode)
    for edge in path:
        episode.step(edge)
    write(ROOT.parent / "docs/training/kdd-gp8-harare/minimum-access.json",
          {"actions": path, "excluded_depths": list(range(len(path))), "metrics": episode.metrics()})
    print(episode.metrics())
