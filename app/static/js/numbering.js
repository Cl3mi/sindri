// Balloon numbering order (F1 design §3, F1.2 plan 2026-11-29-f1.2-numbering-plan.md).
// Line-for-line mirror of app/pipeline/numbering.py, pinned by
// tests/test_numbering_parity.py: the live review UI must number exactly as
// the pipeline and the export do. Only + - * /, floor, min, max, abs and
// comparisons -- IEEE-exact in V8 and CPython; atan2 could flip a tie. sqrt is
// used once (v4's band depth) and is correctly rounded by IEEE 754 on both sides.

// v3 (F1.3a ink membership) was measured and not kept. `membership` below is
// dormant plumbing; with none it is v2 exactly. v4 (F1.3b) orders a view that
// has a stored outline along it; a view without one keeps v2's hull layers.
export const NUMBERING = 'views-spiral-v4';
const BAND_PX = 60;
const LAYER_TOL_FRAC = 0.08;
const VIEW_BAND_FRAC = 0.1;

// Math.floor(q + 0.5), the same expression numbering.py uses (Python's round
// is half-to-even, so neither side uses its native rounding).
const band = (y, h) => Math.floor(y / h + 0.5);
const contains = (b, p) => b[0] <= p[0] && p[0] <= b[2] && b[1] <= p[1] && p[1] <= b[3];
const area = (b) => (b[2] - b[0]) * (b[3] - b[1]);
function dist2(b, p) {
  const dx = Math.max(b[0] - p[0], 0, p[0] - b[2]);
  const dy = Math.max(b[1] - p[1], 0, p[1] - b[3]);
  return dx * dx + dy * dy;
}

// Lexicographic tuple compare. Python's str compares code points and JS `<`
// compares UTF-16 code units; the two orders agree only because ids are ASCII
// by construction (uuid4 hex from the pipeline, generated ids in the UI).
function cmp(a, b) {
  for (let k = 0; k < a.length; k++) {
    if (a[k] < b[k]) return -1;
    if (a[k] > b[k]) return 1;
  }
  return 0;
}

function assign(p, views) {
  let best = -1, bestKey = null;
  views.forEach((b, i) => {
    if (!contains(b, p)) return;
    const k = [area(b), i];
    if (best < 0 || cmp(k, bestKey) < 0) { best = i; bestKey = k; }
  });
  if (best >= 0) return best;
  views.forEach((b, i) => {
    const k = [dist2(b, p), area(b), i];
    if (best < 0 || cmp(k, bestKey) < 0) { best = i; bestKey = k; }
  });
  return best;
}

const cross = (o, a, b) => (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0]);

// Strict convex hull (monotone chain) of UNIQUE points sorted by (x, y).
function hull(pts) {
  if (pts.length <= 2) return pts.slice();
  const lower = [], upper = [];
  for (const p of pts) {
    while (lower.length >= 2 && cross(lower[lower.length - 2], lower[lower.length - 1], p) <= 0) lower.pop();
    lower.push(p);
  }
  for (let k = pts.length - 1; k >= 0; k--) {
    const p = pts[k];
    while (upper.length >= 2 && cross(upper[upper.length - 2], upper[upper.length - 1], p) <= 0) upper.pop();
    upper.push(p);
  }
  return lower.slice(0, -1).concat(upper.slice(0, -1));
}

function segD2(p, a, b) {
  const dx = b[0] - a[0], dy = b[1] - a[1];
  const seg = dx * dx + dy * dy;
  const t = seg === 0 ? 0 : Math.min(1, Math.max(0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / seg));
  const qx = a[0] + t * dx - p[0], qy = a[1] + t * dy - p[1];
  return qx * qx + qy * qy;
}

