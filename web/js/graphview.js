// Floating "knock-on path" graph: a small node-link SVG (segment -> feeder -> primary -> circuit -> BSP -> customers).
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);

const KIND = (sid = "", label = "") => {
  const s = (sid + " " + label).toLowerCase();
  if (/:seg|^seg|span/.test(s)) return { k: "span", t: "Span" };
  if (/fdr|feeder/.test(s)) return { k: "feeder", t: "Feeder" };
  if (/c33|c132|circuit/.test(s)) return { k: "circuit", t: "Circuit" };
  if (/xfmr|transformer/.test(s)) return { k: "primary", t: "Transformer" };
  if (/gsp/.test(s)) return { k: "bsp", t: "Grid supply point" };
  if (/bsp/.test(s)) return { k: "bsp", t: "Bulk supply point" };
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
      const chain = (item.path ?? []).filter((n) => !/^cust/.test(n.sid ?? "")).map((n) => {
        const k = KIND(n.sid, n.label);
        if (/xfmr/i.test(n.sid ?? "")) return { ...n, k: "primary", t: "Transformer" };
        return { ...n, ...k };
      });
      const cust = { sid: "cust", name: `${(item.customers ?? 0).toLocaleString("en-GB")} customers`, t: `${(item.psr_customers_est ?? item.psr_customers ?? 0).toLocaleString("en-GB")} PSR (est.)`, k: "customers" };
      const n = chain.length, W = 700, padX = 56, H = 190;
      const step = (W - 2 * padX) / Math.max(1, n - 1);
      const xs = chain.map((_, i) => padX + i * step);
      const ys = chain.map((_, i) => (i % 2 ? 84 : 58));
      const maxc = Math.max(11, Math.floor((step * 1.9) / 7.4));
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
        if (raw && step > 70) s += `<text x="${(xs[i] + xs[i + 1]) / 2}" y="${(ys[i] + ys[i + 1]) / 2 - 10}" class="gv-el">${esc(rel(raw))}</text>`;
      }
      const label = (x, y0, nd, up) => {
        const lines = wrap(nd.name ?? nd.label ?? nd.sid);
        const rows = [...lines.map((t) => ({ t, c: "gv-lab" })), ...(nd.t ? [{ t: String(nd.t).slice(0, maxc + 6), c: "gv-sub" }] : [])];
        const start = up ? y0 - 18 - (rows.length - 1) * 14 : y0 + 26;
        return rows.map((r, k) => `<text x="${x}" y="${start + k * 14}" class="${r.c}">${esc(r.t)}</text>`).join("");
      };
      chain.forEach((nd, i) => {
        s += `<g class="gv-node ${nd.k}" style="animation-delay:${i * 0.08}s">
          <circle cx="${xs[i]}" cy="${ys[i]}" r="${i === 0 ? 10 : 8}"/>
          <circle class="pulse" cx="${xs[i]}" cy="${ys[i]}" r="10" style="animation-delay:${(i * 0.35).toFixed(2)}s"/>${label(xs[i], ys[i], nd, i % 2 === 0)}</g>`;
      });
      // customers hang off the primary
      let pi = chain.findIndex((c) => c.t === "Primary");
      if (pi < 0) pi = Math.min(1, n - 1);
      const cx = xs[pi] + Math.min(46, step * 0.5), cy = 152;
      s += `<path d="M${xs[pi]},${ys[pi]} Q${xs[pi]},${cy} ${cx - 16},${cy}" class="gv-edge"/><path d="M${xs[pi]},${ys[pi]} Q${xs[pi]},${cy} ${cx - 16},${cy}" class="gv-run"/>
        <text x="${xs[pi] + 6}" y="${(ys[pi] + cy) / 2 + 6}" class="gv-el" style="text-anchor:start">serves</text>
        <g class="gv-node customers end"><rect x="${cx - 14}" y="${cy - 12}" width="24" height="24" rx="6"/>
        <text x="${cx + 18}" y="${cy - 1}" class="gv-lab" style="text-anchor:start">${esc(cust.name)}</text><text x="${cx + 18}" y="${cy + 14}" class="gv-sub" style="text-anchor:start">${esc(cust.t)}</text></g>`;
      svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
      svg.removeAttribute("style");
      svg.innerHTML = s;
      title.textContent = item.title ?? "";
      foot.textContent = (item.reasons ?? [])[0] ?? "";
      want = true; sync();
    },
    isPinned: () => pinned,
    hide() { want = false; sync(); api.onHide?.(); },
    setAuto(a) { if (a !== auto) { auto = a; sync(); } },
  };
  return api;
}
