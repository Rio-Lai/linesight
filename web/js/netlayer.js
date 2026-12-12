// The network on the map: lines coloured per segment by health, substations, depots, NOPs, storm pulses on spans.
import { LineSegments2 } from "three/addons/lines/LineSegments2.js";
import { LineSegmentsGeometry } from "three/addons/lines/LineSegmentsGeometry.js";
import { LineMaterial } from "three/addons/lines/LineMaterial.js";
import { toXZ } from "./geo.js";
import { cssVar } from "../kit/theme.js";

// health ramp: HI1 cool teal -> HI5 hot red (low bands stay dim so the hot ones read from the back of the room)
export const HEALTH_STOPS = ["#14d9c6", "#7fe06a", "#ffc02e", "#ff7a26", "#ff2540"];

export function indexNetwork(net) {
  const idx = { segs: new Map(), subs: new Map(), lines: new Map(), depots: new Map(), nops: new Map() };
  for (const s of net.substations ?? []) idx.subs.set(s.sid, { ...s, ...toXZ(s.lat, s.lon) });
  for (const d of net.depots ?? []) idx.depots.set(d.sid, { ...d, ...toXZ(d.lat, d.lon) });
  for (const n of net.nops ?? []) idx.nops.set(n.sid, { ...n, ...toXZ(n.lat, n.lon) });
  for (const l of net.lines ?? []) idx.lines.set(l.sid, { ...l, pts: (l.coords ?? []).map(([la, lo]) => toXZ(la, lo)) });
  for (const s of net.segments ?? []) idx.segs.set(s.sid, { ...s, ...toXZ(s.lat, s.lon) });
  /** sid -> {x, z} (a line resolves to its mid point) */
  idx.resolve = (sid) => {
    const a = idx.segs.get(sid) ?? idx.subs.get(sid) ?? idx.depots.get(sid) ?? idx.nops.get(sid);
    if (a) return { x: a.x, z: a.z };
    const l = idx.lines.get(sid);
    if (l?.pts.length) return l.pts[Math.floor(l.pts.length / 2)];
    return null;
  };
  return idx;
}

function hiValue(s) {
  const m = /(\d)/.exec(s.hi_band ?? "");
  if (m) return Math.min(5, Math.max(1, +m[1]));
  const h = Number(s.health_index);
  return Number.isFinite(h) ? Math.min(5, Math.max(1, h)) : 2;
}

const tierOf = (v, kind) => {
  const n = parseFloat(String(v ?? "")) || (kind === "c132" ? 132 : kind === "c33" ? 33 : 11);
  return n >= 100 ? "t132" : n >= 30 ? "t33" : "t11";
};
const TIER = {
  t132: { y: 40, w: 2.0, label: "132 kV" },
  t33: { y: 28, w: 1.3, label: "33 kV" },
  t11: { y: 18, w: 1.0, label: "11 kV" },
};

/** Round / square / diamond / ring markers at a fixed on-screen size. */
const texCache = {};
function shapeTex(THREE, shape) {
  if (texCache[shape]) return texCache[shape];
  const c = document.createElement("canvas");
  c.width = c.height = 64;
  const g = c.getContext("2d");
  g.fillStyle = g.strokeStyle = "#fff";
  g.lineWidth = 7;
  if (shape === "square") g.fillRect(8, 8, 48, 48);
  else if (shape === "diamond") { g.beginPath(); g.moveTo(32, 3); g.lineTo(61, 32); g.lineTo(32, 61); g.lineTo(3, 32); g.fill(); }
  else if (shape === "ring") { g.beginPath(); g.arc(32, 32, 24, 0, 7); g.stroke(); }
  else { g.beginPath(); g.arc(32, 32, 28, 0, 7); g.fill(); }
  return (texCache[shape] = new THREE.CanvasTexture(c));
}
export function addMarkers(map, pts, { color = "--ink", size = 10, y = 3, shape = "circle", order = 2 } = {}) {
  const { THREE } = map;
  const geo = new THREE.BufferGeometry().setFromPoints(pts.map((p) => new THREE.Vector3(p.x, p.y ?? y, p.z)));
  const mat = new THREE.PointsMaterial({ color: 0, size, sizeAttenuation: false, map: shapeTex(THREE, shape), transparent: true, alphaTest: 0.4, depthWrite: false });
  map.tint(mat, color);
  const p = new THREE.Points(geo, mat);
  p.renderOrder = order;
  p.frustumCulled = false;
  map.add(p);
  return p;
}

