// Side panels: Risk list (left), Agents feed / Plans / Audit (right), eval modal.
import { createTabPanel, esc, toast } from "../kit/ui.js";
import * as api from "./api.js";

export const AGENTS = ["watch", "risk", "mission", "restore", "dispatch"];
/** Drop a repeated lead-in from "A section 7, A 11 kV School Lane" style titles. */
export function tidy(title = "") {
  const parts = String(title).split(", ");
  if (parts.length === 2) {
    const a = parts[0].split(" "), b = parts[1].split(" ");
    let k = 0;
    while (k < a.length && k < b.length && a[k] === b[k]) k++;
    if (k >= 2) return `${parts[0]}, ${b.slice(k).join(" ")}`.replace(/, $/, "");
  }
  return title;
}
export function shortTitle(it) {
  const t = String(it.title ?? "");
  let m;
  if ((m = /^(.+?) primary: .*?33 kV.*?N-1/i.exec(t))) return `${m[1]} primary · 33 kV N-1`;
  if ((m = /^(\S+(?: \S+)? T\d)\b.*?(HI\d)/i.exec(t))) return `${m[1]} · ${m[2]} transformer`;
  let s = tidy(t).replace(/\s*\([^)]*\)/g, "").replace(/ section (\d+)/i, " s$1").replace(/\s{2,}/g, " ").trim();
  if (s.length > 46) { s = s.slice(0, 46); s = s.slice(0, s.lastIndexOf(" ")) + "…"; }
  return s;
}
export function normMetrics(m = {}) {
  const r1 = m.customers_restored_1h;
  return { customers_off: m.customers_off, restored: r1 ?? m.customers_restored_3h, restLabel: r1 != null ? "Restored in 1 h" : "Restored in 3 h",
    psr: m.psr_protected ?? m.psr_protected_est, cml: m.cml_expected, gbp: m.gbp_expected, sorties: m.sorties, work_orders: m.work_orders, generators: m.generators };
}
export const ROWS = [["customers_off", "Customers off", -1], ["restored", "Restored in time", 1], ["psr", "PSR protected (est.)", 1], ["cml", "Customer minutes lost", -1], ["gbp", "Expected cost", -1]];
/** metric key -> index of the winning variant (absent when tied or missing) */
export function winners(variants) {
  const out = {};
  if (variants.length < 2) return out;
  for (const [k, , dir] of ROWS) {
    const vals = variants.map((v) => normMetrics(v.metrics)[k]);
    if (vals.some((x) => x == null) || new Set(vals).size < 2) continue;
    out[k] = vals.indexOf(dir > 0 ? Math.max(...vals) : Math.min(...vals));
  }
  return out;
}
export const approvalLine = (a) => `Merged into main · TuringDB commit ${esc(String(a.commit ?? "").slice(0, 12) || "n/a")} · approved by ${esc(a.approved_by ?? "")}`;

export const PLACEHOLDER_NOTE = "Aircraft figures are generic placeholders · PSR counts are a 1-in-70 sample scaled ×70 (est.) · fictional network";
export const chgLabel = (id) => (id == null || id === "" ? "pending" : /^\d+$/.test(String(id)) ? `#${id}` : String(id));
const VARIANT_ORDER = ["psr_first", "min_cml"];
export const sortVariants = (vs) => vs.sort((a, b) => { const f = (x) => { const i = VARIANT_ORDER.indexOf(x.id); return i < 0 ? 9 : i; }; return f(a) - f(b); });
const lcFirst = (s) => (/^[A-Z]{2,}/.test(s) ? s : s.charAt(0).toLowerCase() + s.slice(1));
export { lcFirst };

