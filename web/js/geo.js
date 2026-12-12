// Map projection, mirrors src/storm_desk/geo.py (PLAN.md contract): local equirectangular, 1 unit = 10 m, x east, z south.
export const LAT0 = 52.0;
export const LON0 = -2.45;
export const METRES_PER_UNIT = 10;
const KX = 111320 * Math.cos((LAT0 * Math.PI) / 180);
const KZ = 110540;

export const toXZ = (lat, lon) => ({ x: ((lon - LON0) * KX) / METRES_PER_UNIT, z: (-(lat - LAT0) * KZ) / METRES_PER_UNIT });
export const toLatLon = (x, z) => ({ lat: LAT0 - (z * METRES_PER_UNIT) / KZ, lon: LON0 + (x * METRES_PER_UNIT) / KX });
export const kmToUnits = (km) => (km * 1000) / METRES_PER_UNIT;
