# Linesight by RealityUAV: plan

**Linesight by RealityUAV** is an agent control room for power-network operations: AI agents do the work, a human
controller stays in charge. Today's demo scenario is **Storm Severn** (a fictional preset): a storm crosses the fictional Severn Vale Power Networks area. Five agents work out
what is at risk, who loses supply, where to fly drones, how to back-feed and who to send. A human controller compares
two plan variants and approves one, which merges it into the TuringDB graph. Code freeze 18:15; no new features after 17:00.

## Demo path (the 2-minute story, about 90 s of it automated)

1. Open http://127.0.0.1:8000 (Linesight). Dark 3D map of the network, segments coloured by health. Mode switch: Replay (default) / Live.
2. Press **Run storm**. The storm front sweeps SW→NE. **Watch** lists the spans in its path, which pulse as it passes.
3. **Risk** (the star) ranks what matters: each item has a £ exposure, customers and PSR customers, and the graph path
   that justifies it (segment → feeder/circuit → primary → customers/PSR). Clicking an item lights up the path on the
   map and in the side graph view.
4. **Mission** puts hubs on the map and drones fly sorties to the top-risk spans; each sensor choice has a reason.
   Findings pop up where damage is found.
5. **Restore** proposes back-feeds through normally-open points with headroom checks; **Dispatch** drafts work orders
   (crew, depot, parts, mobile generators for PSR customers).
6. Two plan variants arrive in the **approval queue**: "Protect vulnerable customers first" vs "Minimise customer
   minutes lost", side by side (£, customers restored, PSR protected, CML). Each lives on its own TuringDB change.
7. Controller presses **Approve** on one: its change is submitted (merged into main), the other is deleted. The audit
   trail shows every action: which agent, why, approved by whom, change id and commit.
8. Optional: **Eval** button scores how many hidden scenarios the agents surfaced unaided. **Real network** toggle shows
   the Herefordshire optimiser outputs with a stats card.

## Architecture

```
web/ (vanilla ES modules on the gridops kit, served by FastAPI)  <-- SSE /api/stream, REST /api/*
src/storm_desk/ (FastAPI, uv, Python 3.12)
  config.py        .env loading, model ids, aircraft placeholders, constants
  db.py            TuringDB access: read client (main) + writer client, each behind a lock; read-only guard
  geo.py           lat/lon <-> map units, haversine
  network.py       network snapshot for the map (cached to data/cache/network.json)
  storm.py         preset storm (track + gust field over time); segments in path
  scoring.py       deterministic risk signals and scores (Cypher-backed); £ exposure model
  tools/           agent tools (thin, JSON-in/JSON-out wrappers over db/scoring/planning)
  planning.py      mission planner (hubs, sorties, energy budget, sensors), restore, dispatch (deterministic cores)
  agents/          base.py (Claude tool loop + event emission); watch, risk, mission, restore, dispatch
  events.py        event bus, SSE fan-out, run recorder
  orchestrator.py  runs the story: Watch → Risk → Mission → (findings) → Restore → Dispatch, per variant
  writeback.py     one TuringDB change per plan variant; approve = CHANGE SUBMIT, reject = CHANGE DELETE
  replay.py        record a live run to data/replay/demo_run.json; replay it paced to ~90 s
  realnet.py       simplified j25 Herefordshire layer + stats (cached)
  eval.py          hidden-scenario scoring + report
  api.py           FastAPI app; serves web/
scripts/dev.sh     one command: uv run uvicorn storm_desk.api:app --port 8000 (serves web too)
tests/             pytest; test_risk.py proves Risk finds Bromyard and Pershore
```

Principle: **deterministic tools do the maths, agents do the reasoning and the explaining.** Each agent is a short
tool-calling loop (Messages API, `tool_choice: auto`, at most ~6 turns). Tools return compact JSON. Every number on
screen comes from a tool, never from the model's imagination. Agents choose what to look at, rank, justify and
write the "why" text the feed shows. If the API fails mid-run, the orchestrator falls back to the deterministic result
and says so in the feed (the demo never dies).

