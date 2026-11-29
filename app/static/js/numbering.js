// Balloon numbering order (F1, docs/plans/2026-11-29-f1-numbering-design.md §3).
// Line-for-line mirror of app/pipeline/numbering.py, pinned by
// tests/test_numbering_parity.py: the live review UI must number exactly as
// the pipeline and the export do. Only + - * /, floor, min, max, abs and
// comparisons -- IEEE-exact in V8 and CPython; atan2/sqrt could flip a tie.

export const NUMBERING = 'views-spiral-v1';
const BAND_PX = 60;
const RINGS = 3;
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

function perimeter(px, py) {
  if (py === -1 && px < 1) return px + 1;
  if (px === 1 && py < 1) return 2 + (py + 1);
  if (py === 1 && px > -1) return 4 + (1 - px);
  return 6 + (1 - py);
}

function spiralKey(p, b) {
  const hw = (b[2] - b[0]) / 2, hh = (b[3] - b[1]) / 2;
  const ux = hw <= 0 ? 0 : Math.min(1, Math.max(-1, (p[0] - (b[0] + hw)) / hw));
  const uy = hh <= 0 ? 0 : Math.min(1, Math.max(-1, (p[1] - (b[1] + hh)) / hh));
  const s = Math.max(Math.abs(ux), Math.abs(uy));
  const ring = Math.min(RINGS - 1, Math.floor((1 - s) * RINGS));
  const t = s === 0 ? 0 : perimeter(ux / s, uy / s);
  return [ring, t];
}

// Boxes are 4 finite numbers [x0, y0, x1, y1] (or null) and points are finite:
// callers validate; nothing here guards, so the Python mirror stays identical.
export function orderIndices(points, ids, views, titleBox) {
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
  const key = (i) => {
    const p = points[i];
    if (titleBox && contains(titleBox, p)) {
      return [titleGroup, band(p[1], BAND_PX), p[0], p[1], ids[i]];
    }
    const v = assign(p, views);
    const [ring, t] = spiralKey(p, views[v]);
    return [posOf.get(v), ring, t, p[1], p[0], ids[i]];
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

export function orderRows(rows, views, titleBox) {
  const idx = orderIndices(rows.map(pointOf), rows.map((r) => r.id ?? ''), views, titleBox);
  return idx.map((i) => rows[i]);
}
