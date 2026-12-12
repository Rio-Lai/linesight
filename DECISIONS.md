# Decisions

Each entry: what we decided and why. Newest at the bottom.

**D1 (14:15) Python FastAPI + vanilla ES modules, no build step.** The kit is vanilla ES modules with an import map for
three.js; a bundler adds setup time and a failure mode on demo day for no visible gain. FastAPI serves `web/` too, so
one command (`scripts/dev.sh`) starts everything on one port.

**D2 (14:15) Deterministic tools do the maths; agents reason, rank and explain.** Every number on screen (scores, £,
customers, energy) comes from a tool backed by Cypher or plain Python. The agents choose what to inspect, weigh it,
order it and write the justification. This keeps the demo correct and reproducible, and lets the orchestrator fall back
to the deterministic result if the API is slow or fails ("fallback" lines appear in the feed, so it is never hidden).

**D3 (14:16) One TuringDB change per plan variant.** Tested: several changes can be open at once, are isolated, are
visible across clients, and `CHANGE DELETE` discards one. So each variant is written to its own change; Approve
submits that change and deletes the others. No `plan_id`-only fallback needed, though every node also carries
`plan_id`/`run_id` so the merged history stays queryable.

**D4 (14:16) Separate read and write clients.** A TuringDB client has one checked-out change at a time, so agents read
main through one client (behind a lock) and write-back uses its own client. Prevents a read accidentally landing on a
half-written plan.

**D5 (14:17) Models.** Risk on `claude-sonnet-5-5` (effort medium) because it does the multi-hop judgement; Watch,
Mission, Restore and Dispatch on `claude-haiku-5-5` (effort low) because their tools do the heavy lifting.
`tool_choice` stays `auto` (forced tool choice is rejected by these models). Manual tool loops on the Messages API, not
Managed Agents: the brief asks for small loops running next to the local database.

**D6 (14:17) Hidden scenarios are never named in prompts or tools.** Risk signals are generic (alarms, health, skipped
inspections, overdue vegetation, past storm faults, N-1 dependency). Only `eval.py` knows the expected answers, so the
eval score means "found unaided".

**D7 (14:17) Map projection: local equirectangular, origin 52.0 N, 2.45 W, 1 unit = 10 m.** Keeps the region inside
the kit's tuned scale (about ±5,500 units; the kit demo uses ±5,000), so its camera, fog and drone scale work unchanged.

**D8 (14:17) The demo replay is the default mode.** A recorded live run (`data/replay/demo_run.json`) is replayed with
its real agent text, paced to ~90 s. Live mode sits beside it. Approve does a real TuringDB write in both modes.

**D9 (14:17) Storm preset is fictional ("Storm Severn, demo preset").** The track is chosen so the storm crosses the
areas where the data has history (Herefordshire, Worcestershire); Risk still has to find the weak points among
hundreds of spans in the path.

**D10 (14:20) Four builders in parallel from the start, with Milestone 3's planning core pulled forward.** Milestone 0
finished early, and the Mission/Restore/Dispatch maths depends only on the contracts in PLAN.md, not on the Risk
agent. Split by file ownership in one working tree (A: data, storm, risk, agent loop; B: API, events, replay,
write-back, real-network layer; C: web UI; D: mission, restore, dispatch). The lead wrote config/db/geo first so all
four code against the same real interfaces. Only the lead commits, after review.

**D11 (14:35) Risk ranks by expected £ in this storm; known defects in alarm are flagged "act now" separately.**
The first scoring pass counted any primary with both circuits in the storm's path as N-1 compromised, which filled the
top 20. Fixed with a joint probability (both circuits must fail) and a restorability factor (radial feeders, back-feed
partners without headroom). The result is honest: a primary whose second circuit is in good condition ranks mid-list
even if its other circuit has an alarmed cable, because the storm is unlikely to take both. We did not bend the
ranking to promote a known story. Instead every item carries generic `flags` (alarm, hi5, single_circuit, radial)
and `act_now` with a concrete action, because a defect in alarm is urgent whatever the weather does.

**D12 (14:35) Both plan variants inspect the same spans and therefore find the same damage.** Damage is physical
reality and must not depend on which plan the controller picks. Variants differ only in sortie order (time to find),
restore priority and contested headroom, and generator allocation. This makes the side-by-side comparison fair.

