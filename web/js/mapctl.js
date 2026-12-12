import { METRES_PER_UNIT } from "./geo.js";
// Map controls (bottom-right), panel fold tabs, and footer credits.
const $ = (s) => document.querySelector(s);

export function createMapControls(parent, { map, idx, director }) {
  const el = document.createElement("div");
  el.className = "sd-mapctl";
  el.innerHTML = `<div class="mc-box mc-seg" role="group" aria-label="Base map"><button data-b="plain" class="on">Plain</button><button data-b="osm">OSM</button></div>
  <div class="mc-box mc-row"><button data-z="in" aria-label="Zoom in">+</button><button data-z="out" aria-label="Zoom out">−</button><button data-z="all" title="Fit the whole network">All</button></div>
  <button class="mc-box mc-only" aria-pressed="false">Map only</button>`;
  parent.appendChild(el);
  const manual = () => director?.setFollow(false);
  el.addEventListener("click", (e) => {
    const b = e.target.closest("button"); if (!b) return;
    if (b.dataset.z === "in" || b.dataset.z === "out") { manual(); map.flyTo({ dist: map.view.dist * (b.dataset.z === "in" ? 0.65 : 1.5) }, 350); }
    if (b.dataset.z === "all") {
      manual();
      const pts = [...idx.subs.values(), ...idx.depots.values()];
      const rot = (p) => p; // fit() works in world x/z
      map.fit(pts.map(rot), map.view.el, map.view.az);
    }
    if (b.dataset.b) {
      map.setBasemap(b.dataset.b);
      fitOsmTiles(map);
      el.querySelectorAll("[data-b]").forEach((x) => x.classList.toggle("on", x === b));
      credits.sync();
    }
    if (b.classList.contains("mc-only")) {
      const on = document.documentElement.classList.toggle("map-only");
      b.setAttribute("aria-pressed", String(on)); b.classList.toggle("on", on);
      b.textContent = on ? "Show panels" : "Map only";
    }
  });
  const credits = createCredits(parent, map);
  return { el };
}

function createCredits(parent, map) {
  const el = document.createElement("div");
  el.className = "sd-credits";
  el.innerHTML = `<button class="cr-tog" aria-expanded="false">Credits ▸</button><span class="cr-txt"></span>`;
  parent.appendChild(el);
  const tog = el.querySelector(".cr-tog"), txt = el.querySelector(".cr-txt");
  let open = false;
  const sync = () => {
    const osm = map.basemap === "osm";
    const full = '© <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a> contributors (ODbL) · fictional Severn Vale network · TuringDB';
    txt.innerHTML = open ? full : osm ? '© <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a> contributors' : "";
    tog.textContent = open ? "Credits ▾" : "Credits ▸";
    tog.setAttribute("aria-expanded", String(open));
  };
  tog.addEventListener("click", () => { open = !open; sync(); });
  sync();
  return { sync };
}

/** Square chevron tab at each panel's inner top edge; collapsed = slim edge tab with a vertical label. */
export function initFolds() {
  for (const [id, cls, side, label] of [["#foldL", "lp-off", "l", "Risk"], ["#foldR", "rp-off", "r", "Operations"]]) {
    const b = $(id);
    b.innerHTML = `<b class="fd-ch"></b><span class="fd-lab">${label}</span>`;
    const sync = () => { const off = document.documentElement.classList.contains(cls); b.setAttribute("aria-expanded", String(!off)); b.setAttribute("aria-label", `${off ? "Open" : "Collapse"} ${label} panel`); };
    b.addEventListener("click", () => { document.documentElement.classList.toggle(cls); sync(); });
    sync();
  }
}

// The kit's OSM tiles assume one map unit = one metre; Linesight uses 10 m per unit (geo.js METRES_PER_UNIT), so
// shrink the kit's tile group once, about the shared origin, to line the tiles up with the network.
function fitOsmTiles(map) {
  for (const g of map.scene.children) {
    if (!g.isGroup || g.userData.sdScaled || !g.children.length) continue;
    const w = g.children[0].geometry?.parameters?.width;
    if (!g.children.every((m) => m.isMesh && m.geometry?.parameters?.width === w) || !(w > 5000)) continue;
    g.scale.setScalar(1 / METRES_PER_UNIT);
    g.userData.sdScaled = true;
  }
}
