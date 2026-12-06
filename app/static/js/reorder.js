// Manual balloon order (operator feedback 2026-12-03). The spiral rule
// (numbering.js) is a starting point; when it numbers a view wrongly the
// reviewer types the number they want, or drags the row there.
//
// A correction is RELATIVE -- "put balloon X directly after balloon Y" (Y null
// = first) -- not "make X number N". An absolute index would mean something
// different once a balloon is added or deleted earlier in the list; "after Y"
// keeps its meaning, and a move whose row or anchor is gone is simply skipped.
// Pure, and importing nothing, so node pins every rule; state.js owns the op
// and the journal event (`set_order`).

// The move that puts `id` at balloon number `n` (1-based, suggestions have no
// number and do not count), or null when there is nothing to do: junk input,
// an unknown id, or the number it already has. Out-of-range numbers clamp.
export function moveFor(rows, id, n) {
  if (!Number.isInteger(n)) return null;
  const balloons = rows.filter((r) => !r.suggested);
  const at = balloons.findIndex((r) => r.id === id);
  if (at < 0) return null;
  const target = Math.min(Math.max(n, 1), balloons.length);
  if (target === at + 1) return null;
  const others = balloons.filter((r) => r.id !== id);
  return { id, after: target === 1 ? null : others[target - 2].id };
}

// `rows` (already in spiral order) with each move applied in turn. A new array;
// the rows themselves are shared.
export function applyOrderMoves(rows, moves) {
  let out = rows.slice();
  for (const { id, after } of moves) {
    if (id === after) continue;
    const from = out.findIndex((r) => r.id === id);
    if (from < 0) continue;
    if (after !== null && !out.some((r) => r.id === after)) continue;
    const [row] = out.splice(from, 1);
    out.splice(after === null ? 0 : out.findIndex((r) => r.id === after) + 1, 0, row);
  }
  return out;
}

// The move for dragging `dragId` onto `overId`: below it (`below`) or above it.
// Above is "after the row before it", so it composes with the same
// {id, after} event as typing a number. null when the drop changes nothing.
export function dropMove(rows, dragId, overId, below) {
  const from = rows.findIndex((r) => r.id === dragId);
  const over = rows.findIndex((r) => r.id === overId);
  if (from < 0 || over < 0 || from === over) return null;
  let after = below ? overId : (over === 0 ? null : rows[over - 1].id);
  // Suggestions are numbered by nobody and sit after every balloon, so an anchor on one means "last balloon".
  if (after !== null && rows.find((r) => r.id === after).suggested) {
    const lastBalloon = rows.filter((r) => !r.suggested && r.id !== dragId).pop();
    after = lastBalloon ? lastBalloon.id : null;
  }
  if (after === dragId) return null;
  const balloons = rows.filter((r) => !r.suggested);
  const moved = applyOrderMoves(balloons, [{ id: dragId, after }]);
  return moved.findIndex((r) => r.id === dragId) === balloons.findIndex((r) => r.id === dragId)
    ? null : { id: dragId, after };
}
