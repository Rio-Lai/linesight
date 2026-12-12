// Floating "knock-on path" graph: a small node-link SVG (segment -> feeder -> primary -> circuit -> BSP -> customers).
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);

const KIND = (sid = "", label = "") => {
  const s = (sid + " " + label).toLowerCase();
  if (/:seg|^seg|span/.test(s)) return { k: "span", t: "Span" };
  if (/fdr|feeder/.test(s)) return { k: "feeder", t: "Feeder" };
  if (/c33|c132|circuit/.test(s)) return { k: "circuit", t: "Circuit" };
  if (/bsp|gsp/.test(s)) return { k: "bsp", t: "Grid / bulk supply" };
  if (/pss|prim/.test(s)) return { k: "primary", t: "Primary" };
  return { k: "node", t: "" };
};

const tidyTitle = (t) => t;
export function createGraphView(el) {
  el.innerHTML = `<div class="gv-head"><span class="gk-k">Knock-on path</span><b class="gv-title"></b><button class="gv-pin" aria-label="Pin" aria-pressed="false" title="Keep visible while drones fly">Pin</button><button class="gv-x" aria-label="Close">×</button></div><svg class="gv-svg" role="img"></svg><div class="gv-foot"></div>`;
  const svg = el.querySelector("svg"), title = el.querySelector(".gv-title"), foot = el.querySelector(".gv-foot");
  let want = false, auto = false, pinned = false;
  const sync = () => { el.hidden = !(want && (pinned || !auto)); };
  const pin = el.querySelector(".gv-pin");
  pin.addEventListener("click", () => { pinned = !pinned; pin.setAttribute("aria-pressed", String(pinned)); pin.classList.toggle("on", pinned); sync(); });
  el.querySelector(".gv-x").addEventListener("click", () => api.hide());
  const api = {
    show(item) {
      const nodes = (item.path ?? []).map((n) => ({ ...n, ...KIND(n.sid, n.label) }));
      nodes.push({ sid: "cust", name: `${(item.customers ?? 0).toLocaleString("en-GB")} customers`, label: "", t: `${(item.psr_customers_est ?? item.psr_customers ?? 0).toLocaleString("en-GB")} PSR (est.)`, k: "customers" });
      const n = nodes.length, step = n > 6 ? 100 : 118, padX = 62;
      const W = padX * 2 + (n - 1) * step, H = 176;
      const xs = nodes.map((_, i) => padX + i * step);
      const ys = nodes.map((_, i) => (i % 2 ? 100 : 66));
      const maxc = Math.floor((step * 2) / 8.2);
      const wrap = (s) => {
        s = String(s ?? "");
        if (s.length <= maxc) return [s];
        let a = "", b = "";
        for (const w of s.split(" ")) { if (!b && (a + " " + w).trim().length <= maxc) a = (a + " " + w).trim(); else b = (b + " " + w).trim(); }
        if (!a) { a = s.slice(0, maxc); b = s.slice(maxc); }
        if (b.length > maxc) b = b.slice(0, maxc - 1) + "…";
        return b ? [a, b] : [a];
      };
      const rel = (raw) => { const m = /-([A-Za-z_]+)->/.exec(raw ?? ""); return (m ? m[1] : String(raw ?? "")).toLowerCase().replace(/_/g, " "); };
      let s = "";
      for (let i = 0; i < n - 1; i++) {
        const d = `M${xs[i]},${ys[i]} C${(xs[i] + xs[i + 1]) / 2},${ys[i]} ${(xs[i] + xs[i + 1]) / 2},${ys[i + 1]} ${xs[i + 1]},${ys[i + 1]}`;
        s += `<path d="${d}" class="gv-edge"/><path d="${d}" class="gv-run" style="animation-delay:${(i * 0.35).toFixed(2)}s"/>`;
        const raw = (item.path_edges ?? [])[i];
        if (raw) s += `<text x="${(xs[i] + xs[i + 1]) / 2}" y="${(ys[i] + ys[i + 1]) / 2 + 4}" class="gv-el">${esc(rel(raw))}</text>`;
      }
      nodes.forEach((nd, i) => {
        const last = i === n - 1, up = i % 2 === 0;
        const lines = wrap(nd.name ?? nd.label ?? nd.sid);
        const type = nd.t || nd.label || "";
        const y0 = up ? ys[i] - 20 - (lines.length - 1) * 16 - 16 : ys[i] + 30;
        const rows = [...lines.map((t) => ({ t, c: "gv-lab" })), ...(type ? [{ t: String(type).slice(0, maxc + 4), c: "gv-sub" }] : [])];
        const ordered = up ? rows : rows;
        s += `<g class="gv-node ${nd.k}${last ? " end" : ""}" style="animation-delay:${i * 0.08}s">
          ${last ? `<rect x="${xs[i] - 14}" y="${ys[i] - 14}" width="28" height="28" rx="6"/>` : `<circle cx="${xs[i]}" cy="${ys[i]}" r="${i === 0 ? 11 : 9}"/>`}
          <circle class="pulse" cx="${xs[i]}" cy="${ys[i]}" r="11" style="animation-delay:${(i * 0.35).toFixed(2)}s"/>
          ${ordered.map((r, k) => `<text x="${xs[i]}" y="${y0 + k * 16}" class="${r.c}">${esc(r.t)}</text>`).join("")}</g>`;
      });
      svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
      svg.style.minWidth = Math.min(W, 640) + "px";
      svg.innerHTML = s;
      title.textContent = tidyTitle(item.title ?? "");
      foot.textContent = (item.reasons ?? [])[0] ?? "";
      want = true; sync();
    },
    hide() { want = false; sync(); api.onHide?.(); },
    setAuto(a) { if (a !== auto) { auto = a; sync(); } },
  };
  return api;
}