const KIND_LABEL = { span: "Span", circuit_n1: "Circuit N-1", primary_asset: "Primary asset" };
export const gbp = (v) => {
  v = Number(v) || 0;
  if (v >= 1e6) return `£${(v / 1e6).toPrecision(3)}m`;
  if (v >= 1e3) return `£${Math.round(Number((v / 1e3).toPrecision(3)))}k`;
  return `£${Math.round(v)}`;
};
/** to the nearest £1k, for the compare sheet */
export const gbpK = (v) => `£${Math.round((Number(v) || 0) / 1000).toLocaleString("en-GB")}k`;
/** two-step approve: first click asks, second click (within 5 s) confirms */
export function confirmClick(b) {
  if (b.dataset.confirm) { delete b.dataset.confirm; return true; }
  b.dataset.confirm = "1"; b.classList.add("confirm"); b.dataset.label = b.textContent; b.textContent = "Approve and merge into main?";
  setTimeout(() => { if (b.dataset.confirm) { delete b.dataset.confirm; b.classList.remove("confirm"); b.textContent = b.dataset.label; } }, 5000);
  return false;
}
export const num = (v) => (v == null ? "n/a" : Number(v).toLocaleString("en-GB", { maximumFractionDigits: 1 }));
const hhmm = (t) => { const m = 180 + Math.round((Math.max(0, Math.min(90, t)) / 90) * 720); return `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`; };

// ------------------------------------------------------------------ risk
export function createRiskPanel(parent, { onSelect }) {
  const panel = createTabPanel(parent, "left", [{ id: "risk", label: "Risk" }]);
  const pane = panel.pane("risk");
  pane.innerHTML = `<h2 class="rk-h">What matters</h2><div class="rk-sum"><span class="gk-k">Ranked by risk · £ exposure + vulnerable customers</span><span class="rk-n"></span></div><div class="rk-act" hidden></div><div class="rk-empty">Press <b>Run storm</b>. Risk ranks the spans, circuits and primaries that matter most, with the graph path that justifies each.</div><ol class="rk-list"></ol>`;
  const actBox = pane.querySelector(".rk-act"), list = pane.querySelector(".rk-list"), empty = pane.querySelector(".rk-empty"), count = pane.querySelector(".rk-n");
  let items = [], sel = null, maxScore = 1;

  function render() {
    items.sort((a, b) => a.rank - b.rank);
    maxScore = Math.max(1, ...items.map((i) => i.gbp?.total ?? i.score ?? 0));
    empty.hidden = items.length > 0;
    count.textContent = items.length ? `${items.length} items` : "";
    actBox.hidden = true;
    list.innerHTML = items.map((it) => {
      const tot = it.gbp?.total ?? 0;
      const on = it.id === sel;
      return `<li><button class="rk-card${on ? " on" : ""}${it._new ? " new" : ""}" data-id="${esc(it.id)}">
        <span class="rk-rank">${it.rank}</span>
        <span class="rk-body">
          <span class="rk-kick">${esc(KIND_LABEL[it.kind] ?? it.kind)}${it.p_fail != null ? ` · p(fail) ${Math.round(it.p_fail * 100)}%` : ""}${it.act_now ? ' <span class="rk-chip">Act now</span>' : ""}</span>
          <span class="rk-title">${esc(shortTitle(it))}</span>
          <span class="rk-money">${gbp(tot)}<small>exposure</small></span>
          <span class="rk-bar"><i style="width:${Math.max(3, (tot / maxScore) * 100)}%"></i></span>
          <span class="rk-meta">${num(it.customers)} customers · ${num(it.psr_customers_est ?? it.psr_customers)} PSR (est.)</span>
          ${on ? `<span class="rk-full">${esc(tidy(it.title))}</span>${it.act_now && it.action ? `<span class="rk-action">${esc(it.action)}</span>` : ""}${(it.flags ?? []).length ? `<span class="rk-flags">${it.flags.map((f) => `<i>${esc(String(f).replace(/_/g, " "))}</i>`).join("")}</span>` : ""}` : ""}
          <span class="rk-why${on ? " full" : ""}">${esc((it.reasons ?? [])[0] ?? "")}</span>
        </span></button></li>`;
    }).join("");
    for (const it of items) it._new = false;
  }
  const pick = (e) => {
    const b = e.target.closest(".rk-card, .rk-actrow");
    if (b?.classList.contains("rk-actrow")) b.classList.toggle("open");
    if (b) select(b.dataset.id, true);
  };
  list.addEventListener("click", pick);
  actBox.addEventListener("click", pick);
  function select(id, user) {
    sel = id;
    render();
    const it = items.find((i) => i.id === id);
    if (it) onSelect?.(it, user);
  }
  return {
    add(it) { it = { ...it, _new: true }; const k = items.findIndex((x) => x.id === it.id); k >= 0 ? (items[k] = it) : items.push(it); render(); },
    setAll(arr) { items = arr.map((a) => ({ ...a })); render(); },
    select, items: () => items, selected: () => sel,
    setThinking(on) {
      if (items.length) return;
      empty.classList.toggle("thinking", on);
      empty.innerHTML = on ? "Risk agent is ranking…" : "Press <b>Run storm</b>. Risk ranks the spans, circuits and primaries that matter most, with the graph path that justifies each.";
    },
    reset() { items = []; sel = null; this.setThinking(false); render(); },
  };
}

