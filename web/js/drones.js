// Hubs, sorties (kit tailsitter + planFlight, as in kit/demo.js) and findings.
import { createTailsitter, poseTailsitter, spinProps, TAILSITTER_STAND } from "../kit/tailsitter.js";
import { planFlight } from "../kit/flight.js";
import { toXZ } from "./geo.js";
import { addMarkers } from "./netlayer.js";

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
  const { THREE } = map;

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
      const glow = addMarkers(map, [{ x: 0, z: 0 }], { color: "--scan", size: 14, shape: "circle", order: 9 });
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
      sorties.set(s.id, { s, flight, drone, glow, route, label, trail, tp, N, last: 0, t0: start + 1.2 + (s.order ?? i) * 1.6, wps });
    });
  }

  function onFinding(ev) {
    const so = sorties.get(ev.sortie_id);
    const p = (ev.lat != null ? toXZ(ev.lat, ev.lon) : null) ?? idx.resolve(ev.sid) ?? (so?.wps?.length ? so.wps[Math.floor(so.wps.length / 2)] : null);
    if (!p) return null;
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
    return { ...p, finding: ev.finding, severity: ev.severity };
  }

  function recolour() { for (const f of finds) { f.mk.material.color.set(f.color); f.halo.material.color.set(f.color); } }
  map.onTheme(recolour);

  return {
    onMission, onFinding,
    sorties, hubs,
    bounds() {
      const pts = [...hubs.values()];
      for (const s of sorties.values()) pts.push(...s.wps);
      return pts;
    },
    update(dt) {
      const sc = Math.max(38, Math.min(110, map.view.dist / 130));
      for (const s of sorties.values()) {
        s.drone.scale.setScalar(sc);
        const tt = clock.t - s.t0;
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
      sorties.clear(); hubs.clear(); finds.length = 0; objs.length = 0;
      document.querySelectorAll(".sd-hub").forEach((e) => e.remove());
    },
  };
}
