// Linesight (by RealityUAV): wires the map, layers, panels and the SSE event stream together.
import { createMap } from "../kit/map.js";
import { createVoice } from "./voice.js";
import { initTheme, setTheme } from "../kit/theme.js";
import { toast } from "../kit/ui.js";
import * as api from "./api.js";
import { LAT0, LON0 } from "./geo.js";
import { indexNetwork, createNetLayer } from "./netlayer.js";
import { createStorm } from "./storm.js";
import { createBeacons, createPathLayer, createFx } from "./highlight.js";
import { createDrones } from "./drones.js";
import { createDirector, HOME_VIEW } from "./director.js";
import { createCompare } from "./compare.js";
import { createOps } from "./ops.js";
import { createDraw } from "./draw.js";
import { createGraphView } from "./graphview.js";
import { createRiskPanel, createRightPanel, showEval, hhmm } from "./panels.js";
import { createRealnet } from "./realnet.js";
import { createDeclutter } from "./declutter.js";
import { createTimeBar } from "./timebar.js";
import { createLegend } from "./legend.js";
import { createMapControls, initFolds } from "./mapctl.js";

const $ = (s) => document.querySelector(s);
const q = new URLSearchParams(location.search);
const SPEED = Number(q.get("speed") ?? 1) || 1;

initTheme($("#themeBtn"));
try { if (!localStorage.getItem("gridops-kit-theme")) setTheme("dark", false); } catch { setTheme("dark", false); }

// ---------------------------------------------------------------- network (wait for the server if needed)
const overlay = $("#loading");
async function loadNetwork() {
  for (let i = 0; ; i++) {
    try {
      const n = await api.getNetwork();
      if (n?.segments?.length) return n;
    } catch (e) { overlay.querySelector("small").textContent = String(e.message ?? e).slice(0, 120); }
    overlay.hidden = false;
    await new Promise((r) => setTimeout(r, 2000));
  }
}
const net = await loadNetwork();
overlay.hidden = true;
const idx = indexNetwork(net);
if (api.MOCK) (await import("./mock.js")).setNetwork(net, idx);

// ---------------------------------------------------------------- map and layers
// osm: the real place the map origin sits on (geo.js LAT0/LON0); zoom 10 so 5x5 tiles cover the network once rescaled
const map = createMap($("#stage"), { extent: 6500, basemap: "plain", view: HOME_VIEW, osm: { lat: LAT0, lon: LON0, zoom: 10 } });
// the kit only sets LineMaterial.resolution on resize, so lines added later would draw enormous: set it on creation
{
  const orig = map.addLine, el = map.renderer.domElement;
  map.addLine = (...args) => { const l = orig(...args); l.material.resolution.set(el.clientWidth, el.clientHeight); return l; };
}
map.camera.near = 30; map.camera.updateProjectionMatrix();
map.scene.traverse((o) => { if (o.isMesh && o.geometry?.type === "PlaneGeometry" && o.position.y < 0) { o.material.polygonOffset = true; o.material.polygonOffsetFactor = 2; o.material.polygonOffsetUnits = 2; o.material.depthWrite = false; o.renderOrder = -1; } });
const clock = { t: 0, running: false };
const netLayer = createNetLayer(map, net, idx);
const storm = createStorm(map, clock);
const fx = createFx(map);
const beacons = createBeacons(map, idx);
const pathLayer = createPathLayer(map, idx);
const drones = createDrones(map, idx, clock, fx);
const ops = createOps(map, idx, clock, fx);
const draw = createDraw(map, (m) => toast(m));
const timebar = createTimeBar($("#tb"), (on) => director.setFollow(on));
const director = createDirector(map, (on) => timebar.setFollow(on));
const graph = createGraphView($("#gv"));
graph.onHide = () => { pathLayer.hide(); netLayer.setDim(false); };

