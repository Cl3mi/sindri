// Single source of truth for session state + undo/redo + event bus.
//
// Components should mutate state ONLY via the apply()/operation system or via
// the direct setters defined here, so undo/redo stays consistent.  Subscribers
// receive a `change` event after each apply() and react idempotently.

import { LOG_ONLY_TYPES } from './scanlog.js';
import { orderRows } from './numbering.js';
import { applyOrderMoves } from './reorder.js';

const listeners = new Map();   // event -> Set<fn>

export function on(event, fn) {
  if (!listeners.has(event)) listeners.set(event, new Set());
  listeners.get(event).add(fn);
  return () => listeners.get(event)?.delete(fn);
}
export function emit(event, payload) {
  listeners.get(event)?.forEach((fn) => fn(payload));
}

export const state = {
  sessionId: null,
  imageUrl: null,
  imageSize: { w: 0, h: 0 },
  fileName: null,
  rows: [],          // each row gets a transient `reviewed: bool` client-side
  notes: null,
  // The REVIEWER's free-text note on this drawing (set_note; campaign design
  // §3) -- not `notes` above, which is the drawing's own notes from the
  // proposal. '' rather than null: replay's note_of() also reads "no note"
  // as an empty string.
  note: '',
  marks: null,
  title_block: [],
  // F1: the proposal's view boxes and title block; null = a pre-F1 record,
  // which keeps the banded order (numbering.js).
  views: null,
  titleBox: null,
  // F1.3b: each view's outline (or null per view); null = a record from before it.
  viewOutlines: null,
  // The reviewer's manual corrections to the spiral order, oldest first
  // ({id, after}; reorder.js). renumber() applies them on top of the spiral.
  orderMoves: [],
  selectedId: null,  // selected marker / row id
  anchorId: null,    // row whose anchor handles were asked for (a balloon click)
  hoverId: null,
  filter: 'all',     // 'all' | 'review' | 'ok' | 'suggested'
  search: '',
  ocrBackend: '—',
  ocrOk: null,       // null | true | false
  // Another tab holds this drawing's writer (banner.js's 'stale' banner):
  // every retry would be refused the same way the server already refused
  // this tab's last flush, so apply()/undo()/redo() below refuse too rather
  // than build local history the journal can never send. Reset on both a
  // fresh open and a close, so it never survives into the next drawing.
  readOnly: false,
};

export function setSession(payload) {
  state.sessionId = payload.session_id;
  state.imageUrl  = payload.image_url;
  state.rows      = payload.rows.map((r) => ({ ...r, reviewed: false }));
  state.notes     = payload.notes;
  // A restore rebuilds the note from the journal's set_note events, so a
  // fresh session always starts from none.
  state.note      = '';
  state.marks     = payload.marks ?? null;
  state.title_block = payload.title_block ?? [];
  state.views     = payload.views ?? null;
  state.titleBox  = payload.title_box ?? null;
  state.viewOutlines = payload.view_outlines ?? null;
  state.orderMoves = [];
  state.fileName  = payload.fileName ?? state.fileName;
  state.selectedId = null;
  state.anchorId  = null;
  state.readOnly  = false;
  undoStack.length = 0;
  redoStack.length = 0;
  emit('session', state);
  emit('change');
}

// The selection outlives the moment that made it (a scan adds and selects its
// row), so it needs a way out: an empty-canvas click or Esc (viewer.js). The
// anchor box and its handles draw only for a row the reviewer clicked the
// balloon of, never merely for the selected one.
export function clearSelection() {
  if (state.selectedId === null && state.anchorId === null) return;
  state.selectedId = null;
  state.anchorId = null;
  emit('select', null);
  emit('change');
}

export function showAnchorFor(id) {
  return id != null && state.selectedId === id && state.anchorId === id;
}

export function clearSession() {
  state.sessionId = null;
  state.imageUrl  = null;
  state.imageSize = { w: 0, h: 0 };
  state.fileName  = null;
  state.rows      = [];
  state.notes     = null;
  state.note      = '';
  state.marks     = null;
  state.title_block = [];
  state.views     = null;
  state.titleBox  = null;
  state.viewOutlines = null;
  state.orderMoves = [];
  state.selectedId = null;
  state.anchorId  = null;
  state.readOnly  = false;
  undoStack.length = 0;
  redoStack.length = 0;
  emit('session', state);
  emit('change');
}

// ===== Undo / redo ====================================================
const undoStack = [];
const redoStack = [];

