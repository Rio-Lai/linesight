// Grid Ops kit: the 3D map. One WebGL renderer, scene and perspective camera over a flat ground, a map-style camera
// (drag to pan, right-drag or Shift-drag to turn and tilt, wheel or pinch to zoom), and layers for lines, points,
// posts, labels and any three.js object. The base map is "plain" (a sheet and a faint grid in the theme's colours) or
// "osm" (OpenStreetMap raster tiles, no key needed, shown with their attribution).
// Coordinates: map units, x east, z south (north is -z), y up. Colours are CSS custom properties ("--accent") so they
// follow the light/dark theme.
import * as THREE from "three";
import { Line2 } from "three/addons/lines/Line2.js";
import { LineMaterial } from "three/addons/lines/LineMaterial.js";
import { LineGeometry } from "three/addons/lines/LineGeometry.js";
import { cssVar, onThemeChange } from "./theme.js";

const OSM_URL = (z, x, y) => `https://tile.openstreetmap.org/${z}/${x}/${y}.png`;

/**
 * Create the map inside a container element (it gets a canvas and a label layer).
 * opts: extent (half-width of the ground in map units, default 6000), basemap ("plain" or "osm"),
 *   osm ({lat, lon, zoom}: the real place the map's origin sits on, only for the "osm" base map),
 *   view ({x, z, dist, az, el}: the first camera view).
 */
