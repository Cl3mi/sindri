// The remove-region tool (B2, docs/plans/2026-11-28-b2-region-removal-design.md
// §2-4): which rows a drawn region catches, and the preview that holds them
// until the reviewer says why. Pure, so node tests cover it; the viewer and
// regioncard.js own the DOM.
import { REGION_REASONS } from './reasons.js';

// The anchor is what the article or table owns: a bubble parked outside the
// frame still goes, and a neighbour's long leader into the frame does not
// drag it in. A row with no anchor falls back to its bubble. Edges inclusive.
export function rowsInRegion(rows, box) {
  const [x0, y0, x1, y1] = box;
  const inside = (x, y) => x >= x0 && x <= x1 && y >= y0 && y <= y1;
  return rows.filter((r) => {
    const t = r.target_region;
    if (t) return inside((t[0] + t[2]) / 2, (t[1] + t[3]) / 2);
    const b = r.balloon_xy;
    return !!b && inside(b[0], b[1]);
  });
}

export function regionSummary(rows) {
  const suggestions = rows.filter((r) => r.suggested).length;
  return { balloons: rows.length - suggestions, suggestions };
}

const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;
export function regionTitle({ balloons, suggestions }) {
  const head = `Remove ${plural(balloons, 'balloon')}`;
  return suggestions ? `${head} + ${plural(suggestions, 'suggestion')}` : head;
}

// One pending region. Nothing is journaled until commit(reason); cancel()
// (Esc, an outside click, another op, a session switch) leaves no trace.
// The phase leaves 'open' BEFORE io.apply runs, so a listener on the op bus
// that cancels open previews never cancels the one being committed.
// `io` = { rows() -> current state.rows, apply(op), makeOp(box, ids, reason),
//          readOnly?() }.
export function createRegionPreview(box, caught, io) {
  const ids = caught.map((r) => r.id);
  let phase = 'open';
  return {
    box,
    ids,
    summary: regionSummary(caught),
    get phase() { return phase; },
    commit(reason) {
      if (phase !== 'open' || !REGION_REASONS.has(reason)) return false;
      // apply() refuses silently when another tab holds the writer; claiming
      // a removal that never happened would be worse than leaving the card.
      if (io.readOnly?.()) return false;
      phase = 'done';
      // Rows can vanish between preview and pick only through another op,
      // which cancels the preview, but a stale id must still never reach the
      // journal as if the reviewer had seen it removed.
      const present = new Set(io.rows().map((r) => r.id));
      const still = ids.filter((i) => present.has(i));
      if (!still.length) return false;
      io.apply(io.makeOp(box, still, reason));
      return true;
    },
    cancel() { if (phase === 'open') phase = 'cancelled'; },
  };
}
