// Hubs, sorties (kit tailsitter + planFlight, as in kit/demo.js) and findings.
import { createTailsitter, poseTailsitter, spinProps, TAILSITTER_STAND } from "../kit/tailsitter.js";
import { planFlight } from "../kit/flight.js";
import { toXZ } from "./geo.js";
import { addMarkers } from "./netlayer.js";
import { hhmm } from "./panels.js";

/** Sensor payloads: the ring colour round each drone (the map legend imports this). */
export const PAYLOADS = { rgb_thermal: { label: "RGB zoom + thermal", color: "#6c8cff" }, lidar: { label: "LiDAR", color: "#f4c44e" }, uv_corona: { label: "UV corona", color: "#b48cf0" } };

/** Deterministic payload from the sortie's own sensor list: UV for partial discharge / alarms, LiDAR if vegetation drives at least half the targets. */
export function payloadOf(s) {
  const sen = s.sensors ?? [];
  if (sen.some((x) => /uv|corona/i.test(x.sensor ?? "") || /partial.?discharge|corona|sensor alarm|\balarm/i.test(x.reason ?? ""))) return "uv_corona";
  const veg = new Set(sen.filter((x) => /lidar/i.test(x.sensor ?? "") || /vegetation|overdue|cut_due/i.test(x.reason ?? "")).map((x) => x.sid));
  const n = (s.waypoints ?? []).length || 1;
  return veg.size * 2 >= n ? "lidar" : "rgb_thermal";
}

// Findings are revealed when the flying drone reaches the span. In the replay the story clock has the findings window at
// 39-51 s, so flights are sped up (never slowed) to reach every target by ~REVEAL_BY.
const REVEAL_BY = 53, MIN_WINDOW = 9;

const SCALE = 110;
const FIND = {
  damage: { color: "#ff5c5c", label: "Damage" },
  vegetation_contact: { color: "#fbbf24", label: "Vegetation" },
  clear: { color: "#4fd08a", label: "Clear" },
};

