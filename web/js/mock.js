// Offline harness (?mock=1): a synthetic network if the API has none, a plausible event sequence derived from the
// network, and fake REST answers. Everything here is PLACEHOLDER data for developing the UI; nothing is real.
import { toXZ, toLatLon } from "./geo.js";

let NET = null, IDX = null;
export function setNetwork(net, idx) { NET = net; IDX = idx; }

// ------------------------------------------------------------------ synthetic network
function rng(seed) { let s = seed >>> 0; return () => ((s = (Math.imul(s, 1664525) + 1013904223) >>> 0) / 4294967296); }

export function syntheticNetwork() {
  const R = rng(7);
  const subs = [
    ["gsp:severn", "Severn GSP", "gsp", 52.0, -2.4], ["bsp:leominster", "Leominster BSP", "bsp", 52.23, -2.74], ["bsp:worcester", "Worcester BSP", "bsp", 52.2, -2.2],
    ["pss:bromyard", "Bromyard", "primary", 52.19, -2.51], ["pss:pershore", "Pershore", "primary", 52.11, -2.08], ["pss:ledbury", "Ledbury", "primary", 52.04, -2.42],
    ["pss:hereford", "Hereford", "primary", 52.06, -2.72], ["pss:ross", "Ross", "primary", 51.91, -2.58], ["pss:malvern", "Malvern", "primary", 52.11, -2.33],
    ["pss:droitwich", "Droitwich", "primary", 52.27, -2.15], ["pss:kington", "Kington", "primary", 52.2, -3.02], ["pss:tenbury", "Tenbury", "primary", 52.31, -2.59],
    ["pss:evesham", "Evesham", "primary", 52.09, -1.95], ["pss:upton", "Upton", "primary", 52.06, -2.21], ["pss:bewdley", "Bewdley", "primary", 52.38, -2.32],
  ].map(([sid, name, kind, lat, lon]) => ({ sid, name, kind, lat, lon, customers_served: kind === "primary" ? 4000 + Math.floor(R() * 9000) : 0, headroom_mw: 4 + R() * 8, firm_capacity_mw: 20 }));
  const S = Object.fromEntries(subs.map((s) => [s.sid, s]));
  const lines = [], segments = [];
  const hotspots = [[52.19, -2.51], [52.11, -2.08]];
  const hiAt = (lat, lon) => {
    let h = 1 + R() * 2.2;
    for (const [a, b] of hotspots) h += Math.max(0, 1 - Math.hypot(lat - a, lon - b) / 0.12) * 2.2 * R();
    return Math.min(5, h);
  };
  function mkLine(sid, name, kind, voltage, from, pts, cust) {
    const segs = pts.slice(1).map((p, j) => {
      const sg = `${sid}:seg${j + 1}`;
      segments.push({ sid: sg, name: `${name} span ${j + 1}`, code: `${sid.split(":")[1]}/${j + 1}`, line_sid: sid, seq: j + 1, type: R() < 0.18 ? "cable" : "ohl", voltage,
        lat: p[0], lon: p[1], health_index: hiAt(p[0], p[1]), hi_band: null, length_km: 0.3 + R() * 0.6, year_installed: 1960 + Math.floor(R() * 60),
        construction: "wood pole", veg_status: R() < 0.2 ? "overdue" : R() < 0.4 ? "cut_due" : "compliant", alarm: false, storm_faults: R() < 0.1 ? 1 : 0 });
      return sg;
    });
    lines.push({ sid, name, kind, voltage, from_sid: from, customers_served: cust, segments: segs, coords: pts });
  }
  const link = (a, b, n, jit = 0.012) => {
    const pts = [[S[a].lat, S[a].lon]];
    for (let i = 1; i <= n; i++) {
      const k = i / n;
      pts.push([S[a].lat + (S[b].lat - S[a].lat) * k + (i < n ? (R() - 0.5) * jit : 0), S[a].lon + (S[b].lon - S[a].lon) * k + (i < n ? (R() - 0.5) * jit : 0)]);
    }
    return pts;
  };
  mkLine("c132:1", "Severn–Leominster 132 kV", "c132", "132kV", "gsp:severn", link("gsp:severn", "bsp:leominster", 8), 0);
  mkLine("c132:2", "Severn–Worcester 132 kV", "c132", "132kV", "gsp:severn", link("gsp:severn", "bsp:worcester", 6), 0);
  const parent = { bromyard: "bsp:leominster", hereford: "bsp:leominster", kington: "bsp:leominster", tenbury: "bsp:leominster", pershore: "bsp:worcester", droitwich: "bsp:worcester", evesham: "bsp:worcester", upton: "bsp:worcester", bewdley: "bsp:worcester", malvern: "bsp:worcester", ledbury: "bsp:leominster", ross: "bsp:leominster" };
  let ci = 70;
  for (const p of subs.filter((s) => s.kind === "primary")) {
    const key = p.sid.split(":")[1];
    const n = key === "bromyard" ? 2 : 1;
    for (let k = 0; k < n; k++) mkLine(`c33:${ci++}`, `${S[parent[key]].name.split(" ")[0]}–${p.name} 33 kV${n > 1 ? " " + "AB"[k] : ""}`, "c33", "33kV", parent[key], link(parent[key], p.sid, 5 + k, 0.02), 0);
    const nf = 4 + Math.floor(R() * 3);
    for (let f = 0; f < nf; f++) {
      const sid = `fdr:${ci++}`;
      let [la, lo] = [p.lat, p.lon];
      let ang = R() * Math.PI * 2;
      const pts = [[la, lo]];
      const m = 7 + Math.floor(R() * 7);
      for (let i = 0; i < m; i++) { ang += (R() - 0.5) * 0.7; la += Math.sin(ang) * 0.011; lo += Math.cos(ang) * 0.017; pts.push([la, lo]); }
      mkLine(sid, `${p.name} 11 kV feeder ${f + 1}`, "hv_feeder", "11kV", p.sid, pts, 300 + Math.floor(R() * 1500));
    }
  }
  const depots = [{ sid: "dep:hereford", name: "Hereford", lat: 52.07, lon: -2.69 }, { sid: "dep:worcester", name: "Worcester", lat: 52.18, lon: -2.18 }, { sid: "dep:ross", name: "Ross", lat: 51.92, lon: -2.6 }];
  const fl = lines.filter((l) => l.kind === "hv_feeder");
  const nops = Array.from({ length: 8 }, (_, i) => { const a = fl[Math.floor(R() * fl.length)]; const e = a.coords[a.coords.length - 1]; return { sid: `nop:${i + 1}`, code: `NOP${i + 1}`, lat: e[0], lon: e[1], remote_controlled: R() < 0.5, connects: [a.sid, fl[(i * 7 + 3) % fl.length].sid] }; });
  return { generated_at: "mock", projection: { lat0: 52, lon0: -2.45, metres_per_unit: 10 }, substations: subs, lines, segments, depots, nops };
}

