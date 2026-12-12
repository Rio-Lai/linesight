// The camera "director": frames the action (overview -> storm -> selected risk -> drones). Stops as soon as the user
// drags, scrolls or pinches the map; the "Follow story" toggle brings it back.
export const HOME_VIEW = { x: 300, z: -250, dist: 14200, az: 0.32, el: 0.68 };
export function createDirector(map, onChange) {
  let follow = true;
  let mode = "overview";
  let flyUntil = 0;
  let stormRef = null;
  const el = map.renderer.domElement;

  const HOME = { x: 300, z: -250, dist: 14200, az: 0.32, el: 0.68 };
  const fly = (to, ms = 1600) => { map.flyTo(to, ms); flyUntil = performance.now() + ms; };

  const stop = () => { if (follow) { follow = false; mode = "user"; onChange?.(false); } };
  let down = false;
  el.addEventListener("pointerdown", () => (down = true));
  addEventListener("pointerup", () => (down = false));
  el.addEventListener("pointermove", (e) => { if (down && e.buttons) stop(); });
  el.addEventListener("wheel", stop, { passive: true });

  function frameBox(pts, { el: elev = 0.85, az = 0.12, pad = 1.25, minDist = 1800, ms = 1800 } = {}) {
    if (!pts.length) return;
    let x0 = 1e9, x1 = -1e9, z0 = 1e9, z1 = -1e9;
    for (const p of pts) { x0 = Math.min(x0, p.x); x1 = Math.max(x1, p.x); z0 = Math.min(z0, p.z); z1 = Math.max(z1, p.z); }
    const r = Math.max(x1 - x0, (z1 - z0) * 1.5) / 2;
    const fov = (map.camera.fov * Math.PI) / 180;
    const dist = Math.max(minDist, (r / Math.tan(fov / 2)) * pad * 0.8);
    fly({ x: (x0 + x1) / 2, z: (z0 + z1) / 2, dist, el: elev, az }, ms);
  }

  return {
    get follow() { return follow; },
    setFollow(on) {
      follow = on;
      if (on && mode === "user") mode = "overview";
      onChange?.(follow);
    },
    get mode() { return mode; },
    overview(force) { if (!follow && !force) return; mode = "overview"; fly(HOME, 1800); },
    storm(stormState) { if (!follow) return; mode = "storm"; stormRef = stormState; fly({ x: stormState.x || 0, z: stormState.z || 0, dist: 9500, el: 0.85, az: 0.15 }, 1800); },
    /** pts: [{x,z}] the item's spans / path; explicit user picks pass force=true */
    risk(pts, force) {
      if (!follow && !force) return;
      mode = "risk";
      frameBox(pts, { el: 0.8, az: -0.18, minDist: 2600, pad: 1.4, ms: 1700 });
    },
    drones(pts) { if (!follow) return; mode = "drones"; frameBox(pts, { el: 0.85, az: 0.1, minDist: 3200, pad: 1.3, ms: 2200 }); },
    point(p, dist = 2400) { if (!follow) return; fly({ x: p.x, z: p.z, dist, el: 0.8 }, 1200); },
    update(dt) {
      if (!follow || mode !== "storm" || !stormRef?.active) return;
      if (performance.now() < flyUntil) return;
      const k = Math.min(1, dt * 1.2);
      map.view.target.x += (stormRef.x - map.view.target.x) * k;
      map.view.target.z += (stormRef.z - map.view.target.z) * k;
    },
  };
}
