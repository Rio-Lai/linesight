// The storm: a translucent swirling disc with rain streaks, moving along storm.track in sync with the story clock.
import { toXZ, kmToUnits } from "./geo.js";
import { cssVar } from "../kit/theme.js";

const VERT = `varying vec2 vUv; void main(){ vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position,1.0); }`;
const FRAG = `
varying vec2 vUv; uniform float uTime; uniform vec3 uColor; uniform float uAlpha; uniform vec2 uDir;
float hash(vec2 p){ return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
void main(){
  vec2 p = vUv * 2.0 - 1.0; float r = length(p);
  if (r > 1.0) discard;
  float a = atan(p.y, p.x);
  // slowly rotating spiral of translucent rain bands
  float sp = a * 3.0 + r * 7.0 - uTime * 0.35;
  float arms = pow(0.5 + 0.5 * sin(sp), 1.6);
  float fine = 0.5 + 0.5 * sin(a * 9.0 + r * 26.0 - uTime * 0.6);
  float eye = smoothstep(0.06, 0.32, r);
  float body = 1.0 - smoothstep(0.62, 1.0, r);
  float front = dot(normalize(p + 1e-4), uDir);
  float lead = smoothstep(0.55, 0.98, r) * smoothstep(0.1, 0.95, front) * (1.0 - smoothstep(0.97, 1.0, r));
  float core = (1.0 - smoothstep(0.0, 0.42, r)) * 0.20;
  float w = fwidth(r) * 1.4;
  float rim = (1.0 - smoothstep(0.0, w, abs(r - 0.985))) * 0.7;
  vec2 q = vec2(p.x * 60.0 + p.y * 12.0, p.y * 8.0 + uTime * 1.4);
  vec2 cell = floor(q); float f = fract(q.y);
  float streak = step(0.92, hash(cell)) * smoothstep(0.0, 0.2, f) * (1.0 - smoothstep(0.3, 0.9, f)) * step(abs(fract(q.x) - 0.5), 0.16);
  float v = body * eye * (0.14 + 0.34 * arms + 0.10 * fine) + streak * body * 0.35 + lead * 0.55 + core + rim;
  gl_FragColor = vec4(uColor, v * uAlpha);
}`;

export function createStorm(map, clock) {
  const { THREE } = map;
  const mat = new THREE.ShaderMaterial({
    vertexShader: VERT, fragmentShader: FRAG, transparent: true, depthWrite: false,
    uniforms: { uTime: { value: 0 }, uColor: { value: new THREE.Color("#6f8fb0") }, uAlpha: { value: 0 }, uDir: { value: new THREE.Vector2(1, 0) } },
  });
  const mesh = new THREE.Mesh(new THREE.PlaneGeometry(2, 2), mat);
  mesh.rotation.x = -Math.PI / 2;
  mesh.position.y = 60;
  mesh.renderOrder = 5;
  mesh.visible = false;
  map.add(mesh);

  let track = []; // [{t, x, z, r, gust}]
  let trackLine = null;
  const state = { x: 0, z: 0, r: 0, gust: 0, active: false, t: 0 };

  function sample(t) {
    if (!track.length) return null;
    if (t <= track[0].t) return { ...track[0], k: 0 };
    for (let i = 1; i < track.length; i++) {
      if (t <= track[i].t) {
        const a = track[i - 1], b = track[i], k = (t - a.t) / (b.t - a.t || 1);
        const l = (u, v) => u + (v - u) * k;
        return { x: l(a.x, b.x), z: l(a.z, b.z), r: l(a.r, b.r), gust: l(a.gust, b.gust), dx: b.x - a.x, dz: b.z - a.z };
      }
    }
    return { ...track[track.length - 1] };
  }

  return {
    state,
    setTrack(points) {
      track = (points ?? []).map((p) => ({ t: p.t, ...toXZ(p.lat, p.lon), r: kmToUnits(p.radius_km ?? 20), gust: p.peak_gust_ms ?? 0 }))
        .sort((a, b) => a.t - b.t);
      if (trackLine) { map.scene.remove(trackLine); trackLine.geometry.dispose(); }
      if (track.length > 1) {
        trackLine = map.addLine(track.map((p) => ({ x: p.x, z: p.z, y: 3 })), { color: "--scan", width: 1.6, dashed: true, dashSize: 90, gapSize: 70, opacity: 0.55 });
      }
    },
    /** position at story time t; the disc fades in at the start and out after the end */
    update(t, dt) {
      mat.uniforms.uTime.value += dt;
      const s = track.length ? sample(Math.max(0, t)) : null;
      if (!s || (!state.runStarted && false)) { mesh.visible = false; state.active = false; return; }
      const first = track[0].t, last = track[track.length - 1].t;
      const fade = Math.min(1, (t - first + 2) / 3, (last + 5 - t) / 4);
      mesh.visible = fade > 0.01;
      state.active = mesh.visible;
      const dd = Math.min(1, Math.max(0, (map.view.dist - 2500) / 6500));
      mat.uniforms.uAlpha.value = Math.max(0, fade) * 0.95 * (0.3 + 0.7 * dd * dd * (3 - 2 * dd));
      mesh.position.x = s.x; mesh.position.z = s.z;
      const R = s.r * 1.35;
      mesh.scale.set(R, R, R);
      if (s.dx !== undefined) { const L = Math.hypot(s.dx, s.dz) || 1; mat.uniforms.uDir.value.set(s.dx / L, -s.dz / L); }
      Object.assign(state, { x: s.x, z: s.z, r: R, gust: s.gust, t });
    },
    reset() {
      track = []; mesh.visible = false; state.active = false;
      if (trackLine) { map.scene.remove(trackLine); trackLine = null; }
    },
    hasTrack: () => track.length > 0,
  };
}
