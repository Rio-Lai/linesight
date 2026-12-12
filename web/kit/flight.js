// Grid Ops kit: a tailsitter's flight, as a pure function of time (no DOM, no three.js). Phases: takeoff (vertical,
// nose up), transition to forward flight, cruise along a path, transition back to nose-up, vertical landing, then on
// the ground. All parameters are in map units and seconds; the defaults are display values chosen for the demo, not
// performance figures of any aircraft.

export const FLIGHT_DEFAULTS = {
  hoverHeight: 40, // height reached by the vertical climb before the transition (map units)
  cruiseHeight: 70, // height held along the path (map units)
  climbRate: 8, // vertical speed in the climb and the descent (map units per second)
  cruiseSpeed: 45, // speed along the path (map units per second)
  transitionTime: 5, // seconds to go from nose-up to forward flight, and back
  cruisePitch: 0.12, // nose above the horizon in forward flight (rad)
  maxBank: 0.5, // steepest bank in turns (rad)
  groundTime: 4, // seconds on the pad before takeoff and after landing
  standHeight: 0, // height of the model's origin when it stands on the pad (TAILSITTER_STAND times your scale)
};

/** A smooth curve through points [{x, z}], sampled every `step` map units, as [{x, z}]. */
function smoothPath(pts, step) {
  const out = [];
  const P = (i) => pts[Math.max(0, Math.min(pts.length - 1, i))];
  for (let i = 0; i < pts.length - 1; i++) {
    const p0 = P(i - 1),
      p1 = P(i),
      p2 = P(i + 1),
      p3 = P(i + 2);
    const n = Math.max(2, Math.ceil(Math.hypot(p2.x - p1.x, p2.z - p1.z) / step));
    for (let k = 0; k < n; k++) {
      const t = k / n,
        t2 = t * t,
        t3 = t2 * t;
      const f = (a, b, c, d) =>
        0.5 * (2 * b + (-a + c) * t + (2 * a - 5 * b + 4 * c - d) * t2 + (-a + 3 * b - 3 * c + d) * t3);
      out.push({ x: f(p0.x, p1.x, p2.x, p3.x), z: f(p0.z, p1.z, p2.z, p3.z) });
    }
  }
  out.push({ ...pts[pts.length - 1] });
  return out;
}

const smooth = (a, b, x) => {
  const t = Math.min(1, Math.max(0, (x - a) / (b - a)));
  return t * t * (3 - 2 * t);
};
const wrap = (a) => Math.atan2(Math.sin(a), Math.cos(a));

/**
 * Plan one sortie from a pad {x, z} through waypoints [{x, z}] and back to the pad.
 * Returns {duration, phases: [{name, t0, t1}], at(t)}: at(t) gives
 * {x, y, z, heading, pitch, bank, speed, power, phase} for t in seconds (clamped to 0..duration).
 */