// ------------------------------------------------------------------ right panel
export function createRightPanel(parent, { onApprove, onOpenAudit, onPlans }) {
  const variants = [];
  let panel = null;
  panel = createTabPanel(parent, "right", [
    { id: "agents", label: "Agents" }, { id: "plans", label: "Plans" }, { id: "audit", label: "Audit" },
  ], (id) => {
    if (id === "audit") onOpenAudit?.();
  });
  const restoreBy = {}, dispatchBy = {};
  let approval = null;

  // ---- agents ----
  const ap = panel.pane("agents");
  ap.innerHTML = `<div class="ag-chips">${AGENTS.map((a) => `<div class="ag-chip a-${a} idle" data-a="${a}" title=""><i></i><b>${a}</b><span>idle</span></div>`).join("")}</div>
    <div class="ag-empty">Agents report here as they work. Each line is one step: what the agent did, and in grey, why.</div><ol class="ag-feed"></ol>`;
  const feed = ap.querySelector(".ag-feed"), feedEmpty = ap.querySelector(".ag-empty");
  const chip = (a) => ap.querySelector(`.ag-chip[data-a="${a}"]`);

  // ---- plans ----
  const pp = panel.pane("plans");
  pp.innerHTML = `<div class="pl-empty">Two plan variants arrive here for approval once Restore and Dispatch have finished.</div><div class="pl-grid"></div>`;
  const grid = pp.querySelector(".pl-grid"), plEmpty = pp.querySelector(".pl-empty");

  // ---- audit ----
  const up = panel.pane("audit");
  up.innerHTML = `<div class="au-head"><span class="gk-k">Audit trail</span><button class="gk-btn quiet au-refresh">Refresh</button></div><div class="au-list"><p class="au-empty">Nothing recorded yet.</p></div>`;
  up.querySelector(".au-refresh").addEventListener("click", () => onOpenAudit?.());

  function renderPlans() {
    plEmpty.hidden = variants.length > 0;
    onPlans?.(variants, approval);
    const best = winners(variants);
    const open = new Set([...grid.querySelectorAll("details[open]")].map((d) => d.dataset.k));
    grid.innerHTML = variants.map((v, i) => {
      const m = normMetrics(v.metrics), merged = approval?.variant_id === v.id, gone = approval && !merged;
      const M = (k, label, f = num) => `<div class="pl-m${best[k] === i ? " best" : ""}"><span class="v">${f(m[k])}</span><span class="l">${label}</span></div>`;
      const rs = (restoreBy[v.id] ?? []).map((p) => `<li><b>${esc(p.damaged_sid)}</b> via ${esc(p.feeder_name ?? p.feeder_sid)}: restores ${num(p.customers_restored)} of ${num(p.customers)} (residual ${num(p.residual_customers)}, ${num(p.psr_residual)} PSR est.)<ol>${(p.steps ?? []).map((s) => `<li class="${s.ok === false ? "bad" : ""}">${s.seq}. ${esc(s.action)} ${esc(s.nop ?? "")} → ${esc(s.to_feeder ?? "")} <span class="mu">headroom ${num(s.headroom_mw)} MW, load ${num(s.load_mw)} MW ${s.ok === false ? "· FAILS" : "· ok"}</span></li>`).join("")}</ol></li>`).join("");
      const wo = (dispatchBy[v.id] ?? []).map((w) => `<li><b>${esc(w.code)}</b> ${esc(w.kind)} · ${esc(w.priority ?? "")} · ${esc(w.crew?.name ?? "")} from ${esc(w.depot?.name ?? "")} · ETA ${num(w.eta_min)} min${w.generator ? ` · <span class="gen">generator ${esc(w.generator.name)}</span>` : ""}${(w.parts ?? []).length ? `<br><span class="mu">Parts: ${w.parts.map((p) => `${esc(p.name)} ×${p.qty}${p.stock != null && p.stock < p.qty ? ` (stock ${p.stock}, lead ${p.lead_time_weeks ?? "?"} wk)` : ""}`).join(", ")}</span>` : ""}${w.reason ? `<br><span class="mu">${esc(w.reason)}</span>` : ""}</li>`).join("");
      return `<article class="pl-card${merged ? " merged" : ""}${gone ? " gone" : ""}" data-id="${esc(v.id)}">
        <div class="pl-top"><span class="gk-k">Variant ${i + 1}</span>${merged ? '<span class="gk-tag ok">Merged</span>' : gone ? '<span class="gk-tag">Discarded</span>' : '<span class="gk-tag scan">Proposed</span>'}</div>
        <h3>${esc(v.name)}</h3><p class="pl-obj">${esc(v.objective ?? "")}</p>
        <div class="pl-money ${best.gbp === i ? "best" : ""}"><span class="v">${gbp(m.gbp)}</span><span class="l">expected cost</span></div>
        <div class="pl-metrics">${M("customers_off", "customers off")}${M("restored", m.restLabel)}${M("psr", "PSR protected (est.)")}${M("cml", "customer minutes lost")}</div>
        <div class="pl-small">${num(m.sorties)} sorties · ${num(m.work_orders)} work orders · ${num(m.generators)} generators</div>
        <div class="pl-change">TuringDB change <code>${esc(chgLabel(v.change_id))}</code></div>
        <div class="sd-ph">${PLACEHOLDER_NOTE}</div>
        ${approval ? (merged ? `<div class="pl-done">${approvalLine(approval)}</div>` : `<div class="pl-done mu">Discarded (change deleted)</div>`)
          : `<button class="sd-approve" data-id="${esc(v.id)}">Approve</button>`}
        <details data-k="${esc(v.id)}:r" ${open.has(v.id + ":r") ? "open" : ""}><summary>Restore steps ${restoreBy[v.id] ? `(${restoreBy[v.id].length})` : ""}</summary><ul class="pl-steps">${rs || '<li class="mu">None yet.</li>'}</ul></details>
        <details data-k="${esc(v.id)}:w" ${open.has(v.id + ":w") ? "open" : ""}><summary>Work orders ${dispatchBy[v.id] ? `(${dispatchBy[v.id].length})` : ""}</summary><ul class="pl-steps">${wo || '<li class="mu">None yet.</li>'}</ul></details>
      </article>`;
    }).join("");
  }
  grid.addEventListener("click", async (e) => {
    const b = e.target.closest(".sd-approve");
    if (!b || !confirmClick(b)) return;
    b.disabled = true; b.textContent = "Approving…";
    try { await onApprove(b.dataset.id); } catch (err) { b.disabled = false; b.textContent = "Approve"; toast("Approve failed: " + err.message); }
  });

  const msTxt = (ms) => (Number(ms) < 1 ? "<1 ms" : `${ms} ms`);
  const pretty = (ev) => {
    const t = String(ev.text ?? "");
    if (ev.kind === "tool_call") {
      const m = /^(\[[^\]]+\]\s*)?(\w+)\s*(\{.*\})?\s*$/s.exec(t);
      if (!m) return t;
      let args = "";
      try {
        const o = m[3] ? JSON.parse(m[3]) : {};
        const e = Object.entries(o).filter(([, v]) => typeof v !== "object" && v !== "");
        args = e.length === 1 && /^(sid|id|code|name)$/.test(e[0][0]) ? String(e[0][1]) : e.map(([k, v]) => `${k.replace(/_/g, " ")} ${v}`).join(", ");
      } catch { args = ""; }
      return `${m[1] ?? ""}${m[2]}${args ? " · " + args : ""}`;
    }
    if (ev.kind === "tool_result") {
      const ms = /\((\d+)\s*ms\)/.exec(t)?.[1];
      const n = ev.queries;
      return ev.cypher ? `Ran ${n > 1 ? n + " graph queries" : "a graph query"}${ms != null ? ` (${msTxt(ms)})` : ""}` : t.replace(/\((\d+(?:\.\d+)?)\s*ms\)/, (_, a) => `(${msTxt(Number(a) < 1 ? 0 : Math.round(Number(a)))})`);
    }
    return t.replace(/\((\d+)\s*ms\)/, (_, a) => `(${msTxt(a)})`);
  };
  let lastKey = "";
  feed.addEventListener("click", (e) => {
    const mb = e.target.closest(".more-chip");
    if (mb) { const o = mb.closest(".ag-row").classList.toggle("open"); mb.textContent = o ? "less" : "more"; return; }
    const b = e.target.closest(".cy-chip");
    if (!b) return;
    const pre = b.nextElementSibling;
    pre.hidden = !pre.hidden;
    b.setAttribute("aria-expanded", String(!pre.hidden));
  });
  function addFeed(ev) {
    const k = ev.kind ?? "thought";
    if (k === "tool_result" && !ev.cypher && /returned [\d,]+ characters/i.test(ev.text ?? "")) return;
    const key = ev.agent + "|" + ev.text;
    if (key === lastKey) return;
    lastKey = key;
    feedEmpty.hidden = true;
    const li = document.createElement("li");
    li.className = `ag-row k-${k}`;
    li.innerHTML = `<span class="ag-badge a-${esc(ev.agent)}">${esc(ev.agent)}</span><div><p class="tx">${k === "fallback" ? '<span class="fb">fallback</span> ' : ""}${esc(pretty(ev))}</p>${k === "decision" && String(ev.text).length > 240 ? '<button class="more-chip">more</button>' : ""}${ev.why ? `<p class="why">${esc(ev.why)}</p>` : ""}${ev.cypher ? `<button class="cy-chip" aria-expanded="false">Cypher</button><pre class="cy" hidden>${esc(ev.cypher)}</pre>` : ""}</div><time>${ev._at ?? ""}</time>`;
    feed.prepend(li);
    while (feed.children.length > 240) feed.lastChild.remove();
  }

  return {
    panel,
    showTab: (id) => panel.show(id),
    status(ev) {
      const c = chip(ev.agent);
      if (!c) return;
      c.className = `ag-chip a-${ev.agent} ${ev.state}`;
      c.querySelector("span").textContent = ev.state === "tool" ? "using tool" : ev.state;
      c.title = ev.text ?? "";
    },
    log: addFeed,
    addVariant(v) {
      const k = variants.findIndex((x) => x.id === v.id);
      k >= 0 ? (variants[k] = v) : variants.push(v);
      sortVariants(variants);
      renderPlans();
    },
    setRestore(ev) { restoreBy[ev.variant] = ev.plans ?? []; renderPlans(); },
    setDispatch(ev) { dispatchBy[ev.variant] = ev.work_orders ?? []; renderPlans(); },
    setApproval(a) { approval = a; renderPlans(); },
    getApproval: () => approval,
    variantCount: () => variants.length,
    setAudit(rep) {
      const box = up.querySelector(".au-list");
      if (Array.isArray(rep)) rep = { actions: rep, proposed: [], approvals: [] };
      const when = (w) => esc(String(w ?? "").slice(0, 19).replace("T", " "));
      const act = (a) => `<div class="au-row"><div class="au-top"><span class="ag-badge a-${esc(a.agent ?? "controller")}">${esc(a.agent ?? "agent")}</span><span class="au-act">${esc(a.summary ?? a.action ?? a.kind ?? a.text ?? "")}</span></div>${a.why ? `<p class="why">${esc(a.why)}</p>` : ""}</div>`;
      const merged = (rep.approvals ?? []).map((a) => `<div class="au-merged"><p class="gk-k">Merged into main</p>
        <p class="au-who">Approved by <b>${esc(a.who ?? a.approved_by ?? "")}</b></p>
        <p class="au-meta">${when(a.when ?? a.at)}${a.change_id ? ` · TuringDB change <code>${esc(chgLabel(a.change_id))}</code>` : ""}${a.commit ? ` · commit <code>${esc(String(a.commit).slice(0, 12))}</code>` : ""}</p>
        ${a.rationale ? `<p class="why">${esc(a.rationale)}</p>` : ""}</div>`).join("");
      const prop = (rep.proposed ?? []).map((v) => `<details class="au-var" ${!(rep.approvals ?? []).length ? "open" : ""}><summary>${esc(v.variant_name ?? v.variant)} <span class="gk-tag ${/merg|approv/i.test(v.status) ? "ok" : ""}">${esc(v.status ?? "proposed")}</span> <code>${esc(chgLabel(v.change_id))}</code></summary>${(v.actions ?? []).slice(0, 10).map(act).join("") || '<p class="au-empty">No actions recorded.</p>'}${(v.actions ?? []).length > 10 ? `<p class="au-empty">+ ${(v.actions ?? []).length - 10} more</p>` : ""}</details>`).join("");
      const hist = rep.history?.approvals ?? [];
      const histH = hist.length ? `<details class="au-hist"><summary>${esc(rep.history.label ?? "Earlier approvals in the graph")} (${hist.length})</summary>${hist.map((a) => `<div class="au-row"><p class="au-meta"><b>${esc(a.who ?? "")}</b> · ${when(a.when)}${a.change_id ? ` · change <code>${esc(chgLabel(a.change_id))}</code>` : ""}${a.commit ? ` · commit <code>${esc(String(a.commit).slice(0, 12))}</code>` : ""}</p>${a.rationale ? `<p class="why">${esc(a.rationale)}</p>` : ""}</div>`).join("")}</details>` : "";
      const legacy = !rep.proposed && !rep.approvals && rep.actions ? rep.actions.map(act).join("") : "";
      box.innerHTML = merged + prop + legacy + histH || '<p class="au-empty">Nothing recorded yet.</p>';
    },
    reset() {
      feed.innerHTML = ""; feedEmpty.hidden = false; lastKey = "";
      variants.length = 0; approval = null;
      for (const k in restoreBy) delete restoreBy[k];
      for (const k in dispatchBy) delete dispatchBy[k];
      for (const a of AGENTS) this.status({ agent: a, state: "idle", text: "" });
      renderPlans(); panel.show("agents");
    },
  };
}