Models: Watch, Mission, Restore, Dispatch `claude-haiku-5-5` (effort low); Risk `claude-sonnet-5-5` (effort medium).

## Shared contracts (builders must keep to these)

### Map projection (geo.py, mirrored in web/js/geo.js)
Origin lat0 = 52.0, lon0 = -2.45. 1 map unit = 10 m.
`x = (lon - lon0) * 111320 * cos(lat0 rad) / 10`, `z = -(lat - lat0) * 110540 / 10` (x east, z south, kit convention).
Region is about ±5,500 units; use map extent 6,500.

### GET /api/network → data/cache/network.json
```json
{
  "generated_at": "...", "projection": {"lat0": 52.0, "lon0": -2.45, "metres_per_unit": 10},
  "substations": [{"sid","name","kind":"gsp|bsp|primary","lat","lon","customers_served","headroom_mw","firm_capacity_mw"}],
  "lines": [{"sid":"fdr:246","name","kind":"hv_feeder|c33|c132","voltage":"11kV","from_sid":"pss:...",
             "customers_served", "segments":["fdr:246:seg1", ...], "coords":[[lat,lon], ...]}],
  "segments": [{"sid","name","code","line_sid","seq","type":"ohl|cable","voltage","lat","lon","health_index","hi_band",
                "length_km","year_installed","construction","veg_status":null|"compliant|cut_due|overdue",
                "alarm":false,"storm_faults":0}],
  "depots": [{"sid","name","lat","lon"}],
  "nops": [{"sid","code","lat","lon","remote_controlled","connects":["fdr:1","fdr:2"]}]
}
```
Line polylines: start at the upstream substation (feeder's primary; circuit's upstream BSP/GSP), then segment points by
`seq`. Secondary substations are NOT sent (4,660; too many). NOP lat/lon = midpoint of the two feeders' nearest ends.

### SSE GET /api/stream?run_id=… (also recorded verbatim into replays)
Every event: `{"seq": int, "t": float seconds since run start, "type": str, ...payload}`.

| type | payload |
|---|---|
| `run.started` | `run_id, mode ("live"/"replay"), storm{name, start_iso, end_iso, story_seconds}, variants[{id,name}]` |
| `storm.track` | `track[{t, lat, lon, radius_km, peak_gust_ms, heading_deg}]` (t in story seconds, 0..90) |
| `agent.status` | `agent ("watch"/"risk"/"mission"/"restore"/"dispatch"/"controller"), state ("idle"/"thinking"/"tool"/"done"/"error"), text` |
| `agent.log` | `agent, kind ("thought"/"tool_call"/"tool_result"/"decision"/"fallback"), text, why?, tool?, cypher?` |
| `watch.result` | `segments[{sid, t_hit, gust_ms}]`, `summary{count, by_voltage{}}` |
| `risk.item` | `item{rank, id, kind ("span"/"circuit_n1"/"primary_asset"), title, sids[], score, p_fail, customers, psr_customers, gbp{gs, iis, total}, reasons[str], path[{sid, label, name}], path_edges[str]}` |
| `risk.done` | `items[...] , narrative` |
| `mission.plan` | `variant, hubs[{id, name, kind ("depot"/"substation"), lat, lon}], sorties[{id, hub_id, order, waypoints[{lat, lon, sid}], energy_wh, share_of_usable, time_min, sensors[{sid, sensor, reason}]}], aircraft{hover_w, cruise_w, usable_wh, placeholder: true}` |
| `drone.finding` | `variant, sortie_id, sid, finding ("damage"/"vegetation_contact"/"clear"), severity ("high"/"medium"/"low"), note` |
| `restore.plan` | `variant, plans[{damaged_sid, feeder_sid, feeder_name, customers, steps[{seq, action, nop, to_feeder, to_primary, headroom_mw, load_mw, ok}], customers_restored, residual_customers, psr_residual}]` |
| `dispatch.plan` | `variant, work_orders[{code, kind, priority, sid, crew{sid,name}, depot{sid,name}, eta_min, parts[{name, qty, stock, lead_time_weeks}], generator{sid,name}?, psr_customers, reason}]` |
| `plan.variant` | `variant{id, name, objective, metrics{customers_off, customers_restored_1h, psr_protected, cml_expected, gbp_expected, sorties, work_orders, generators}, change_id, status ("proposed")}` |
| `plan.written` | `variant_id, change_id, nodes_written` |
| `approval.done` | `variant_id, approved_by, change_id, commit, rejected[{variant_id, change_id}]` |
| `story.phase` | `phase ("storm"/"watch"/"risk"/"risk_top"/"mission"/"findings"/"restore"/"dispatch"/"plans"/"approved"), caption, item_id? (risk_top: rank-1 item id)`. Captions are generic one-liners (see `events.CAPTIONS`); `t` is story time (excludes replay pauses) |
| `db.stats` | `queries, ms_total` (TuringDB reads made so far in this run, cumulative; emitted after each agent finishes). `agent.log` tool_result lines also carry `queries` |
| `run.done` | `run_id, duration_s` |

