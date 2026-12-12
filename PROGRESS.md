# Progress

## Needs from you
- **Two stray TuringDB changes (8 and 9)** from an early smoke test are still open (unsubmitted; main is unaffected).
  Builder B's attempt to delete them was blocked by the permission check, so I've left them. If you want them gone:
  `! uv run python -c "from storm_desk.db import Writer; w=Writer(); w.delete(8); w.delete(9)"`. Each run also
  leaves its two plan changes open until you approve one; the app cleans up its own changes within a server session.

## Status (14:38)
- Backend core, Risk, API/SSE, write-back, Mission/Restore/Dispatch, real-network layer and a first UI pass all
  built (41 tests). Opus review of the backend found 4 must-fixes (double approve, switching plans not written,
  zero metrics, drones targeting substations) and ~10 should-fixes: B and D are fixing them now; C is doing a UI polish
  pass (map space, storm presence, plan comparison sheet, Cypher chips in the feed).
- Risk ranking decision (D11): honest expected-£ ranking plus "act now" flags for defects in alarm.
- Next: integrate, live end-to-end run, frontend review, record the demo replay, eval mode.

## Status (14:22)
- **Milestones 1, 1b, 2 and the core of 3 are in progress in parallel** (four builders; see DECISIONS.md D10).
  Expected: backend core + Risk by ~15:05, API/replay/write-back by ~15:10, mission/restore/dispatch by ~15:40,
  UI first pass by ~15:45. Then review, integrate, record the demo replay.

## Status (14:19)
- **Milestone 0 done.** Docs and dataset README read, example queries run, TuringDB versioning tested (one change per
  plan variant works; see DATA_NOTES.md and DECISIONS.md D3). Plan, decisions and data notes written; uv env
  (Python 3.12, turingdb 3.1, anthropic, fastapi); scaffold; first commit.
- **Next:** Milestone 1 (query layer, storm, scoring, Watch and Risk agents, Bromyard/Pershore test) and 1b (API, SSE,
  replay, real-network layer) in parallel; Milestone 2 frontend starts at the same time on the shared contracts in PLAN.md.
- **Blockers:** none.

## Log
- 14:13 started; read building-agents.md, enterprise-layer.md, energy_grid README + queries, TuringDB skill, kit README.
- 14:14 versioning API tested in throwaway changes (deleted afterwards). Main untouched.
- 14:19 Milestone 0 committed and pushed to a private GitHub repo (storm-desk).
- 14:20 Shared foundation (config, db, geo, agent interface) committed; four builders launched.
- 14:24–14:33 Builders B, D, A, C delivered. Risk scoring revised twice (joint N-1 probability, restorability, act-now flags).
- 14:36 Backend review (Opus): fixes dispatched to B and D.
