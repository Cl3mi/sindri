// Review loop (docs/plans/2026-12-03-review-loop-design.md): step through the
// values the table shows and act on the current one from the keyboard. Pure,
// and importing nothing, so node pins every rule; the DOM glue lives in
// shortcuts.js (navigation, Enter, E) and viewer.js (Delete, Alt+arrow nudge).

// The ids the table shows, in its own order (state.rows), by the predicate the
// table itself uses -- so the loop can never disagree with what is on screen.
export function navList(rows, isVisible) {
  return rows.filter(isVisible).map((r) => r.id);
}

// The id one step (`dir` = +1 / -1) from `currentId`. It walks the FULL row
// order, so a current row that has just left the filter still steps from where
// it was instead of jumping to the top. Nothing (or an unknown id) selected:
// the first visible row going down, the last going up. At an end: the current
// id if it is still visible, else null.
export function stepId(allIds, visible, currentId, dir) {
  if (!visible.size) return null;
  const i = currentId == null ? -1 : allIds.indexOf(currentId);
  if (i < 0) {
    const vis = allIds.filter((id) => visible.has(id));
    return (dir > 0 ? vis[0] : vis[vis.length - 1]) ?? null;
  }
  for (let j = i + dir; j >= 0 && j < allIds.length; j += dir) {
    if (visible.has(allIds[j])) return allIds[j];
  }
  return visible.has(currentId) ? currentId : null;
}

// Where to land after acting on `actedId`: the row after it in the list as it
// was BEFORE the action. Under the Review filter an accepted row leaves the
// view, and the reviewer must land on what was below it, not back at the top.
export function nextAfter(listBefore, actedId) {
  const i = listBefore.indexOf(actedId);
  return i >= 0 && i + 1 < listBefore.length ? listBefore[i + 1] : null;
}

// What Enter does to `row`: 'review' (accept it), 'confirm' (a suggestion,
// only inside the Suggestions filter -- the rule acceptTargets already
// enforces) or 'skip' (already done: move on, journal nothing, so a fast run of
// Enters never records duplicates).
export function acceptPlan(row, filter) {
  if (row.suggested) return filter === 'suggested' ? 'confirm' : 'skip';
  return row.reviewed ? 'skip' : 'review';
}

const NAV = { ArrowDown: 'next', ArrowUp: 'prev', j: 'next', J: 'next', k: 'prev', K: 'prev' };

// 'next' | 'prev' | 'accept' | 'edit' | 'nudge' | null. Nothing while a cell,
// input or select is being edited (its own keys win), nothing with Ctrl/Cmd
// (Ctrl+K is the jump palette, Ctrl+Z undo). Plain arrows navigate; Alt+arrows
// nudge the selected balloon, which plain arrows used to do. Enter is left to
// a focused button, which it would otherwise click AND accept a row. Shift+Enter
// does not accept either: it often means "reverse" or "newline" in other tools,
// and an unsurprising loop must not accept a row on a chord the reviewer did
// not mean as accept. Some events (autofill, IME, synthetic) carry no string
// key at all; those are not keys to act on, so they map to null, never a throw.
export function keyAction(e, { editing = false, onButton = false } = {}) {
  if (editing || e.ctrlKey || e.metaKey) return null;
  const k = e.key;
  if (typeof k !== 'string') return null;
  if (k.startsWith('Arrow')) return e.altKey ? 'nudge' : (NAV[k] ?? null);
  if (e.altKey) return null;
  if (NAV[k]) return NAV[k];
  if (k === 'Enter') return onButton || e.shiftKey ? null : 'accept';
  if (k === 'e' || k === 'E' || k === 'F2') return 'edit';
  return null;
}

// The legend is hard-coded and mirrors keys handled in shortcuts.js and
// viewer.js (Delete), so keep it in step with them.
export function statusText(list, currentId) {
  const i = list.indexOf(currentId);
  const pos = i < 0 ? `– / ${list.length}` : `${i + 1} / ${list.length}`;
  return `${pos} · ↓/J next · Enter accept · E edit · Del delete`;
}

// The editable cell one Tab step (`dir` = +1 / -1) from (id, field): along the
// row, then onto the next visible row. null at either end and for an unknown
// cell, so table.js leaves the key to the browser and Tab can still reach the
// toolbar instead of being trapped in the grid.
export function stepCell(ids, fields, id, field, dir) {
  const r = ids.indexOf(id), f = fields.indexOf(field);
  if (r < 0 || f < 0) return null;
  const n = r * fields.length + f + dir;
  if (n < 0 || n >= ids.length * fields.length) return null;
  return { id: ids[Math.floor(n / fields.length)], field: fields[n % fields.length] };
}

// What a click on a table row does to the drawing. `interactive` is "the click
// landed on one of the row's own controls" (button, checkbox, link): those keep
// their jobs. A row that is not yet selected is selected and centred; the
// selected one is only re-centred, because selecting emits a change that
// rebuilds every row, and a cell being typed in would lose its place.
export function rowClickAction({ interactive }, id, selectedId) {
  if (interactive) return 'none';
  return id === selectedId ? 'recenter' : 'select';
}