export function createNetLayer(map, net, idx) {
  const { THREE } = map;
  const groups = new Map(); // key -> {pos[], col[], base[], ids[], mat, obj}
  const segSlot = new Map(); // sid -> {g, i}
  const stormCol = new THREE.Color(cssVar("--scan") || "#5b8cff");
  const ramp = HEALTH_STOPS.map((h) => new THREE.Color(h));
  const rampAt = (h, out) => {
    const f = Math.min(3.9999, Math.max(0, h - 1)), i = Math.floor(f);
    return out.copy(ramp[i]).lerp(ramp[i + 1], f - i);
  };
  const tmp = new THREE.Color();
  const GREY = new THREE.Color("#8a918d");

  function group(tier, cable) {
    const key = tier + (cable ? "c" : "o");
    if (!groups.has(key)) groups.set(key, { key, tier, cable, pos: [], base: [], n: 0 });
    return groups.get(key);
  }
  function push(g, a, b, rgb, sid) {
    const y = g.cable ? 6 : TIER[g.tier].y;
    g.pos.push(a.x, y, a.z, b.x, y, b.z);
    g.base.push(rgb[0], rgb[1], rgb[2]);
    if (sid) segSlot.set(sid, { g, i: g.n });
    g.n++;
  }

  const c = new THREE.Color();
  for (const line of net.lines ?? []) {
    const L = idx.lines.get(line.sid);
    const pts = L.pts;
    const segs = (line.segments ?? []).map((sid) => idx.segs.get(sid)).filter(Boolean);
    if (pts.length < 2) continue;
    if (!segs.length) {
      const g = group(tierOf(line.voltage, line.kind), false);
      for (let k = 1; k < pts.length; k++) push(g, pts[k - 1], pts[k], [0.18, 0.2, 0.2]);
      continue;
    }
    segs.forEach((s, j) => {
      let k = pts.findIndex((p) => Math.abs(p.x - s.x) < 0.5 && Math.abs(p.z - s.z) < 0.5);
      if (k < 0) k = Math.min(pts.length - 1, j + 1);
      if (k < 1) k = 1;
      const cable = s.type === "cable";
      const g = group(tierOf(s.voltage ?? line.voltage, line.kind), cable);
      const hv = hiValue(s);
      rampAt(hv, c);
      { const f = Math.min(3.999, Math.max(0, hv - 1)), i0 = Math.floor(f), K = [0.06, 0.18, 0.5, 0.9, 1], kk = K[i0] + (K[i0 + 1] - K[i0]) * (f - i0); c.lerp(GREY, 1 - kk); }
      const dim = cable ? 0.5 : 1;
      push(g, pts[k - 1], pts[k], [c.r * dim, c.g * dim, c.b * dim], s.sid);
    });
  }

  const mats = [];
  const root = new THREE.Group();
  map.add(root);
  for (const g of groups.values()) {
    const geo = new LineSegmentsGeometry();
    geo.setPositions(g.pos);
    g.col = new Float32Array(g.n * 6);
    for (let i = 0; i < g.n; i++) g.col.set([...g.base.slice(i * 3, i * 3 + 3), ...g.base.slice(i * 3, i * 3 + 3)], i * 6);
    geo.setColors(g.col);
    const mat = new LineMaterial({
      color: 0xffffff, linewidth: TIER[g.tier].w, vertexColors: true, dashed: g.cable,
      dashSize: 22, gapSize: 14, worldUnits: false, transparent: true, opacity: g.tier === "t11" ? 0.95 : 1,
    });
    g.mat = mat;
    mats.push(mat);
    const obj = new LineSegments2(geo, mat);
    if (g.cable) obj.computeLineDistances();
    obj.frustumCulled = false;
    obj.renderOrder = g.tier === "t132" ? 3 : g.tier === "t33" ? 2 : 1;
    root.add(obj);
    g.obj = obj;
    g.dirty = false;
  }
  const el = map.renderer.domElement;
  const res = () => { for (const m of mats) m.resolution.set(el.clientWidth, el.clientHeight); };
  new ResizeObserver(res).observe(el);
  res();

  // ---- substations, depots, NOPs ----
  const subs = [...idx.subs.values()];
  const kindOf = (k) => (k === "gsp" ? 0 : k === "bsp" ? 1 : 2);
  const primDots = addMarkers(map, subs.filter((s) => s.kind === "primary"), { color: "--ink", size: 7, y: 44, shape: "circle" });
  addMarkers(map, subs.filter((s) => s.kind === "bsp"), { color: "--ink", size: 11, y: 46, shape: "square" });
  addMarkers(map, subs.filter((s) => s.kind === "gsp"), { color: "--ink", size: 15, y: 48, shape: "square" });
  const nopDots = addMarkers(map, [...idx.nops.values()], { color: "--muted", size: 7, y: 20, shape: "ring" });
  addMarkers(map, [...idx.depots.values()], { color: "--accent", size: 13, y: 22, shape: "diamond" });
  const labelEls = [];
  for (const s of subs.sort((a, b) => kindOf(a.kind) - kindOf(b.kind))) {
    const l = map.addLabel(s.name, { x: s.x, y: 26, z: s.z }, s.kind === "primary" ? "muted" : "");
    l.el.classList.add("sd-sub", s.kind);
    labelEls.push(l.el);
    l.el.dataset.sid = s.sid;
  }
  for (const d of idx.depots.values()) {
    const l = map.addLabel(/depot/i.test(d.name) ? d.name : d.name + " depot", { x: d.x, y: 12, z: d.z }, "accent");
    l.el.classList.add("sd-sub", "depot");
    l.dy = 14;
  }
  const labelLayer = map.renderer.domElement.parentElement.querySelector(".gk-labels");

  // ---- storm hits: spans pulse as the front passes ----
  let hits = []; // [{slot, t, gust}] sorted by t
  let lo = 0, hi = 0;
  const PULSE = 3.2;
  const amount = (dt) => (dt < 0 ? 0 : dt < 0.5 ? dt / 0.5 : 0.35 + 0.65 * Math.max(0, 1 - (dt - 0.5) / PULSE) * (0.6 + 0.4 * Math.cos(dt * 9)));
  function paint(slot, a0, k = 1) {
    const a = a0 * k;
    const { g, i } = slot;
    const b = g.base;
    tmp.setRGB(b[i * 3], b[i * 3 + 1], b[i * 3 + 2]).lerp(stormCol, Math.min(0.85, a * 0.85));
    if (a > 0.5) { tmp.r += (a - 0.5) * 0.5; tmp.g += (a - 0.5) * 0.5; tmp.b += (a - 0.5) * 0.5; }
    g.col.set([tmp.r, tmp.g, tmp.b, tmp.r, tmp.g, tmp.b], i * 6);
    g.dirty = true;
  }
  function flush() {
    for (const g of groups.values()) if (g.dirty) {
      g.obj.geometry.attributes.instanceColorStart.data.needsUpdate = true;
      g.dirty = false;
    }
  }

  // opacity / width are the product of: story dim, "fade" (real network on) and a zoom factor (11 kV / 33 kV thin out when far)
  const st = { dim: false, fade: 1, zoom: 1 };
  const baseOp = (g) => (g.tier === "t11" ? 0.95 : 1);
  function applyLook() {
    const z = st.zoom;
    for (const g of groups.values()) {
      const tz = g.tier === "t11" ? 0.4 + 0.6 * z : g.tier === "t33" ? 0.7 + 0.3 * z : 1;
      const wz = g.tier === "t11" ? 0.55 + 0.45 * z : g.tier === "t33" ? 0.8 + 0.2 * z : 1;
      g.mat.opacity = baseOp(g) * tz * (st.dim ? 0.2 : 1) * st.fade;
      g.mat.linewidth = TIER[g.tier].w * wz;
    }
    primDots.material.opacity = (0.25 + 0.75 * z) * st.fade;
    nopDots.material.opacity = z * st.fade;
    nopDots.visible = z > 0.15;
  }
  let lastZ = -1;
  const api = {
    root,
    /** 0..1 opacity of the whole fictional network (dims it while the real network is shown) */
    setOpacity(f) { st.fade = f; applyLook(); labelLayer?.style.setProperty("opacity", f < 1 ? String(Math.max(0.15, f)) : ""); },
    /** camera distance -> zoom factor (0 far .. 1 close) */
    setZoom(dist) { const z = Math.min(1, Math.max(0, (22000 - dist) / 17000)); if (Math.abs(z - lastZ) > 0.01) { lastZ = z; st.zoom = z; applyLook(); } },
    hits: () => hits.length,
    reset() {
      for (const [, slot] of segSlot) paint(slot, 0);
      hits = []; lo = hi = 0; flush();
    },
    setHits(list) {
      const seen = new Map();
      for (const h of list) if (segSlot.has(h.sid)) seen.set(h.sid, { slot: segSlot.get(h.sid), t: h.t_hit ?? 0, sid: h.sid, k: Math.min(1.15, 0.45 + 0.55 * ((h.gust_ms ?? 32) / 38)) });
      hits = [...seen.values()].sort((a, b) => a.t - b.t);
      lo = hi = 0;
    },
    /** advance the pulse state to story time t */
    update(t) {
      if (!hits.length) return;
      while (hi < hits.length && hits[hi].t <= t) hi++;
      let work = false;
      for (let i = lo; i < hi; i++) {
        const dt = t - hits[i].t;
        paint(hits[i].slot, amount(dt), hits[i].k);
        work = true;
        if (dt > PULSE + 0.6 && i === lo) { paint(hits[i].slot, 0.35, hits[i].k); lo++; }
      }
      if (work) flush();
    },
    setDim(on) { st.dim = on; applyLook(); },
    setFar(far) { labelLayer?.classList.toggle("far", far); },
    setPlay(set) { for (const e of labelEls) e.classList.toggle("play", set.has(e.dataset.sid)); },
    setNear(f) { labelLayer?.classList.toggle("near", f); },
    setVeryFar(f) { labelLayer?.classList.toggle("vfar", f); },
  };
  return api;
}