// Onion layers of points[idx]: each pass takes every point within the
// tolerance of the current convex hull's boundary. idx in input order.
function layers(idx, points) {
  let remaining = idx.slice();
  const out = [];
  while (remaining.length) {
    // sorted(set(...)): sort by x then y, drop exact duplicates.
    const sorted = remaining.map((i) => [points[i][0], points[i][1]])
      .sort((p, q) => (p[0] < q[0] ? -1 : p[0] > q[0] ? 1 : p[1] < q[1] ? -1 : p[1] > q[1] ? 1 : 0));
    const uniq = sorted.filter((p, k) => k === 0 || p[0] !== sorted[k - 1][0] || p[1] !== sorted[k - 1][1]);
    const h = hull(uniq);
    let minX = h[0][0], maxX = h[0][0], minY = h[0][1], maxY = h[0][1];
    for (const p of h) {
      minX = Math.min(minX, p[0]); maxX = Math.max(maxX, p[0]);
      minY = Math.min(minY, p[1]); maxY = Math.max(maxY, p[1]);
    }
    const tol = LAYER_TOL_FRAC * Math.max(maxX - minX, maxY - minY);
    const edges = [];
    if (h.length > 1) for (let k = 0; k < h.length; k++) edges.push([h[k], h[(k + 1) % h.length]]);
    else edges.push([h[0], h[0]]);
    const layer = remaining.filter((i) => {
      let best = Infinity;
      for (const [a, b] of edges) best = Math.min(best, segD2(points[i], a, b));
      return best <= tol * tol;
    });
    out.push(layer);
    const taken = new Set(layer);
    remaining = remaining.filter((i) => !taken.has(i));
  }
  return out;
}

// Monotone in atan2(dy, dx), in [0, 4]: y points DOWN, so increasing is
// clockwise on screen. Exact arithmetic only.
function pseudo(dx, dy) {
  if (dx === 0 && dy === 0) return 0;
  if (dy >= 0) return dx >= 0 ? dy / (dx + dy) : 1 - dx / (-dx + dy);
  return dx < 0 ? 2 - dy / (-dx - dy) : 3 + dx / (dx - dy);
}

// Map i -> offset along the layer's major axis from its top-left end, or null
// when the layer is not thin (see _thin_keys in numbering.py: every point within
// LAYER_TOL_FRAC x the bbox's larger side of the segment between the extremes).
function thinKeys(layer, points, ids) {
  let minX = points[layer[0]][0], maxX = minX, minY = points[layer[0]][1], maxY = minY;
  for (const i of layer) {
    minX = Math.min(minX, points[i][0]); maxX = Math.max(maxX, points[i][0]);
    minY = Math.min(minY, points[i][1]); maxY = Math.max(maxY, points[i][1]);
  }
  const w = maxX - minX, h = maxY - minY;
  const k = w >= h ? 0 : 1;
  const tol = LAYER_TOL_FRAC * Math.max(w, h);
  const ordKey = (i) => [points[i][k], points[i][1 - k], ids[i]];
  let lo = layer[0], hi = layer[0];
  for (const i of layer) {
    if (cmp(ordKey(i), ordKey(lo)) < 0) lo = i;
    if (cmp(ordKey(i), ordKey(hi)) > 0) hi = i;
  }
  for (const i of layer) {
    if (segD2(points[i], points[lo], points[hi]) > tol * tol) return null;
  }
  const flip = points[hi][0] + points[hi][1] < points[lo][0] + points[lo][1];
  const keys = new Map();
  for (const i of layer) keys.set(i, flip ? points[hi][k] - points[i][k] : points[i][k] - points[lo][k]);
  return keys;
}

// Map i -> offset: clockwise from the layer's top-left-most point around its
// centroid (a thin layer: along its axis). Sums run in `layer` order, as in
// Python (float determinism).
function layerKeys(layer, points, ids) {
  const thin = thinKeys(layer, points, ids);
  if (thin !== null) return thin;
  let sx = 0, sy = 0;
  for (const i of layer) { sx += points[i][0]; sy += points[i][1]; }
  const cx = sx / layer.length, cy = sy / layer.length;
  let start = layer[0];
  for (const i of layer) {
    if (cmp([points[i][0] + points[i][1], points[i][1], ids[i]],
            [points[start][0] + points[start][1], points[start][1], ids[start]]) < 0) start = i;
  }
  const s0 = pseudo(points[start][0] - cx, points[start][1] - cy);
  const keys = new Map();
  for (const i of layer) {
    const d = pseudo(points[i][0] - cx, points[i][1] - cy) - s0;
    keys.set(i, d < 0 ? d + 4 : d);   // never %: Python and JS differ on negatives
  }
  return keys;
}

