// Inspection table: rendering, edit, filter, search, bulk-accept.
// Hover and selection are bidirectional with the plan viewer via state events.

import {
  state, on, emit,
  apply, reasonIO, opEditCell, opSetOrder, opBulkReview, opFlagRows, opConfirmSuggestions, isVisibleRow, counts, progress,
} from './state.js';
import { flashAndCenter, selectAndCenter } from './viewer.js';
import { openReason, reopenReason, canReopen } from './reasons.js';
import { attachTypeMenu } from './typemenu.js';
import { moveTargets, targetIds, rowAction } from './moverows.js';
import { stepCell, rowClickAction } from './reviewloop.js';
import { moveFor, dropMove } from './reorder.js';
import { rawRead, takeover } from './rawread.js';

const COLS = ['char_type', 'nominal', 'upper_tol', 'lower_tol'];
const NUMERIC = new Set(['nominal', 'upper_tol', 'lower_tol']);

let body, notesBody, notesSection, notesCount;
let marksBody, marksSection, marksCount;
let titleBody, titleSection, titleCount;

export function initTable() {
  body         = document.getElementById('grid-body');
  notesBody    = document.getElementById('notes-body');
  notesSection = document.getElementById('notes-section');
  notesCount   = document.getElementById('notes-count');
  marksBody    = document.getElementById('marks-body');
  marksSection = document.getElementById('marks-section');
  marksCount   = document.getElementById('marks-count');
  titleBody    = document.getElementById('title-body');
  titleSection = document.getElementById('title-section');
  titleCount   = document.getElementById('title-count');

  on('session', renderAll);
  on('change',  renderAll);
  on('hover',   syncHoverFromViewer);
  on('select',  syncSelectFromViewer);

  bindFilters();
  bindSearch();
  bindSelectAll();
  bindBulkAccept();
  bindMoveButtons();
  bindNotesToggle();
  bindMarksToggle();
  bindTitleToggle();
}

function bindFilters() {
  document.querySelectorAll('#filter-pills button').forEach((btn) => {
    btn.addEventListener('click', () => {
      state.filter = btn.dataset.filter;
      document.querySelectorAll('#filter-pills button').forEach((b) =>
        b.classList.toggle('active', b === btn));
      renderRows();
      updateBulkAvailability();
    });
  });
}

function bindSearch() {
  const wrap  = document.getElementById('search-wrap');
  const input = document.getElementById('search-input');
  const clear = document.getElementById('search-clear');
  input.addEventListener('input', () => {
    state.search = input.value;
    wrap.classList.toggle('has-value', !!input.value);
    renderRows();
  });
  clear.addEventListener('click', () => {
    input.value = '';
    state.search = '';
    wrap.classList.remove('has-value');
    renderRows();
    input.focus();
  });
}

function bindSelectAll() {
  const all = document.getElementById('select-all');
  all.addEventListener('change', () => {
    body.querySelectorAll('tr:not(.hidden) .row-check').forEach((cb) => {
      cb.checked = all.checked;
    });
    updateBulkAvailability();
  });
}

// Which rows "Accept" acts on. Explicitly ticked rows always; otherwise the
// visible unreviewed ones -- but a suggestion is confirmed only
// when it was ticked or the Suggestions filter is active, so one click on
// the default view can never export values nobody looked at.
export function acceptTargets(selectedIds) {
  const byId = (id) => state.rows.find((r) => r.id === id);
  const explicit = selectedIds.length > 0;
  const ids = explicit
    ? selectedIds
    : state.rows.filter(isVisibleRow).filter((r) => !r.reviewed).map((r) => r.id);
  const allowSugg = explicit || state.filter === 'suggested';
  const suggested = ids.filter((id) => byId(id)?.suggested);
  return {
    confirm: allowSugg ? suggested : [],
    review: ids.filter((id) => !byId(id)?.suggested),
  };
}

export function acceptRows(selectedIds) {
  const t = acceptTargets(selectedIds);
  if (t.confirm.length) apply(opConfirmSuggestions(t.confirm));
  if (t.review.length) apply(opBulkReview(t.review, true));
}

