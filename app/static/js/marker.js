// Pure text for a balloon's hover title (no DOM, so node tests cover it).
// A tray row is not ballooned for one of two reasons -- a low-confidence drop
// or a ballooning-policy class that is often read at 0.99+ -- so the title
// states only the fact and lets the row's own review_reasons say why.
export function markerTitle(r) {
  const head = r.suggested ? 'Not ballooned' : `Pos ${r.pos}`;
  return head + (r.review_reasons?.length ? ' · ' + r.review_reasons.join(', ') : '');
}
