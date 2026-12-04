# Development freeze

The segment-count contract and seed aggregation were fixed in f5f5eeb. The local PPO reproduction budget was fixed in cd8b621. Only Epworth was executed during adapter development. The earlier interface audit had already inspected the schemas of all four layouts.

The code in this freeze fixes the translated inputs, depth-three route search, 1e-12 tie tolerance, edge-ID tuple tie breaker, neutral inputs, post-access proposals, authors' HS helpers and fallback, and the reduced-budget official PPO script. No held-out GP evaluation or held-out PPO training preceded this freeze. Held-out refers to the adapter, not each separately fitted GNN.