function bindBulkAccept() {
  document.getElementById('bulk-accept').addEventListener('click', () => {
    const selectedIds = [...body.querySelectorAll('.row-check:checked')].map((cb) => cb.dataset.id);
    acceptRows(selectedIds);
  });
}

// Move to OK / Move to Review for the ticked rows, else the selected row
// (review UX plan task 3). OK is the existing accept; Review is the new
// `flag`, so the reviewer's doubt is journaled and blocks Approve until
// resolved. One op per button press, so one undo reverses the whole move.
function moveSelection() {
  const ticked = [...body.querySelectorAll('.row-check:checked')].map((cb) => cb.dataset.id);
  return moveTargets(state.rows, targetIds(ticked, state.selectedId));
}

function bindMoveButtons() {
  document.getElementById('move-ok').addEventListener('click', () => {
    const { toOk } = moveSelection();
    if (toOk.length) apply(opBulkReview(toOk, true));
  });
  document.getElementById('move-review').addEventListener('click', () => {
    const { toReview } = moveSelection();
    if (toReview.length) apply(opFlagRows(toReview));
  });
}

function bindNotesToggle() {
  document.getElementById('notes-toggle').addEventListener('click', () => {
    const collapsed = notesSection.dataset.collapsed === 'true';
    notesSection.dataset.collapsed = collapsed ? 'false' : 'true';
  });
}

function bindMarksToggle() {
  document.getElementById('marks-toggle').addEventListener('click', () => {
    const collapsed = marksSection.dataset.collapsed === 'true';
    marksSection.dataset.collapsed = collapsed ? 'false' : 'true';
  });
}

function bindTitleToggle() {
  document.getElementById('title-toggle').addEventListener('click', () => {
    const collapsed = titleSection.dataset.collapsed === 'true';
    titleSection.dataset.collapsed = collapsed ? 'false' : 'true';
  });
}

// ===== Rendering ====================================================
function renderAll() {
  renderRows();
  renderNotes();
  renderMarks();
  renderTitleBlock();
  renderCounts();
  updateBulkAvailability();
}

// A rebuild must not take the cell being edited with it. renderRows throws
// every row away on each 'change', and an op can land -- and rebuild -- while
// the reviewer is already typing in the next cell: a late reason pick swaps
// the top op (reasons.js), and an apply-on-blur rebuilt during Tab's own focus
// change and dropped focus to <body>, so the keystroke meant for the next
// cell was lost. So the focused
// cell is captured before the rebuild and handed to its replacement: same
// row and field, any unsaved text, its _orig, and the caret.
function captureEditFocus() {
  const el = document.activeElement;
  if (!el || el.tagName !== 'TD' || !el.isContentEditable || !body.contains(el)) return null;
  const saved = { id: el.dataset.id, field: el.dataset.field,
                  text: el.textContent, orig: el.dataset._orig, sel: null };
  const s = window.getSelection();
  if (s && s.rangeCount && el.contains(s.anchorNode) && el.contains(s.focusNode)) {
    saved.sel = [textOffset(el, s.anchorNode, s.anchorOffset),
                 textOffset(el, s.focusNode, s.focusOffset)];
  }
  return saved;
}

// The caret as a character offset into the cell's text. A cell holds one
// text node (rendered via textContent); a caret on the element itself counts
// child nodes, so it is read as "before/after the text".
function textOffset(el, node, offset) {
  if (node === el) return offset === 0 ? 0 : el.textContent.length;
  return offset;
}

function restoreEditFocus(saved) {
  if (!saved) return;
  const td = body.querySelector(
    `td[data-id="${CSS.escape(saved.id)}"][data-field="${CSS.escape(saved.field)}"]`);
  if (!td) return;   // the row was deleted or filtered out: nothing to keep
  // Unsaved typing survives the rebuild instead of reverting to the state's
  // value; its blur then still sees it as an edit against the old _orig.
  if (saved.orig !== undefined && saved.text !== saved.orig) td.textContent = saved.text;
  td.focus();
  // After focus(): the focus listener sets _orig to the current text, which
  // would hide a pending edit from the blur that commits it.
  if (saved.orig !== undefined) td.dataset._orig = saved.orig;
  if (saved.sel) {
    const len = td.textContent.length;
    const node = td.firstChild || td;
    const at = (o) => (node === td ? 0 : Math.max(0, Math.min(o, len)));
    const s = window.getSelection();
    s.setBaseAndExtent(node, at(saved.sel[0]), node, at(saved.sel[1]));
  }
}

