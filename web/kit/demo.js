// Grid Ops kit: the demo page's script. Draws the fictional sample network on the map, puts a hub on it and flies the
// tailsitter round a sortie from the hub in a loop, with the panels, time bar, legend and theme switch.
import { createMap } from "./map.js";
import { createTailsitter, poseTailsitter, spinProps, TAILSITTER_STAND } from "./tailsitter.js";
import { planFlight } from "./flight.js";
import { createTabPanel, createGroupedList, renderCard, createTimeBar, renderLegend, toast } from "./ui.js";
import { initTheme, cssVar } from "./theme.js";
import { SAMPLE_NETWORK as NET, linePoints, lineName, pointsAlong, polyLength } from "../data/sample-network.js";

initTheme(document.getElementById("themeBtn"));

// base map: plain by default; ?basemap=osm&lat=..&lon=..&zoom=.. puts OpenStreetMap tiles under the map's origin
const q = new URLSearchParams(location.search);
const map = createMap(document.getElementById("stage"), {
  extent: 5000,
  basemap: q.get("basemap") === "osm" ? "osm" : "plain",
  osm: { lat: Number(q.get("lat") ?? 0), lon: Number(q.get("lon") ?? 0), zoom: Number(q.get("zoom") ?? 13) },
  view: { x: 300, z: 500, dist: 15500, az: 0.35, el: 0.85 },
});

// ---------- the network ----------
const lines = NET.lines.map((l) => {
  const pts = linePoints(NET, l),
    tier = NET.tiers[l.tier];
  const towers = pointsAlong(pts, 260);
  map.addLine(pts.map((p) => ({ ...p, y: tier.towerHeight })), { color: tier.color, width: tier.width });
  map.addPosts(towers, tier.towerHeight, { color: tier.color });
  return { ...l, name: lineName(NET, l), pts, length: polyLength(pts), tierLabel: tier.label };
});
map.addPoints(NET.substations, { color: "--ink", size: 11, y: 4 });
for (const s of NET.substations) map.addLabel(s.name, { x: s.x, y: 4, z: s.z });

// hubs: a pad ring on the ground and a marker
const hubRing = (h) => {
  const pts = [];
  for (let i = 0; i <= 64; i++) {
    const a = (i / 64) * Math.PI * 2;
    pts.push({ x: h.x + Math.cos(a) * 60, z: h.z + Math.sin(a) * 60, y: 1 });
  }
  map.addLine(pts, { color: "--accent", width: 2 });
};
for (const h of NET.hubs) {
  hubRing(h);
  map.addLabel(h.name, { x: h.x, y: 2, z: h.z }, "accent");
}
map.addPoints(NET.hubs, { color: "--accent", size: 13, y: 3 });

// ---------- the drone and its sortie ----------
const SCALE = 24; // drawn size of the model on this map (body length 1.0 -> 24 map units)
const sortie = NET.sorties[0];
const hub = NET.hubs.find((h) => h.id === sortie.hub);
const flight = planFlight(hub, sortie.waypoints, { standHeight: TAILSITTER_STAND * SCALE });
map.addLine(flight.route.map((p) => ({ ...p, y: 2 })), { color: "--accent", width: 1.5, dashed: true, dashSize: 50, gapSize: 40 });
const drone = createTailsitter();
drone.scale.setScalar(SCALE);
map.add(drone);
const marker = map.addPoints([{ x: 0, z: 0 }], { color: "--scan", size: 10 });

let t = 0,
  playing = true,
  speed = 4,
  follow = false;
const bar = createTimeBar(document.body, {
  speeds: [1, 4, 10, 30],
  speed,
  onChange: (s) => {
    playing = s.playing;
    speed = s.speed;
  },
});

// ---------- panels ----------
const left = createTabPanel(document.body, "left", [
  { id: "lines", label: "Lines" },
  { id: "subs", label: "Substations" },
  { id: "hubs", label: "Hubs" },
]);
const right = createTabPanel(document.body, "right", [
  { id: "drone", label: "Drone" },
  { id: "map", label: "Map" },
]);

const pickLine = (l) => {
  map.fit(l.pts);
  toast(`${l.name} · ${l.tierLabel}`);
};
left.pane("lines").innerHTML = `<p class="gk-k">${NET.name}</p><div id="lineList"></div>`;
const lineList = createGroupedList(left.pane("lines").querySelector("#lineList"), {
  groupOf: (l) => l.tierLabel,
  label: (l) => l.name,
  sub: (l) => `${Math.round(l.length).toLocaleString("en-GB")} u`,
  dot: (l) => `var(${NET.tiers[l.tier].color})`,
  onPick: pickLine,
  open: ["Trunk lines"],
});
lineList.render(lines);

