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
      nodes.push({ sid: "cust", label: `${(item.customers ?? 0).toLocaleString("en-GB")} customers`, name: `${(item.psr_customers ?? 0).toLocaleString("en-GB")} on PSR`, k: "customers", t: "Impact" });
      const n = nodes.length, W = 560, H = 150, padX = 66;
      const xs = nodes.map((_, i) => padX + (i * (W - 2 * padX)) / Math.max(1, n - 1));
      const ys = nodes.map((_, i) => 62 + (i % 2 ? 20 : -8));
      const maxc = Math.max(10, Math.floor(((W - 2 * padX) / Math.max(1, n - 1)) * 2 / 7));
      let s = `<defs><filter id="gvglow"><feGaussianBlur stdDeviation="3"/></filter></defs>`;
      for (let i = 0; i < n - 1; i++) {
        const d = `M${xs[i]},${ys[i]} C${(xs[i] + xs[i + 1]) / 2},${ys[i]} ${(xs[i] + xs[i + 1]) / 2},${ys[i + 1]} ${xs[i + 1]},${ys[i + 1]}`;
        s += `<path d="${d}" class="gv-edge"/><path d="${d}" class="gv-run" style="animation-delay:${(i * 0.35).toFixed(2)}s"/>`;
        const raw = (item.path_edges ?? [])[i], lab = raw && (/-([A-Za-z_]+)->/.exec(raw)?.[1] ?? raw);
        if (lab) s += `<text x="${(xs[i] + xs[i + 1]) / 2}" y="${(ys[i] + ys[i + 1]) / 2 - 8}" class="gv-el">${esc(lab)}</text>`;
      }
      nodes.forEach((nd, i) => {
        const last = i === n - 1;
        s += `<g class="gv-node ${nd.k}${last ? " end" : ""}" style="animation-delay:${i * 0.08}s">
          ${last ? `<rect x="${xs[i] - 14}" y="${ys[i] - 14}" width="28" height="28" rx="6"/>` : `<circle cx="${xs[i]}" cy="${ys[i]}" r="${i === 0 ? 11 : 9}"/>`}
          <circle class="pulse" cx="${xs[i]}" cy="${ys[i]}" r="11" style="animation-delay:${(i * 0.35).toFixed(2)}s"/>
          <text x="${xs[i]}" y="${ys[i] + (i % 2 ? 36 : -24)}" class="gv-lab">${esc(String(nd.label ?? nd.sid).slice(0, maxc))}</text>
          <text x="${xs[i]}" y="${ys[i] + (i % 2 ? 50 : -38)}" class="gv-sub">${esc(String(nd.name ?? nd.t ?? "").slice(0, maxc + 4))}</text></g>`;
      });
      svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
      svg.innerHTML = s;
      title.textContent = item.title ?? "";
      foot.textContent = (item.reasons ?? [])[0] ?? "";
      want = true; sync();
    },
    hide() { want = false; sync(); api.onHide?.(); },
    setAuto(a) { if (a !== auto) { auto = a; sync(); } },
  };
  return api;
}
