// "Draw storm" (live mode only): click 2-5 points along a track, pick radius and peak gust, then Run storm.
import { toXZ, toLatLon, kmToUnits } from "./geo.js";
import { cssVar } from "../kit/theme.js";

export function createDraw(map, onToast) {
  const { THREE } = map;
  const el = map.renderer.domElement;
  const stage = el.parentElement;
  const ctl = document.createElement("div");
  ctl.className = "sd-draw"; ctl.hidden = true;
  ctl.innerHTML = `<p>Click 2–5 points along the storm's track, then press <b>Run storm</b>. <span class="mu">Esc cancels.</span></p>
    <span class="grp">Peak gust ${[30, 38, 45].map((v) => `<button class="gk-btn quiet" data-g="${v}">${v} m/s</button>`).join("")}</span>
    <span class="grp">Radius ${[10, 15, 20].map((v) => `<button class="gk-btn quiet" data-r="${v}">${v} km</button>`).join("")}</span>
    <span class="grp"><button class="gk-btn quiet" data-a="undo">Undo</button><button class="gk-btn quiet" data-a="clear">Clear</button><button class="gk-btn quiet" data-a="cancel">Cancel</button></span>`;
  document.body.appendChild(ctl);

  let active = false, pts = [], radius = 15, peak = 38, line = null, labels = [];
  const group = new THREE.Group();
  map.add(group);
  const ray = new THREE.Raycaster(), plane = new THREE.Plane(new THREE.Vector3(0, 1, 0), 0);

  function paintBtns() {
    for (const b of ctl.querySelectorAll("[data-g]")) b.classList.toggle("on", +b.dataset.g === peak);
    for (const b of ctl.querySelectorAll("[data-r]")) b.classList.toggle("on", +b.dataset.r === radius);
  }
  function rebuild() {
    for (const c of [...group.children]) { group.remove(c); c.traverse?.((o) => { o.geometry?.dispose(); o.material?.dispose?.(); }); }
    if (line) { map.scene.remove(line); line.geometry.dispose(); line = null; }
    for (const l of labels) l.el.remove();
    labels = [];
    const R = kmToUnits(radius), col = new THREE.Color(cssVar("--scan") || "#5b8cff");
    const mat = () => new THREE.MeshBasicMaterial({ color: col, transparent: true, opacity: 0.16, depthWrite: false, side: THREE.DoubleSide });
    pts.forEach((p, i) => {
      const c = new THREE.Mesh(new THREE.CircleGeometry(R, 48), mat());
      c.rotation.x = -Math.PI / 2; c.position.set(p.x, 4, p.z); group.add(c);
      const l = map.addLabel(String(i + 1), { x: p.x, y: 12, z: p.z });
      l.el.classList.add("sd-pt"); l.dx = 0; l.dy = 0; labels.push(l);
      if (i) {
        const a = pts[i - 1], dx = p.x - a.x, dz = p.z - a.z, L = Math.hypot(dx, dz) || 1;
        const g = new THREE.Group(); g.position.set((a.x + p.x) / 2, 4, (a.z + p.z) / 2); g.rotation.y = -Math.atan2(dz, dx);
        const m = new THREE.Mesh(new THREE.PlaneGeometry(1, 1), mat());
        m.rotation.x = -Math.PI / 2; m.scale.set(L, 2 * R, 1); g.add(m); group.add(g);
      }
    });
    if (pts.length > 1) line = map.addLine(pts.map((p) => ({ x: p.x, z: p.z, y: 10 })), { color: "--scan", width: 3, dashed: true, dashSize: 70, gapSize: 45 });
    paintBtns();
  }
  function groundAt(cx, cy) {
    const r = el.getBoundingClientRect();
    ray.setFromCamera(new THREE.Vector2(((cx - r.left) / r.width) * 2 - 1, -((cy - r.top) / r.height) * 2 + 1), map.camera);
    const hit = new THREE.Vector3();
    return ray.ray.intersectPlane(plane, hit) ? hit : null;
  }
  let down = null;
  el.addEventListener("pointerdown", (e) => { down = { x: e.clientX, y: e.clientY, b: e.button, shift: e.shiftKey }; });
  el.addEventListener("pointerup", (e) => {
    if (!active || !down || down.b !== 0 || down.shift || Math.hypot(e.clientX - down.x, e.clientY - down.y) > 5) return;
    const g = groundAt(e.clientX, e.clientY);
    if (!g) return;
    if (pts.length >= 5) return onToast("A storm track takes at most 5 points. Undo or Clear to change it.");
    const ll = toLatLon(g.x, g.z);
    pts.push({ x: g.x, z: g.z, ...ll });
    rebuild();
  });
  ctl.addEventListener("click", (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    if (b.dataset.g) peak = +b.dataset.g;
    if (b.dataset.r) radius = +b.dataset.r;
    if (b.dataset.a === "undo") pts.pop();
    if (b.dataset.a === "clear") pts = [];
    if (b.dataset.a === "cancel") return api.exit(true);
    rebuild();
  });
  addEventListener("keydown", (e) => { if (e.key === "Escape" && active) api.exit(true); });

  const api = {
    get active() { return active; },
    get hasPoints() { return pts.length > 0; },
    enter() { active = true; ctl.hidden = false; stage.classList.add("drawing"); rebuild(); api.onChange?.(true); },
    exit(clear = true) {
      active = false; ctl.hidden = true; stage.classList.remove("drawing");
      if (clear) { pts = []; rebuild(); }
      api.onChange?.(false);
    },
    storm() {
      if (pts.length < 2) return null;
      return { waypoints: pts.map((p) => [+p.lat.toFixed(4), +p.lon.toFixed(4)]), radius_km: radius, peak_ms: peak, name: "Custom storm" };
    },
  };
  return api;
}
