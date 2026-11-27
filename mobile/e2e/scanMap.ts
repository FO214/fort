/**
 * A scanned map for tests: two rooms side by side with one doorway between
 * them, in the form the mapping pipeline produces (docs/protocols.md,
 * section 3). The same building as backend/tests/scanmap.py.
 *
 *     y=10 +-----------+-----------+
 *          |   west    |   east    |
 *          |          door         |      doorway: x = 10, y from 4 to 6
 *     y=0  +-----------+-----------+
 *         x=0         x=10        x=20
 */
export const TWO_ROOMS = {
  id: 'm_test', name: 'Two rooms', kind: 'scan', version: 2, origin: null, rotation_deg: 0,
  start: [3, 5],
  helicopter: { x: 17, y: 5, radius_m: 2.5, qr: 'LOONIE:HELI' },
  outline: [[0, 0], [20, 0], [20, 10], [0, 10]],
  walls: [[0, 0, 20, 0], [20, 0, 20, 10], [20, 10, 0, 10], [0, 10, 0, 0], [10, 0, 10, 4], [10, 6, 10, 10]],
  doors: [[10, 4, 10, 6]],
  labels: [],
  graph: {
    nodes: { west: [5, 5], door: [10, 5], east: [15, 5], ne: [18, 9], sw: [2, 1] },
    edges: [['west', 'door'], ['door', 'east'], ['east', 'ne'], ['west', 'sw']],
  },
  spawn: { mode: 'points', min_m: 4, max_m: 14, hidden: true },
  spawn_points: [[2, 2], [2, 8], [8, 8], [12, 8], [18, 2], [18, 8], [15, 1.5]],
  loc: { db: 'loc.npz', scale: 1.0, cam_height_m: 1.35 },
  stats: { area_m2: 200.0, path_m: 60.0, frames: 120, points: 20000, scale_source: 'phone_height', scale_confidence: 0.8 },
};