export function createMap(container, opts = {}) {
  const extent = opts.extent ?? 6000;
  const canvas = document.createElement("canvas");
  container.appendChild(canvas);
  const labelLayer = document.createElement("div");
  labelLayer.className = "gk-labels";
  container.appendChild(labelLayer);
  const attrib = document.createElement("div");
  attrib.className = "gk-attrib";
  attrib.hidden = true;
  container.appendChild(attrib);

  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(35, 1, 1, extent * 12);
  scene.fog = new THREE.Fog(0xffffff, extent * 2.2, extent * 6);

  const themed = []; // [{mat, token, key}] recoloured on every theme change
  const lineMats = [];
  const labels = [];
  const frameFns = [];

  function tint(mat, token, key = "color") {
    themed.push({ mat, token, key });
    mat[key].set(cssVar(token) || "#888");
    return mat;
  }

  // ---------- ground ----------
  const groundMat = tint(new THREE.MeshBasicMaterial({ color: 0xffffff }), "--bg");
  const ground = new THREE.Mesh(new THREE.PlaneGeometry(extent * 8, extent * 8), groundMat);
  ground.rotation.x = -Math.PI / 2;
  ground.position.y = -0.5;
  scene.add(ground);
  const gridMat = tint(new THREE.LineBasicMaterial({ color: 0, transparent: true, opacity: 0.55 }), "--faint");
  const grid = new THREE.Group();
  {
    const step = extent / 6,
      pts = [];
    for (let v = -extent; v <= extent + 1e-6; v += step) {
      pts.push(new THREE.Vector3(v, 0, -extent), new THREE.Vector3(v, 0, extent));
      pts.push(new THREE.Vector3(-extent, 0, v), new THREE.Vector3(extent, 0, v));
    }
    grid.add(new THREE.LineSegments(new THREE.BufferGeometry().setFromPoints(pts), gridMat));
  }
  scene.add(grid);
  const tiles = new THREE.Group();
  tiles.visible = false;
  scene.add(tiles);
  let osmBuilt = false;

  function buildOsm() {
    const o = opts.osm ?? { lat: 0, lon: 0, zoom: 13 };
    const z = o.zoom ?? 13,
      n = 2 ** z;
    const latR = (o.lat * Math.PI) / 180;
    const fx = ((o.lon + 180) / 360) * n;
    const fy = ((1 - Math.log(Math.tan(latR) + 1 / Math.cos(latR)) / Math.PI) / 2) * n;
    const unitsPerTile = (40075016.686 * Math.cos(latR)) / n; // one map unit = one ground metre on this base map
    const r = Math.ceil(extent / unitsPerTile) + 1;
    const loader = new THREE.TextureLoader();
    loader.setCrossOrigin("anonymous");
    const geo = new THREE.PlaneGeometry(unitsPerTile, unitsPerTile);
    for (let ty = Math.floor(fy) - r; ty <= Math.floor(fy) + r; ty++)
      for (let tx = Math.floor(fx) - r; tx <= Math.floor(fx) + r; tx++) {
        if (ty < 0 || ty >= n) continue;
        const mat = new THREE.MeshBasicMaterial({ color: 0xffffff, fog: false });
        loader.load(OSM_URL(z, ((tx % n) + n) % n, ty), (t) => {
          t.colorSpace = THREE.SRGBColorSpace;
          mat.map = t;
          mat.needsUpdate = true;
        });
        const m = new THREE.Mesh(geo, mat);
        m.rotation.x = -Math.PI / 2;
        m.position.set((tx + 0.5 - fx) * unitsPerTile, -0.2, (ty + 0.5 - fy) * unitsPerTile);
        tiles.add(m);
      }
    osmBuilt = true;
  }

  /** Base map: "plain" (default) or "osm" (OpenStreetMap tiles around opts.osm; no key needed). */
  function setBasemap(kind) {
    const osm = kind === "osm";
    if (osm && !osmBuilt) buildOsm();
    tiles.visible = osm;
    grid.visible = !osm;
    attrib.hidden = !osm;
    attrib.innerHTML = osm
      ? '© <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a> contributors'
      : "";
    map.basemap = osm ? "osm" : "plain";
  }

  // ---------- camera ----------
  const startView = opts.view ?? {};
  const view = {
    target: new THREE.Vector3(startView.x ?? 0, 0, startView.z ?? 0),
    dist: startView.dist ?? extent * 1.6,
    az: startView.az ?? 0,
    el: startView.el ?? 0.9,
  };
  let anim = null;
  function placeCamera() {
    const ce = Math.cos(view.el);
    camera.position.set(
      view.target.x - Math.sin(view.az) * ce * view.dist,
      view.target.y + Math.sin(view.el) * view.dist,
      view.target.z + Math.cos(view.az) * ce * view.dist,
    );
    camera.lookAt(view.target);
  }
  const clampView = () => {
    view.dist = Math.min(extent * 5, Math.max(15, view.dist));
    view.el = Math.min(1.5, Math.max(0.12, view.el));
  };

  /** Move the camera (instantly, or over ms milliseconds): {x, z, dist, az, el}, any subset. */
  function flyTo(to, ms = 700) {
    const from = { x: view.target.x, z: view.target.z, dist: view.dist, az: view.az, el: view.el };
    const end = { ...from, ...to };
    if (!ms) {
      Object.assign(view, { dist: end.dist, az: end.az, el: end.el });
      view.target.set(end.x, 0, end.z);
      clampView();
      return;
    }
    anim = { from, end, t0: performance.now(), ms };
  }

  /** Fit the view to a box of points [{x, z}]. */
  function fit(points, el = view.el, az = view.az) {
    let x0 = Infinity,
      x1 = -Infinity,
      z0 = Infinity,
      z1 = -Infinity;
    for (const p of points) {
      x0 = Math.min(x0, p.x);
      x1 = Math.max(x1, p.x);
      z0 = Math.min(z0, p.z);
      z1 = Math.max(z1, p.z);
    }
    const r = Math.max(x1 - x0, z1 - z0) / 2;
    const fov = (camera.fov * Math.PI) / 180;
    flyTo({ x: (x0 + x1) / 2, z: (z0 + z1) / 2, dist: (r / Math.tan(fov / 2)) * 1.15, el, az });
  }

  // pointer: left drag pans, right drag or Shift + drag turns and tilts, wheel zooms; touch: one finger pans, two pinch
  const ptrs = new Map();
  let mode = null,
    last = null,
    pinch = null;
  const ray = new THREE.Raycaster(),
    plane = new THREE.Plane(new THREE.Vector3(0, 1, 0), 0);
  function groundAt(cx, cy) {
    const r = canvas.getBoundingClientRect();
    ray.setFromCamera(
      new THREE.Vector2(((cx - r.left) / r.width) * 2 - 1, -((cy - r.top) / r.height) * 2 + 1),
      camera,
    );
    const hit = new THREE.Vector3();
    return ray.ray.intersectPlane(plane, hit) ? hit : null;
  }
  canvas.addEventListener("contextmenu", (e) => e.preventDefault());
  canvas.addEventListener("pointerdown", (e) => {
    canvas.setPointerCapture(e.pointerId);
    ptrs.set(e.pointerId, { x: e.clientX, y: e.clientY });
    anim = null;
    if (ptrs.size === 2) {
      const [a, b] = [...ptrs.values()];
      pinch = { d: Math.hypot(a.x - b.x, a.y - b.y), ang: Math.atan2(b.y - a.y, b.x - a.x) };
      mode = "pinch";
      return;
    }
    mode = e.button === 2 || e.shiftKey ? "turn" : "pan";
    last = { x: e.clientX, y: e.clientY, g: groundAt(e.clientX, e.clientY) };
  });
  canvas.addEventListener("pointermove", (e) => {
    if (!ptrs.has(e.pointerId)) return;
    ptrs.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (mode === "pinch" && ptrs.size === 2) {
      const [a, b] = [...ptrs.values()];
      const d = Math.hypot(a.x - b.x, a.y - b.y),
        ang = Math.atan2(b.y - a.y, b.x - a.x);
      view.dist *= pinch.d / Math.max(1, d);
      view.az -= ang - pinch.ang;
      pinch = { d, ang };
      clampView();
      return;
    }
    if (!last) return;
    if (mode === "turn") {
      view.az -= (e.clientX - last.x) * 0.005;
      view.el += (e.clientY - last.y) * 0.004;
      clampView();
      last = { x: e.clientX, y: e.clientY };
    } else if (mode === "pan" && last.g) {
      placeCamera();
      const g = groundAt(e.clientX, e.clientY);
      if (g) {
        view.target.x += last.g.x - g.x;
        view.target.z += last.g.z - g.z;
      }
    }
  });
  const up = (e) => {
    ptrs.delete(e.pointerId);
    if (ptrs.size === 0) {
      mode = null;
      last = null;
    }
  };
  canvas.addEventListener("pointerup", up);
  canvas.addEventListener("pointercancel", up);
  canvas.addEventListener(
    "wheel",
    (e) => {
      e.preventDefault();
      anim = null;
      view.dist *= Math.exp(e.deltaY * 0.0012);
      clampView();
    },
    { passive: false },
  );

  // ---------- layers ----------
  /** A line through points [{x, z, y?}] (y defaults to opts.y or 0): {color: "--token", width (px), dashed, y}. */
  function addLine(points, o = {}) {
    const pos = [];
    for (const p of points) pos.push(p.x, p.y ?? o.y ?? 0, p.z);
    const geo = new LineGeometry();
    geo.setPositions(pos);
    const mat = new LineMaterial({
      color: 0,
      linewidth: o.width ?? 2,
      dashed: !!o.dashed,
      dashSize: o.dashSize ?? 40,
      gapSize: o.gapSize ?? 30,
      transparent: o.opacity != null,
      opacity: o.opacity ?? 1,
    });
    tint(mat, o.color ?? "--ink");
    lineMats.push(mat);
    const line = new Line2(geo, mat);
    line.computeLineDistances();
    (o.parent ?? scene).add(line);
    return line;
  }

  /** Vertical posts (e.g. towers) at points [{x, z}], height h: {color: "--token"}. */
  function addPosts(points, h, o = {}) {
    const pts = [];
    for (const p of points) pts.push(new THREE.Vector3(p.x, 0, p.z), new THREE.Vector3(p.x, h, p.z));
    const mat = tint(new THREE.LineBasicMaterial({ color: 0 }), o.color ?? "--ink");
    const seg = new THREE.LineSegments(new THREE.BufferGeometry().setFromPoints(pts), mat);
    scene.add(seg);
    return seg;
  }

  const dotTex = (() => {
    const c = document.createElement("canvas");
    c.width = c.height = 64;
    const g = c.getContext("2d");
    g.fillStyle = "#fff";
    g.beginPath();
    g.arc(32, 32, 28, 0, Math.PI * 2);
    g.fill();
    return new THREE.CanvasTexture(c);
  })();

  /** Round markers at points [{x, z, y?}], a fixed size on screen: {color: "--token", size (px)}. */
  function addPoints(points, o = {}) {
    const geo = new THREE.BufferGeometry().setFromPoints(
      points.map((p) => new THREE.Vector3(p.x, p.y ?? o.y ?? 2, p.z)),
    );
    const mat = new THREE.PointsMaterial({
      color: 0,
      size: o.size ?? 9,
      sizeAttenuation: false,
      map: dotTex,
      transparent: true,
      alphaTest: 0.4,
      depthWrite: false,
    });
    tint(mat, o.color ?? "--ink");
    const pts = new THREE.Points(geo, mat);
    pts.renderOrder = 2;
    scene.add(pts);
    return pts;
  }

  /** A text label pinned to a map point {x, z, y?}; cls adds a class ("muted", "accent"). */
  function addLabel(text, p, cls = "") {
    const el = document.createElement("div");
    el.className = "gk-label" + (cls ? " " + cls : "");
    el.textContent = text;
    labelLayer.appendChild(el);
    const l = { el, p: new THREE.Vector3(p.x, p.y ?? 0, p.z), dx: 8, dy: -6 };
    labels.push(l);
    return l;
  }

  /** Add any three.js object to the scene. */
  function add(obj) {
    scene.add(obj);
    return obj;
  }

  function applyTheme() {
    renderer.setClearColor(new THREE.Color(cssVar("--bg")), 1);
    scene.fog.color.set(cssVar("--bg"));
    for (const t of themed) t.mat[t.key].set(cssVar(t.token) || "#888");
    for (const fn of themeFns) fn();
  }
  const themeFns = [];
  onThemeChange(applyTheme);

  function resize() {
    const W = container.clientWidth,
      H = container.clientHeight;
    if (!W || !H) return;
    renderer.setSize(W, H, false);
    camera.aspect = W / H;
    camera.updateProjectionMatrix();
    for (const m of lineMats) m.resolution.set(W, H);
  }
  new ResizeObserver(resize).observe(container);
  resize();

  const tmp = new THREE.Vector3();
  function placeLabels() {
    const W = container.clientWidth,
      H = container.clientHeight;
    for (const l of labels) {
      tmp.copy(l.p).project(camera);
      const vis = tmp.z < 1 && Math.abs(tmp.x) < 1.1 && Math.abs(tmp.y) < 1.1;
      l.el.style.display = vis ? "" : "none";
      if (vis)
        l.el.style.transform = `translate(${((tmp.x + 1) / 2) * W + l.dx}px,${((1 - tmp.y) / 2) * H + l.dy}px)`;
    }
  }

  let prev = performance.now();
  function frame(now) {
    const dt = Math.min(0.1, (now - prev) / 1000);
    prev = now;
    if (anim) {
      const k = Math.min(1, (now - anim.t0) / anim.ms),
        e = k * k * (3 - 2 * k);
      const f = anim.from,
        t = anim.end;
      view.target.set(f.x + (t.x - f.x) * e, 0, f.z + (t.z - f.z) * e);
      view.dist = f.dist * Math.pow(t.dist / f.dist, e);
      view.az = f.az + (t.az - f.az) * e;
      view.el = f.el + (t.el - f.el) * e;
      if (k >= 1) anim = null;
    }
    for (const fn of frameFns) fn(dt, now);
    placeCamera();
    renderer.render(scene, camera);
    placeLabels();
    requestAnimationFrame(frame);
  }

  const map = {
    THREE,
    renderer,
    scene,
    camera,
    view,
    basemap: "plain",
    setBasemap,
    flyTo,
    fit,
    addLine,
    addPosts,
    addPoints,
    addLabel,
    add,
    tint,
    /** Run fn(dt seconds, now ms) every frame, before the render. */
    onFrame: (fn) => frameFns.push(fn),
    /** Run fn after every theme change (to recolour your own materials). */
    onTheme: (fn) => themeFns.push(fn),
    applyTheme,
  };
  applyTheme();
  setBasemap(opts.basemap ?? "plain");
  clampView();
  requestAnimationFrame(frame);
  return map;
}
