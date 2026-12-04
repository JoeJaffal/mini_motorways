"""C*'s effective weights on the seven route features under the adapter, and the feature scales.

Under the adapter, every C* input that is not one of the protocol features is either zero or constant within a
decision, and the three interaction terms are zero. So within a decision, C*'s priority should be an exact
linear function of the features. This script:
  1. measures the weights w_k by unit finite differences of TreePolicy.priority, in both phases;
  2. replays C*'s own trajectory on every map and checks, at every decision, that priority - w.x is the same
     for every candidate route (max deviation = max_linear_residual);
  3. computes s_k, the standard deviation of feature k over all those candidate routes (all maps pooled),
     which protocol.json uses to standardize the null weights.

Writes measurements/cstar-effective-weights.json.
"""
import json

import numpy as np

from variants import FEATURES, HERE, LAYOUTS, VariantAdapter, feature_value, run_variant


def unit(f, name, value):
    g = dict(f)
    if name == "coverage":
        g["shop_demand"] = g["shop_houses"] = value
    else:
        g[name] = value
    return g


def weights_in_phase(adapter, phase):
    base = dict(adapter.neutral, is_attach=int(phase == "access"), is_direct=int(phase != "access"))
    p0 = adapter.policy.priority(base)
    return {k: adapter.policy.priority(unit(base, k, 1.0)) - p0 for k in FEATURES}


class Recorder(VariantAdapter):
    """C* adapter that keeps every candidate row it scores."""

    def __init__(self):
        super().__init__("cstar")
        self.decisions = []

    def __call__(self, graph, state, remaining):
        board, rows = self.candidates(graph, remaining)
        self.decisions.append([(self.policy.priority(f), [feature_value(f, k) for k in FEATURES])
                               for _, f, *_ in rows])
        return super().__call__(graph, state, remaining)


def main():
    probe = VariantAdapter("cstar")
    by_phase = {phase: weights_in_phase(probe, phase) for phase in ("access", "distance")}
    phase_gap = max(abs(by_phase["access"][k] - by_phase["distance"][k]) for k in FEATURES)
    w = np.array([by_phase["access"][k] for k in FEATURES])

    residual, values, per_map = 0.0, [], {}
    for layout in LAYOUTS:
        rec = Recorder()
        run_variant(layout, rec)
        rows = 0
        for decision in rec.decisions:
            p = np.array([r[0] for r in decision])
            x = np.array([r[1] for r in decision], dtype=float)
            r = p - x @ w
            residual = max(residual, float(np.max(np.abs(r - r[0]))))
            values.append(x)
            rows += len(decision)
        per_map[layout] = dict(decisions=len(rec.decisions), candidate_routes=rows)
    x = np.concatenate(values)
    scales = x.std(axis=0)

    out = dict(
        weights=dict(zip(FEATURES, w.tolist())),
        scales=dict(zip(FEATURES, scales.tolist())),
        standardized_weights=dict(zip(FEATURES, (w * scales).tolist())),
        max_phase_weight_gap=phase_gap,
        max_linear_residual=residual,
        candidate_routes=int(len(x)),
        per_map=per_map,
    )
    path = HERE / "measurements" / "cstar-effective-weights.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(out, indent=1) + "\n")
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