// Every op carries event(): the review journal's self-description of it
// (journal.js). Python mirrors these semantics in app/review/replay.py --
// if that file falls out of step with this one, seal reports mismatches on
// healthy sessions.
export function apply(op) {
  if (state.readOnly) return;   // another tab holds the writer; see state.readOnly
  op.do();
  undoStack.push(op);
  redoStack.length = 0;
  emit('op', { kind: 'do', op });
  emit('change');
  emit('history');
}
export function undo() {
  if (state.readOnly) return;
  const op = undoStack.pop();
  if (!op) return;
  op.undo();
  redoStack.push(op);
  emit('op', { kind: 'undo', op });
  emit('change');
  emit('history');
}
export function redo() {
  if (state.readOnly) return;
  const op = redoStack.pop();
  if (!op) return;
  op.do();
  undoStack.push(op);
  emit('op', { kind: 'do', op });
  emit('change');
  emit('history');
}
// Swap the op on top of the undo stack for another. Used by a reason picked
// AFTER its edit/delete was applied (reasons.js): undo + apply, so the journal
// retracts the unexplained event and sends the explained one, and one Ctrl+Z
// still reverts the whole change. Refused (false) unless `op` is still on top:
// anything done since means the reason would describe a different state.
export function replaceTop(op, next) {
  if (state.readOnly || undoStack[undoStack.length - 1] !== op) return false;
  undo();
  apply(next);
  return true;
}
// What reasons.js needs from the undo stack, bundled once for its callers.
export const reasonIO = { apply, replaceTop, onOp: (fn) => on('op', fn) };

// What the next undo / redo will do, for the buttons' tooltip and the toast
// (main.js). An op names itself with describe() where the balloon number
// matters; the number is captured when the op runs, because a deleted row is
// no longer in state.rows to ask.
const describeOp = (op) => (op.describe ? op.describe() : op.label);
export const undoLabel = () => (undoStack.length ? describeOp(undoStack[undoStack.length - 1]) : null);
export const redoLabel = () => (redoStack.length ? describeOp(redoStack[redoStack.length - 1]) : null);
const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;
export const canUndo = () => undoStack.length > 0;
export const canRedo = () => redoStack.length > 0;

// ===== F1 numbering ===================================================
// numbering.js (mirrored from app/pipeline/numbering.py and pinned by
// tests/test_numbering_parity.py), so the numbers a reviewer sees are the ones
// the pipeline and the export produce. In place: callers and listeners hold
// state.rows itself.
export function renumber() {
  // The pipeline and the export number CONFIRMED rows only, so the order is
  // computed on them alone: a suggestion in the band peeling (v4) or the hull
  // layers (v2) could shift d_min or end a band, and the confirmed numbers
  // would then differ from the export's and jump on the first edit. A manual
  // move whose anchor is a suggestion (only a table drop below a suggestion
  // can make one) is skipped like any move with a missing anchor
  // (reorder.js): suggestions are not in the numbered list it moves within.
  const confirmed = state.rows.filter((r) => !r.suggested);
  const suggestions = state.rows.filter((r) => r.suggested);
  const ordered = [
    ...applyOrderMoves(orderRows(confirmed, state.views, state.titleBox, state.viewOutlines),
                       state.orderMoves),
    // Among themselves, so the tray still reads spatially and is stable.
    ...orderRows(suggestions, state.views, state.titleBox, state.viewOutlines),
  ];
  state.rows.splice(0, state.rows.length, ...ordered);
  // Suggestions are not balloons: they keep pos 0 until confirmed, so the
  // numbers a reviewer sees are exactly the numbers that will be exported.
  let n = 0;
  state.rows.forEach((r) => (r.pos = r.suggested ? 0 : ++n));
}

// ===== Operations =====================================================
export function opAddRow(row) {
  const snapshot = { row };
  return {
    label: 'add balloon',
    describe: () => `add balloon ${row.pos}`,
    do() {
      state.rows.push(row);
      renumber();
      state.selectedId = row.id;
    },
    undo() {
      state.rows = state.rows.filter((r) => r.id !== row.id);
      renumber();
      if (state.selectedId === row.id) state.selectedId = null;
    },
    // JSON clone, so a later edit of the row cannot rewrite the logged event
    event: () => ({ type: 'add_row', row: JSON.parse(JSON.stringify(row)) }),
  };
}

