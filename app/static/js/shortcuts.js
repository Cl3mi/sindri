// Global keyboard shortcuts that aren't already handled in viewer.js.

import { undo, redo, state, apply, on, opBulkReview, opConfirmSuggestions,
         isVisibleRow } from './state.js';
import { acceptRows } from './table.js';
import { openHelp, isHelpOpen, reviewScreenActive } from './ui.js';
import { selectAndCenter } from './viewer.js';
import { navList, stepId, nextAfter, acceptPlan, keyAction, statusText } from './reviewloop.js';

export function initShortcuts() {
  initReviewLoop();
  window.addEventListener('keydown', (e) => {
    if (typeof e.key !== 'string') return;
    if (isEditing(e.target)) return;

    // Undo / Redo
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'z') {
      e.preventDefault();
      if (e.shiftKey) redo(); else undo();
      return;
    }
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'y') {
      e.preventDefault();
      redo();
      return;
    }

    // Focus search
    if (e.key === '/') {
      e.preventDefault();
      const s = document.getElementById('search-input');
      if (s) s.focus();
      return;
    }

    // Help
    if (e.key === '?') {
      e.preventDefault();
      openHelp();
      return;
    }

    // Filter pills
    if (e.key === '1') clickFilter('all');
    if (e.key === '2') clickFilter('review');
    if (e.key === '3') clickFilter('ok');
    if (e.key === '4') clickFilter('suggested');

    // Accept visible -- the same rule as the Accept button: suggestions are
    // confirmed only inside the Suggestions filter (key 4).
    if (e.key.toLowerCase() === 'y' && !e.ctrlKey && !e.metaKey && !loopBlocked()) {
      e.preventDefault();
      acceptRows([]);
    }
  });
}

function clickFilter(name) {
  const btn = document.querySelector(`#filter-pills button[data-filter="${name}"]`);
  if (btn) btn.click();
}

function isEditing(el) {
  if (!el) return false;
  if (el.isContentEditable) return true;
  const t = el.tagName;
  return t === 'INPUT' || t === 'TEXTAREA' || t === 'SELECT';
}

// Review loop (docs/plans/2026-12-03-review-loop-design.md): ↓/↑ and J/K step
// through the rows the table shows, Enter accepts and moves on, E/F2 edits the
// nominal. Delete lives in viewer.js, Alt+arrow nudging too.
function initReviewLoop() {
  window.addEventListener('keydown', (e) => {
    if (loopBlocked()) return;
    const act = keyAction(e, { editing: isEditing(e.target),
                               onButton: e.target?.tagName === 'BUTTON' });
    if (!act || act === 'nudge' || !state.rows.length) return;
    // A read-only tab must not journal: navigation stays, Enter and E do not.
    if (state.readOnly && (act === 'accept' || act === 'edit')) return;
    e.preventDefault();
    if (act === 'next' || act === 'prev') return step(act === 'next' ? 1 : -1);
    const row = state.rows.find((r) => r.id === state.selectedId);
    if (!row) return step(1);              // nothing selected: start the loop
    if (act === 'edit') return editNominal(row.id);
    acceptAndAdvance(row);
  });
  // The listeners get an id / nothing; updateLoopStatus's argument is a
  // suffix string, so they must not forward it.
  on('select', () => updateLoopStatus());
  on('change', () => updateLoopStatus());
  // Filter and search re-render the table directly, with no state event.
  document.getElementById('filter-pills')?.addEventListener('click', () => updateLoopStatus());
  document.getElementById('search-input')?.addEventListener('input', () => updateLoopStatus());
  document.getElementById('search-clear')?.addEventListener('click', () => updateLoopStatus());
}

// Keys that act on rows only while a drawing is open for review (leaving one
// keeps state.rows) and no overlay owns the keyboard: the help modal, the
// Ctrl+K palette, or the region-removal card.
function loopBlocked() {
  if (!reviewScreenActive() || isHelpOpen()) return true;
  const jump = document.getElementById('jump-backdrop');
  if (jump && !jump.hidden) return true;
  return !!document.querySelector('.region-card');
}

function step(dir) {
  const visible = new Set(navList(state.rows, isVisibleRow));
  if (!visible.size) return;
  const to = stepId(state.rows.map((r) => r.id), visible, state.selectedId, dir);
  if (to && to !== state.selectedId) selectAndCenter(to);
  else updateLoopStatus(dir > 0 ? ' · last' : ' · first');
}

function acceptAndAdvance(row) {
  const before = navList(state.rows, isVisibleRow);
  const plan = acceptPlan(row, state.filter);
  if (plan === 'confirm') apply(opConfirmSuggestions([row.id]));
  if (plan === 'review') apply(opBulkReview([row.id], true));
  const now = state.rows.find((r) => r.id === row.id);
  selectAndCenter(nextAfter(before, row.id) ?? (now && isVisibleRow(now) ? row.id : null));
}

function editNominal(id) {
  const td = document.querySelector(`td[data-id="${CSS.escape(id)}"][data-field="nominal"]`);
  if (!td) return;
  td.focus();
  const range = document.createRange();
  range.selectNodeContents(td);
  const sel = window.getSelection();
  sel.removeAllRanges();
  sel.addRange(range);
}

function updateLoopStatus(suffix) {
  const el = document.getElementById('loop-status');
  if (!el) return;
  const tail = typeof suffix === 'string' ? suffix : '';
  el.textContent = statusText(navList(state.rows, isVisibleRow), state.selectedId) + tail;
}