export function createDrones(map, idx, clock, fx, onToast) {
  const sorties = new Map();
  const hubs = new Map();
  const finds = [];
  const objs = [];
  const pending = [];
  const names = new Map();
  const { THREE } = map;
  let card = null, cardSid = null, onReveal = null;

  function ring(c, r, y = 2) {
    const pts = [];
    for (let i = 0; i <= 64; i++) pts.push({ x: c.x + Math.cos((i / 64) * 6.2832) * r, z: c.z + Math.sin((i / 64) * 6.2832) * r, y });
    return map.addLine(pts, { color: "--accent", width: 2 });
  }

  function onMission(ev) {
    const start = clock.t;
    for (const h of ev.hubs ?? []) {
      if (hubs.has(h.id)) continue;
      const p = toXZ(h.lat, h.lon);
      hubs.set(h.id, { ...h, ...p });
      objs.push(ring(p, 70), ring(p, 120));
      objs.push(addMarkers(map, [p], { color: "--accent", size: 16, y: 6, shape: "diamond", order: 8 }));
      const l = map.addLabel(h.name + " hub", { x: p.x, y: 10, z: p.z }, "accent");
      l.el.classList.add("sd-hub");
      l.dy = 16;
      fx.ring(p.x, p.z, "#3cc6bc", 380, 2.2);
    }
    const hubRingTimer = [];
    (ev.sorties ?? []).forEach((s, i) => {
      if (sorties.has(s.id)) return;
      const hub = hubs.get(s.hub_id);
      if (!hub || !s.waypoints?.length) return;
      const wps = s.waypoints.map((w) => ({ ...toXZ(w.lat, w.lon), sid: w.sid }));
      const flight = planFlight({ x: hub.x, z: hub.z }, wps, {
        standHeight: TAILSITTER_STAND * SCALE, cruiseSpeed: 135, climbRate: 20, hoverHeight: 40, cruiseHeight: 80,
        transitionTime: 2.6, groundTime: 0.8,
      });
      const route = map.addLine(flight.route.map((p) => ({ ...p, y: 3 })), { color: "--accent", width: 1.6, dashed: true, dashSize: 60, gapSize: 46, opacity: 0.85 });
      const drone = createTailsitter();
      drone.scale.setScalar(SCALE);
      map.add(drone);
      const payload = payloadOf(s);
      const glow = addMarkers(map, [{ x: 0, z: 0 }], { color: "--scan", size: 34, shape: "ring", order: 9 });
      glow.material.color.set(PAYLOADS[payload].color);
      // first time the flight passes each waypoint (in flight seconds), searched in order
      const arr = [];
      let from = 0;
      for (const w of wps) {
        let best = 1e18, bt = from;
        for (let t = from; t <= flight.duration; t += 0.25) { const q = flight.at(t); const d = Math.hypot(q.x - w.x, q.z - w.z); if (d < best) { best = d; bt = t; } else if (best < 80 && d > best + 400) break; }
        arr.push(bt); from = bt;
      }
      const t0 = start + 0.4 + (s.order ?? i) * 0.9;
      const lastArr = arr[arr.length - 1] ?? 0;
      const k = Math.max(1.5, lastArr / Math.max(MIN_WINDOW, REVEAL_BY - t0));
      const label = map.addLabel(s.id.toUpperCase().replace(/^SORTIE[-_ ]?/, "S"), { x: hub.x, y: 40, z: hub.z }, "accent");
      label.el.classList.add("sd-sortie");
      label.dy = -20;
      const N = 110, tp = new Float32Array(N * 3);
      const tg = new THREE.BufferGeometry();
      tg.setAttribute("position", new THREE.BufferAttribute(tp, 3));
      const tm = map.tint(new THREE.LineBasicMaterial({ color: 0, transparent: true, opacity: 0.7 }), "--accent");
      const trail = new THREE.Line(tg, tm);
      trail.frustumCulled = false; trail.visible = false;
      map.add(trail);
      sorties.set(s.id, { s, flight, drone, glow, route, label, trail, tp, N, last: 0, t0, wps, payload, arr, k, variant: ev.variant, variantName: ev.variant_name });
    });
  }

  const reached = (so, sid) => {
    if (!so) return true;
    const i = so.wps.findIndex((w) => w.sid === sid);
    if (i < 0) return (clock.t - so.t0) * so.k >= so.arr[so.arr.length - 1];
    return (clock.t - so.t0) * so.k >= so.arr[i];
  };

  /** Queue the finding; it is shown by update() when the drone reaches the span. Returns where it will appear. */
  function onFinding(ev) {
    const so = sorties.get(ev.sortie_id);
    const p = place(ev, so);
    if (!p) return null;
    const item = { ev, so, p };
    if (reached(so, ev.sid)) reveal(item); else pending.push(item);
    return { ...p, finding: ev.finding, severity: ev.severity, _pending: !item.done };
  }

  function place(ev, so) {
    return (ev.lat != null ? toXZ(ev.lat, ev.lon) : null) ?? idx.resolve(ev.sid) ?? (so?.wps?.length ? so.wps[Math.floor(so.wps.length / 2)] : null);
  }

  function reveal(item) {
    if (item.done) return;
    item.done = true;
    show(item.ev, item.so, item.p);
    if (item.ev.severity === "high" && onReveal) onReveal({ ...item.p, finding: item.ev.finding, severity: item.ev.severity });
  }

  function show(ev, so, p) {
    const f = FIND[ev.finding] ?? FIND.clear;
    const mk = addMarkers(map, [{ x: p.x, y: 34, z: p.z }], { color: "--ink", size: 13, shape: "circle", order: 10 });
    mk.material.color.set(f.color);
    mk.material.userData = { fixed: true };
    // the kit's tint() recolours on theme change; override by removing it from use: set after tint each frame is overkill, so keep a separate halo
    const halo = addMarkers(map, [{ x: p.x, y: 34, z: p.z }], { color: "--ink", size: 24, shape: "ring", order: 9 });
    halo.material.color.set(f.color);
    const note = (ev.note ?? "").length > 54 ? ev.note.slice(0, 52) + "…" : ev.note ?? "";
    const l = map.addLabel(f.label, { x: p.x, y: 40, z: p.z });
    l.el.title = note;
    l.el.classList.add("sd-find", ev.finding);
    fx.ring(p.x, p.z, f.color, ev.finding === "clear" ? 160 : 320, 1.8);
    finds.push({ mk, halo, l, color: f.color, born: performance.now() });
  }

  function recolour() { for (const f of finds) { f.mk.material.color.set(f.color); f.halo.material.color.set(f.color); } }
  map.onTheme(recolour);

  // ---- click-for-card (screen-space pick, so it works at any zoom) ----
  const canvas = map.renderer.domElement;
  const mount = canvas.parentElement ?? document.body;
  function closeCard() { card?.remove(); card = null; cardSid = null; }
  function screenOf(st) {
    const v = new THREE.Vector3(st.x, st.y + 10, st.z).project(map.camera);
    const r = canvas.getBoundingClientRect();
    return { x: r.left + ((v.x + 1) / 2) * r.width, y: r.top + ((1 - v.y) / 2) * r.height, vis: v.z < 1 };
  }
  function cardHtml(s) {
    const pl = PAYLOADS[s.payload];
    const tt = (clock.t - s.t0) * s.k;
    let i = s.arr.findIndex((a) => a > tt);
    const done = i < 0;
    if (done) i = s.arr.length - 1;
    const eta = s.t0 + (s.arr[i] ?? 0) / s.k;
    const vn = names.get(s.variant) ?? s.variantName ?? (s.variant ? null : "Shared inspection");
    return `<button class="sd-dc-x" aria-label="Close">×</button><b>Sortie ${s.s.id}</b>
      <div><i>Plan</i>${vn ?? "Shared inspection"}</div>
      <div><i>Payload</i><span class="sd-dc-dot" style="background:${pl.color}"></span>${pl.label}</div>
      <div><i>${done ? "Last span" : "Target span"}</i>${s.wps[i]?.sid ?? "n/a"}</div>
      <div><i>${done ? "Reached" : "ETA"}</i>${hhmm(eta)}</div>`;
  }
  function openCard(s) {
    closeCard();
    card = document.createElement("div");
    card.className = "sd-dronecard";
    card.innerHTML = cardHtml(s);
    card.addEventListener("pointerdown", (e) => e.stopPropagation());
    card.addEventListener("click", (e) => { if (e.target.closest(".sd-dc-x")) closeCard(); });
    mount.appendChild(card);
    cardSid = s.s.id;
  }
  let down = null;
  canvas.addEventListener("pointerdown", (e) => { down = { x: e.clientX, y: e.clientY }; });
  canvas.addEventListener("pointerup", (e) => {
    if (!down || Math.hypot(e.clientX - down.x, e.clientY - down.y) > 5) return;
    let best = null, bd = 30;
    for (const s of sorties.values()) {
      if (!s.state) continue;
      const q = screenOf(s.state);
      const d = Math.hypot(q.x - e.clientX, q.y - e.clientY);
      if (q.vis && d < bd) { bd = d; best = s; }
    }
    if (best) openCard(best); else closeCard();
  });

  return {
    onMission, onFinding,
    onReveal(fn) { onReveal = fn; },
    setVariantName(id, name) { names.set(id, name); },
    closeCard,
    sorties, hubs,
    bounds() {
      const pts = [...hubs.values()];
      for (const s of sorties.values()) pts.push(...s.wps);
      return pts;
    },
    update(dt) {
      for (let j = pending.length - 1; j >= 0; j--) if (reached(pending[j].so, pending[j].ev.sid)) { const it = pending[j]; pending.splice(j, 1); reveal(it); }
      if (card && cardSid) { const s = sorties.get(cardSid); if (s) { const h = cardHtml(s); if (card.dataset.h !== h) { card.dataset.h = h; card.innerHTML = h; } } }
      const sc = Math.max(38, Math.min(110, map.view.dist / 130));
      for (const s of sorties.values()) {
        s.drone.scale.setScalar(sc);
        const tt = (clock.t - s.t0) * s.k;
        const st = s.flight.at(Math.max(0, tt));
        poseTailsitter(s.drone, st);
        spinProps(s.drone, dt, tt > 0 && tt < s.flight.duration ? st.power : 0);
        s.glow.geometry.attributes.position.setXYZ(0, st.x, st.y + 26, st.z);
        s.glow.geometry.attributes.position.needsUpdate = true;
        s.glow.visible = tt > 0 && tt < s.flight.duration;
        s.state = st;
        const fly = tt > 0 && tt < s.flight.duration + 4;
        s.trail.visible = fly;
        if (fly) {
          s.last += dt;
          if (s.last > 0.12) {
            s.last = 0; const a = s.tp;
            a.copyWithin(3, 0, a.length - 3);
          }
          s.tp[0] = st.x; s.tp[1] = st.y + 8; s.tp[2] = st.z;
          if (s.first === undefined) { for (let k = 3; k < s.tp.length; k += 3) { s.tp[k] = st.x; s.tp[k + 1] = st.y; s.tp[k + 2] = st.z; } s.first = 1; }
          s.trail.geometry.attributes.position.needsUpdate = true;
        }
      }
    },
    flying() { for (const s of sorties.values()) if (s.glow.visible) return true; return false; },
    /** position of the first airborne drone, if any */
    lead() {
      for (const s of sorties.values()) if (s.glow.visible) return s.state;
      return null;
    },
    reset() {
      for (const s of sorties.values()) { map.scene.remove(s.drone, s.route, s.glow, s.trail); s.label.el.remove(); }
      for (const f of finds) { map.scene.remove(f.mk, f.halo); f.l.el.remove(); }
      for (const o of objs) map.scene.remove(o);
      pending.length = 0; closeCard();
      sorties.clear(); hubs.clear(); finds.length = 0; objs.length = 0;
      document.querySelectorAll(".sd-hub").forEach((e) => e.remove());
    },
  };
}
