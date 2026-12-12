# Linesight by RealityUAV

**An agent control room for power-network operations: your agents do the work while you stay in charge.**

Today's demo scenario is **Storm Severn** (a fictional preset), crossing the fictional *Severn Vale Power Networks*
(Herefordshire, Worcestershire, Gloucestershire). Five AI agents work out which lines are most at risk, who loses power if
they fail (including vulnerable customers on the Priority Services Register), plan drone inspection sorties, find
back-feed routes, and line up crews, parts and mobile generators. A human controller compares two plan variants side by
side and approves one, which merges it into the TuringDB graph with a full audit trail.

> Fictional network, fictional storm. Aircraft figures are generic placeholders. PSR counts marked "est." are the
> graph's 1-in-70 customer sample scaled by 70. £ figures use the dataset's illustrative Guaranteed Standards and IIS rates.

![Linesight: the storm crossing the network while the Risk agent works](docs/screenshots/overview.png)

| The top risk and the graph path that justifies it | Drones fly sorties; findings come back | The human chooses between two plans |
|---|---|---|
| ![](docs/screenshots/risk-path.png) | ![](docs/screenshots/drones.png) | ![](docs/screenshots/choose-plan.png) |

## What it does

| Agent | Model | What it does | Tools (all Cypher-backed, read-only) |
|---|---|---|---|
| **Watch** | Claude Haiku 5.5 | Reads the storm track and gust field; lists the overhead spans in its path over time | storm summary, spans in path |
| **Risk** (the star) | Claude Sonnet 5.5 | Multi-hop reasoning from at-risk spans to feeders, primaries, circuits, customers and PSR customers; weighs health index, overdue vegetation, past tree and storm faults, skipped inspections, single-circuit (N-1) dependency and restorability; estimates £ exposure (GS payments + IIS). Every item carries the graph path that justifies it. Known defects in alarm are flagged **Act now**. | rank candidates, inspect span, check primary N-1, check primary assets, trace path, run Cypher |
| **Mission** | Claude Haiku 5.5 | Plans drone sorties from hubs (depots and primary substations) under a per-sortie energy budget; assigns sensors per line with reasons (UV corona on 132 kV, LiDAR where vegetation risk is flagged, RGB zoom + thermal elsewhere) | priorities, check sortie energy, mission plan |
| **Restore** | Claude Haiku 5.5 | For damaged spans: back-feed through normally-open points, checks the receiving primary's headroom, proposes a switching plan | back-feed options, restore plan |
| **Dispatch** | Claude Haiku 5.5 | Nearest suitable crew and depot, spare-part stock and lead time, mobile generators for PSR customers; drafts work orders | crews, parts, generators |

Deterministic tools do all the maths; the agents choose what to inspect, rank, justify and explain. Each plan's
planner optimises its own objective exactly, so an agent can reorder work only where that doesn't make its plan worse. If the API is slow
or fails, each agent falls back to its deterministic result and the feed says so.

**Controller.** Each plan variant ("Protect vulnerable customers first" vs "Minimise customer minutes lost") is written
to its **own TuringDB change** (a branch) as new nodes: `DroneHub`, `Sortie`, `Finding`, `SwitchingPlan`, draft
`WorkOrder`, `Agent` and `AgentAction` (each action linked to its agent, the record it is about and the evidence it
cites). **Approve** adds a `ControllerDecision` (who, when, why), submits that change into main and deletes the other.
The Audit tab reads it back from the graph: which agent did what, why, approved by whom, change id and commit.

**Eval mode.** One button scores how many of the dataset's four hidden scenarios the agents surface unaided (a 33 kV
N-1 weakness with an alarmed cable section, a declining transformer with skipped inspections, tree outages on overdue
vegetation spans, the Storm Darragh fault pattern), with evidence, next to a no-LLM baseline. The scenarios are named
only in `eval.py`; prompts and tools never mention them.

**Real network layer.** An optional overlay of RealityUAV's mission-optimiser outputs on the real Herefordshire
network (OpenStreetMap, ODbL): 3,387 km of line, 356 hubs, 2,432 sorties, with a stats card. Shown as produced; not
recomputed here.

