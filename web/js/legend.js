// Collapsible legend (bottom-left of the map). Presenter mode: starts open, folds itself ~20 s into the story.
import * as api from "./api.js";
import { PAYLOADS as P } from "./drones.js";

const FALLBACK = { rgb_thermal: { label: "RGB + thermal", color: "#6c8cff" }, lidar: { label: "LiDAR", color: "#f4c44e" }, uv_corona: { label: "UV corona", color: "#b48cf0" } };
const PAY = P && typeof P === "object" ? P : FALLBACK;
const sw = (kind, c = "var(--ink)") => `<i class="lg-sw ${kind}" style="--c:${c}"></i>`;
const row = (s, t) => `<li>${s}<span>${t}</span></li>`;

export function createLegend(parent, { presenter = () => true, clock } = {}) {
  const el = document.createElement("div");
  el.className = "sd-legend";
  const grad = "linear-gradient(90deg,#14d9c6,#7fe06a,#ffc02e,#ff7a26,#ff2540)";
  const pay = Object.values(PAY).map((p) => row(sw("dot", p.color), "Drone: " + (p.label ?? ""))).join("");
  el.innerHTML = `<button class="lg-tog" aria-expanded="false"><span>Legend</span><b>▸</b></button>
  <div class="lg-body" hidden><ul>
    ${row(`<i class="lg-sw line" style="background:${grad}"></i>`, "Line health, calm to failing")}
    ${row(sw("line thick"), "132 kV")}${row(sw("line mid"), "33 kV")}${row(sw("line thin"), "11 kV")}
    ${row(sw("dash"), "Underground cable")}
    ${row(sw("sq"), "Grid / bulk supply point")}${row(sw("dot"), "Primary substation")}${row(sw("ring", "var(--muted)"), "Network operating point")}
    ${row(sw("dia", "var(--accent)"), "Drone hub, depot")}
    ${pay}
    ${row(sw("dot", "#ff5c5c"), "Finding: damage")}${row(sw("dot", "#fbbf24"), "Finding: vegetation")}${row(sw("dot", "#4fd08a"), "Finding: clear")}
    ${row(`<i class="lg-sw storm"></i>`, "Storm gust field")}
  </ul></div>`;
  parent.appendChild(el);
  const tog = el.querySelector(".lg-tog"), body = el.querySelector(".lg-body");
  let user = false;
  const set = (on, byUser) => { if (byUser) user = true; body.hidden = !on; tog.setAttribute("aria-expanded", String(on)); tog.querySelector("b").textContent = on ? "▾" : "▸"; };
  tog.addEventListener("click", () => set(body.hidden, true));
  api.on("run.started", () => { user = false; set(!!presenter(), false); });
  api.on("*", (ev) => { if (!user && !body.hidden && presenter() && (clock?.t ?? ev.t ?? 0) >= 20) set(false, false); });
  set(!!presenter(), false);
  return { set };
}
