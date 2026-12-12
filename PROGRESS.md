# Progress

## Needs from you
- **Nothing blocking. Polish round done (17:08); ready for the Loom.** Your 11 points are in; see the 17:08 status below.
  The review servers are stopped. Builders' replay checks may have left unapproved test changes, so run the cleanup below.
- Before recording: `! uv run python scripts/cleanup_changes.py --delete` (clears Linesight's unapproved test
  changes; never touches others), then `scripts/dev.sh`, open http://127.0.0.1:8000 full screen, Replay selected,
  Presenter on, and follow VOICEOVER.md. Approve takes two clicks.
- FYI: the `storm_desk_scratch` graph stays on the TuringDB server (no API to delete it; D17).

## Status (17:08): polish round done
- 1 Findings now appear as each drone reaches its span (~44–51 s), not at planning time.
- 2 Every drone is a tailsitter with a payload ring: LiDAR (yellow) and RGB + thermal (blue) appear in the preset; UV
  corona (purple) is in the legend, but no preset sortie needs it. Click a drone for sortie, plan, payload, target, ETA.
- 3 Presenter mode: the knock-on path holds from 22 s to 31 s, captions are held long enough to read, and the camera
  pulls back at Restore. Space = Step, P = Pause.
- 4 Legend (bottom-left), open for the first ~20 s in presenter mode. 5 Real network: banner, fictional network faded,
  camera fit, stats card; off restores the view. 6 Fainter 11 kV when zoomed out; label de-clutter also keeps labels out
  from under the panels and controls.
- 7 Map controls (Plain/OSM, + − All, Map only) and credits. 8 Square panel tabs, vertical Risk / Operations when
  collapsed. 9 Timeline labels sit under the bar. 10 Chips, header pills and the Choose a plan pill are tidied.
- 11 Voice toggle (off by default), cue table in VOICEOVER.md. Tested with a simulated recogniser only.
- The Opus reviewer stepped through the replay at 1600 and 1280 px. Its four blocking issues are fixed: the legend
  covered the caption, the plan sheet covered the caption, the caption overlapped the map controls at 1280 px, and P
  did nothing after a button click.

## Status (16:52): final polish round in progress (hard stop 17:30)
- Your 11 polish points from the PDF are split across four Sonnet builders: A (drones and findings timing, points 1–2),
  B (presenter pacing, timeline, voice; points 3, 9, 11), C (legend, map controls, panel tabs, tidy; 4, 7, 8, 10),
  D (real-network layer, map clarity; 5–6). After that, an Opus reviewer steps through the replay's motion and timing.

## Status (15:52): ready for the Loom
- All milestones done; feature work stopped at ~15:50 (freeze was 17:00).
- Demo: Replay plays a recorded live run (no fallbacks, 190 TuringDB queries) re-timed so the agents finish by ~80 s;
  presenter captions, tab switching, knock-on path, Pause/Step; "Choose a plan" → Approve merges one TuringDB change
  and deletes the other; Audit shows who approved what, why, change and commit. Two approvals so far in energy_grid
  (yours at 15:06, the rehearsal at 15:28).
- Plans differ on merit: "Vulnerable first" protects 1,161 PSR customers (est.) vs 713; "Fewest minutes lost"
  restores 1,285 within 1 h vs 71 and loses fewer customer minutes. Each planner optimises its own objective exactly.
- Eval: agents 4/4, no-LLM baseline 4/4 (vegetation scenario passes at the edge of the pre-set weighting range, D14).
- UI matches the Grid Ops v0.3 style (Opus comparison applied). 58 tests. README with screenshots; VOICEOVER.md timed
  to the replay.

## Status (15:41)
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
- 15:41–15:50 v0.3 alignment, storm legibility, final screenshots; README updated. Final docs check started.
- 15:51 Final docs check applied (VOICEOVER plan-sheet timing, honest eval note). Server stopped; test changes cleaned up.