export function opDeleteRow(id, reason) {
  let removed = null;
  return {
    label: 'delete balloon',
    describe: () => `delete balloon ${removed ? removed.pos : ''}`.trim(),
    do() {
      removed = state.rows.find((r) => r.id === id) || null;
      state.rows = state.rows.filter((r) => r.id !== id);
      renumber();
      if (state.selectedId === id) state.selectedId = null;
    },
    undo() {
      if (removed) {
        state.rows.push(removed);
        renumber();
      }
    },
    // `reason` is omitted, never sent as undefined/null, so the server's
    // e.get("reason") and this agree on "absent" (journal.py).
    event: () => (reason ? { type: 'delete_row', id, reason } : { type: 'delete_row', id }),
  };
}

// Remove every row a drawn region caught (B2 design §3): balloons and
// suggestions alike, one op so one undo restores the whole region. The ids
// were decided at preview time (region.js) and are never recomputed from the
// box; replay.py pops exactly these ids, so the two cannot drift.
export function opDeleteRegion(box, ids, reason) {
  ids = [...new Set(ids)];   // a dup made replay diverge from export; see opBulkReview
  const drop = new Set(ids);
  let removed = [];
  return {
    label: 'remove region',
    describe: () => `remove ${plural(removed.length, 'balloon')} (region)`,
    do() {
      removed = state.rows.filter((r) => drop.has(r.id));
      state.rows = state.rows.filter((r) => !drop.has(r.id));
      renumber();
      // independently: the anchor can sit on a removed row while the selection
      // is a kept one, and clearing both would drop a live selection
      if (drop.has(state.selectedId)) state.selectedId = null;
      if (drop.has(state.anchorId)) state.anchorId = null;
    },
    undo() {
      state.rows.push(...removed);
      renumber();
    },
    event: () => ({ type: 'delete_region', box: [...box], ids: [...ids], reason }),
  };
}

// The reviewer puts balloon `id` directly after `after` (null = first): the
// spiral numbered a view wrongly. Journaled as `set_order`; replay.py need not
// act on it, since `pos` is derived and never compared -- the numbers in the
// sealed rows are the client's, which is what the exports render.
export function opSetOrder(id, after) {
  let prev = null, from = null, to = null;
  return {
    label: 'reorder balloon',
    describe: () => (from == null ? 'reorder balloon' : `move balloon ${from} to ${to}`),
    do() {
      from = state.rows.find((r) => r.id === id)?.pos ?? null;
      prev = state.orderMoves;
      state.orderMoves = [...prev, { id, after }];
      renumber();
      to = state.rows.find((r) => r.id === id)?.pos ?? null;
    },
    undo() {
      state.orderMoves = prev;
      renumber();
    },
    event: () => ({ type: 'set_order', id, after }),
  };
}

export function opMoveRow(id, newXY) {
  let oldXY = null, pos = null;
  return {
    label: 'move balloon',
    describe: () => `move balloon ${pos ?? ''}`.trim(),
    do() {
      const r = state.rows.find((x) => x.id === id);
      if (!r) return;
      pos = r.pos;
      oldXY = r.balloon_xy ? [...r.balloon_xy] : null;
      r.balloon_xy = [...newXY];
    },
    undo() {
      const r = state.rows.find((x) => x.id === id);
      if (r) r.balloon_xy = oldXY;
    },
    event: () => ({ type: 'move_row', id, xy: [...newXY] }),
  };
}

// The anchor: which feature the balloon points at (campaign design §3),
// separate from where the bubble sits (opMoveRow). It renumbers because
// target_region drives reading order; replay.py need not, since `pos` is
// derived and replay.mismatches never compares it.
// F1.3a: the row's `view` (the ink part its OLD anchor sat on) overrides the
// box rule, so a moved anchor would stay numbered in the old part's spiral --
// a long jump. Its membership is unknown once moved, so it becomes null and
// the box rule follows the anchor, like a UI-added row. replay.py does the
// same so a sealed moved row never claims its old part.
export function opMoveTarget(id, newBox) {
  let oldBox = null, pos = null, hadView = false, oldView = null;
  return {
    label: 'move anchor',
    describe: () => `move anchor of balloon ${pos ?? ''}`.trim(),
    do() {
      const r = state.rows.find((x) => x.id === id);
      if (!r) return;
      pos = r.pos;
      oldBox = r.target_region ? [...r.target_region] : null;
      // Remember whether the key existed, so undo restores the row's exact
      // shape (a pre-v3 row has no `view` at all, not a null one).
      hadView = 'view' in r;
      oldView = hadView ? r.view : null;
      r.target_region = [...newBox];
      r.view = null;
      renumber();
    },
    undo() {
      const r = state.rows.find((x) => x.id === id);
      if (!r) return;
      r.target_region = oldBox;
      if (hadView) r.view = oldView; else delete r.view;
      renumber();
    },
    event: () => ({ type: 'move_target', id, box: [...newBox] }),
  };
}

