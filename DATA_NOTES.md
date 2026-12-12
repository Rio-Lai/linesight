# Data notes: energy_grid (Severn Vale Power Networks, fictional)

TuringDB 3.1 at localhost:6666, graph `energy_grid`, 100,370 nodes / 283,840 edges. "Today" in the graph is 2 Dec 2026.
Supply edges point upstream (`FED_FROM`); a blast radius walks them backwards. `health_index` is CNAIM, higher is worse
(HI1 good … HI5 end of life). Customers/service points are a ~1 in 70 sample; use `customers_served` for totals.

## What each node type holds, and whether we use it

| Label | Holds | Used by |
|---|---|---|
| `OverheadLineSegment` (1,182: 792 × 11 kV, 282 × 33 kV, 108 × 132 kV) | one point per span (`lat`,`lon`), `seq` along its parent, `health_index`, `hi_band`, `construction`, `year_installed`, `length_km` | map, Watch, Risk, Mission |
| `CableSegment` (1,709) | same shape, underground; has lat/lon | map (thin), Risk N-1 check (Bromyard weak point is a cable section) |
| `HVFeeder` (417, 304 with overhead spans) | `customers_served`, `rating_mva`, `urban`; `-FED_FROM->` primary; `-HAS_SEGMENT->` spans | Risk consequence, Restore |
| `Circuit33kV` / `Circuit132kV` (129 / 24) | `rating_mva`; `HAS_SEGMENT`; primary `-FED_FROM->` c33 `-FED_FROM->` BSP | Risk N-1 |
| `PrimarySubstation` (73) | `lat`,`lon`, `firm_capacity_mw`, `headroom_mw`, `peak_utilisation_pct`, `customers_served` | Risk, Restore headroom, Mission hubs |
| `BulkSupplyPoint` (12), `GridSupplyPoint` (4) | `lat`,`lon`, `customers_served` | map, paths |
| `SecondarySubstation` (4,660) | `customers_served`, `TEED_FROM` a segment | Risk (customers per span), not drawn |
| `NormallyOpenPoint` (321; 179 remote) | `state` open, `remote_controlled`; `CONNECTS` two feeders/circuits | Restore |
| `VegetationSurvey` (770: 319 overdue, 77 cut_due) | `status`, `clearance_m`, `required_clearance_m`, `ash_dieback`, `next_cut_due`; `ON_SEGMENT` | Risk, Mission (LiDAR) |
| `Fault` (1,224) / `Outage` (1,605) | `cause`, `occurred_at`; `ON_ASSET`, `CAUSED`, `DURING` WeatherEvent; `ATTRIBUTED_TO` VegetationSurvey | Risk history (storm/vegetation faults per span) |
| `WeatherEvent` (2) | Storm Darragh (cat 2), July 2025 lightning cluster | Risk history |
| `SensorChannel` (569) | `measure`, `last_value`, `threshold`, `alarm`, `alarm_since`; `FOR_ASSET` | Risk (alarms on circuit sections and transformers) |
| `HealthIndexScore` (3,584) | quarterly `health_index`, `pof`; `NEXT_SCORE` | Risk (trend) |
| `Inspection` (5,228) | `status` completed/deferred/skipped, `skip_reason`; `INSPECTED` substation/circuit/transformer (none on spans) | Risk (skipped inspections) |
| `Transformer` (166; 129 primary) | `health_index`, `hi_band`, `year_installed`; `LOCATED_AT` substation | Risk primary-asset check |
| `Customer`, `PSRRegistration`, `PSRNeed` | sampled customers, PSR needs (`critical`) | Risk (PSR counts), Dispatch (generators) |
| `GSPayment` (397), `IISImpact` (65), `IISPeriod` (3) | £ amounts, CML, penalties | £ exposure model (GS rates, £/CML) |
| `Crew` (39) / `Depot` (8, lat/lon) / `Vehicle` (84, 16 `MobileGenerator`) | crew `kind`, `BASED_AT` depot | Dispatch, Mission hubs |
| `SparePart` (34) | `stock`, `lead_time_weeks`, `critical` | Dispatch |
| `WorkOrder` (2,295) | `kind`, `status`, `priority`; `FOR_ASSET`, `ASSIGNED_CREW`, `USES_PART` | Dispatch (drafts, same shape) |
| Enterprise layer: `Agent`/`AgentAction` (none yet), `ProcessStep` (e.g. `fr_backfeed`, `veg_prioritise`), `Role`, `Employee`, `Control`, `Regulation` | write-back targets | writeback.py |
| Ownership, flexibility, connections, cyber, PPAs | other stories | not used |

## Findings from probing (14:20)
- **Every substation has lat/lon** (GSP, BSP, primary and secondary), as do generation sites and depots. The brief
  expected most substations without coordinates; we keep a centroid-of-segments fallback in network.py anyway.
- Segments are points, not polylines. Lines are drawn as the parent's upstream substation followed by its spans in `seq`.
- Inspections never target spans; they target substations, circuits and transformers.
- Storm Darragh: 95 outages, faults on 69 distinct overhead spans (storm damage 53, vegetation 42), mostly Herefordshire
  and west Gloucestershire. The July 2025 lightning cluster adds 28 span faults.
- Sensor alarms in the whole graph: exactly two (the Bromyard 33 kV cable section PD, Pershore T2 DGA acetylene).
- Bromyard primary (52.19, -2.49): circuit 1 = OHL, **cable section 2 (HI 8.9, PD alarm)**, OHL, OHL; circuit 2 = cable,
  OHL, OHL. Pershore primary (52.12, -2.08): 4 skipped inspections, T2 HI5.
- 784 overhead spans have secondaries teed from them (195,840 customers).

## Versioning (tested 14:25, in unsubmitted changes only; main untouched)
- `new_change()` returns an int id; only one change per client at a time (`checkout("main")` before opening another).
- Several changes can be open at once and are isolated from each other and from main.
- Changes are server-side: a second client can `checkout(change_id)` and see the same writes.
- Inside a change, new nodes are invisible to `MATCH` until `COMMIT` (as documented).
- `CHANGE LIST` lists open changes; `CHANGE DELETE` (with the change checked out) discards it; `CHANGE SUBMIT` merges.
- Change 1 already existed before we started; we leave it alone.
→ Branch-per-plan-variant is workable. See DECISIONS.md D3.
