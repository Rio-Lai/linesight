# Progress

## Needs from you
- Nothing right now.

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