// ---------------------------------------------------------------- panels
const approve = async (id) => {
  const r = await api.approvePlan(id);
  api.emit({ type: "approval.done", variant_id: id, approved_by: "Duty control engineer", ...r, t: clock.t, _rest: true });
};
const compare = createCompare($("#sheet"), $("#pill"), { onApprove: approve, onOpen: () => { const rb = $("#realBtn"); if (rb.getAttribute("aria-pressed") === "true") rb.click(); } });
let presenter = true;
const risk = createRiskPanel(document.body, { onSelect });
const right = createRightPanel(document.body, {
  onApprove: approve,
  onOpenAudit: refreshAudit,
  onPlans: (vs, ap) => compare.update(vs, ap),
});
async function refreshAudit() {
  try { right.setAudit(await api.getAudit()); } catch (e) { console.warn("audit", e); }
}
const realnet = createRealnet(map, $("#realCard"), api.getRealnet, { director, fade: (f) => { netLayer.setOpacity(f); beacons.setFade(f); } });

function itemPoints(item) {
  const pts = (item.sids ?? []).map((s) => idx.resolve(s)).filter(Boolean);
  const path = pathLayer.points();
  return path.length > 1 ? path : pts;
}
function onSelect(item, user) {
  beacons.select(item.id);
  pathLayer.show(item);
  graph.show(item);
  netLayer.setDim(true);
  const pts = itemPoints(item);
  if (pts.length) director.risk(pts, !!user);
  if (user) director.setFollow(director.follow); // keep toggle state as is
}

// ---------------------------------------------------------------- events
api.on("*", (ev) => { if (typeof ev.t === "number" && ev.t > clock.t + 0.4 && ev.t < 400) clock.t = ev.t; });

