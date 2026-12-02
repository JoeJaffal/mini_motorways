// Deterministic path-based Wardrop assignment on the fixed Sioux Falls topology.
// Inputs are zero-based ordered arcs and an OD matrix. Each call starts cold.
#include <algorithm>
#include <array>
#include <cmath>
#include <limits>
#include <vector>

namespace {
constexpr int N = 24, E = 76;
struct Route {
    std::vector<int> arcs;
    double flow = 0;
};
struct OD {
    int origin, dest;
    double demand;
    std::vector<Route> routes;
};
using Costs = std::array<double, E>;

double travel(double flow, double cap, double free_time) {
    const double ratio = flow / cap;
    const double square = ratio * ratio;
    return free_time * (1.0 + 0.15 * square * square);
}

double path_cost(const Route& route, const Costs& time) {
    double cost = 0;
    for (int e : route.arcs) cost += time[e];
    return cost;
}

// Move flow between two feasible paths. Shared arcs have zero net change.
// Newton step with current derivatives; cap at available flow and backtrack if
// it overshoots the equal-cost point. Each accepted shift reduces Beckmann cost.
void shift(Route& expensive, Route& cheap, Costs& x, Costs& t,
           const double* cap, const double* free_time) {
    std::vector<int> add, sub;
    for (int e : cheap.arcs)
        if (std::find(expensive.arcs.begin(), expensive.arcs.end(), e) == expensive.arcs.end()) add.push_back(e);
    for (int e : expensive.arcs)
        if (std::find(cheap.arcs.begin(), cheap.arcs.end(), e) == cheap.arcs.end()) sub.push_back(e);
    double difference = 0, slope = 0;
    auto derivative = [&](int e) {
        double r = x[e] / cap[e];
        return 0.6 * free_time[e] * r*r*r / cap[e];
    };
    for (int e : sub) { difference += t[e]; slope += derivative(e); }
    for (int e : add) { difference -= t[e]; slope += derivative(e); }
    if (difference <= 1e-13) return;
    double delta = expensive.flow;
    if (slope > 0) delta = std::min(delta, difference / slope);
    while (true) {
        double after = 0;
        for (int e : sub) after += travel(x[e]-delta, cap[e], free_time[e]);
        for (int e : add) after -= travel(x[e]+delta, cap[e], free_time[e]);
        if (after >= -1e-12 || delta < 1e-10) break;
        // Secant interpolation usually brings the next trial close to the root.
        delta *= std::clamp(difference / (difference - after), 0.1, 0.99);
    }
    for (int e : sub) { x[e] -= delta; t[e] = travel(x[e], cap[e], free_time[e]); }
    for (int e : add) { x[e] += delta; t[e] = travel(x[e], cap[e], free_time[e]); }
    expensive.flow -= delta;
    cheap.flow += delta;
}
}

extern "C" int assign(const int* tail, const int* head, const double* cap, const double* free_time,
                      const double* demand, double tolerance, double* output, double* stats) {
    std::array<std::vector<int>, N> outgoing;
    for (int e = 0; e < E; ++e) outgoing[tail[e]].push_back(e);
    std::vector<OD> ods;
    for (int i = 0; i < N; ++i) for (int j = 0; j < N; ++j)
        if (demand[i*N+j] > 0) ods.push_back({i,j,demand[i*N+j],{}});
    Costs x{}, time;
    std::copy_n(free_time, E, time.begin());
    for (int sweep = 0; sweep < 10000; ++sweep) {
        double distance[N][N];
        int pred[N][N];
        for (int origin = 0; origin < N; ++origin) {
            auto& d = distance[origin];
            std::fill_n(d, N, std::numeric_limits<double>::infinity());
            d[origin] = 0;
            bool used[N]{};
            for (int step = 0; step < N; ++step) {
                int u = -1;
                for (int i = 0; i < N; ++i)
                    if (!used[i] && (u == -1 || d[i] < d[u])) u = i;
                if (!std::isfinite(d[u])) return -2;
                used[u] = true;
                for (int e : outgoing[u]) {
                    const int v = head[e];
                    if (d[u] + time[e] < d[v]) {
                        d[v] = d[u] + time[e];
                        pred[origin][v] = e;
                    }
                }
            }
        }
        double shortest = 0, total = 0;
        for (const auto& od : ods) shortest += od.demand * distance[od.origin][od.dest];
        for (int e = 0; e < E; ++e) total += time[e] * x[e];
        if (sweep > 0 && total - shortest <= tolerance * total) {
            std::copy(x.begin(), x.end(), output);
            stats[0] = total;
            stats[1] = (total-shortest)/total;
            return sweep;
        }
        for (auto& od : ods) {
            std::vector<int> path;
            for (int v = od.dest; v != od.origin; ) {
                int e = pred[od.origin][v];
                path.push_back(e);
                v = tail[e];
            }
            if (std::none_of(od.routes.begin(), od.routes.end(), [&](const Route& r){return r.arcs == path;}))
                od.routes.push_back({path,0});
            if (sweep == 0) {
                od.routes.front().flow = od.demand;
                for (int e : path) x[e] += od.demand;
            }
        }
        if (sweep == 0) {
            for (int e = 0; e < E; ++e) time[e] = travel(x[e],cap[e],free_time[e]);
            continue;
        }
        // Equilibrate the generated path set between shortest-path updates.
        for (int inner = 0; inner < 8; ++inner) {
            for (auto& od : ods) {
                if (od.routes.size() < 2) continue;
                auto best = std::min_element(od.routes.begin(), od.routes.end(), [&](const Route& a, const Route& b){
                    return path_cost(a,time) < path_cost(b,time);
                });
                for (auto& r : od.routes)
                    if (&r != &*best && r.flow > 0) shift(r,*best,x,time,cap,free_time);
            }
        }
        for (auto& od : ods)
            od.routes.erase(std::remove_if(od.routes.begin(), od.routes.end(), [](const Route& r){return r.flow == 0;}), od.routes.end());
    }
    return -1;
}
