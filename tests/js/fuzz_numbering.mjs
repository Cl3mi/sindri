// Emits seeded random numbering cases with the JS order, one JSON document on
// stdout; tests/test_numbering_parity.py replays them through numbering.py.
// Coordinates are mostly multiples of 10 so points land EXACTLY on ring,
// band, edge and corner boundaries -- where a drifting mirror would differ.
import { orderIndices } from '../../app/static/js/numbering.js';

let s = Number(process.argv[2] || 1) >>> 0;
const rnd = () => { s = (s * 1664525 + 1013904223) >>> 0; return s / 4294967296; };
const coord = (max) => (rnd() < 0.7 ? Math.floor(rnd() * (max / 10)) * 10 : rnd() * max);
function box(max) {
  // ~10% of boxes start at a negative offset and ~10% have swapped corners
  // (x1 < x0), the degenerate shapes a bad detection could hand the rule.
  const off = rnd() < 0.1 ? -max / 4 : 0;
  const x0 = coord(max) + off, y0 = coord(max) + off;
  const w = coord(max / 2), h = coord(max / 2);
  return rnd() < 0.1 ? [x0 + w, y0 + h, x0, y0] : [x0, y0, x0 + w, y0 + h];
}

// Views whose tops sit exactly on the reading-order band edges: one view spans
// 0..1000, so the band is 100 and every other top is a multiple of it.
function bandEdgeViews() {
  const views = [[coord(1000), 0, coord(1000), 1000]];
  for (let k = 1 + Math.floor(rnd() * 3); k > 0; k--) {
    const top = 100 * Math.floor(rnd() * 9), x0 = coord(1000);
    views.push([x0, top, x0 + coord(500), 1000]);
  }
  return views;
}

const N = Number(process.argv[3] || 400);
const cases = [];
for (let c = 0; c < N; c++) {
  const n = 1 + Math.floor(rnd() * 25);
  const points = Array.from({ length: n }, () => [coord(1000), coord(1000)]);
  // Some duplicate points, so the id tie-break is exercised.
  if (n > 2 && rnd() < 0.3) points[1] = [...points[0]];
  const ids = points.map((_, i) => `r${Math.floor(rnd() * 1000)}_${i}`);
  const r = rnd();
  const views = r < 0.15 ? null : r < 0.2 ? [] : r < 0.35 ? bandEdgeViews()
    : Array.from({ length: 1 + Math.floor(rnd() * 4) }, () => box(1000));
  const titleBox = rnd() < 0.4 ? box(1000) : null;
  cases.push({ points, ids, views, titleBox, order: orderIndices(points, ids, views, titleBox) });
}
process.stdout.write(JSON.stringify(cases));