api.on("run.started", (ev) => {
  resetAll();
  clock.t = 0; clock.running = true; clock.paused = false; clock.stepping = false; syncPause();
  pauseBtn.hidden = stepBtn.hidden = !(ev.mode === "replay") || api.MOCK;
  setRunning(true);
  $("#scenName").innerHTML = ev.storm?.name === "Custom storm" ? "Custom storm (live)<br><small>fictional network</small>" : "Storm Severn (demo preset)<br><small>fictional network</small>";
  draw.exit(true);
  $("#scenName").title = ev.storm ? `${ev.storm.start_iso} to ${ev.storm.end_iso}` : "";
  director.overview();
});
api.on("storm.track", (ev) => { storm.setTrack(ev.track); director.storm(storm.state); });
api.on("agent.status", (ev) => { if (ev.agent === "risk") risk.setThinking(ev.state === "thinking" || ev.state === "tool"); right.status(ev); timebar.pip(ev.agent, ev.state === "done" ? "done" : ev.state === "idle" ? "" : "on"); });
api.on("agent.log", (ev) => right.log({ ...ev, _at: hhmm(clock.t) }));
api.on("watch.result", (ev) => netLayer.setHits(ev.segments ?? []));
api.on("risk.item", (ev) => {
  const it = ev.item;
  risk.add(it);
  beacons.add(it);
  if (!presenter && !risk.selected() && it.rank === 1) risk.select(it.id, false);
});
let tourTimer = null, missionSeen = false;
function tour(items) {
  const q = [], seen = new Set();
  for (const i of [...items.filter((x) => x.act_now), ...items.slice(0, 3)]) if (!seen.has(i.id) && q.length < 5) { seen.add(i.id); q.push(i); }
  let k = 0;
  const step = () => {
    if (!director.follow || missionSeen || k >= q.length) return;
    risk.select(q[k++].id, false);
    tourTimer = setTimeout(step, 4500);
  };
  clearTimeout(tourTimer);
  step();
}
api.on("risk.done", (ev) => {
  const items = ev.items ?? [];
  if (items.length) { risk.setAll(items); items.forEach((i) => beacons.add(i)); if (!presenter) tour(items); }
});
let missionVariant = null;
api.on("mission.plan", (ev) => {
  if (missionVariant && ev.variant && ev.variant !== missionVariant) return; // one set of sorties on the map
  missionVariant = ev.variant ?? "x";
  missionSeen = true; clearTimeout(tourTimer);
  drones.onMission(ev);
  setTimeout(() => director.drones(drones.bounds()), 600);
});
api.on("drone.finding", (ev) => {
  if (missionVariant && ev.variant && ev.variant !== missionVariant) return;
  drones.onFinding(ev); // queued: shown (and the camera nudged) when the drone reaches the span
});
drones.onReveal((p) => director.point(p, 2600));
api.on("plan.variant", (ev) => { if (ev.variant?.id) drones.setVariantName(ev.variant.id, ev.variant.name); });
let opsR = null, opsD = null;
api.on("restore.plan", (ev) => { right.setRestore(ev); opsR ??= ev.variant ?? "x"; if ((ev.variant ?? "x") === opsR) ops.onRestore(ev); });
api.on("dispatch.plan", (ev) => { right.setDispatch(ev); opsD ??= ev.variant ?? "x"; if ((ev.variant ?? "x") === opsD) ops.onDispatch(ev); });
api.on("plan.variant", (ev) => {
  const first = right.variantCount() === 0;
  right.addVariant(ev.variant);
  if (first) { right.showTab("plans"); toast("Plan variants ready for approval"); }
  director.overview();
});
api.on("approval.done", (ev) => {
  right.setApproval(ev);
  const b = $("#banner");
  b.textContent = `Merged into main · TuringDB commit ${String(ev.commit ?? "").slice(0, 12) || "n/a"} · approved by ${ev.approved_by ?? "Duty control engineer"}`;
  b.hidden = !$("#sheet").hidden; b.onclick = () => (b.hidden = true);
  director.overview();
  timebar.pip("controller", "done");
  toast(`Approved: change ${ev.change_id ?? ""} merged${ev.commit ? " (commit " + String(ev.commit).slice(0, 8) + ")" : ""}`);
  if (ev._rest && presenter) { caption("Approved: merged into the main graph with a full audit trail."); right.showTab("audit"); }
  refreshAudit();
});
api.on("run.done", () => { pauseBtn.hidden = stepBtn.hidden = true; clock.paused = false; setRunning(false); refreshAudit(); if (right.variantCount() === 1) compare.open(); });
let qAcc = 0, qStat = 0;
const showQ = () => ($("#qn").textContent = Math.max(qAcc, qStat).toLocaleString("en-GB"));
api.on("db.stats", (ev) => { qStat = Number(ev.queries) || 0; showQ(); });
api.on("agent.log", (ev) => { if (ev.kind === "tool_result") { const n = Number(ev.queries) || (ev.cypher ? 1 : 0); if (n) { qAcc += n; showQ(); } } });

// ---- presenter mode: captions, panels and camera follow story.phase
const cap = $("#caption");
let capTimer = null, capShownAt = 0, capHold = 0, capLatest;
function paintCaption(text) {
  clearTimeout(capTimer);
  cap.classList.remove("show");
  capTimer = setTimeout(() => {
    cap.textContent = text ?? "";
    if (text && presenter) cap.classList.add("show");
    capShownAt = performance.now();
    capHold = text ? Math.max(3500, (String(text).trim().split(/\s+/).length / 2.5) * 1000) : 0;
  }, 220);
}
function caption(text) {   // a caption stays up >= max(3.5 s, words/2.5 s); a newer one waits (latest wins)
  const wait = capShownAt + capHold - performance.now();
  clearTimeout(capQ);
  if (wait > 0 && text) { capLatest = text; capQ = setTimeout(() => paintCaption(capLatest), wait); }
  else paintCaption(text);
}
let capQ = null, pathTimer = null;
api.on("story.phase", (ev) => {
  if (clock.stepping) { clock.paused = true; clock.stepping = false; syncPause(); }
  caption(ev.caption);
  if (!presenter) return;
  const ph = ev.phase;
  if (["storm", "watch", "risk", "risk_top", "mission", "findings", "restore", "dispatch"].includes(ph)) right.showTab("agents");
  if (ph === "storm") director.storm(storm.state);
  clearTimeout(pathTimer);
  // the knock-on path holds from risk_top (22 s) until mission (31 s): ~9 s of story time, pause-safe
  if (ph === "risk_top" && ev.item_id) risk.select(ev.item_id, false);
  if (ph === "mission" && !graph.isPinned()) graph.hide();
  if (ph === "restore" && director.follow) director.overview();
  if (ph === "plans") { right.showTab("plans"); compare.open(); director.overview(); }
  if (ph === "approved") { right.showTab("audit"); refreshAudit(); }
});
$("#presBtn").addEventListener("click", (e) => {
  presenter = !presenter;
  e.currentTarget.setAttribute("aria-pressed", String(presenter));
  e.currentTarget.classList.toggle("on", presenter);
  if (!presenter) cap.classList.remove("show");
});
$("#presBtn").classList.add("on");