// The edit in progress, per cell. Held here, not on the <td>, because every
// table rebuild replaces the TDs (captureEditFocus/restoreEditFocus hand the
// cell's text across, and this hands its reason session across).
let editReason = null;   // { id, field, value, session }

function liveEdit(id, field) {
  const e = editReason;
  return e && e.id === id && e.field === field && e.session.phase === 'editing' ? e : null;
}

function startEdit(id, field, value, td) {
  const entry = { id, field, value, session: null };
  // Reads entry.value at call time: the late-pick op (after commit) must carry
  // the value the commit saw, and the commit updates it from the final text.
  entry.session = openReason('edit', (reason) => opEditCell(id, field, entry.value, reason),
                             td, reasonIO);
  editReason = entry;
  // The row's "why?" button exists only while a reason can still be attached,
  // so it must come and go with the session, not only with the next edit.
  entry.session.onChange(() => { if (editReason === entry) renderRows(); });
  return entry;
}

function renderRows() {
  const editing = captureEditFocus();
  renderRowsInto();
  restoreEditFocus(editing);
}

function renderRowsInto() {
  body.innerHTML = '';
  for (const r of state.rows) {
    const tr = document.createElement('tr');
    tr.dataset.id = r.id;
    if (r.suggested) tr.classList.add('suggested');
    else if (r.needs_review && !r.reviewed) tr.classList.add('review');
    if (r.reviewed) tr.classList.add('reviewed');
    if (r.id === state.selectedId) tr.classList.add('selected');
    if (!isVisibleRow(r)) tr.classList.add('hidden');
    if (r.review_reasons?.length) tr.title = r.review_reasons.join(', ');

    // checkbox
    const tdC = document.createElement('td');
    tdC.className = 'check';
    const cb = document.createElement('input');
    cb.type = 'checkbox'; cb.className = 'checkbox row-check';
    cb.dataset.id = r.id;
    cb.addEventListener('change', updateBulkAvailability);
    tdC.appendChild(cb);
    tr.appendChild(tdC);

    // pos
    const tdP = document.createElement('td');
    tdP.className = 'pos';
    const dot = document.createElement('span'); dot.className = 'review-dot';
    if (r.suggested || (!(r.needs_review && !r.reviewed) && !r.reviewed)) dot.style.visibility = 'hidden';
    const num = document.createElement('span'); num.className = 'pos-num';
    num.textContent = r.suggested ? '◌ –' : r.pos;
    tdP.appendChild(dot);
    if (!r.suggested) {
      tdP.appendChild(posGrip(r));
      makeNumberEditable(num, r);
    }
    tdP.appendChild(num);
    if (r.note_ref_pos) {
      const ref = document.createElement('span');
      ref.className = 'note-ref'; ref.dataset.pos = r.note_ref_pos;
      ref.title = 'Jump to referenced note';
      ref.textContent = '→' + r.note_ref_pos;
      tdP.appendChild(ref);
    }
    tr.appendChild(tdP);

    // editable cells
    for (const k of COLS) {
      const td = document.createElement('td');
      td.contentEditable = 'true';
      td.spellcheck = false;
      td.dataset.id = r.id;
      td.dataset.field = k;
      if (NUMERIC.has(k)) td.className = 'num mono';
      else if (k === 'char_type') td.className = 'mono';
      td.textContent = r[k] ?? '';

      td.addEventListener('focus', () => { td.dataset._orig = td.textContent; });
      // After the _orig listener above and before keydown below: the menu
      // reads _orig on focus and must see Enter before the cell's handler.
      if (k === 'char_type') attachTypeMenu(td);
      td.addEventListener('input', () => {
        // The reason card opens as soon as the value actually changes (batch 3:
        // "pick a reason while editing"), not after the commit.
        const text = td.textContent.trim();
        const live = liveEdit(r.id, k);
        if (text === td.dataset._orig) { live?.session.cancel(); return; }
        if (live) { live.value = text; return; }
        startEdit(r.id, k, text, td);
      });
      td.addEventListener('blur', () => {
        const newVal = td.textContent.trim();
        const live = liveEdit(r.id, k);
        if (newVal === td.dataset._orig) { live?.session.cancel(); return; }
        // A pick (typemenu.js) sets the text without an input event, so the
        // session may not exist yet. The op is applied now, never held for
        // the card; the card stays open for a late pick (reasons.js).
        const e = live ?? startEdit(r.id, k, newVal, td);
        e.value = newVal;
        e.session.commit();
      });
      td.addEventListener('keydown', (e) => {
        if (e.key === 'Tab' && !e.ctrlKey && !e.altKey && !e.metaKey) tabFrom(e, td);
        if (e.key === 'Enter') { e.preventDefault(); td.blur(); }
        if (e.key === 'Escape') { td.textContent = td.dataset._orig ?? ''; td.blur(); }
      });
      td.addEventListener('paste', (e) => {        // strip HTML on paste
        e.preventDefault();
        const text = (e.clipboardData || window.clipboardData).getData('text/plain');
        document.execCommand('insertText', false, text);
      });
      tr.appendChild(td);
    }

    wireRowDrop(tr, r);

    // Click anywhere on the row to focus it in the drawing (operator
    // 2026-12-03). The row's own controls keep their jobs; see rowClickAction.
    tr.addEventListener('click', (e) => {
      const interactive = !!e.target.closest('button, input, a, .note-ref, .pos-grip, .pos-num');
      const act = rowClickAction({ interactive }, r.id, state.selectedId);
      if (act === 'select') selectAndCenter(r.id);
      else if (act === 'recenter') flashAndCenter(r.id);
    });

    tr.addEventListener('mouseenter', () => {
      state.hoverId = r.id; emit('hover', r.id);
    });
    tr.addEventListener('mouseleave', () => {
      state.hoverId = null; emit('hover', null);
    });

    // jump to balloon on note-ref click
    const ref = tr.querySelector('.note-ref');
    if (ref) ref.addEventListener('click', (e) => {
      e.stopPropagation();
      const targetPos = +ref.dataset.pos;
      const target = document.getElementById(`note-${targetPos}`);
      if (target) {
        target.classList.add('target');
        target.scrollIntoView({ behavior: 'smooth', block: 'center' });
        setTimeout(() => target.classList.remove('target'), 1100);
      }
    });

    // what the reader actually returned (read-only; the columns above drop
    // parts of it by design). Not a data-field cell, so Tab skips it.
    const tdR = document.createElement('td');
    tdR.className = 'raw-read mono';
    const raw = rawRead(r);
    const take = takeover(r);
    if (take) {
      // One click makes the read the nominal -- when the columns dropped part
      // of it (18 MIN -> 18) or the cell is simply wrong. The same edit path as
      // typing into the cell, so the reason card, undo and journal all apply.
      const use = document.createElement('button');
      use.type = 'button';
      use.className = 'raw-use';
      use.textContent = raw;
      use.title = `Read as: ${raw}\nClick to use this as the nominal`;
      use.setAttribute('aria-label', `Use "${raw}" as the nominal (balloon ${r.pos})`);
      use.addEventListener('click', (e) => {
        e.stopPropagation();
        const nominalTd = tr.querySelector('td[data-field="nominal"]');
        const entry = startEdit(r.id, 'nominal', take, nominalTd);
        entry.value = take;
        entry.session.commit();
      });
      tdR.appendChild(use);
    } else {
      tdR.textContent = raw;
      if (raw) tdR.title = `Read as: ${raw}`;
    }
    tr.appendChild(tdR);

    // per-row action: flip this row to the other side
    const tdA = document.createElement('td');
    tdA.className = 'row-act';
    const act = rowAction(r);
    if (act) {
      const b = document.createElement('button');
      b.type = 'button';
      b.className = `row-move ${act.kind}`;
      b.title = act.label;
      b.setAttribute('aria-label', `${act.label} (balloon ${r.pos})`);
      b.textContent = act.kind === 'ok' ? '✓' : '⚑';
      b.addEventListener('click', (e) => {
        e.stopPropagation();
        apply(act.kind === 'ok' ? opBulkReview([r.id], true) : opFlagRows([r.id]));
      });
      tdA.appendChild(b);
    }
    if (editReason && editReason.id === r.id && canReopen(editReason.session)) {
      const why = document.createElement('button');
      why.type = 'button';
      why.className = 'row-why';
      why.title = 'Say what was wrong with this edit';
      why.setAttribute('aria-label', `Say what was wrong (balloon ${r.pos})`);
      why.textContent = '?';
      why.addEventListener('click', (e) => {
        e.stopPropagation();
        reopenReason(editReason.session, why, reasonIO);
      });
      tdA.appendChild(why);
    }
    tr.appendChild(tdA);

    body.appendChild(tr);
  }
}

