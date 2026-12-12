# Progress

## Needs from you
- **Two stray TuringDB changes (8 and 9)** from an early smoke test are still open (unsubmitted; main is unaffected).
  Deleting them was blocked by the permission check, so I've left them for you:
  `! uv run python -c "from storm_desk.db import Writer; w=Writer(); w.delete(8); w.delete(9)"`.
- **Optional tidy-up before the demo:** 20 unsubmitted plan changes from our test runs are open on the TuringDB server
  (main is unaffected; each run leaves its two plans open until one is approved). `scripts/cleanup_changes.py` lists
  only changes that contain Linesight's own nodes and never touches others (change 1 etc.). Dry run:
  `! uv run python scripts/cleanup_changes.py`; to delete: add `--delete`. Run it **before** starting the demo
  server (it would otherwise delete the current run's plans). I haven't run the delete myself.
- **FYI: a tiny scratch graph `storm_desk_scratch`** now exists on the TuringDB server (3 nodes). I used it to prove
  `CHANGE SUBMIT` works without putting a rehearsal merge into energy_grid's main. Harmless; tell me if you want it gone.
- **Decision for you before the demo:** the approve → merge path into energy_grid has been tested everywhere except the
  final `CHANGE SUBMIT` on energy_grid itself (proven on the scratch graph). Every approval leaves a permanent commit in
  energy_grid's history. I plan to do **one rehearsal approval** during the replay recording (~15:30) so the demo's
  merge is not its first. Say no if you'd rather the first merge be the live one.

## Status (15:43)
- Rehearsal approval done through the new UI (change #88 → commit 5ea776c7b075), on top of your 15:06 one. The merge
  path, audit read-back and the run-scoped audit tab all work.
- Plans now differ on merit and can't be contradicted by an agent: each plan's planner optimises its own objective
  exactly (D18). Preset: "Vulnerable first" protects 1,161 PSR customers (est.) vs 713; "Fewest minutes lost" restores
  1,285 customers within 1 h vs 71 and loses fewer customer minutes.
- Demo replay re-recorded with the final backend (no fallbacks, 190 TuringDB queries); its phase times match
  VOICEOVER.md. Presenter mode, Pause/Step, captions, "Choose a plan" all in.
- v0.3 comparison (Opus): 5.5/10, with the map the main gap (line weight, colour, label collisions); C is applying
  the changes now. Then: final screenshots for the README, last check, Loom-ready.

## Status (15:23)
- Your answers applied: changes 8 and 9 deleted; `cleanup_changes.py --delete` removed 24 of Linesight's own test
  changes (only change 1, not ours, remains open). Your 15:06 approval verified in main (ControllerDecision, approved
  actions, hubs, sorties, findings, switching plans; HEAD edebf5d3). The scratch graph cannot be deleted through
  TuringDB's API (D17); it stays, harmless.
- Design pass to the v0.3 style (C) and presenter mode (B: backend done; replay re-timed so plans land at 72–78 s and
  the approval fits inside the 100 s) in progress. Final demo review (Opus) found 4 credibility MUSTs (audit showing an
  earlier approval, ranking label, PSR estimate above customer count, double-counted customers in a sortie
  summary): fixes with D and B. Then: re-record the replay, rehearsal approval, Opus check against v0.3, screenshots.
- VOICEOVER.md drafted against the new phase timings.

## Status (15:14)
- **Milestones 0–4 done, ahead of plan.** The demo replay is recorded (`data/replay/demo_run.json`, a real live run
  with no fallbacks) and plays end to end in the UI in ~90 s, creating real TuringDB changes for both plans.
- The two plans now differ on merit: "Vulnerable first" protects more PSR customers (560 vs 432 est.); "Fewest
  minutes lost" loses fewer customer minutes (0.77m vs 1.04m) at lower expected cost. An agent's reorder is kept only if
  it doesn't worsen its own plan's objective.
- Eval: 4/4 for the agents and 4/4 for the no-LLM baseline (see D14 for the vegetation margin).
- 48 tests. Reviews: backend (Opus) and frontend (Opus) done, all MUST items fixed.
- Now: optional "draw your own storm" (live mode), small polish, then final review, screenshots, README.

## Status (14:50)
- Everything in Milestones 1, 2 and 3 runs end to end: a live run takes ~63 s with no fallbacks (Watch → Risk →
  two variants of Mission/Restore/Dispatch → two TuringDB changes → compare). Each variant wins on its own objective.
- Eval mode in (deterministic baseline 4/4; see D14 for an honest note on the vegetation margin). 47 tests.
- Product renamed in the UI and PLAN: Linesight by RealityUAV (D13).
- Now: Opus frontend review. Next: fixes, record the demo replay, README, screenshots.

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
- 14:41 First full live run: 64 s, no fallbacks; found a variant metrics anomaly, fixed thread-shared state.
- 14:44 Eval mode; vegetation recurrence signal; second live run clean. Committed.
- 14:48 Frontend review (Opus) started.
- 14:53 Frontend review: feed blank (undefined function from an untested last tweak), live variants nearly identical, eval modal and graph path unreadable, 1280×800 overflow. Fixes dispatched to C (UI) and D (variant guard, more Cypher). New rule: screenshots after the final change before any commit.
- 15:00 UI fixes committed. 15:05 variant guard + Cypher on all graph tools.
- 15:09 Recorded the demo replay from a clean live run; verified Replay mode on screen end to end.
- 15:13 Started optional draw-your-own-storm feature (live mode only) and polish.
- 15:20–15:40 Design pass, presenter mode, final-review fixes, exact per-plan optimisation, re-recorded replay.