## Run it

Needs: macOS/Linux, [uv](https://docs.astral.sh/uv/), a TuringDB 3.1 server on `localhost:6666` with the
`energy_grid` graph loaded (from the Orchestra datasets repo: `./start.sh`), and an Anthropic API key in `.env`:

```bash
echo "ANTHROPIC_API_KEY=..." > .env     # never committed
uv sync
scripts/dev.sh                          # API + web app on http://127.0.0.1:8000
```

Open http://127.0.0.1:8000 and press **Run storm**.

- **Replay** (default) plays a recorded live run with its real agent output, re-timed by phase so the agents finish
  in about 80 s and the human's choice fits inside 100 s. **Presenter** mode (on by default) captions each phase,
  switches to the tab that matters and opens the top risk's knock-on path; **Pause** / **Step** (Space / →) hold or
  advance the story on the server, so the clock and the TuringDB writes stay in step.
- **Live** runs the agents now (about 65 s). **Draw storm** (live only) lets you click your own storm track.
- **Approve** (two clicks) does a real TuringDB write in both modes: it submits that plan's change into main and
  deletes the other.
- `VOICEOVER.md` is a timed narration script for a 2-minute recording of the replay.

URL options: `?autorun=1` starts a run on load; `?mock=1` runs a scripted offline event stream (UI development only).

Tests: `uv run pytest -q` (58 tests; no API calls; write-back tests use unsubmitted changes and delete them).

Housekeeping: each run leaves its two plan changes open until one is approved. `scripts/cleanup_changes.py` lists the
unsubmitted changes that contain Linesight's own nodes (never anyone else's); add `--delete` to remove them. Run it
before starting the server.

## How it is built

```
web/                    vanilla ES modules on the gridops kit (three.js map, tailsitter drone, theme, panels)
src/storm_desk/
  api.py                FastAPI: REST + server-sent events; serves web/
  orchestrator.py       Watch → Risk → per variant: Mission → findings → Restore → Dispatch → write-back
  agents/               base.py (Messages API tool loop, budgets, fallbacks) + one module per agent
  tools/                the agents' tools
  scoring.py            risk model: p_fail, consequence, restorability, £ exposure, graph paths, flags
  planning.py           sorties under the energy budget, sensors, findings, back-feed, dispatch, metrics
  storm.py, network.py  preset storm and gust field; network snapshot for the map
  writeback.py          one TuringDB change per plan variant; approve = submit, reject = delete
  replay.py, events.py  recorded runs and the event bus
  eval.py, realnet.py   hidden-scenario scoring; real-network layer
```

Design notes: [PLAN.md](PLAN.md) (architecture and contracts), [DECISIONS.md](DECISIONS.md) (every decision and why),
[DATA_NOTES.md](DATA_NOTES.md) (what the graph holds and what we use), [PROGRESS.md](PROGRESS.md).

## What existed before today

Built today at the Orchestra hackathon, on top of three things that existed beforehand:

- **gridops kit** (RealityUAV's own): the three.js 3D map component, the quad-rotor tailsitter VTOL model with fixed
  wings and its flight animation, light/dark theme, panels and time bar. Copied unchanged into `web/kit/`.
- **j25-herefordshire outputs** of RealityUAV's mission optimiser on the real Herefordshire network (hubs, routes, work
  units; OpenStreetMap data © OpenStreetMap contributors, ODbL). Displayed, not reproduced.
- **The Orchestra datasets and TuringDB**: the fictional `energy_grid` graph (Severn Vale Power Networks) served by
  TuringDB 3.1.

Everything in `src/`, `web/` (outside `web/kit/`), `tests/` and the docs was written today.

## Licences and credits

three.js (MIT), Archivo and IBM Plex Mono (SIL OFL 1.1), loaded from CDNs at run time. Real-network layer: OpenStreetMap
data © OpenStreetMap contributors, ODbL 1.0. The energy_grid data, network, people and companies are fictional.