// ------------------------------------------------------------------ event script
function buildEvents() {
  const R = rng(42);
  const net = NET, idx = IDX;
  const E = [];
  const add = (t, type, p) => E.push({ t, type, ...p });
  const track = [[51.78, -2.98, 0], [51.87, -2.82, 15], [51.97, -2.62, 30], [52.07, -2.42, 45], [52.17, -2.22, 60], [52.27, -2.04, 75], [52.38, -1.84, 90]]
    .map(([lat, lon, t], i) => ({ t, lat, lon, radius_km: 24 + 2 * Math.sin(i), peak_gust_ms: 31 + (i < 5 ? i * 1.6 : 9 - i), heading_deg: 40 }));
  add(0, "run.started", { run_id: "mock", mode: "replay", storm: { name: "Storm Severn (demo preset)", start_iso: "2026-12-14T03:00:00Z", end_iso: "2026-12-14T15:00:00Z", story_seconds: 90 }, variants: [{ id: "psr_first", name: "Protect vulnerable customers first" }, { id: "min_cml", name: "Minimise customer minutes lost" }] });
  add(0.4, "storm.track", { track });
  const st = (t) => { for (let i = 1; i < track.length; i++) if (t <= track[i].t) { const a = track[i - 1], b = track[i], k = (t - a.t) / (b.t - a.t); return { lat: a.lat + (b.lat - a.lat) * k, lon: a.lon + (b.lon - a.lon) * k, r: a.radius_km + (b.radius_km - a.radius_km) * k }; } return { ...track[6], r: 24 }; };
  const hits = [];
  const samples = Array.from({ length: 181 }, (_, i) => { const t = i * 0.5, s = st(t); return { t, ...toXZ(s.lat, s.lon), r: s.r * 100 }; });
  for (const s of idx.segs.values()) {
    let best = null;
    for (const m of samples) { const d = Math.hypot(s.x - m.x, s.z - m.z) / m.r; if (!best || d < best.d) best = { d, t: m.t }; }
    if (best.d < 0.6) hits.push({ sid: s.sid, t_hit: best.t, gust_ms: +(38 * (1 - best.d * 0.55)).toFixed(1) });
  }
  const byV = {};
  for (const h of hits) { const v = idx.segs.get(h.sid).voltage; byV[v] = (byV[v] ?? 0) + 1; }
  add(1, "agent.status", { agent: "watch", state: "thinking", text: "Reading the storm track" });
  add(2, "agent.log", { agent: "watch", kind: "tool_call", tool: "spans_in_path", text: "Querying spans whose peak gust is at least 24 m/s", cypher: "MATCH (s:Segment) ..." });
  add(2.2, "agent.status", { agent: "watch", state: "tool", text: "spans_in_path" });
  add(4.5, "agent.log", { agent: "watch", kind: "tool_result", text: `${hits.length} spans lie in the storm's path` });
  add(5, "watch.result", { segments: hits, summary: { count: hits.length, by_voltage: byV } });
  add(5.3, "agent.log", { agent: "watch", kind: "decision", text: `The front crosses ${hits.length} spans between 05:00 and 14:00; the first reach the south-west feeders at 03:40.`, why: "Spans are listed from the gust field, not estimated by the model." });
  add(5.6, "agent.status", { agent: "watch", state: "done", text: "" });

  // risk items
  const hitSet = new Map(hits.map((h) => [h.sid, h]));
  const cand = [];
  for (const l of net.lines) {
    if (l.kind !== "hv_feeder") continue;
    const segs = l.segments.map((s) => idx.segs.get(s)).filter((s) => hitSet.has(s.sid));
    if (!segs.length) continue;
    const worst = segs.sort((a, b) => b.health_index - a.health_index)[0];
    cand.push({ l, worst, score: worst.health_index * hitSet.get(worst.sid).gust_ms * l.customers_served });
  }
  cand.sort((a, b) => b.score - a.score);
  const c33 = (pid) => net.lines.find((x) => x.kind === "c33" && x.coords.at(-1)[0] === idx.subs.get(pid).lat);
  const items = cand.slice(0, 8).map(({ l, worst }, i) => {
    const prim = idx.subs.get(l.from_sid), cir = c33(prim.sid);
    const cust = l.customers_served, psr = Math.round(cust * (0.06 + R() * 0.08));
    const gs = Math.round(cust * 0.12 * 95 * (0.4 + R() * 0.5)), iis = Math.round(cust * (20 + R() * 40));
    return { id: `risk:${worst.sid}`, kind: "span", title: `${worst.name}, ${l.name}`, sids: [worst.sid], score: gs + iis, p_fail: +(0.35 + R() * 0.5).toFixed(2), customers: cust, psr_customers: psr,
      gbp: { gs, iis, total: gs + iis }, reasons: [`${worst.hi_band ?? "HI" + Math.round(worst.health_index)} ${worst.construction}, installed ${worst.year_installed}; peak gust ${hitSet.get(worst.sid).gust_ms} m/s`, `Vegetation ${worst.veg_status}`],
      path: [{ sid: worst.sid, label: worst.code, name: "Span" }, { sid: l.sid, label: l.sid, name: l.name }, { sid: prim.sid, label: prim.sid, name: prim.name + " primary" }, ...(cir ? [{ sid: cir.sid, label: cir.sid, name: cir.name }] : []), { sid: cir?.from_sid ?? "bsp:leominster", label: cir?.from_sid ?? "bsp", name: idx.subs.get(cir?.from_sid)?.name ?? "BSP" }],
      path_edges: ["ON", "FED_BY", "SUPPLIED_BY", "FROM"] };
  });
  const brom = idx.subs.get("pss:bromyard"), bc = net.lines.filter((x) => x.kind === "c33" && x.name.includes("Bromyard"));
  if (bc[0]) items.push({ id: "risk:c33n1", kind: "circuit_n1", title: `${bc[0].name}: N-1 weakness`, sids: [bc[0].sid], score: 0, p_fail: 0.55, customers: brom.customers_served, psr_customers: 610,
    gbp: { gs: 310000, iis: 680000, total: 990000 }, reasons: ["Both circuits in the path; circuit B has an alarmed cable section, so one trip leaves the primary on a single circuit"],
    path: [{ sid: bc[0].sid, label: bc[0].sid, name: bc[0].name }, { sid: brom.sid, label: brom.sid, name: "Bromyard primary" }, { sid: "bsp:leominster", label: "bsp", name: "Leominster BSP" }], path_edges: ["SUPPLIES", "FROM"] });
  const per = idx.subs.get("pss:pershore");
  items.push({ id: "risk:t2", kind: "primary_asset", title: "Pershore primary: transformer T2", sids: [per.sid], score: 0, p_fail: 0.41, customers: per.customers_served, psr_customers: 740,
    gbp: { gs: 220000, iis: 540000, total: 760000 }, reasons: ["HI5 transformer, sensor alarm, rising health and two skipped inspections"],
    path: [{ sid: per.sid, label: per.sid, name: "Pershore primary" }, { sid: "bsp:worcester", label: "bsp", name: "Worcester BSP" }], path_edges: ["FED_BY"] });
  items.sort((a, b) => b.gbp.total - a.gbp.total).forEach((it, i) => { it.rank = i + 1; it.score = it.gbp.total; });
  add(7, "agent.status", { agent: "risk", state: "thinking", text: "Scoring spans in the path" });
  add(8, "agent.log", { agent: "risk", kind: "tool_call", tool: "score_spans", text: "Scoring failure probability and consequence for every span in the path" });
  add(8.2, "agent.status", { agent: "risk", state: "tool", text: "score_spans" });
  add(11, "agent.log", { agent: "risk", kind: "thought", text: "Several feeders look alike on gust alone; weighting by customers downstream and PSR sharpens the order." });
  items.forEach((it, i) => {
    add(13 + i * 1.7, "risk.item", { item: it });
    if (i % 2 === 0) add(13.2 + i * 1.7, "agent.log", { agent: "risk", kind: "decision", text: `#${it.rank}: ${it.title}. ${it.customers.toLocaleString("en-GB")} customers, ${it.psr_customers} PSR.`, why: it.reasons[0] });
  });
  items.slice(0, 2).forEach((it, i) => { it.act_now = true; it.action = i ? "Pre-position a generator at the primary" : "Send a crew to inspect before the front arrives"; it.flags = ["alarm", "single_circuit"]; it.psr_customers_est = it.psr_customers; });
  add(11.5, "agent.log", { agent: "risk", kind: "thought", text: "Checking whether the second circuit can carry the load." });
  add(28, "risk.done", { items, narrative: "mock" });
  add(28.2, "agent.status", { agent: "risk", state: "done", text: "" });

  // mission
  const hubs = [{ id: "h1", name: "Hereford depot", kind: "depot", lat: 52.07, lon: -2.69 }, { id: "h2", name: "Worcester depot", kind: "depot", lat: 52.18, lon: -2.18 }, { id: "h3", name: "Bromyard primary", kind: "substation", lat: brom.lat ? toLatLon(brom.x, brom.z).lat : 52.19, lon: toLatLon(brom.x, brom.z).lon }];
  const top = items.slice(0, 8);
  const sorties = [0, 1, 2, 3].map((i) => {
    const pair = top.filter((_, k) => k % 4 === i);
    const hub = hubs[i % 3];
    return { id: `s${i + 1}`, hub_id: hub.id, order: i, waypoints: pair.map((p) => { const q = idx.resolve(p.sids[0]); return { ...toLatLon(q.x, q.z), sid: p.sids[0] }; }), energy_wh: 118 + i * 9, share_of_usable: 0.55 + i * 0.05, time_min: 24 + i * 3,
      sensors: pair.map((p) => ({ sid: p.sids[0], sensor: i % 2 ? "thermal + RGB" : "RGB zoom", reason: "Look for conductor damage and tree contact" })) };
  });
  add(30, "agent.status", { agent: "mission", state: "thinking", text: "Placing hubs" });
  add(31, "agent.log", { agent: "mission", kind: "decision", text: "Hubs at Hereford and Worcester depots plus Bromyard primary: every top-8 span is within one battery's range.", why: "Aircraft figures are placeholders (216 Wh usable, 15% reserve)." });
  add(33, "mission.plan", { variant: "psr_first", hubs, sorties, aircraft: { hover_w: 767, cruise_w: 175, usable_wh: 216, placeholder: true } });
  add(33.2, "agent.status", { agent: "mission", state: "done", text: "" });
  const kinds = ["damage", "vegetation_contact", "clear", "damage", "vegetation_contact", "clear", "damage", "clear"];
  const notes = { damage: "Conductor down across the lane", vegetation_contact: "Ash limb on the line", clear: "No fault visible" };
  top.forEach((p, i) => add(44 + i * 3.2, "drone.finding", { variant: "psr_first", sortie_id: `s${(i % 4) + 1}`, sid: p.sids[0], finding: kinds[i], severity: kinds[i] === "damage" ? "high" : kinds[i] === "clear" ? "low" : "medium", note: notes[kinds[i]] }));
  // restore + dispatch + variants
  const dm = top.filter((p, i) => kinds[i] === "damage" && p.kind === "span");
  const variants = [
    { id: "psr_first", name: "Protect vulnerable customers first", objective: "Restore PSR customers within 30 minutes, generators to all PSR sites", metrics: { customers_off: 6120, customers_restored_1h: 4380, psr_protected: 596, cml_expected: 38.4, gbp_expected: 412000, sorties: 4, work_orders: 6, generators: 5 }, change_id: "chg-0001", status: "proposed" },
    { id: "min_cml", name: "Minimise customer minutes lost", objective: "Maximise customers back on within an hour", metrics: { customers_off: 6120, customers_restored_3h: 5210, psr_protected_est: 402, cml_expected: 29.1, gbp_expected: 366000, sorties: 4, work_orders: 6, generators: 2 }, change_id: "chg-0002", status: "proposed" },
  ];
  add(60, "agent.status", { agent: "restore", state: "thinking", text: "Finding back-feeds" });
  add(61, "agent.log", { agent: "restore", kind: "tool_call", tool: "nop_headroom", text: "Checking headroom through normally-open points" });
  for (const [vi, v] of variants.entries()) {
    add(63 + vi, "restore.plan", { variant: v.id, plans: dm.slice(0, 2).map((p, i) => { const l = idx.lines.get(idx.segs.get(p.sids[0]).line_sid); return { damaged_sid: p.sids[0], feeder_sid: l.sid, feeder_name: l.name, customers: p.customers, steps: [{ seq: 1, action: "Open", nop: "NOP" + (i + 1), to_feeder: l.sid, to_primary: "adjacent", headroom_mw: 3.1, load_mw: 1.4, ok: true }, { seq: 2, action: "Close", nop: "NOP" + (i + 2), to_feeder: "adjacent", to_primary: "adjacent", headroom_mw: 2.2, load_mw: 1.9, ok: true }], customers_restored: Math.round(p.customers * (vi ? 0.92 : 0.78)), residual_customers: Math.round(p.customers * (vi ? 0.08 : 0.22)), psr_residual: vi ? 18 : 2 }; }) });
  }
  add(65, "agent.log", { agent: "restore", kind: "decision", text: "Two back-feed sets drafted: one weights PSR customers, one weights customers per minute.", why: "Every step passes the headroom check at the receiving primary." });
  add(65.5, "agent.status", { agent: "restore", state: "done", text: "" });
  add(66, "agent.status", { agent: "dispatch", state: "thinking", text: "Drafting work orders" });
  for (const [vi, v] of variants.entries()) {
    add(68 + vi, "dispatch.plan", { variant: v.id, work_orders: dm.concat(top.filter((p) => p.kind === "span")).slice(0, 4).map((p, i) => ({ code: `WO-${100 + i}`, kind: i % 2 ? "Tree clearance" : "Repair conductor", priority: i < 2 ? "P1" : "P2", sid: p.sids[0], crew: { sid: `crew:${i}`, name: `Crew ${"ABCD"[i]}` }, depot: { sid: ["dep:hereford", "dep:worcester", "dep:ross"][i % 3], name: hubs[i % 3].name }, eta_min: 40 + i * 15, parts: [{ name: "11 kV conductor, 100 m", qty: 1, stock: 3, lead_time_weeks: 0 }], generator: vi === 0 && i < 2 ? { sid: "gen1", name: "Generator 50 kVA" } : null, psr_customers: p.psr_customers, reason: "Nearest crew with the part in stock" })) });
  }
  add(70, "agent.log", { agent: "dispatch", kind: "decision", text: "Four work orders per plan; generators reserved for PSR sites first.", why: "Mobile generators are limited to five." });
  add(70.5, "agent.status", { agent: "dispatch", state: "done", text: "" });
  variants.forEach((v, i) => add(72 + i, "plan.variant", { variant: v }));
  add(75, "agent.status", { agent: "controller", state: "thinking", text: "Waiting for approval" });
  add(78, "run.done", { run_id: "mock", duration_s: 78 });
  E.sort((a, b) => a.t - b.t);
  E.forEach((e, i) => (e.seq = i));
  MOCK_VARIANTS = variants;
  return E;
}
let MOCK_VARIANTS = [];
const AUDIT = [];