// A usable v4 outline: >= 3 vertices of two finite numbers each (outlineOk ==
// _outline_ok); anything else means v2's hull layers.
function outlineOk(poly) {
  if (!Array.isArray(poly) || poly.length < 3) return false;
  for (const v of poly) {
    if (!Array.isArray(v) || v.length !== 2) return false;
    for (const c of v) if (typeof c !== 'number' || !Number.isFinite(c)) return false;
  }
  return true;
}

// Even-odd test, exact arithmetic, as _inside_poly.
function insidePoly(p, poly) {
  let inside = false;
  const n = poly.length;
  for (let k = 0; k < n; k++) {
    const a = poly[k], b = poly[(k + 1) % n];
    if ((a[1] > p[1]) !== (b[1] > p[1])) {
      const x = a[0] + (p[1] - a[1]) * (b[0] - a[0]) / (b[1] - a[1]);
      if (p[0] < x) inside = !inside;
    }
  }
  return inside;
}

// [j, t, d2]: nearest segment (ties: smaller j), projection parameter, squared distance.
function contourPos(p, poly) {
  let best = null;
  const n = poly.length;
  for (let j = 0; j < n; j++) {
    const a = poly[j], b = poly[(j + 1) % n];
    const dx = b[0] - a[0], dy = b[1] - a[1];
    const seg = dx * dx + dy * dy;
    const t = seg === 0 ? 0 : Math.min(1, Math.max(0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / seg));
    const qx = a[0] + t * dx - p[0], qy = a[1] + t * dy - p[1];
    const d2 = qx * qx + qy * qy;
    if (best === null || d2 < best[2]) best = [j, t, d2];
  }
  return best;
}

// [bands, pos, depth] as _outline_bands: depth 0 outside, bands peeled
// outside-in within w of the shallowest remaining, input order kept.
function outlineBands(idx, points, poly) {
  let minX = poly[0][0], maxX = minX, minY = poly[0][1], maxY = minY;
  for (const v of poly) {
    minX = Math.min(minX, v[0]); maxX = Math.max(maxX, v[0]);
    minY = Math.min(minY, v[1]); maxY = Math.max(maxY, v[1]);
  }
  const w = LAYER_TOL_FRAC * Math.max(maxX - minX, maxY - minY);
  const pos = new Map(), depth = new Map();
  for (const i of idx) {
    const [j, t, d2] = contourPos(points[i], poly);
    pos.set(i, [j, t]);
    depth.set(i, insidePoly(points[i], poly) ? Math.sqrt(d2) : 0);
  }
  let remaining = idx.slice();
  const bands = [];
  while (remaining.length) {
    let dmin = Infinity;
    for (const i of remaining) dmin = Math.min(dmin, depth.get(i));
    const band = remaining.filter((i) => depth.get(i) <= dmin + w);
    bands.push(band);
    const taken = new Set(band);
    remaining = remaining.filter((i) => !taken.has(i));
  }
  return [bands, pos, depth];
}

// Clockwise position relative to ref, as _cyc (never %).
function cyc(p, ref, n) {
  let jj = p[0] >= ref[0] ? p[0] - ref[0] : p[0] - ref[0] + n;
  if (jj === 0 && p[1] < ref[1]) jj = n;
  return [jj, p[1]];
}

// idx in v4 order, as _outline_order: band 0 from its top-left-most point,
// each later band from where the previous ended; the deepest band last.
function outlineOrder(idx, points, ids, poly) {
  const n = poly.length;
  const [bands, pos, depth] = outlineBands(idx, points, poly);
  const out = [];
  let ref = null;
  for (const band of bands) {
    let start = null;
    if (ref === null) {
      start = band[0];
      for (const i of band) {
        if (cmp([points[i][0] + points[i][1], points[i][1], ids[i]],
                [points[start][0] + points[start][1], points[start][1], ids[start]]) < 0) start = i;
      }
      ref = pos.get(start);
    }
    const r0 = ref;
    const key = (i) => [...cyc(pos.get(i), r0, n), i === start ? 0 : 1,
                        depth.get(i), points[i][1], points[i][0], ids[i]];
    const sorted = band.slice().sort((a, b) => cmp(key(a), key(b)));
    out.push(...sorted);
    ref = pos.get(sorted[sorted.length - 1]);
  }
  return out;
}