### REST
`GET /api/network`, `GET /api/storm/preset`, `POST /api/run {mode:"live"|"replay"}` → `{run_id}`,
`GET /api/stream?run_id=`, `GET /api/plans`, `POST /api/plans/{variant_id}/approve {approved_by}`,
`GET /api/audit`, `POST /api/eval` → report, `GET /api/realnet` (simplified GeoJSON + stats), `GET /api/health`.

### Write-back (writeback.py)
One TuringDB change per plan variant, opened when the variant is complete. New labels, all with `sid`, `name`,
`plan_id`, `run_id`: `DroneHub`, `Sortie`, `Finding`, `SwitchingPlan`, `WorkOrder` (status `draft`), `AgentAction`
(`review_status: "pending_review"`), and `Agent` (registered once; reuse if already on main).
Edges: `DroneHub-AT->Depot|Substation`, `Sortie-FROM_HUB->DroneHub`, `Sortie-INSPECTS->Segment`,
`Finding-ON_SEGMENT->Segment`, `Finding-FROM_SORTIE->Sortie`, `SwitchingPlan-OPERATES->NormallyOpenPoint`,
`SwitchingPlan-RESTORES->HVFeeder`, `WorkOrder-FOR_ASSET->Segment`, `WorkOrder-ASSIGNED_CREW->Crew`,
`WorkOrder-USES_PART->SparePart`, `AgentAction-TAKEN_BY->Agent`, `AgentAction-ON->record`, `AgentAction-CITES->evidence`.
Approve: checkout the change, create `ControllerDecision {approved_by, at, rationale}` and set `review_status`
on its actions, `CHANGE SUBMIT`; every other variant's change: `CHANGE DELETE`. COMMITs inside a change only between
phases where later statements must match nodes created earlier (≤ 6 commits per approved plan).

### Storm preset
Fictional "Storm Severn (demo preset)", 14 Dec 2026 03:00 to 15:00, story time 0 to 90 s. Track SW→NE across the area
(roughly Forest of Dean → Bromsgrove). Gust field: peak ~38 m/s at the core, decaying with distance; a span is "in the
path" when its max gust ≥ 24 m/s. The preset track must put both Bromyard primary's 33 kV circuits and Pershore
primary's 11 kV feeders inside the path (checked by a test), plus most of Herefordshire.

### Risk model (scoring.py), all generic: no scenario names in code or prompts
- p_fail per span = f(gust exposure, health_index, vegetation status (overdue ×, ash dieback ×), past storm/vegetation
  faults on the span (Darragh and other weather events), construction/age).
