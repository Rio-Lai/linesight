// Restore and Dispatch on the map: NOP switches closing, restored feeders re-lighting, crews and generators moving
// from depot to site (straight-line lerp, simulated).
import { toXZ } from "./geo.js";
import { addMarkers } from "./netlayer.js";

export function createOps(map, idx, clock, fx) {
  const { THREE } = map;
  const jobs = [];
  const objs = [];
  const nopBy = new Map();
  for (const n of idx.nops.values()) { nopBy.set(n.sid, n); if (n.code) nopBy.set(n.code, n); }
  const accent = () => new THREE.Color(getComputedStyle(document.documentElement).getPropertyValue("--accent").trim() || "#3cc6bc");
  const ease = (k) => k * k * (3 - 2 * k);

  function makeSwitch(p, label) {
    const g = new THREE.Group();
    g.position.set(p.x, 30, p.z);
    const mat = new THREE.MeshBasicMaterial({ color: accent(), depthTest: false, transparent: true });
    const bar = new THREE.Group();
    const m = new THREE.Mesh(new THREE.BoxGeometry(170, 16, 16), mat);
    m.position.x = 85;
    bar.add(m);
    g.add(bar);
    for (const x of [0, 170]) { const c = new THREE.Mesh(new THREE.SphereGeometry(20, 14, 10), mat); c.position.x = x; g.add(c); }
    g.rotation.y = 0;
    g.renderOrder = 12; m.renderOrder = 12;
    bar.rotation.y = -1.0; // open
    map.add(g);
    const l = map.addLabel(label, { x: p.x, y: 70, z: p.z }, "accent");
    l.el.classList.add("sd-hub", "sd-nop");
    l.dy = 18;
    return { g, bar, mat, l };
  }

  function relight(sid) {
    const L = idx.lines.get(sid);
    if (!L || L.pts.length < 2) return null;
    const line = map.addLine(L.pts.map((p) => ({ ...p, y: 20 })), { color: "--accent", width: 2.5, opacity: 0.01 });
    line.renderOrder = 9;
    objs.push(line);
    return line;
  }

  return {
    onRestore(ev) {
      let k = 0;
      for (const plan of ev.plans ?? []) {
        for (const st of plan.steps ?? []) {
          const nop = nopBy.get(st.nop) ?? nopBy.get(st.nop_sid);
          if (!nop) continue;
          const sw = makeSwitch(nop, `${/open/i.test(st.action ?? "") ? "Open" : "Close"} ${nop.code ?? st.nop}`);
          objs.push(sw.g);
          const closing = !/open/i.test(st.action ?? "");
          jobs.push({ kind: "switch", sw, p: nop, closing, t0: clock.t + 1.0 + k * 1.6, done: false });
          if (closing && (st.to_feeder || plan.feeder_sid)) {
            const line = relight(st.to_feeder ?? plan.feeder_sid);
            if (line) jobs.push({ kind: "light", line, t0: clock.t + 2.0 + k * 1.6 });
          }
          k++;
        }
        const line = plan.feeder_sid ? relight(plan.feeder_sid) : null;
        if (line) jobs.push({ kind: "light", line, t0: clock.t + 1.5 + k * 1.2 });
      }
    },
    onDispatch(ev) {
      let k = 0;
      for (const wo of ev.work_orders ?? []) {
        const dep = idx.depots.get(wo.depot?.sid);
        const site = (wo.lat != null ? toXZ(wo.lat, wo.lon) : null) ?? idx.resolve(wo.sid);
        if (!dep || !site) continue;
        const mk = (shape, color, size, off) => {
          const pt = addMarkers(map, [{ x: dep.x, y: 40, z: dep.z }], { color, size, shape, order: 11 });
          objs.push(pt);
          return pt;
        };
        const van = mk("square", "--lidar", 14);
        jobs.push({ kind: "move", pt: van, a: dep, b: site, t0: clock.t + 1.0 + k * 1.1, dur: 13, label: wo.code });
        if (wo.generator) {
          const gen = mk("circle", "--uv", 13);
          jobs.push({ kind: "move", pt: gen, a: dep, b: { x: site.x + 80, z: site.z - 60 }, t0: clock.t + 2.0 + k * 1.1, dur: 15, label: "GEN" });
        }
        k++;
      }
    },
    update() {
      for (const j of jobs) {
        const k = clock.t - j.t0;
        if (k < 0) continue;
        if (j.kind === "switch") {
          const u = Math.min(1, k / 1.2);
          j.sw.bar.rotation.y = j.closing ? -1.0 * (1 - ease(u)) : -1.0 * ease(u);
          if (!j.done && u >= 1) { j.done = true; fx.ring(j.p.x, j.p.z, "#4fd08a", 420, 1.8, 30); }
        } else if (j.kind === "light") {
          j.line.material.opacity = Math.min(0.95, 0.01 + k * 0.7);
        } else if (j.kind === "move") {
          const u = ease(Math.min(1, k / j.dur));
          const a = j.pt.geometry.attributes.position;
          a.setXYZ(0, j.a.x + (j.b.x - j.a.x) * u, 40, j.a.z + (j.b.z - j.a.z) * u);
          a.needsUpdate = true;
          if (!j.done && u >= 1) { j.done = true; fx.ring(j.b.x, j.b.z, "#fbbf24", 260, 1.6, 30); }
        }
      }
    },
    reset() {
      for (const o of objs) map.scene.remove(o);
      objs.length = 0; jobs.length = 0;
    },
  };
}