// The drawing's free-text note (campaign design §3). Not a row: replay
// reads it with note_of(), latest net set_note wins.
export function opSetNote(text) {
  let oldText = '';
  return {
    label: 'edit note',
    do() { oldText = state.note; state.note = text; },
    undo() { state.note = oldText; },
    event: () => ({ type: 'set_note', text }),
  };
}

export function opEditCell(id, field, newValue, reason) {
  let oldValue = null, pos = null;
  return {
    label: `edit ${field}`,
    describe: () => `edit ${field} on balloon ${pos ?? ''}`.trim(),
    do() {
      const r = state.rows.find((x) => x.id === id);
      if (!r) return;
      pos = r.pos;
      oldValue = r[field];
      r[field] = newValue;
    },
    undo() {
      const r = state.rows.find((x) => x.id === id);
      if (r) r[field] = oldValue;
    },
    // evaluated after do(), so oldValue is the captured one; `reason` only
    // when given, as in opDeleteRow
    event: () => {
      const e = { type: 'edit_cell', id, field, old: oldValue ?? '', new: newValue };
      if (reason) e.reason = reason;
      return e;
    },
  };
}

// Confirm low-confidence suggestions: each becomes a normal, numbered,
// reviewed balloon. Undo restores the suggestion exactly.
export function opConfirmSuggestions(ids) {
  ids = [...new Set(ids)];   // a dup made replay diverge from export; see opBulkReview
  const confirmed = [];
  return {
    label: 'confirm suggestions',
    do() {
      confirmed.length = 0;
      for (const id of ids) {
        const r = state.rows.find((x) => x.id === id);
        if (r && r.suggested) {
          confirmed.push([id, r.reviewed]);
          r.suggested = false;
          r.reviewed = true;
        }
      }
      renumber();
    },
    undo() {
      for (const [id, wasReviewed] of confirmed) {
        const r = state.rows.find((x) => x.id === id);
        if (r) { r.suggested = true; r.reviewed = wasReviewed; }
      }
      renumber();
    },
    event: () => ({ type: 'confirm_suggestions', ids: [...ids] }),
  };
}

export function opBulkReview(ids, target /* true|false */) {
  // A duplicate id made this op's own prev-map overwrite the original value
  // with the value just applied (do() visits it twice), so undo "restored"
  // the applied value instead of the original -- unrestorable, and the
  // divergence this caused between replay and export was the fuzzer's
  // biggest finding (124 mismatches with dup ids, 0 without).
  ids = [...new Set(ids)];
  const prev = new Map();
  return {
    label: target ? 'accept rows' : 'unaccept rows',
    describe: () => `${target ? 'accept' : 'unaccept'} ${plural(prev.size || ids.length, 'row')}`,
    do() {
      for (const id of ids) {
        const r = state.rows.find((x) => x.id === id);
        if (r) { prev.set(id, r.reviewed); r.reviewed = target; }
      }
    },
    undo() {
      for (const id of ids) {
        const r = state.rows.find((x) => x.id === id);
        if (r) r.reviewed = prev.get(id);
      }
    },
    event: () => ({ type: target ? 'accept' : 'unaccept', ids: [...ids] }),
  };
}

// Move to Review: the reviewer's own flag (review UX plan task 2). Balloons
// only, like replay.py's `flag`, and persistent -- the row blocks Approve until
// it is resolved, exactly as a pipeline-flagged one does. Undo restores the
// flag state, reasons and accepted bit each row had.
export function opFlagRows(ids) {
  ids = [...new Set(ids)];
  const prev = new Map();
  return {
    label: 'move to review',
    describe: () => `move ${plural(prev.size || ids.length, 'row')} to review`,
    do() {
      for (const id of ids) {
        const r = state.rows.find((x) => x.id === id);
        if (!r || r.suggested) continue;
        prev.set(id, { needs_review: r.needs_review, review_reasons: r.review_reasons,
                       reviewed: r.reviewed });
        r.needs_review = true;
        const reasons = [...(r.review_reasons || [])];
        if (!reasons.includes('manual')) reasons.push('manual');
        r.review_reasons = reasons;
        r.reviewed = false;
      }
    },
    undo() {
      for (const [id, p] of prev) {
        const r = state.rows.find((x) => x.id === id);
        if (r) Object.assign(r, p);
      }
    },
    event: () => ({ type: 'flag', ids: [...ids] }),
  };
}