- Consequence: customers downstream (feeder `customers_served`; for 33 kV, the primary's customers only if N-1 is
  compromised), PSR customers (sampled count ×70 scale noted), GS exposure (GS2 £95 domestic / £150 non-domestic,
  GS2 severe-weather rules), IIS (£/CML from the graph's IISImpact penalty ratio).
- Circuit N-1 check: a primary whose circuits are in the path **and** whose other circuit has an alarm/HI5 section or is
  single-circuit → `circuit_n1` item, consequence = whole primary.
- Primary asset check: primaries in the path whose transformers have HI5, a sensor alarm, rising health and skipped
  inspections → `primary_asset` item.
- Every item carries `path` (the graph walk) and `reasons` that cite node codes.

### Aircraft (placeholders, labelled as such everywhere)
hover 767 W, cruise 175 W, usable 216 Wh, cruise 20 m/s, 2 min hover per inspected span, 15% reserve.

### Hidden scenarios (eval.py)
1. Bromyard cascade: Risk surfaces the Leominster–Bromyard N-1 weakness (c33:73 / pss:bromyard) or cites the
   PD-alarmed cable section.
2. Pershore T2: Risk surfaces Pershore primary's transformer with skipped inspections.
3. Tree outages on overdue vegetation spans: ≥3 top-20 items cite an overdue vegetation survey with past tree faults.
4. Storm Darragh pattern: ≥3 top-20 items cite past storm faults on the same spans (Darragh).
Score = n/4 with evidence per scenario. Prompts and code never name these scenarios; eval.py is the only place.

## Milestones (times today)

| # | Due | Content | Owner |
|---|---|---|---|
| 0 | 14:35 | Docs read, versioning tested, DATA_NOTES/PLAN/DECISIONS/PROGRESS, scaffold, first commit | lead |
| 1 | 15:10 | db/geo/network/storm/scoring + Watch & Risk agents; test Risk finds Bromyard & Pershore | builder A |
| 1b | 15:10 | API, SSE events, recorder/replay, orchestrator skeleton, real-network layer | builder B |
| 2 | 15:50 | Frontend on the kit: map, segments, storm, risk list, graph path view, activity feed | builder C |
| 3 | 16:50 | Mission + Restore + Dispatch, drones flying, variants, approve/merge, audit trail | builders |
| 4 | 17:15 | Eval mode, polish, replay recording | builders + lead |
| 5 | 17:45 | README, screenshots, final commit | lead |

Each milestone: Opus reviewer (medium effort) checks against this plan before the commit.
Scope cuts if a milestone slips 20 min, in order: Dispatch generators, eval mode, real-network layer.
Never cut: visuals, demo replay.

## Agent interface (agents/base.py, owned by builder A; everyone codes against this)

```python
@dataclass
class Tool:
    name: str; description: str; input_schema: dict; fn: Callable[..., Any]   # fn(**input) -> JSON-able

@dataclass
class AgentResult:
    final: dict | None        # the input of the agent's `submit_*` tool call (its structured answer)
    text: str                 # last assistant text, if any
    tool_calls: list[dict]    # [{tool, input, ms}]
    used_fallback: bool       # True if the API failed and `fallback()` produced `final`

def run_agent(*, agent: str, model: str, effort: str, system: str, user: str, tools: list[Tool],
              submit: Tool, emit: Callable[[dict], None], fallback: Callable[[], dict] | None = None,
              max_turns: int = config.AGENT_MAX_TURNS) -> AgentResult
```
The agent finishes by calling its `submit` tool (strict schema); the loop stops there. `emit` receives event dicts
without `seq`/`t` (the bus adds them): `agent.status` on start/each tool/done, `agent.log` for each tool call
(`kind: tool_call`, with the Cypher when the tool ran one), each short reasoning text (`kind: thought`), and the
decision (`kind: decision`, with `why`). No API key, API error or turn limit → `fallback()` (deterministic), logged as
`kind: fallback`.

Agent modules, each with `run(..., emit) -> dict` returning the event payload shapes above:
`watch.run(storm, emit)`, `risk.run(watch_result, emit)`, `mission.run(risk_result, variant, emit)`,
`restore.run(findings, variant, emit)`, `dispatch.run(findings, restore_plan, variant, emit)`.
Deterministic `planning.simulate_findings(mission_plan, risk_result) -> list[finding]` sits between Mission and Restore
(seeded, so a replay and a live run agree).
Variants: `config.VARIANTS` (`psr_first`, `min_cml`) with weights.