// ----- manual balloon order (operator feedback 2026-12-03) --------------------
// The spiral can number a view wrongly. Typing the number a balloon should
// have, or dragging its row by the grip, both end in ONE op (opSetOrder), so
// undo, the journal and the export treat them alike.
let draggedId = null;

function makeNumberEditable(num, r) {
  num.contentEditable = 'true';
  num.spellcheck = false;
  num.classList.add('editable');
  num.title = 'Type a new number to move this balloon there';
  num.addEventListener('focus', () => {
    const sel = window.getSelection();
    sel.selectAllChildren(num);
  });
  num.addEventListener('click', (e) => e.stopPropagation());   // no jump-to-balloon while typing
  num.addEventListener('keydown', (e) => {
    if (e.key === 'Enter') { e.preventDefault(); num.blur(); }
    if (e.key === 'Escape') { num.textContent = String(r.pos); num.blur(); }
  });
  num.addEventListener('blur', () => {
    const text = num.textContent.trim();
    const mv = /^\d+$/.test(text) ? moveFor(state.rows, r.id, Number(text)) : null;
    if (mv) apply(opSetOrder(mv.id, mv.after));
    // Rebuilt by the change above; when nothing moved (junk, same number,
    // read-only) put the real number back instead of leaving what was typed.
    num.textContent = String(r.pos);
  });
}

