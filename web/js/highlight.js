// Risk beacons on the map, the lit knock-on path, and little one-shot effects (expanding rings).
import { cssVar } from "../kit/theme.js";
import { toXZ } from "./geo.js";
import { addMarkers } from "./netlayer.js";

export function createFx(map) {
  const { THREE } = map;
  const geo = new THREE.RingGeometry(0.82, 1, 56);
  geo.rotateX(-Math.PI / 2);
  const live = [];
  return {
    ring(x, z, color, maxR = 200, dur = 1.6, y = 6) {
      const mat = new THREE.MeshBasicMaterial({ color: new THREE.Color(color), transparent: true, opacity: 0.9, depthWrite: false, side: THREE.DoubleSide });
      const m = new THREE.Mesh(geo, mat);
      m.position.set(x, y, z);
      m.renderOrder = 6;
      map.add(m);
      live.push({ m, t: 0, dur, maxR });
    },
    update(dt) {
      for (let i = live.length - 1; i >= 0; i--) {
        const f = live[i];
        f.t += dt;
        const k = f.t / f.dur;
        if (k >= 1) { map.scene.remove(f.m); f.m.material.dispose(); live.splice(i, 1); continue; }
        const s = 10 + (f.maxR - 10) * (1 - Math.pow(1 - k, 2));
        f.m.scale.set(s, 1, s);
        f.m.material.opacity = 0.9 * (1 - k);
      }
    },
  };
}

export function createBeacons(map, idx) {
  const { THREE } = map;
  const hot = () => new THREE.Color(cssVar("--ir") || "#ff5c5c");
  const beams = [];
  const ringGeo = new THREE.RingGeometry(0.8, 1, 56);
  ringGeo.rotateX(-Math.PI / 2);
  const beamGeo = new THREE.CylinderGeometry(5, 5, 1, 10, 1, true);
  const byId = new Map();
  let points = null;
  let fade = 1;

  function add(item) {
    if (byId.has(item.id)) return byId.get(item.id);
    const p = idx.resolve(item.sids?.[0] ?? item.path?.[0]?.sid) ?? (item.lat != null ? toXZ(item.lat, item.lon) : null);
    if (!p) return null;
    const top = item.rank <= 3;
    const color = hot();
    const group = new THREE.Group();
    group.position.set(p.x, 0, p.z);
    const h = top ? 420 : 280;
    const beam = new THREE.Mesh(beamGeo, new THREE.MeshBasicMaterial({ color, transparent: true, opacity: 0.32, depthWrite: false, blending: THREE.AdditiveBlending, side: THREE.DoubleSide }));
    beam.scale.set(top ? 1.4 : 1, h, top ? 1.4 : 1);
    beam.position.y = h / 2;
    group.add(beam);
    const rings = [0, 1].map((k) => {
      const r = new THREE.Mesh(ringGeo, new THREE.MeshBasicMaterial({ color, transparent: true, opacity: 0.45, depthWrite: false, side: THREE.DoubleSide }));
      r.position.y = 7;
      r.renderOrder = 6;
      group.add(r);
      return { mesh: r, off: k * 0.5 };
    });
    const core = addMarkers(map, [{ x: p.x, y: 12, z: p.z }], { color: "--ir", size: top ? 15 : 11, shape: "circle", order: 7 });
    map.add(group);
    const b = { item, group, beam, rings, core, size: top ? 170 : 110, sel: false, born: performance.now(), x: p.x, z: p.z };
    beams.push(b);
    byId.set(item.id, b);
    return b;
  }
  return {
    add,
    has: (id) => byId.has(id),
    pos: (id) => byId.get(id) && { x: byId.get(id).x, z: byId.get(id).z },
    setFade(f) { fade = f; for (const b of beams) b.core.material.opacity = f; },
    select(id) { for (const b of beams) b.sel = b.item.id === id; },
    update(dt, now) {
      const t = now / 1000;
      for (const b of beams) {
        const age = Math.min(1, (now - b.born) / 700);
        const boost = b.sel ? 1.7 : 1;
        const act = b.sel || b.item.rank <= 3;
        b.beam.material.opacity = (0.14 + 0.08 * Math.sin(t * 2.4 + b.x)) * age * (b.sel ? 1.6 : act ? 1 : 0.6) * fade;
        b.beam.scale.y = (b.sel ? 1.25 : 1) * (b.beam.position.y * 2) * age || 1;
        for (const r of b.rings) {
          const k = (t * 0.6 + r.off) % 1;
          const s = (14 + b.size * boost * (act ? 1 : 0.6) * k) * age;
          r.mesh.scale.set(s, 1, s);
          r.mesh.material.opacity = (act ? 0.5 : 0.22) * (1 - k) * age * fade;
        }
      }
    },
    reset() {
      for (const b of beams) { map.scene.remove(b.group); map.scene.remove(b.core); }
      beams.length = 0; byId.clear();
    },
  };
}

/** The knock-on path lit on the map: a soft wide line under a bright running-dash line. */
export function createPathLayer(map, idx) {
  const glow = map.addLine([{ x: 0, z: 0 }, { x: 1, z: 1 }], { color: "--accent", width: 11, opacity: 0.2, y: 26 });
  const core = map.addLine([{ x: 0, z: 0 }, { x: 1, z: 1 }], { color: "--accent", width: 4, dashed: true, dashSize: 70, gapSize: 45, y: 28 });
  const dots = addMarkers(map, [{ x: 0, z: 0 }], { color: "--accent", size: 12, y: 30, shape: "circle", order: 8 });
  glow.visible = core.visible = dots.visible = false;
  glow.renderOrder = 8; core.renderOrder = 9;
  let pts = [];

  const dist = (a, b) => Math.hypot(a.x - b.x, a.z - b.z);
  function nodePts(sid, from) {
    const l = idx.lines.get(sid);
    if (l && l.pts.length > 1) {
      const a = l.pts;
      return !from || dist(from, a[0]) <= dist(from, a[a.length - 1]) ? a : [...a].reverse();
    }
    const p = idx.resolve(sid);
    return p ? [p] : [];
  }
  return {
    /** item.path: [{sid,label,name}] in order from the span outwards */
    show(item) {
      pts = [];
      let prev = null;
      for (const n of item.path ?? []) {
        for (const p of nodePts(n.sid, prev)) {
          if (!prev || dist(prev, p) > 1) pts.push(p);
          prev = p;
        }
      }
      if (pts.length < 2) { this.hide(); return null; }
      const flat = [];
      for (const p of pts) flat.push(p.x, 28, p.z);
      for (const l of [glow, core]) {
        l.geometry.dispose();
        l.geometry.setPositions(flat);
        l.computeLineDistances();
        l.visible = true;
      }
      // beads at path nodes
      const nodes = (item.path ?? []).map((n) => idx.resolve(n.sid)).filter(Boolean);
      dots.geometry.dispose();
      dots.geometry.setFromPoints(nodes.map((p) => new map.THREE.Vector3(p.x, 30, p.z)));
      dots.visible = true;
      return pts;
    },
    hide() { glow.visible = core.visible = dots.visible = false; pts = []; },
    update(dt) { if (core.visible) core.material.dashOffset -= dt * 160; },
    points: () => pts,
  };
}
