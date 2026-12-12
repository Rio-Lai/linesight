// "Compare plans" sheet: centred over the lower map when both variants are ready; dismisses to a header pill.
import { esc, toast } from "../kit/ui.js";
import { normMetrics, ROWS, winners, gbp, gbpK, num, approvalLine, confirmClick, chgLabel, lcFirst, PLACEHOLDER_NOTE } from "./panels.js";

export function createCompare(el, pill, { onApprove, onOpen }) {
  let vs = [], ap = null, isOpen = false, auto = false;
  const fmt = { gbp: gbpK, customers_off: num, restored: num, psr: num, cml: num };

  function render() {
    const win = winners(vs);
    const rl = (k, l) => (k === "restored" ? normMetrics(vs[0]?.metrics).restLabel : l);
    const wins = vs.map((_, i) => ROWS.filter(([k]) => win[k] === i).map(([k, l]) => rl(k, l)));
    const cols = `grid-template-columns:minmax(120px,170px) repeat(${vs.length},minmax(0,1fr))`;
    el.innerHTML = `<div class="cp-card" role="dialog" aria-label="Compare plans">
      <button class="cp-x" aria-label="Dismiss">×</button>
      ${ap ? `<div class="cp-banner">${approvalLine(ap)}</div>` : `<h2 class="cp-h">Choose a plan</h2><p class="gk-k">Each plan lives on its own TuringDB change</p>`}
      <div class="cp-grid" style="${cols}">
        <span></span>${vs.map((v, i) => {
          const merged = ap?.variant_id === v.id, gone = ap && !merged;
          return `<div class="cp-head${merged ? " merged" : ""}${gone ? " gone" : ""}"><h3>${esc(v.name)}</h3><p>${esc(v.objective ?? "")}</p>
            ${merged ? '<span class="gk-tag ok">Merged</span>' : gone ? '<span class="cp-stamp">Discarded (change deleted)</span>'
              : `<button class="sd-approve" data-id="${esc(v.id)}">Approve</button>`}</div>`;
        }).join("")}
        ${ROWS.map(([k, label]) => `<span class="cp-l">${rl(k, label)}</span>${vs.map((v, i) => {
          const m = normMetrics(v.metrics), gone = ap && ap.variant_id !== v.id;
          const lab = k === "restored" ? m.restLabel : label;
          return `<span class="cp-v${win[k] === i ? " win" : ""}${gone ? " gone" : ""}">${(fmt[k] ?? num)(m[k])}${win[k] === i ? '<i>best</i>' : ""}</span>`;
        }).join("")}`).join("")}
        <span class="cp-l">Resources</span>${vs.map((v) => { const m = normMetrics(v.metrics); return `<span class="cp-s">${num(m.sorties)} sorties · ${num(m.work_orders)} work orders · ${num(m.generators)} generators<br>TuringDB change <code>${esc(chgLabel(v.change_id))}</code></span>`; }).join("")}
        <span class="cp-l">Differences</span>${vs.map((v, i) => `<span class="cp-d">${wins[i].length ? "Wins on " + esc(wins[i].map(lcFirst).join(", ")) : "No outright wins"}</span>`).join("")}
      </div><p class="sd-ph">${PLACEHOLDER_NOTE}</p></div>`;
  }
  const show = (on) => {
    isOpen = on;
    if (on) onOpen?.();
    el.hidden = !on;
    pill.hidden = on || vs.length < 2 || !!ap;
  };
  el.addEventListener("click", async (e) => {
    if (e.target.closest(".cp-x") || e.target === el) return show(false);
    const b = e.target.closest(".sd-approve");
    if (!b || !confirmClick(b)) return;
    b.disabled = true; b.textContent = "Approving…";
    try { await onApprove(b.dataset.id); } catch (err) { b.disabled = false; b.textContent = "Approve"; toast("Approve failed: " + err.message); }
  });
  pill.addEventListener("click", () => show(true));
  return {
    update(variants, approval) {
      vs = variants; ap = approval;
      pill.textContent = "Choose a plan";
      if (vs.length >= 2 && !auto) { auto = true; render(); show(true); return; }
      render();
      if (ap) pill.hidden = true; else if (!isOpen) pill.hidden = vs.length < 2;
    },
    open() { if (vs.length) { render(); show(true); } },
    close: () => show(false),
    reset() { vs = []; ap = null; auto = false; el.hidden = true; pill.hidden = true; isOpen = false; },
  };
}