function posGrip(r) {
  const grip = document.createElement('span');
  grip.className = 'pos-grip';
  grip.draggable = true;
  grip.title = 'Drag to move this balloon to another number';
  grip.textContent = '⠿';
  grip.addEventListener('dragstart', (e) => {
    draggedId = r.id;
    e.dataTransfer.effectAllowed = 'move';
    e.dataTransfer.setData('text/plain', r.id);
  });
  grip.addEventListener('dragend', () => { draggedId = null; clearDropMarks(); });
  grip.addEventListener('click', (e) => e.stopPropagation());
  return grip;
}

function clearDropMarks() {
  body.querySelectorAll('.drop-above, .drop-below').forEach((el) =>
    el.classList.remove('drop-above', 'drop-below'));
}

const isBelow = (e, tr) => {
  const b = tr.getBoundingClientRect();
  return e.clientY > b.top + b.height / 2;
};

function wireRowDrop(tr, r) {
  tr.addEventListener('dragover', (e) => {
    if (!draggedId || draggedId === r.id) return;
    e.preventDefault();
    clearDropMarks();
    tr.classList.add(isBelow(e, tr) ? 'drop-below' : 'drop-above');
  });
  tr.addEventListener('drop', (e) => {
    if (!draggedId) return;
    e.preventDefault();
    const mv = dropMove(state.rows, draggedId, r.id, isBelow(e, tr));
    draggedId = null;
    clearDropMarks();
    if (mv) apply(opSetOrder(mv.id, mv.after));
  });
}

