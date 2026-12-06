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

// Hull-layer shapes (F1.2). Rings of points on a rectangle, nested; jitter that
// straddles LAYER_TOL_FRAC (0.08) of the bbox side so the in/out test flips on
// exact boundaries; and collinear runs, whose hull degenerates to a segment.
function ringPoints() {
  const pts = [];
  const x0 = coord(600), y0 = coord(600), w = 100 + coord(400), h = 100 + coord(400);
  for (let layer = 1 + Math.floor(rnd() * 3); layer > 0; layer--) {
    const inset = (layer - 1) * 0.2 * Math.min(w, h);
    const lx = x0 + inset, ly = y0 + inset, lw = w - 2 * inset, lh = h - 2 * inset;
    for (let k = 3 + Math.floor(rnd() * 8); k > 0; k--) {
      const t = rnd(), side = Math.floor(rnd() * 4);
      pts.push(side === 0 ? [lx + t * lw, ly] : side === 1 ? [lx + lw, ly + t * lh]
        : side === 2 ? [lx + t * lw, ly + lh] : [lx, ly + t * lh]);
    }
  }
  return pts;
}
function jitterPoints() {
  // A square's four corners plus points 0.08 * side +- a few ulps-ish inside the
  // edges, so some sit exactly at, below and above the tolerance.
  const side = 10 * (5 + Math.floor(rnd() * 40));
  const pts = [[0, 0], [side, 0], [side, side], [0, side]];
  for (let k = 2 + Math.floor(rnd() * 6); k > 0; k--) {
    const d = side * 0.08 + [-1, 0, 1][Math.floor(rnd() * 3)] * (rnd() < 0.5 ? 0 : 1e-9 * side);
    const t = Math.floor(rnd() * 11) * side / 10;
    pts.push(rnd() < 0.5 ? [t, d] : [d, t]);
  }
  return pts;
}
function collinearPoints() {
  const pts = [], dx = 10 * Math.floor(rnd() * 5), dy = 10 * Math.floor(rnd() * 5);
  const x0 = coord(500), y0 = coord(500);
  for (let k = 2 + Math.floor(rnd() * 6); k > 0; k--) pts.push([x0 + k * dx, y0 + k * dy]);
  if (rnd() < 0.5) pts.push([coord(1000), coord(1000)]);   // plus an off-line point
  return pts;
}

// A row or column of balloons with a few px of jitter (the thin-layer branch),
// sometimes with a deviation of exactly the tolerance, 0.08 x the length.
function jitteredRowPoints() {
  const len = 10 * (10 + Math.floor(rnd() * 90)), x0 = coord(300), y0 = coord(300);
  const vertical = rnd() < 0.4, pts = [];
  for (let k = 2 + Math.floor(rnd() * 9); k > 0; k--) {
    const t = Math.floor(rnd() * 11) * len / 10;
    const j = rnd() < 0.2 ? 0.08 * len : [-2, 0, 2][Math.floor(rnd() * 3)] * (1 + Math.floor(rnd() * 3));
    pts.push(vertical ? [x0 + j, y0 + t] : [x0 + t, y0 + j]);
  }
  return pts;
}

// v4 outlines (F1.3b): rectangles, an L and a U with vertices on the 10-grid,
// so points land exactly on segments, vertices and the band tolerance; plus
// the malformed shapes both orderers must treat as "no outline".
function outline() {
  const r = rnd();
  const x0 = coord(400), y0 = coord(400), w = 100 + coord(600), h = 100 + coord(600);
  if (r < 0.1) return null;
  if (r < 0.15) return [[x0, y0], [x0 + w, y0]];                       // too short
  if (r < 0.2) return [[x0, y0], [x0 + w, null], [x0, y0 + h]];        // a non-number
  // Degenerate rectangles, carved out of the rectangle branch so the shape
  // mix above stays about the same: a zero-length segment, clockwise vs
  // counter-clockwise winding, and a vertex that is not an array at all.
  if (r < 0.23) return [[x0, y0], [x0 + w, y0], [x0 + w, y0], [x0 + w, y0 + h], [x0, y0 + h]];
  if (r < 0.26) return [[x0, y0], [x0, y0 + h], [x0 + w, y0 + h], [x0 + w, y0]];
  if (r < 0.29) return [[x0, y0], 7, [x0 + w, y0 + h], [x0, y0 + h]];
  if (r < 0.5) return [[x0, y0], [x0 + w, y0], [x0 + w, y0 + h], [x0, y0 + h]];
  const a = Math.floor(w / 30) * 10, b = Math.floor(h / 30) * 10;
  if (r < 0.75) return [[x0, y0], [x0 + a, y0], [x0 + a, y0 + h - b], [x0 + w, y0 + h - b],
                        [x0 + w, y0 + h], [x0, y0 + h]];                // an L
  return [[x0, y0], [x0 + a, y0], [x0 + a, y0 + h - b], [x0 + w - a, y0 + h - b],
          [x0 + w - a, y0], [x0 + w, y0], [x0 + w, y0 + h], [x0, y0 + h]];  // a U
}

const N = Number(process.argv[3] || 400);
const cases = [];
for (let c = 0; c < N; c++) {
  const n = 1 + Math.floor(rnd() * 25);
  const shape = rnd();
  let points = Array.from({ length: n }, () => [coord(1000), coord(1000)]);
  if (shape < 0.2) points = ringPoints();
  else if (shape < 0.35) points = jitterPoints();
  else if (shape < 0.5) points = collinearPoints();
  else if (shape < 0.65) points = jitteredRowPoints();
  // Some duplicate points, so the id tie-break is exercised.
  if (points.length > 2 && rnd() < 0.3) points[1] = [...points[0]];
  const ids = points.map((_, i) => `r${Math.floor(rnd() * 1000)}_${i}`);
  const r = rnd();
  let views = r < 0.15 ? null : r < 0.2 ? [] : r < 0.35 ? bandEdgeViews()
    : Array.from({ length: 1 + Math.floor(rnd() * 4) }, () => box(1000));
  // Hull shapes mostly live in one view, so their layers actually interact.
  if (shape < 0.65 && rnd() < 0.6) views = [[0, 0, 1200, 1200]];
  const titleBox = rnd() < 0.4 ? box(1000) : null;
  // Stored ink membership (F1.3a): none half the time; else each row has none,
  // a real view, or an index past the end (which must fall back to the box rule).
  const membership = !views || !views.length || rnd() < 0.5 ? null
    : points.map(() => { const r2 = rnd();
        return r2 < 0.4 ? null : r2 < 0.9 ? Math.floor(rnd() * views.length) : views.length + 3; });
  // Outlines per view: none at all a third of the time; else one per view,
  // sometimes one short (the missing view keeps hull layers).
  let outlines = null;
  if (views && views.length && rnd() < 0.67) {
    outlines = views.map(() => outline());
    if (rnd() < 0.15) outlines.pop();
    // Not a list at all: both orderers must fall back to v2, not throw.
    if (rnd() < 0.03) outlines = 'junk';
  }
  cases.push({ points, ids, views, titleBox, membership, outlines,
               order: orderIndices(points, ids, views, titleBox, membership, outlines) });
}
process.stdout.write(JSON.stringify(cases));
