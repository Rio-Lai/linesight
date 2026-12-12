// REST + SSE plumbing. Everything the UI needs from the backend goes through here; with ?mock=1 it is served by mock.js.
import * as mock from "./mock.js";

export const MOCK = new URLSearchParams(location.search).has("mock");

const handlers = new Map();
/** Subscribe to an SSE event type ("*" for all). */
export function on(type, fn) {
  if (!handlers.has(type)) handlers.set(type, []);
  handlers.get(type).push(fn);
}
export function emit(ev) {
  for (const k of [ev.type, "*"]) for (const fn of handlers.get(k) ?? []) {
    try { fn(ev); } catch (e) { console.error("handler failed for", ev.type, e); }
  }
}

async function http(path, opts) {
  if (MOCK) return mock.rest(path, opts);
  const r = await fetch(path, opts && opts.body ? { ...opts, headers: { "Content-Type": "application/json" } } : opts);
  if (!r.ok) {
    const txt = await r.text().catch(() => "");
    let d = ""; try { d = JSON.parse(txt).detail; } catch {}
    throw new Error(typeof d === "string" && d ? d : `${path}: ${r.status} ${txt}`.slice(0, 200));
  }
  return r.json();
}

export async function getNetwork() {
  if (MOCK) {
    try {
      const r = await fetch("/api/network");
      if (r.ok) { const n = await r.json(); if (n?.segments?.length) return n; }
    } catch {}
    return mock.syntheticNetwork();
  }
  return http("/api/network");
}
export const getHealth = () => fetch("/api/health").then((r) => r.json());
export const getRealnet = () => http("/api/realnet");
let currentRun = null;
export const getAudit = () => http(currentRun ? `/api/audit?run_id=${encodeURIComponent(currentRun)}` : "/api/audit");
export const replayCtl = (action) => (MOCK ? Promise.resolve({ paused: action === "pause" }) : http(`/api/replay/${action}`, { method: "POST", body: "{}" }));
export const getPlans = () => http("/api/plans");
export const runEval = () => http("/api/eval", { method: "POST", body: "{}" });
export const approvePlan = (id, by = "Duty control engineer") =>
  http(`/api/plans/${encodeURIComponent(id)}/approve`, { method: "POST", body: JSON.stringify({ approved_by: by }) });

let es = null;
let stopMock = null;
export function stopRun() {
  es?.close(); es = null;
  stopMock?.(); stopMock = null;
}

/** Start a run: POST /api/run then open the stream. Events go to on(...) subscribers. */
export async function startRun(mode, { speed = 1, onError, onNote, storm } = {}) {
  stopRun();
  if (MOCK) {
    const { run_id } = await mock.rest("/api/run", { method: "POST", body: JSON.stringify({ mode }) });
    stopMock = mock.play(emit, speed);
    return run_id;
  }
  const rr = await http("/api/run", { method: "POST", body: JSON.stringify(storm ? { mode, storm } : { mode }) });
  const { run_id } = rr;
  currentRun = run_id;
  if (rr.note) onNote?.(rr.note);
  es = new EventSource(`/api/stream?run_id=${encodeURIComponent(run_id)}`);
  es.onmessage = (m) => {
    let ev;
    try { ev = JSON.parse(m.data); } catch { return; }
    if (!ev?.type) return;
    emit(ev);
    if (ev.type === "run.done") { es?.close(); es = null; }
  };
  es.onerror = () => {
    if (es && es.readyState === EventSource.CLOSED) { onError?.("Event stream closed"); es = null; }
    // while CONNECTING the browser retries by itself
  };
  return run_id;
}