// Tab / Shift+Tab hop to the neighbouring editable cell (operator feedback
// 2026-12-03). Left to the browser this lost the keystroke after the commit:
// the blur applies the edit, which rebuilds every row, so the cell Tab was
// heading for no longer existed. So the commit happens first, explicitly, and
// the target is looked up in the REBUILT table. At the grid's ends the key is
// left alone so Tab can still reach the toolbar.
function tabFrom(e, td) {
  const ids = [...new Set([...body.querySelectorAll('td[data-field]')].map((c) => c.dataset.id))];
  const next = stepCell(ids, COLS, td.dataset.id, td.dataset.field, e.shiftKey ? -1 : 1);
  if (!next) return;
  e.preventDefault();
  td.blur();
  const target = body.querySelector(
    `td[data-id="${CSS.escape(next.id)}"][data-field="${next.field}"]`);
  if (!target) return;
  target.focus();
  const sel = window.getSelection();
  sel.selectAllChildren(target);
}

function renderNotes() {
  notesBody.innerHTML = '';
  const block = state.notes;
  if (!block || !block.notes || block.notes.length === 0) {
    notesSection.hidden = true;
    return;
  }
  notesSection.hidden = false;
  notesCount.textContent = block.notes.length;
  for (const n of block.notes) {
    const tr = document.createElement('tr');
    const isSub = n.parent_pos != null;
    if (n.needs_review) {
      tr.classList.add('review');
      tr.title = (n.review_reasons || []).join(', ');
    }
    const posLabel = isSub ? `${n.parent_pos}.${n.sub_index}` : `${n.pos}`;
    const posTd = document.createElement('td');
    posTd.className = 'pos' + (isSub ? ' sub' : '');
    posTd.textContent = posLabel;
    if (!isSub) posTd.id = `note-${n.pos}`;
    tr.appendChild(posTd);
    const en = document.createElement('td'); en.textContent = n.text_en ?? ''; tr.appendChild(en);
    const de = document.createElement('td'); de.textContent = n.text_de ?? ''; tr.appendChild(de);
    notesBody.appendChild(tr);
  }
}

function renderMarks() {
  marksBody.innerHTML = '';
  const block = state.marks;
  if (!block || !block.marks || block.marks.length === 0) {
    marksSection.hidden = true;
    return;
  }
  marksSection.hidden = false;
  marksCount.textContent = block.marks.length;
  for (const m of block.marks) {
    const tr = document.createElement('tr');
    if (m.needs_review) {
      tr.classList.add('review');
      tr.title = (m.review_reasons || []).join(', ');
    }
    const posTd = document.createElement('td');
    posTd.className = 'pos';
    posTd.textContent = `${m.pos}`;
    posTd.id = `mark-${m.pos}`;
    tr.appendChild(posTd);
    const en = document.createElement('td'); en.textContent = m.text_en ?? ''; tr.appendChild(en);
    const de = document.createElement('td'); de.textContent = m.text_de ?? ''; tr.appendChild(de);
    marksBody.appendChild(tr);
  }
}

function renderTitleBlock() {
  titleBody.innerHTML = '';
  const fields = state.title_block;
  if (!fields || fields.length === 0) {
    titleSection.hidden = true;
    return;
  }
  titleSection.hidden = false;
  titleCount.textContent = fields.length;
  for (const f of fields) {
    const tr = document.createElement('tr');
    if (f.needs_review) {
      tr.classList.add('review');
      tr.title = (f.review_reasons || []).join(', ');
    }
    const en = document.createElement('td'); en.textContent = f.label_en ?? ''; tr.appendChild(en);
    const de = document.createElement('td'); de.textContent = f.label_de ?? ''; tr.appendChild(de);
    const val = document.createElement('td'); val.textContent = f.value ?? ''; tr.appendChild(val);
    titleBody.appendChild(tr);
  }
}

