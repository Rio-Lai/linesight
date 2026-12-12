// Grid Ops kit: a tailsitter drone model. A lifting body with one fixed wing on each side, winglets at the tips, four
// motors on diagonal arms, props facing the nose, and legs at the tail it stands on. Drawn in the kit's line style
// (fill in the page colour, edges in ink). All dimensions are arbitrary units with the body length = 1.0; scale the
// returned group to whatever size suits your map.
// Body axes: X = across (left to right wing), Y = nose (up when standing on its tail), Z = belly side.
import * as THREE from "three";
import { cssVar, onThemeChange } from "./theme.js";

const BODY_LEN = 1.0,
  BODY_W = 0.46,
  BODY_T = 0.24,
  WING_ROOT = 0.86,
  WING_TIP = 0.56,
  WING_T = 0.12,
  WING_OUT = 1.7,
  ARM = 0.82,
  MOTOR_R = 0.07,
  PROP_R = 0.42;

/** Distance from the model's origin down to the tips of its legs: lift it by this (times your scale) to stand it on the ground. */
export const TAILSITTER_STAND = 0.82;

const thick = (x, t) =>
  5 * t * (0.2969 * Math.sqrt(x) - 0.126 * x - 0.3516 * x * x + 0.2843 * x ** 3 - 0.1036 * x ** 4);

/** A symmetric section, chord c along u (leading edge at +c/2), thickness ratio t. */
function section(c, t, n = 16) {
  const top = [],
    bot = [];
  for (let i = 0; i <= n; i++) {
    const x = (1 - Math.cos((Math.PI * i) / n)) / 2;
    top.push([c / 2 - x * c, thick(x, t) * c]);
  }
  for (let i = n - 1; i >= 1; i--) {
    const x = (1 - Math.cos((Math.PI * i) / n)) / 2;
    bot.push([c / 2 - x * c, -thick(x, t) * c]);
  }
  return top.concat(bot);
}

const SWAP = new THREE.Matrix4().set(0, 0, 1, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 1);
/** Extrude a section along X (chord along Y, thickness along Z), scaling it to `taper` at the far end. */
function extrude(pts, depth, taper = 1) {
  const shape = new THREE.Shape(pts.map((p) => new THREE.Vector2(p[0], p[1])));
  const g = new THREE.ExtrudeGeometry(shape, { depth, bevelEnabled: false, steps: 1 });
  if (taper !== 1) {
    const p = g.attributes.position;
    for (let i = 0; i < p.count; i++) {
      const f = 1 - (1 - taper) * (p.getZ(i) / depth);
      p.setX(i, p.getX(i) * f);
      p.setY(i, p.getY(i) * f);
    }
  }
  g.applyMatrix4(SWAP);
  g.computeVertexNormals();
  return g;
}

/**
 * Build one tailsitter. Returns a THREE.Group; its userData has `props` (for spinProps) and `recolor()` (called by
 * itself on theme changes). opts.colors: {fill, line, blade} as CSS custom properties (defaults "--bg", "--ink").
 */
