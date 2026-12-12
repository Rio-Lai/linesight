// Optional "Real network" overlay: simplified Herefordshire optimiser outputs (OSM-derived) in a muted colour + stats card.
// Server shape: {stats, hubs:[{lon,lat,...}], work_units:[{h,e,k,c:[[lon,lat]...]}], routes:[{v,c:[[lon,lat]...]}]}.
// A GeoJSON FeatureCollection is accepted too.
import { LineSegments2 } from "three/addons/lines/LineSegments2.js";
import { LineSegmentsGeometry } from "three/addons/lines/LineSegmentsGeometry.js";
import { LineMaterial } from "three/addons/lines/LineMaterial.js";
import { toXZ } from "./geo.js";
import { addMarkers } from "./netlayer.js";
import { esc } from "../kit/ui.js";

const STAT_ROWS = [["total_line_km", "Line inspected (km)"], ["hubs_selected", "Hubs"], ["sorties", "Sorties"], ["work_units", "Work units"], ["flight_energy_kwh", "Flight energy (kWh)"], ["median_sortie_min", "Median sortie (min)"], ["mean_share_of_usable_energy", "Battery share used", (v) => Math.round(v * 100) + " %"]];

const BANNER = "Real Herefordshire network, OpenStreetMap: the same planner at county scale";

/** hooks: {fade(f), follow: director-ish {follow,setFollow}, onChange(on)} */
export function createRealnet(map, card, getData, hooks = {}) {
  const { THREE } = map;
  let built = false, objs = [], loading = false, bounds = [], saved = null, prevFollow = null, active = false;
  const banner = document.createElement("div");
  banner.className = "sd-realbanner";
  banner.textContent = BANNER;
  banner.hidden = true;
  card.parentElement.appendChild(banner);

  function batch(polys, { width, color, y, opacity }) {
    const pos = [];
    for (const l of polys) for (let i = 1; i < l.length; i++) pos.push(l[i - 1].x, y, l[i - 1].z, l[i].x, y, l[i].z);
    if (!pos.length) return null;
    const geo = new LineSegmentsGeometry();
    geo.setPositions(pos);
    const mat = new LineMaterial({ color: 0, linewidth: width, transparent: true, opacity });
    map.tint(mat, color);
    const el = map.renderer.domElement;
    mat.resolution.set(el.clientWidth, el.clientHeight);
    new ResizeObserver(() => mat.resolution.set(el.clientWidth, el.clientHeight)).observe(el);
    const o = new LineSegments2(geo, mat);
    o.frustumCulled = false;
    map.add(o);
    return o;
  }
  const lonlat = (c) => toXZ(c[1], c[0]);

  function extract(d) {
    const routes = [], units = [], hubs = [];
    if (Array.isArray(d.routes)) for (const r of d.routes) routes.push(r.c.map(lonlat));
    if (Array.isArray(d.work_units)) for (const w of d.work_units) units.push(w.c.map(lonlat));
    if (Array.isArray(d.hubs)) for (const h of d.hubs) hubs.push(toXZ(h.lat, h.lon));
    const feats = d.features ?? [];
    for (const f of feats) {
      const g = f.geometry; if (!g) continue;
      if (g.type === "LineString") routes.push(g.coordinates.map(lonlat));
      else if (g.type === "Point") hubs.push(lonlat(g.coordinates));
    }
    return { routes, units, hubs };
  }

  function build(d) {
    const { routes, units, hubs } = extract(d);
    bounds = [...routes.flat(), ...units.flat(), ...hubs];
    const a = batch(routes, { width: 0.8, color: "--rock", y: 2, opacity: 0.3 });
    const b = batch(units, { width: 1.4, color: "--rock", y: 3, opacity: 0.7 });
    for (const o of [a, b]) if (o) objs.push(o);
    if (hubs.length) objs.push(addMarkers(map, hubs, { color: "--rock", size: 7, y: 4, shape: "diamond" }));
    const st = d.stats ?? {};
    const rows = STAT_ROWS.filter(([k]) => st[k] != null).map(([k, l, f]) => [l, f ? f(st[k]) : Number(st[k]).toLocaleString("en-GB", { maximumFractionDigits: 1 })]);
    card.innerHTML = `<p class="gk-k">Real network · Herefordshire</p>
      <dl class="gk-kv">${rows.map(([k, v]) => `<dt>${esc(k)}</dt><dd>${esc(v)}</dd>`).join("") || "<dt>Layer</dt><dd>loaded</dd>"}</dl>
      <p class="mu rn-attr">${esc(String(st.note ?? "Output of a separate optimiser.").replace(/Storm Desk/g, "Linesight"))} Real OpenStreetMap-derived data, drawn beside the fictional Severn network. ${esc(st.licence ?? "OpenStreetMap data © OpenStreetMap contributors, ODbL")}.</p>`;
    built = true;
  }
  const fitTo = () => {
    if (bounds.length < 2) return;
    let x0 = 1e9, x1 = -1e9, z0 = 1e9, z1 = -1e9;
    for (const p of bounds) { x0 = Math.min(x0, p.x); x1 = Math.max(x1, p.x); z0 = Math.min(z0, p.z); z1 = Math.max(z1, p.z); }
    const px = (x1 - x0) * 0.22, pz = (z1 - z0) * 0.22; // room for the side panels and banner
    map.fit([{ x: x0 - px, z: z0 - pz }, { x: x1 + px, z: z1 + pz }], 0.9, 0);
  };
  return {
    async set(on) {
      if (on === active) return;
      active = on;
      const d = hooks.director;
      if (on) {
        const v = map.view;
        saved = { x: v.target.x, z: v.target.z, dist: v.dist, az: v.az, el: v.el };
        if (d) { prevFollow = d.follow; if (d.follow) d.setFollow(false); }
        hooks.fade?.(0.18);
        banner.hidden = false;
      }
      if (on && !built && !loading) {
        loading = true;
        card.hidden = false;
        card.innerHTML = '<p class="gk-k">Real network</p><p class="mu">Loading…</p>';
        try { build(await getData()); } catch (e) { card.innerHTML = `<p class="gk-k">Real network</p><p class="mu">Not available yet: ${esc(e.message)}</p>`; }
        loading = false;
      }
      if (active !== on) return; // toggled off while loading
      for (const o of objs) o.visible = on;
      card.hidden = !on;
      if (on) fitTo();
      else {
        banner.hidden = true;
        hooks.fade?.(1);
        if (saved) map.flyTo(saved, 1200);
        if (d && prevFollow) d.setFollow(true);
        saved = null; prevFollow = null;
      }
    },
  };
}