// ===== Rebuilding a review from the server (batch design §3) ==========
// An op from its journal event: the same constructors the reviewer's own
// actions use, so a restored op undoes and redoes exactly like a live one.
// A retract never reaches here -- the server sends NET events -- so any type
// not listed is a contract break, refused rather than silently skipped (a
// skipped op would rebuild a table the server's replay disagrees with).
export function opFromEvent(e) {
  switch (e.type) {
    case 'add_row': return opAddRow(JSON.parse(JSON.stringify(e.row)));
    case 'delete_row': return opDeleteRow(e.id, e.reason);
    case 'delete_region': return opDeleteRegion(e.box, e.ids, e.reason);
    case 'move_row': return opMoveRow(e.id, e.xy);
    case 'set_order': return opSetOrder(e.id, e.after);
    case 'move_target': return opMoveTarget(e.id, e.box);
    case 'edit_cell': return opEditCell(e.id, e.field, e.new, e.reason);
    case 'set_note': return opSetNote(e.text);
    case 'accept': return opBulkReview(e.ids, true);
    case 'unaccept': return opBulkReview(e.ids, false);
    case 'confirm_suggestions': return opConfirmSuggestions(e.ids);
    case 'flag': return opFlagRows(e.ids);
    default: throw new Error(`cannot restore a ${e.type} event`);
  }
}

// Load the proposal, then replay the server's NET events. Silently: they
// are already in the journal, so nothing goes out on the 'op' bus. Each op
// lands on the undo stack, so undo reaches back across a reload; redo
// history is not restored. Returns [op, seq] pairs for journal.resume(), so
// undoing a restored op retracts the seq the server holds it under.
export function restoreSession(payload, events) {
  // Every op is built BEFORE the session is touched (opFromEvent is pure),
  // so an event that cannot be rebuilt throws with the previous session
  // still intact -- not a half-built table while the journal still points
  // at the old session.
  // Log-only events are not operations: nothing to rebuild, nothing to undo.
  const pairs = events.filter((e) => !LOG_ONLY_TYPES.has(e.type)).map((e) => [opFromEvent(e), e.seq]);
  setSession(payload);
  for (const [op] of pairs) {
    op.do();
    undoStack.push(op);
  }
  // A restored add_row selects its row as the live op does; on a reload
  // nothing was clicked, so start with no selection.
  state.selectedId = null;
  emit('change');
  emit('history');
  return pairs;
}

// ===== Filtering / counts ============================================
export function isVisibleRow(r) {
  if (state.filter === 'suggested') { if (!r.suggested) return false; }
  else if (state.filter !== 'all' && r.suggested) return false;
  if (state.filter === 'review' && !(r.needs_review && !r.reviewed)) return false;
  if (state.filter === 'ok'     &&  (r.needs_review && !r.reviewed)) return false;
  const q = state.search.trim().toLowerCase();
  if (!q) return true;
  const hay = `${r.pos} ${r.char_type} ${r.nominal} ${r.upper_tol} ${r.lower_tol}`.toLowerCase();
  return hay.includes(q);
}
export function counts() {
  let review = 0, ok = 0, suggested = 0;
  for (const r of state.rows) {
    if (r.suggested) suggested++;
    else if (r.needs_review && !r.reviewed) review++;
    else ok++;
  }
  return { all: state.rows.length, review, ok, suggested };
}

// The review queue (Phase 1: flagged balloons). Unflagged balloons are counted
// apart as `unchecked`: the system accepted them and nobody was asked to look,
// so an explicit accept on one is not evidence it was checked either.
// Suggestions are not balloons and are neither.
export function progress() {
  const balloons = state.rows.filter((r) => !r.suggested);
  const queue = balloons.filter((r) => r.needs_review);
  const resolved = queue.filter((r) => r.reviewed).length;
  return { resolved, total: queue.length, outstanding: queue.length - resolved,
           unchecked: balloons.length - queue.length };
}
export const canFinish = () => progress().outstanding === 0;