// ---- replay pause / step / resume
const pauseBtn = $("#pauseBtn"), stepBtn = $("#stepBtn");
function syncPause() { pauseBtn.textContent = clock.paused ? "Resume" : "Pause"; pauseBtn.classList.toggle("on", clock.paused); }
async function ctl(action) {
  try {
    const r = await api.replayCtl(action);
    if (action === "pause") clock.paused = true;
    if (action === "resume") { clock.paused = false; clock.stepping = false; }
    if (action === "step") { clock.paused = false; clock.stepping = true; }
    if (r && r.paused === false && action !== "step") clock.paused = false;
  } catch (e) { toast(String(e.message ?? e).slice(0, 120)); }
  syncPause();
}
pauseBtn.addEventListener("click", () => ctl(clock.paused ? "resume" : "pause"));
stepBtn.addEventListener("click", () => ctl("step"));
addEventListener("keydown", (e) => {
  if (e.code === "Space" && !/INPUT|TEXTAREA|SELECT/.test(document.activeElement?.tagName ?? "") && !document.activeElement?.isContentEditable) {
    e.preventDefault(); e.stopPropagation();   // never "click" a focused button
    if (!pauseBtn.hidden && !e.repeat) ctl("step");
    return;
  }
  if (pauseBtn.hidden || /INPUT|TEXTAREA|SELECT/.test(document.activeElement?.tagName ?? "")) return;
  if (e.code === "KeyP") { e.preventDefault(); ctl(clock.paused ? "resume" : "pause"); }
  if (e.code === "ArrowRight") { e.preventDefault(); ctl("step"); }
}, true);
const voice = createVoice({ btn: $("#voiceBtn"), step: () => window.sdStep(), toast });
api.on("run.started", () => voice.reset());
api.on("story.phase", (ev) => voice.onPhase(ev.phase));
window.sdStep = () => { if (!pauseBtn.hidden) ctl("step"); };

function resetAll() {
  opsR = opsD = null; missionSeen = false; clearTimeout(tourTimer); qAcc = qStat = 0; $("#qn").textContent = "0"; cap.classList.remove("show");
  ops.reset(); compare.reset(); $("#banner").hidden = true; netLayer.setDim(false);
  missionVariant = null;
  netLayer.reset(); storm.reset(); beacons.reset(); drones.reset(); pathLayer.hide(); graph.hide();
  risk.reset(); right.reset(); timebar.reset();
}