**D13 (14:42) Product name: "Linesight by RealityUAV", an agent control room for power-network operations.**
(Controller's instruction.) "Storm Severn" is only today's demo scenario. User-facing text (page title, header, README,
PLAN.md) uses the product name; "Storm" stays only where it means the scenario. The code identifiers (`storm_desk`
package, repo name) stay as they are: renaming them mid-build risks breaking imports for no visible gain.
Applied at the next integration point so the builders aren't interrupted.

**D14 (14:45) Vegetation recurrence weighting, and an honest note on the eval margin.** The first eval of the
deterministic baseline scored 3/4: spans that already had a tree fault and whose survey is still overdue ranked low.
We added a separate recurrence factor (×2.5 overdue, ×1.3 cut_due), from a 1.8 to 2.5 range set before measuring. At ×2.2
only two such spans reach the top 20 and that scenario fails; at ×2.5 three do and it passes. So the vegetation
scenario passes at the edge of the pre-stated range, not with room to spare. The other three scenarios pass
comfortably. Eval reports the agent's score next to the deterministic baseline's so the agents' contribution is visible.

**D15 (14:45) Drone findings use a fixed seed (`storm-severn-1`).** Damage is simulated deterministically per span
(probability rising with p_fail). The seed was chosen so the preset run shows a realistic mix (some back-feedable
feeders, some radial), which makes the restore and dispatch steps meaningful. It is scenario design, stated openly,
not a tuned result.

**D16 (15:17) Design pass to match RealityUAV Grid Ops v0.3, plus a presenter mode for the replay.** (Controller's
instruction, with their v0.3 screenshot as the target.) Smaller scale, sans for text with mono only for labels and
numbers, one ranked risk list with "Act now" as a tag, calmer map with labels only where things are happening. Presenter
mode: the backend emits `story.phase` events with one-line captions in live and replay runs; replay is re-timed per
phase to ~100 s (fits a 2-minute video with intro and outro) and can be paused and stepped phase by phase; the UI
follows the phases (switches tabs, opens the top risk's knock-on path). Pause/step is server-side so the UI and the
TuringDB writes stay in one timeline.

**D17 (15:17) Clean-up of test changes, and the scratch graph stays.** With the controller's OK: changes 8 and 9
deleted; Linesight's other unsubmitted test changes are deleted with `scripts/cleanup_changes.py --delete` (identifies
our changes by their nodes, never touches change 1 or anyone else's). The `storm_desk_scratch` graph cannot be deleted
through TuringDB 3.1's API (no drop-graph call; `DROP GRAPH` unsupported), and removing its files from the shared
server's data directory while it runs could damage the server, so it stays (3 nodes, harmless).

**D18 (15:37) Each plan's planner optimises its own objective exactly; agents propose, the objective decides.**
Live runs showed agents finding orders the planner hadn't considered, which once made "Fewest minutes lost" also win on
vulnerable customers, and once made both plans identical. That would make the comparison meaningless. Fix: the planner
searches sortie order, restore priority and generator allocation jointly and exhaustively for its own objective (the
search space is small), and an agent's reorder is kept only if it doesn't worsen that objective. The plans then differ
wherever the objectives genuinely conflict. Disclosure: getting a clear, realistic preset also involved choosing the
findings seed (`storm-severn-42`) and a 120-minute horizon for "PSR protected" (generator or back-feed within 2 h).
These are scenario parameters, stated here and in the code, not results.

## D19 Final polish round (17:00)
- Findings are queued and revealed only when the drone reaches the span (story ~44–51 s); flights were sped up, not
  re-timed on the server, so the recorded run is unchanged.
- Drone payload is derived per sortie from its sensors and reasons: UV corona for alarm / partial discharge targets,
  LiDAR when vegetation drives at least half its spans, otherwise RGB zoom + thermal. The preset uses LiDAR and
  RGB + thermal only (no alarm span is in a sortie); the legend still lists UV corona.
- Space = Step (one phase), P = pause. The knock-on path closes itself after ~8 s unless pinned; captions stay up for
  at least max(3.5 s, words / 2.5 per s).
- Voice uses the browser's Web Speech API (no LLM, no service of ours). Note: in Chrome that recogniser itself sends
  audio to Google's speech service. It is off by default and only ever calls Step.
- The legend shows line health as colour (that is what the map draws) and voltage as line weight.
