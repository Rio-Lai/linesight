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

export function createRealnet(map, card, getData) {
  const { THREE } = map;
  let built = false, objs = [], loading = false;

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
    const a = batch(routes, { width: 1.2, color: "--rock", y: 2, opacity: 0.45 });
    const b = batch(units, { width: 2.2, color: "--rock", y: 3, opacity: 0.85 });
    for (const o of [a, b]) if (o) objs.push(o);
    if (hubs.length) objs.push(addMarkers(map, hubs, { color: "--rock", size: 8, y: 4, shape: "diamond" }));
    const st = d.stats ?? {};
    const rows = STAT_ROWS.filter(([k]) => st[k] != null).map(([k, l, f]) => [l, f ? f(st[k]) : Number(st[k]).toLocaleString("en-GB", { maximumFractionDigits: 1 })]);
    card.innerHTML = `<p class="gk-k">Real network · Herefordshire</p>
      <dl class="gk-kv">${rows.map(([k, v]) => `<dt>${esc(k)}</dt><dd>${esc(v)}</dd>`).join("") || "<dt>Layer</dt><dd>loaded</dd>"}</dl>
      <p class="mu rn-attr">${esc(st.note ?? "Output of a separate optimiser.")} Real OpenStreetMap-derived data, shown in grey beside the fictional Severn network. ${esc(st.licence ?? "OpenStreetMap data © OpenStreetMap contributors, ODbL")}.</p>`;
    built = true;
  }
  return {
    async set(on) {
      if (on && !built && !loading) {
        loading = true;
        card.hidden = false;
        card.innerHTML = '<p class="gk-k">Real network</p><p class="mu">Loading…</p>';
        try { build(await getData()); } catch (e) { card.innerHTML = `<p class="gk-k">Real network</p><p class="mu">Not available yet: ${esc(e.message)}</p>`; }
        loading = false;
      }
      for (const o of objs) o.visible = on;
      card.hidden = !on;
    },
  };
}