// ---------------------------------------------------------------- header
let mode = "replay";
const runBtn = $("#runBtn");
function setRunning(on) {
  runBtn.disabled = on;
  runBtn.textContent = on ? "Storm running…" : "Run storm";
  document.querySelectorAll("#modeSeg button").forEach((b) => (b.disabled = on));
}
document.querySelectorAll("#modeSeg button").forEach((b) => b.addEventListener("click", () => {
  mode = b.dataset.mode;
  $("#drawBtn").hidden = mode !== "live";
  if (mode !== "live" && (draw.active || draw.hasPoints)) { draw.exit(true); toast("Replay uses the recorded preset; switch to Live to run your own storm"); }
  document.querySelectorAll("#modeSeg button").forEach((x) => x.classList.toggle("on", x === b));
}));
$("#drawBtn").addEventListener("click", () => (draw.active ? draw.exit(true) : draw.enter()));
draw.onChange = (on) => $("#drawBtn").classList.toggle("on", on);
runBtn.addEventListener("click", async () => {
  let storm = null;
  if (mode === "live" && draw.active) {
    storm = draw.storm();
    if (!storm) return toast("Click at least 2 points along the storm's track first");
  }
  setRunning(true);
  try { await api.startRun(mode, { storm,  speed: SPEED, onError: (m) => { toast(m); setRunning(false); }, onNote: (m) => toast(m) }); }
  catch (e) { toast("Could not start: " + e.message); setRunning(false); }
});
$("#evalBtn").addEventListener("click", async (e) => {
  const b = e.currentTarget; b.disabled = true; b.textContent = "Scoring…";
  try { showEval($("#modal"), await api.runEval()); } catch (err) { toast("Eval failed: " + err.message); }
  b.disabled = false; b.textContent = "Eval";
});
$("#realBtn").addEventListener("click", (e) => {
  const on = e.currentTarget.getAttribute("aria-pressed") !== "true";
  e.currentTarget.setAttribute("aria-pressed", String(on));
  e.currentTarget.classList.toggle("on", on);
  realnet.set(on);
  if (on) compare.close();
});
addEventListener("keydown", (e) => { if (e.key === "Escape") $("#modal").hidden = true; });
initFolds();
createMapControls(document.body, { map, idx, director });
createLegend(document.body, { presenter: () => presenter, clock });

// ---------------------------------------------------------------- frame loop
let gustShown = 0, playT = 0, colT = 0;
const labelBox = $("#stage").querySelector(".gk-labels");
const declut = createDeclutter(labelBox);
function playSet() {
  const s = new Set();
  const add = (sid) => { if (idx.subs.has(sid)) s.add(sid); };
  for (const it of risk.items()) { (it.sids ?? []).forEach(add); (it.path ?? []).forEach((n) => add(n.sid)); }
  if (storm.state.active) for (const sub of idx.subs.values()) if (Math.hypot(sub.x - storm.state.x, sub.z - storm.state.z) < storm.state.r * 0.5) s.add(sub.sid);
  return s;
}
map.onFrame((dt, now) => {
  if (clock.running && !clock.paused) clock.t += dt * SPEED;
  storm.update(clock.t, dt);
  netLayer.update(clock.t);
  beacons.update(dt, now);
  fx.update(dt);
  pathLayer.update(dt);
  drones.update(dt);
  ops.update();
  graph.setAuto(drones.flying());
  director.update(dt);
  gustShown += (storm.state.gust - gustShown) * Math.min(1, dt * 3);
  timebar.update(clock.t, storm.state.active ? gustShown : 0);
  const d = map.view.dist;
  netLayer.setFar(d > 9000);
  netLayer.setVeryFar(d > 30000);
  netLayer.setNear(d < 3500);
  netLayer.setZoom(d);
  if ((colT += dt) > 0.25) { colT = 0; declut.run(); }
  if ((playT += dt) > 0.5) { playT = 0; netLayer.setPlay(playSet()); }
});

director.overview(true, 0);
window.__sd = { map, clock, api, net, idx, storm, drones, director, risk, right, resetAll };
$("#ready").dataset.ready = "1";
if (q.has("autorun")) setTimeout(() => runBtn.click(), 600);
if (q.has("debug")) setInterval(() => console.log("DBG", JSON.stringify({ t: +clock.t.toFixed(1), v: [map.view.target.x, map.view.target.z, map.view.dist, map.view.az, map.view.el].map((n) => Math.round(n * 100) / 100), storm: storm.state, mode: director.mode })), 1500);