export function planFlight(pad, waypoints, params = {}) {
  const p = { ...FLIGHT_DEFAULTS, ...params };
  const route = smoothPath([pad, ...waypoints, pad], 5);
  const cum = [0];
  for (let i = 1; i < route.length; i++)
    cum.push(cum[i - 1] + Math.hypot(route[i].x - route[i - 1].x, route[i].z - route[i - 1].z));
  const L = cum[cum.length - 1];
  let T = p.transitionTime;
  let dTr = 0.5 * p.cruiseSpeed * T; // distance covered while speeding up (or slowing down)
  if (2 * dTr > L) {
    dTr = L / 2;
    T = (2 * dTr) / p.cruiseSpeed;
  }
  const tGround = p.groundTime,
    tUp = p.hoverHeight / p.climbRate,
    tCruise = (L - 2 * dTr) / p.cruiseSpeed,
    tDown = p.hoverHeight / p.climbRate;
  const phases = [];
  let t = 0;
  for (const [name, d] of [
    ["on pad", tGround],
    ["takeoff", tUp],
    ["transition", T],
    ["cruise", tCruise],
    ["transition back", T],
    ["landing", tDown],
    ["landed", tGround],
  ]) {
    phases.push({ name, t0: t, t1: t + d });
    t += d;
  }
  const duration = t;

  function along(s) {
    s = Math.max(0, Math.min(L, s));
    let lo = 0,
      hi = cum.length - 1;
    while (hi - lo > 1) {
      const m = (lo + hi) >> 1;
      if (cum[m] <= s) lo = m;
      else hi = m;
    }
    const a = route[lo],
      b = route[hi],
      k = (s - cum[lo]) / (cum[hi] - cum[lo] || 1);
    return { x: a.x + (b.x - a.x) * k, z: a.z + (b.z - a.z) * k };
  }
  function headingAt(s) {
    const a = along(Math.max(0, Math.min(L - 1, s) - 8)),
      b = along(Math.min(L, Math.max(1, s) + 8));
    return Math.atan2(-(b.x - a.x), -(b.z - a.z));
  }
  const h0 = headingAt(0),
    h1 = headingAt(L);

  function at(tq) {
    const tt = Math.max(0, Math.min(duration, tq));
    const ph = phases.find((q) => tt < q.t1) ?? phases[phases.length - 1];
    const u = tt - ph.t0;
    const up = Math.PI / 2;
    const base = { phase: ph.name, bank: 0 };
    const hoverY = p.standHeight + p.hoverHeight;
    switch (ph.name) {
      case "on pad":
        return { ...base, x: pad.x, z: pad.z, y: p.standHeight, heading: h1, pitch: up, speed: 0, power: 0 };
      case "takeoff": {
        const k = smooth(0, tUp, u);
        return { ...base, x: pad.x, z: pad.z, y: p.standHeight + p.hoverHeight * k, heading: h1 + wrap(h0 - h1) * k, pitch: up, speed: p.climbRate, power: 0.9 };
      }
      case "landing": {
        const k = smooth(0, tDown, u);
        return { ...base, x: pad.x, z: pad.z, y: hoverY - p.hoverHeight * k, heading: h1, pitch: up, speed: p.climbRate, power: 0.8 - 0.3 * k };
      }
      case "landed":
        return { ...base, x: pad.x, z: pad.z, y: p.standHeight, heading: h1, pitch: up, speed: 0, power: Math.max(0, 0.5 - u) };
      default: {
        // along the route: speeding up through the transition, cruising, slowing down through the transition back
        let s, v, pitchK, yK;
        if (ph.name === "transition") {
          s = (0.5 * p.cruiseSpeed * u * u) / T;
          v = (p.cruiseSpeed * u) / T;
          pitchK = smooth(0, T, u);
          yK = pitchK;
        } else if (ph.name === "cruise") {
          s = dTr + p.cruiseSpeed * u;
          v = p.cruiseSpeed;
          pitchK = 1;
          yK = 1;
        } else {
          s = L - dTr + p.cruiseSpeed * u - (0.5 * p.cruiseSpeed * u * u) / T;
          v = p.cruiseSpeed * (1 - u / T);
          pitchK = 1 - smooth(0, T, u);
          yK = pitchK;
        }
        const q = along(s);
        const h = headingAt(s);
        const turn = wrap(headingAt(s + 10) - headingAt(s - 10)) / 20; // rad per map unit
        const bank = Math.max(-p.maxBank, Math.min(p.maxBank, turn * v * v * 0.04)) * pitchK;
        return {
          ...base,
          x: q.x,
          z: q.z,
          y: hoverY + (p.cruiseHeight - p.hoverHeight) * yK,
          heading: h,
          pitch: up + (p.cruisePitch - up) * pitchK,
          bank,
          speed: v,
          power: 0.9 - 0.35 * pitchK,
        };
      }
    }
  }
  return { duration, phases, length: L, route, at };
}
