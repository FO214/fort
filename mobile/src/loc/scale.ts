/**
 * Between the map's metres and the positioning service's.
 *
 * The positioning database is built once, from the scan, in the scan's own
 * metres. If the owner later corrects the map's size ("this doorway is
 * really 2.0 m"), the map is redrawn larger or smaller and the database is
 * left alone. `scale` is map metres per database metre; the server sends it
 * with the mission (docs/protocols.md, section 4).
 */

const r2 = (v: number) => Math.round(v * 100) / 100;

/** A guess for the service, in its metres: where the tracker thinks we are, and how far off that could be. */
export function priorFor(x: number, y: number, acc: number, scale: number) {
  return { x: r2(x / scale), y: r2(y / scale), radius_m: r2(Math.max(5, Math.min(30, acc * 4)) / scale) };
}

/** The service's answer, in the map's metres. */
export function toMap(x: number, y: number, sigma: number, scale: number) {
  return { x: x * scale, y: y * scale, sigma: sigma * scale };
}