left.pane("subs").innerHTML = `<p class="gk-k">Substations</p><div id="subList"></div>`;
createGroupedList(left.pane("subs").querySelector("#subList"), {
  groupOf: (s) => NET.tiers[s.tier].label,
  label: (s) => s.name,
  onPick: (s) => map.flyTo({ x: s.x, z: s.z, dist: 1800 }),
  open: ["Trunk lines", "Feeder lines", "Spur lines"],
}).render(NET.substations);

left.pane("hubs").innerHTML = `<p class="gk-k">Hubs</p><div id="hubCards"></div>`;
for (const h of NET.hubs) {
  const c = document.createElement("div");
  renderCard(c, {
    kicker: "Hub",
    title: h.name,
    rows: [["Sorties", String(NET.sorties.filter((s) => s.hub === h.id).length)]],
    tags: [{ text: "Simulated", cls: "ok" }],
  });
  c.style.cursor = "pointer";
  c.addEventListener("click", () => map.flyTo({ x: h.x, z: h.z, dist: 1600 }));
  left.pane("hubs").querySelector("#hubCards").appendChild(c);
}

right.pane("drone").innerHTML = `<div id="droneCard"></div>
  <p><button class="gk-btn" id="followBtn">Follow drone</button> <button class="gk-btn quiet" id="fitBtn">Whole map</button></p>
  <p>Simulated flight; dimensions and speeds in arbitrary units.</p>`;
const droneCard = right.pane("drone").querySelector("#droneCard");
const followBtn = right.pane("drone").querySelector("#followBtn");
followBtn.addEventListener("click", () => {
  follow = !follow;
  followBtn.classList.toggle("on", follow);
  if (!follow) map.flyTo({ dist: 4000 });
});
right.pane("drone").querySelector("#fitBtn").addEventListener("click", () => {
  follow = false;
  followBtn.classList.remove("on");
  map.fit(NET.substations, 0.85, 0.35);
});

right.pane("map").innerHTML = `<div id="legend"></div><p class="gk-k" style="margin-top:14px">Data</p><p>${NET.note}</p>`;
renderLegend(right.pane("map").querySelector("#legend"), [
  { label: "Trunk lines", color: "var(--hv)" },
  { label: "Feeder lines", color: "var(--mv)" },
  { label: "Spur lines", color: "var(--lv)" },
  { label: "Substation", color: "var(--ink)", kind: "dot" },
  { label: "Hub", color: "var(--accent)", kind: "dot" },
  { label: "Drone", color: "var(--scan)", kind: "dot" },
  { label: "Sortie path", color: "var(--accent)", kind: "dash" },
]);

// ---------- every frame ----------
let cardTick = 0;
const fmt = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
map.onFrame((dt) => {
  if (playing) t = (t + dt * speed) % flight.duration;
  const s = flight.at(t);
  poseTailsitter(drone, s);
  spinProps(drone, dt * (playing ? speed : 0), s.power);
  marker.geometry.attributes.position.setXYZ(0, s.x, s.y + 30, s.z);
  marker.geometry.attributes.position.needsUpdate = true;
  if (follow) {
    map.view.target.set(s.x, s.y * 0.5, s.z);
    map.view.dist += (260 - map.view.dist) * Math.min(1, dt * 2);
  }
  bar.setClock(`${fmt(t)} / ${fmt(flight.duration)}`);
  bar.setPhase(s.phase);
  if ((cardTick += dt) > 0.2) {
    cardTick = 0;
    renderCard(droneCard, {
      kicker: "Tailsitter · simulated",
      title: hub.name + " sortie",
      tags: [{ text: s.phase, cls: s.phase === "cruise" ? "scan" : "ok" }],
      rows: [
        ["Height", `${Math.round(s.y - TAILSITTER_STAND * SCALE)} u`],
        ["Speed", `${Math.round(s.speed)} u/s`],
        ["Attitude", s.pitch > 1.2 ? "nose up" : "forward"],
        ["Progress", `${Math.round((t / flight.duration) * 100)} %`],
      ],
    });
  }
});

// a small read-only handle for checks and for poking at the demo in the console
window.gridopsKit = {
  map,
  flight,
  state: () => ({ t, playing, speed, follow, ...flight.at(t) }),
  seek: (sec) => (t = Math.max(0, Math.min(flight.duration, sec))),
  setFollow: (on) => {
    follow = !!on;
    followBtn.classList.toggle("on", follow);
  },
  cssVar,
};
