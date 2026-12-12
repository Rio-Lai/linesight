# Decisions

Each entry: what we decided and why. Newest at the bottom.

**D1 (14:15) Python FastAPI + vanilla ES modules, no build step.** The kit is vanilla ES modules with an import map for
three.js; a bundler adds setup time and a failure mode on demo day for no visible gain. FastAPI serves `web/` too, so
one command (`scripts/dev.sh`) starts everything on one port.

**D2 (14:15) Deterministic tools do the maths; agents reason, rank and explain.** Every number on screen (scores, £,
customers, energy) comes from a tool backed by Cypher or plain Python. The agents choose what to inspect, weigh it,
order it and write the justification. This keeps the demo correct and reproducible, and lets the orchestrator fall back
to the deterministic result if the API is slow or fails ("fallback" lines appear in the feed, so it is never hidden).

**D3 (14:25) One TuringDB change per plan variant.** Tested: several changes can be open at once, are isolated, are
visible across clients, and `CHANGE DELETE` discards one. So each variant is written to its own change; Approve
submits that change and deletes the others. No `plan_id`-only fallback needed, though every node also carries
`plan_id`/`run_id` so the merged history stays queryable.

**D4 (14:25) Separate read and write clients.** A TuringDB client has one checked-out change at a time, so agents read
main through one client (behind a lock) and write-back uses its own client. Prevents a read accidentally landing on a
half-written plan.

**D5 (14:30) Models.** Risk on `claude-sonnet-5-5` (effort medium) because it does the multi-hop judgement; Watch,
Mission, Restore and Dispatch on `claude-haiku-5-5` (effort low) because their tools do the heavy lifting.
`tool_choice` stays `auto` (forced tool choice is rejected by these models). Manual tool loops on the Messages API, not
Managed Agents: the brief asks for small loops running next to the local database.

**D6 (14:30) Hidden scenarios are never named in prompts or tools.** Risk signals are generic (alarms, health, skipped
inspections, overdue vegetation, past storm faults, N-1 dependency). Only `eval.py` knows the expected answers, so the
eval score means "found unaided".

**D7 (14:30) Map projection: local equirectangular, origin 52.0 N, 2.45 W, 1 unit = 10 m.** Keeps the region inside
the kit's tuned scale (about ±5,500 units; the kit demo uses ±5,000), so its camera, fog and drone scale work unchanged.

**D8 (14:30) The demo replay is the default mode.** A recorded live run (`data/replay/demo_run.json`) is replayed with
its real agent text, paced to ~90 s. Live mode sits beside it. Approve does a real TuringDB write in both modes.

**D9 (14:30) Storm preset is fictional ("Storm Severn, demo preset").** The track is chosen so the storm crosses the
areas where the data has history (Herefordshire, Worcestershire); Risk still has to find the weak points among
hundreds of spans in the path.

**D10 (14:20) Four builders in parallel from the start, with Milestone 3's planning core pulled forward.** Milestone 0
finished early, and the Mission/Restore/Dispatch maths depends only on the contracts in PLAN.md, not on the Risk
agent. Split by file ownership in one working tree (A: data, storm, risk, agent loop; B: API, events, replay,
write-back, real-network layer; C: web UI; D: mission, restore, dispatch). The lead wrote config/db/geo first so all
four code against the same real interfaces. Only the lead commits, after review.