// ------------------------------------------------------------------ eval modal
export function showEval(modal, report) {
  const list = report.scenarios ?? report.results ?? [];
  const total = report.out_of ?? report.total ?? (list.length || 4);
  const score = report.score ?? list.filter((s) => s.passed).length;
  const base = report.baseline?.score;
  const item = (e) => {
    if (e == null) return "";
    if (typeof e !== "object") return `<p>${esc(e)}</p>`;
    const reasons = (e.reasons ?? []).map((r) => `<li>${esc(r)}</li>`).join("");
    return `<div class="md-ev"><b>${e.rank != null ? `#${esc(e.rank)} ` : ""}${esc(e.title ?? e.id ?? "")}</b>${e.note ? `<span class="mu"> · ${esc(e.note)}</span>` : ""}${reasons ? `<ul>${reasons}</ul>` : ""}</div>`;
  };
  modal.innerHTML = `<div class="md-card" role="dialog" aria-label="Evaluation"><button class="md-x" aria-label="Close">×</button>
    <p class="gk-k">Evaluation · hidden scenarios found unaided</p>
    <div class="md-score"><b>${esc(score)}</b><span>/ ${esc(total)}</span></div>
    <p class="md-line">Agents: <b>${esc(score)}/${esc(total)}</b>${base != null ? ` · Baseline (no LLM): <b>${esc(base)}/${esc(total)}</b>` : ""}</p>
    ${report.summary ? `<p class="mu md-sum">${esc(report.summary)}</p>` : ""}
    <ul class="md-list">${list.map((s) => `<li class="${s.passed ? "ok" : "no"}"><div class="md-h"><span class="md-tick">${s.passed ? "✓" : "✗"}</span><b>${esc(s.name ?? s.id ?? "Scenario")}</b>${s.baseline_passed != null ? `<span class="gk-tag ${s.baseline_passed ? "ok" : ""}">baseline ${s.baseline_passed ? "✓" : "✗"}</span>` : ""}</div>
      ${s.what_the_data_says ? `<p>${esc(s.what_the_data_says)}</p>` : ""}${s.count != null ? `<p>${esc(s.count)} of ${esc(s.needed)} needed</p>` : ""}${(Array.isArray(s.evidence) ? s.evidence : [s.evidence]).map(item).join("")}</li>`).join("") || "<li>No scenarios in the report.</li>"}</ul></div>`;
  modal.hidden = false;
  const close = () => (modal.hidden = true);
  modal.querySelector(".md-x").onclick = close;
  modal.onclick = (e) => { if (e.target === modal) close(); };
}
export { hhmm };