export function play(emit, speed = 1) {
  const evs = buildEvents();
  AUDIT.length = 0;
  const timers = evs.map((e) => setTimeout(() => {
    if (e.type === "agent.log" && e.kind === "decision") AUDIT.push({ agent: e.agent, action: e.text.slice(0, 80), why: e.why, review_status: "pending_review", change_id: null, at: new Date().toISOString() });
    emit(e);
  }, (e.t * 1000) / speed));
  return () => timers.forEach(clearTimeout);
}

// ------------------------------------------------------------------ fake REST
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
export async function rest(path, opts = {}) {
  await wait(120);
  if (path === "/api/run") return { run_id: "mock" };
  if (path === "/api/eval") return { score: 3, total: 4, scenarios: [
    { name: "Circuit N-1 weakness", passed: true, evidence: ["Risk item #2 cites the alarmed cable section on the second 33 kV circuit"] },
    { name: "Primary transformer with skipped inspections", passed: true, evidence: ["Risk item #4 names transformer T2 with two skipped inspections"] },
    { name: "Tree outages on overdue vegetation", passed: true, evidence: ["5 of the top 20 items cite an overdue survey with past tree faults"] },
    { name: "Repeat storm-fault pattern", passed: false, evidence: ["Only 2 of the top 20 items cite past storm faults (needs 3)"] }] };
  if (path === "/api/audit") return AUDIT.slice();
  if (path === "/api/plans") return MOCK_VARIANTS;
  if (path.includes("/approve")) {
    const id = decodeURIComponent(path.split("/")[3]);
    const body = JSON.parse(opts.body ?? "{}");
    const change = MOCK_VARIANTS.find((v) => v.id === id)?.change_id;
    AUDIT.unshift({ agent: "controller", action: `Approved plan ${id}`, why: "Controller decision", review_status: "approved", approved_by: body.approved_by, change_id: change, commit: "a1b2c3d4e5f60718", at: new Date().toISOString() });
    return { variant_id: id, approved_by: body.approved_by, change_id: change, commit: "a1b2c3d4e5f60718", rejected: MOCK_VARIANTS.filter((v) => v.id !== id).map((v) => ({ variant_id: v.id, change_id: v.change_id })) };
  }
  if (path === "/api/realnet") {
    const R = rng(3), routes = [], units = [], hubs = [];
    for (let i = 0; i < 40; i++) { let la = 52.0 + R() * 0.12, lo = -2.78 + R() * 0.2; const c = [[lo, la]]; for (let k = 0; k < 6; k++) { la += (R() - 0.4) * 0.02; lo += (R() - 0.3) * 0.03; c.push([lo, la]); } routes.push({ v: "11 kV and below", c }); }
    for (let i = 0; i < 30; i++) { const lo = -2.78 + R() * 0.2, la = 52.0 + R() * 0.12; units.push({ h: "H1", e: 100, k: 3, c: [[lo, la], [lo + 0.01, la + 0.006]] }); }
    hubs.push({ lon: -2.72, lat: 52.06 });
    return { stats: { total_line_km: 212.4, hubs_selected: 1, sorties: 30, work_units: 30, note: "mock data", licence: "OpenStreetMap data (c) OpenStreetMap contributors, ODbL" }, hubs, work_units: units, routes };
  }
  throw new Error("mock: no route " + path);
}