function renderCounts() {
  const c = counts();
  document.getElementById('cnt-all').textContent    = c.all;
  document.getElementById('cnt-review').textContent = c.review;
  document.getElementById('cnt-ok').textContent     = c.ok;
  document.getElementById('cnt-suggested').textContent = c.suggested;

  // Resolved flagged rows only; unflagged rows are shown apart as unchecked,
  // never as reviewed (design §1).
  const p = progress();
  const balloons = state.rows.filter((r) => !r.suggested);
  const totalN = balloons.length;
  const prog = document.getElementById('review-progress');
  if (totalN > 0) {
    prog.hidden = false;
    document.getElementById('review-text').textContent =
      `${p.resolved}/${p.total} resolved · ${p.unchecked} unchecked`;
    document.getElementById('review-bar').style.width =
      (p.total ? (p.resolved / p.total * 100) : 100) + '%';
  } else {
    prog.hidden = true;
  }

  // Footer counts
  const totalSeg  = document.getElementById('foot-total');
  const totalText = document.getElementById('foot-total-text');
  const revSeg    = document.getElementById('foot-review');
  const revText   = document.getElementById('foot-review-text');
  if (state.sessionId) {
    totalText.textContent = `${totalN} characteristics`;
    totalSeg.classList.add('ok');
    if (c.review > 0) {
      revSeg.hidden = false;
      revText.textContent = `${c.review} to review`;
    } else { revSeg.hidden = true; }
  } else {
    totalText.textContent = 'no session';
    totalSeg.classList.remove('ok');
    revSeg.hidden = true;
  }

  const selSeg  = document.getElementById('foot-selected');
  const selText = document.getElementById('foot-selected-text');
  if (state.selectedId) {
    const r = state.rows.find((x) => x.id === state.selectedId);
    if (r) {
      selSeg.hidden = false;
      selText.textContent = `Pos ${r.pos} selected`;
    }
  } else {
    selSeg.hidden = true;
  }

  // session id chip
  const sessSeg = document.getElementById('foot-session');
  if (state.sessionId) {
    sessSeg.hidden = false;
    sessSeg.textContent = 'session ' + state.sessionId.slice(0, 8) + '…';
  } else {
    sessSeg.hidden = true;
  }
}

function updateBulkAvailability() {
  const checked = body.querySelectorAll('.row-check:checked').length;
  const t = acceptTargets([]);
  const visibleUnreviewed = t.confirm.length + t.review.length;
  const btn = document.getElementById('bulk-accept');
  btn.disabled = checked === 0 && visibleUnreviewed === 0;
  const label = document.getElementById('bulk-accept-label');
  if (label) label.textContent = checked > 0 ? `Accept ${checked}` : 'Accept all';
  updateMoveAvailability();
}

function updateMoveAvailability() {
  const { toOk, toReview } = moveSelection();
  // Read-only (another tab holds the writer): apply() would drop the move.
  document.getElementById('move-ok').disabled = state.readOnly || toOk.length === 0;
  document.getElementById('move-review').disabled = state.readOnly || toReview.length === 0;
}

// ===== sync from viewer =============================================
function syncHoverFromViewer(id) {
  body.querySelectorAll('tr.linked').forEach((tr) => tr.classList.remove('linked'));
  if (!id) return;
  const tr = body.querySelector(`tr[data-id="${cssEsc(id)}"]`);
  if (tr) {
    tr.classList.add('linked');
    // scroll into view if off-screen
    const wrap = document.getElementById('table-wrap');
    const wb = wrap.getBoundingClientRect();
    const rb = tr.getBoundingClientRect();
    if (rb.top < wb.top || rb.bottom > wb.bottom) {
      tr.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    }
  }
}
function syncSelectFromViewer(id) {
  body.querySelectorAll('tr.selected').forEach((tr) => tr.classList.remove('selected'));
  if (!id) return;
  const tr = body.querySelector(`tr[data-id="${cssEsc(id)}"]`);
  if (tr) tr.classList.add('selected');
  renderCounts();
  updateBulkAvailability();
}

function cssEsc(id) {
  return (window.CSS && CSS.escape) ? CSS.escape(id) : String(id).replace(/"/g, '\\"');
}