export function createTailsitter(opts = {}) {
  const col = { fill: "--bg", line: "--ink", blade: "--ink", ...(opts.colors ?? {}) };
  const mFill = new THREE.MeshBasicMaterial({
    color: 0xffffff,
    side: THREE.DoubleSide,
    polygonOffset: true,
    polygonOffsetFactor: 1,
    polygonOffsetUnits: 1,
  });
  const mLine = new THREE.LineBasicMaterial({ color: 0 });
  const mSolid = new THREE.MeshBasicMaterial({ color: 0 });
  const mBlade = new THREE.MeshBasicMaterial({ color: 0, transparent: true, opacity: 0.6 });
  const mDisc = new THREE.LineBasicMaterial({ color: 0, transparent: true, opacity: 0.35 });

  const outlined = (geom, angle = 24) => {
    const g = new THREE.Group();
    g.add(new THREE.Mesh(geom, mFill));
    g.add(new THREE.LineSegments(new THREE.EdgesGeometry(geom, angle), mLine));
    return g;
  };
  const rod = (a, b, r) => {
    const d = new THREE.Vector3().subVectors(b, a),
      len = d.length();
    const m = new THREE.Mesh(new THREE.CylinderGeometry(r, r, len, 8, 1), mSolid);
    m.position.copy(a).addScaledVector(d, 0.5);
    m.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), d.normalize());
    return m;
  };
  const V = (x, y, z) => new THREE.Vector3(x, y, z);

  const drone = new THREE.Group();
  drone.rotation.order = "YXZ";

  // body: a thick lifting section, BODY_LEN along the nose axis
  const body = outlined(extrude(section(BODY_LEN, BODY_T / BODY_LEN, 18), BODY_W), 22);
  body.position.x = -BODY_W / 2;
  drone.add(body);

  // wings: one continuous fixed piece per side, tapered, with a winglet at each tip
  const prof = section(WING_ROOT, WING_T, 14);
  for (const side of [1, -1]) {
    const w = outlined(extrude(prof, WING_OUT, WING_TIP / WING_ROOT), 24);
    w.scale.x = side;
    w.position.x = (side * BODY_W) / 2;
    drone.add(w);
    const fin = outlined(
      extrude(
        [
          [WING_TIP / 2, 0],
          [-WING_TIP / 2, 0],
          [-WING_TIP / 2 - 0.1, 0.4],
          [-WING_TIP / 2 + 0.16, 0.4],
        ],
        0.014,
      ),
      30,
    );
    fin.position.x = side * (BODY_W / 2 + WING_OUT) - 0.007;
    drone.add(fin);
  }

  // four motors on diagonal arms (props face the nose), legs running back to the tail
  const props = [];
  const bladeGeo = new THREE.BoxGeometry(PROP_R * 2, 0.012, 0.07);
  for (const [sx, sz] of [
    [1, 1],
    [-1, 1],
    [1, -1],
    [-1, -1],
  ]) {
    const m = V(sx * ARM * Math.SQRT1_2, -0.1, sz * ARM * Math.SQRT1_2);
    drone.add(rod(V(0, -0.1, 0), m, 0.03));
    drone.add(rod(V(m.x, -0.2, m.z), V(m.x, 0.02, m.z), MOTOR_R));
    drone.add(rod(V(m.x, -TAILSITTER_STAND, m.z), V(m.x, -0.2, m.z), 0.02));
    const p = new THREE.Group();
    p.position.set(m.x, 0.06, m.z);
    p.add(new THREE.Mesh(bladeGeo, mBlade));
    drone.add(p);
    const ring = [];
    for (let i = 0; i <= 48; i++) {
      const a = (i / 48) * Math.PI * 2;
      ring.push(V(m.x + Math.cos(a) * PROP_R, 0.06, m.z + Math.sin(a) * PROP_R));
    }
    drone.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints(ring), mDisc));
    props.push({ p, dir: sx * sz });
  }

  // sensor pod on the belly
  const sensor = outlined(new THREE.BoxGeometry(0.18, 0.16, 0.14), 30);
  sensor.position.set(0, 0.3, -0.2);
  drone.add(sensor);

  function recolor() {
    mFill.color.set(cssVar(col.fill) || "#fff");
    mLine.color.set(cssVar(col.line) || "#000");
    mSolid.color.set(cssVar(col.line) || "#000");
    mBlade.color.set(cssVar(col.blade) || "#000");
    mDisc.color.set(cssVar(col.blade) || "#000");
  }
  recolor();
  onThemeChange(recolor);
  drone.userData = { props, spin: 0, recolor, mats: { mBlade, mDisc } };
  return drone;
}

const qa = new THREE.Quaternion(),
  qb = new THREE.Quaternion(),
  AX = new THREE.Vector3(1, 0, 0),
  AY = new THREE.Vector3(0, 1, 0);

/**
 * Place the drone from a flight state: x, y, z (map units), heading (rad; forward = (-sin h, 0, -cos h)), pitch (rad
 * above the horizon: PI/2 standing or hovering nose up, small in forward flight) and bank (rad, + in a left turn).
 */
export function poseTailsitter(drone, s) {
  drone.position.set(s.x, s.y, s.z);
  drone.quaternion
    .setFromAxisAngle(AY, s.heading)
    .multiply(qa.setFromAxisAngle(AX, -(Math.PI / 2 - s.pitch)))
    .multiply(qb.setFromAxisAngle(AY, -(s.bank || 0)));
}

/** Spin the props: power 0 (stopped) to 1 (full), dt in seconds. */
export function spinProps(drone, dt, power) {
  const u = drone.userData;
  u.spin += dt * power * 38;
  for (const p of u.props) p.p.rotation.y = u.spin * p.dir;
  u.mats.mBlade.opacity = 0.9 - 0.7 * Math.min(1, power * 1.4);
  u.mats.mDisc.opacity = 0.15 + 0.45 * Math.min(1, power * 1.4);
}