// Boxes are 4 finite numbers [x0, y0, x1, y1] (or null) and points are finite:
// callers validate; nothing here guards, so the Python mirror stays identical.
// `membership[i]` is the stored ink view of row i (F1.3a), or null.
// `outlines[v]` is view v's stored ink outline (F1.3b) or null: a usable one
// orders that view by v4, anything else by v2's hull layers.
export function orderIndices(points, ids, views, titleBox, membership = null, outlines = null) {
  const idx = points.map((_, i) => i);
  if (!views || !views.length) {
    const key = (i) => [band(points[i][1], BAND_PX), points[i][0], points[i][1], ids[i]];
    return idx.sort((a, b) => cmp(key(a), key(b)));
  }
  // Bucketed from the highest top on purpose: the topmost view starts row 0.
  const top = Math.min(...views.map((b) => b[1]));
  const bandH = (Math.max(...views.map((b) => b[3])) - top) * VIEW_BAND_FRAC;
  const vkey = (v) => [bandH <= 0 ? 0 : Math.floor((views[v][1] - top) / bandH), views[v][0], v];
  const rank = views.map((_, v) => v).sort((a, b) => cmp(vkey(a), vkey(b)));
  const posOf = new Map(rank.map((v, k) => [v, k]));
  const titleGroup = views.length;
  // The view box only assigns points to views (unless the row stores its ink
  // view); members stay in input order.
  const viewOf = new Map(), members = new Map();
  for (const i of idx) {
    if (titleBox && contains(titleBox, points[i])) continue;
    // Ink membership (F1.3a) when it names a real view; else v2's box rule.
    // Number.isInteger is false for booleans and null, like Python's int-not-bool.
    const m = membership ? membership[i] : null;
    const v = Number.isInteger(m) && m >= 0 && m < views.length ? m : assign(points[i], views);
    viewOf.set(i, v);
    if (!members.has(v)) members.set(v, []);
    members.get(v).push(i);
  }
  const place = new Map();
  for (const [v, mem] of members) {
    const ol = Array.isArray(outlines) && v < outlines.length ? outlines[v] : null;
    if (outlineOk(ol)) {
      // v4: one sequence per view; its index is the in-view key.
      outlineOrder(mem, points, ids, ol).forEach((i, k) => place.set(i, [0, k]));
      continue;
    }
    layers(mem, points).forEach((layer, li) => {
      for (const [i, off] of layerKeys(layer, points, ids)) place.set(i, [li, off]);
    });
  }
  const key = (i) => {
    const p = points[i];
    if (titleBox && contains(titleBox, p)) {
      return [titleGroup, band(p[1], BAND_PX), p[0], p[1], ids[i]];
    }
    const [layer, off] = place.get(i);
    return [posOf.get(viewOf.get(i)), layer, off, p[1], p[0], ids[i]];
  };
  const keys = idx.map(key);
  return idx.sort((a, b) => cmp(keys[a], keys[b]));
}

// Anchor centre, else bubble, else the origin -- the fallback renumber() has
// always used.
export function pointOf(r) {
  const b = r.target_region, xy = r.balloon_xy;
  if (b) return [(b[0] + b[2]) / 2, (b[1] + b[3]) / 2];
  if (xy) return [Number(xy[0]), Number(xy[1])];
  return [0, 0];
}

export function orderRows(rows, views, titleBox, outlines = null) {
  const idx = orderIndices(rows.map(pointOf), rows.map((r) => r.id ?? ''), views, titleBox,
                           rows.map((r) => (r.view ?? null)), outlines);
  return idx.map((i) => rows[i]);
}
