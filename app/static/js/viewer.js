// Plan viewer: transform-based zoom/pan + marker overlay.
//
// Coordinates:
//   plan-space      = pixels in the source PNG (img.naturalWidth × naturalHeight)
//   viewport-space  = pixels inside #plan-viewport (after transform)
//
//   viewport.x = plan.x * zoom + tx
//   viewport.y = plan.y * zoom + ty
//
// Markers are positioned in viewport-space each frame (so they keep a constant
// size as the user zooms).  The image lives inside #plan-stage which IS
// transformed.

import {
  state, on, emit, clearSelection, showAnchorFor,
  apply, opAddRow, opDeleteRow, opMoveRow, opMoveTarget, opDeleteRegion, reasonIO,
  isVisibleRow,
} from './state.js';
import { navList, nextAfter, keyAction } from './reviewloop.js';
import { readRegion } from './api.js';
import { dragBox, settleBox, beyondDeadZone, grabsAnchor } from './anchor.js';
import { openReason, settleReasonPrompt } from './reasons.js';
import { toast, reviewKeysBlocked } from './ui.js';
import { scanEvent } from './scanlog.js';
import { leaderSegment, leadersToDraw } from './leader.js';
import { markerTitle } from './marker.js';
import { rowsInRegion, createRegionPreview, regionTitle } from './region.js';
import { openRegionCard } from './regioncard.js';

const ZOOM_MIN = 0.1;
const ZOOM_MAX = 8;
const ZOOM_STEP = 1.2;

let viewport, stage, markerLayer, rubber, img, empty;
let zoom = 1, tx = 0, ty = 0;
let panning = false, spaceDown = false, altDown = false, panStart = null;
let addMode = false, panMode = false, regionMode = false;
// The remove-region preview (B2): the caught ids, the card's close(), and the
// ids drawn red. Null/empty whenever no preview is open.
let regionPreview = null, closeRegionCard = null, doomed = new Set();
let drawing = null;        // { startView }
let bgClick = null;        // { x, y } mousedown on empty canvas, resolved on mouseup
// Leader lines: the export's thin blue line from balloon rim to value. Marker
// is 22 px across (components.css), so its rim is 11 px out; the margin keeps
// the line off the callout's glyphs as the export's 2.5 pt does.
const LEADER_RADIUS_PX = 11, LEADER_MARGIN_PX = 3;
const LEADERS_KEY = 'sindri.leaders';
let leadersAll = false;    // toolbar toggle: every balloon's line, not just the selected/hovered
const SCAN_SELECT_MS = 2500;   // how long a scan-added row stays selected
let dragging = null;       // { id, lastView, startClient, moved }
let anchorDrag = null;     // { id, handle, startClient, startPlan, origin, box, active }

export function initViewer() {
  viewport     = document.getElementById('plan-viewport');
  stage        = document.getElementById('plan-stage');
  markerLayer  = document.getElementById('marker-layer');
  rubber       = document.getElementById('rubber-band');
  empty        = document.getElementById('plan-empty');

  on('session', onSession);
  on('change', renderMarkers);
  // A marker mousedown selects without a 'change' (that only follows on
  // click or a moved drag), so the anchor box would otherwise lag a
  // selection until the next unrelated re-render.
  on('select', () => renderMarkers());
  on('hover', () => syncLeaders());
  // Another op (an undo, an edit in the table) or a new drawing makes the
  // caught set stale: drop the preview. The commit's own op is not "another
  // op" -- createRegionPreview leaves 'open' before it applies.
  const dropPreview = () => { if (regionPreview?.phase === 'open') closeRegionCard?.(); };
  on('op', dropPreview);
  on('session', dropPreview);

  bindZoomControls();
  bindLeaderToggle();
  bindMouse();
  bindKeys();
  bindResize();
}

function bindZoomControls() {
  document.getElementById('zoom-in') .addEventListener('click', () => zoomBy(ZOOM_STEP, viewportCenter()));
  document.getElementById('zoom-out').addEventListener('click', () => zoomBy(1 / ZOOM_STEP, viewportCenter()));
  document.getElementById('fit-width').addEventListener('click', fitWidth);
  document.getElementById('fit-page') .addEventListener('click', fitPage);
  document.getElementById('zoom-100') .addEventListener('click', () => setZoom(1, viewportCenter()));
  document.getElementById('pan-btn')  .addEventListener('click', togglePan);
  document.getElementById('add-btn')  .addEventListener('click', toggleAdd);
  document.getElementById('region-btn').addEventListener('click', toggleRegion);
}

function onSession() {
  // (re)attach image
  stage.innerHTML = '';
  if (!state.imageUrl) {
    empty.hidden = false;
    renderMarkers();
    return;
  }
  empty.hidden = true;
  img = document.createElement('img');
  img.draggable = false;
  img.src = state.imageUrl + '?t=' + Date.now();
  img.onload = () => {
    state.imageSize = { w: img.naturalWidth, h: img.naturalHeight };
    fitPage();
    emit('change');     // markers
  };
  stage.appendChild(img);
}

function bindResize() {
  const ro = new ResizeObserver(() => {
    // re-apply transform so we don't drift off-screen on resize
    applyTransform();
    renderMarkers();
  });
  ro.observe(viewport);
}

// ----- transform math --------------------------------------------------
function applyTransform(animate = false) {
  stage.classList.toggle('no-anim', !animate);
  stage.style.transform = `translate(${tx}px, ${ty}px) scale(${zoom})`;
  updateZoomReadout();
}
function updateZoomReadout() {
  const el = document.getElementById('zoom-readout');
  if (el) el.textContent = state.imageUrl ? `${Math.round(zoom * 100)}%` : '—';
}
function viewportCenter() {
  const r = viewport.getBoundingClientRect();
  return { x: r.width / 2, y: r.height / 2 };
}
function viewportPoint(clientX, clientY) {
  const r = viewport.getBoundingClientRect();
  return { x: clientX - r.left, y: clientY - r.top };
}
function planToView(px, py) {
  return { x: px * zoom + tx, y: py * zoom + ty };
}
function viewToPlan(vx, vy) {
  return { x: (vx - tx) / zoom, y: (vy - ty) / zoom };
}
function setZoom(newZoom, anchorVP) {
  newZoom = Math.max(ZOOM_MIN, Math.min(ZOOM_MAX, newZoom));
  const a = anchorVP || viewportCenter();
  const plan = viewToPlan(a.x, a.y);
  zoom = newZoom;
  tx = a.x - plan.x * zoom;
  ty = a.y - plan.y * zoom;
  applyTransform();
  renderMarkers();
}
function zoomBy(factor, anchorVP) { setZoom(zoom * factor, anchorVP); }

function fitWidth() {
  if (!img) return;
  const r = viewport.getBoundingClientRect();
  const z = r.width / img.naturalWidth;
  setZoom(z, { x: 0, y: 0 });
  tx = 0; ty = 0;
  applyTransform(true);
  renderMarkers();
}
function fitPage() {
  if (!img) return;
  const r = viewport.getBoundingClientRect();
  const z = Math.min(r.width / img.naturalWidth, r.height / img.naturalHeight) * 0.98;
  zoom = z;
  tx = (r.width  - img.naturalWidth  * z) / 2;
  ty = (r.height - img.naturalHeight * z) / 2;
  applyTransform(true);
  renderMarkers();
}

// Live update of the marker being dragged (committed to state on mouseup).
function placeDraggedMarker(v) {
  const m = markerLayer.querySelector(`.marker[data-id="${cssEsc(dragging.id)}"]`);
  if (m) {
    m.style.left = v.x + 'px';
    m.style.top  = v.y + 'px';
  }
  dragging.lastView = v;
  syncLeaders();
}

// ----- mouse + wheel --------------------------------------------------
function bindMouse() {
  viewport.addEventListener('wheel', (e) => {
    if (!img) return;
    e.preventDefault();
    const f = Math.pow(1.0015, -e.deltaY);
    zoomBy(f, viewportPoint(e.clientX, e.clientY));
    // A zoom re-renders every marker from state, and the one being dragged is
    // only in its new place in the DOM: without this it jumps back to where
    // it was stored until the button is released (H8). The pointer is where
    // the balloon belongs, and zoom is about the pointer, so lastView is
    // still the right point to commit on release.
    if (dragging && dragging.moved) placeDraggedMarker(viewportPoint(e.clientX, e.clientY));
  }, { passive: false });

  viewport.addEventListener('mousedown', (e) => {
    if (!img) return;
    // delete-x click; in region mode the badge is hidden and a click is a drag start
    if (!regionMode && e.target.closest('.marker .del')) return;
    const onMarker = e.target.closest('.marker');

    // PAN (space/alt + drag, persistent pan mode, or middle-button).
    // Alt-drag wins over add-mode / marker-drag so it works anywhere.
    if (((spaceDown || e.altKey || panMode) && e.button === 0) || e.button === 1) {
      e.preventDefault();
      panning = true;
      panStart = { x: e.clientX, y: e.clientY, tx, ty };
      viewport.classList.add('panning');
      return;
    }

    // ANCHOR drag: body or corner of the selected row's anchor box. After
    // pan, so alt/space-pan still starts on top of it, but BEFORE the add
    // rubber band: with Add armed a press on a handle must resize the box, not
    // draw a second one (grabsAnchor). A marker on top still drags itself.
    // Read-only (another tab holds the writer): apply() would drop the edit,
    // so a drag would only show a box that snaps back.
    const handleEl = !onMarker && e.target.closest('.anchor-box, .anchor-handle');
    const anchorRow = state.rows.find((x) => x.id === state.selectedId);
    if (grabsAnchor({ handle: handleEl && handleEl.dataset.handle, row: anchorRow,
                      shown: showAnchorFor(state.selectedId), readOnly: state.readOnly,
                      button: e.button, onMarker: !!onMarker })) {
      const v = viewportPoint(e.clientX, e.clientY);
      anchorDrag = { id: anchorRow.id, handle: handleEl.dataset.handle,
                     startClient: { x: e.clientX, y: e.clientY },
                     startPlan: viewToPlan(v.x, v.y), active: false,
                     origin: [...anchorRow.target_region], box: [...anchorRow.target_region] };
      e.preventDefault();
      e.stopPropagation();
      return;
    }

    // ADD: rubber-band on background
    if (addMode && !onMarker && e.button === 0) {
      const v = viewportPoint(e.clientX, e.clientY);
      drawing = { startView: v };
      rubber.style.display = 'block';
      Object.assign(rubber.style, { left: v.x + 'px', top: v.y + 'px', width: '0px', height: '0px' });
      return;
    }

    // REMOVE REGION (B2): the add rubber band, read as a region. Also on top
    // of a marker: a region is usually drawn over a crowd of them.
    if (regionMode && !regionPreview && e.button === 0 && !state.readOnly) {
      const v = viewportPoint(e.clientX, e.clientY);
      drawing = { startView: v, region: true };
      rubber.classList.add('region');
      rubber.style.display = 'block';
      Object.assign(rubber.style, { left: v.x + 'px', top: v.y + 'px', width: '0px', height: '0px' });
      e.preventDefault();
      return;
    }

    // MARKER drag
    if (onMarker && e.button === 0) {
      const id = onMarker.dataset.id;
      const v = viewportPoint(e.clientX, e.clientY);
      dragging = { id, lastView: v, moved: false,
                   startClient: { x: e.clientX, y: e.clientY } };
      state.selectedId = id;
      state.anchorId = id;      // a balloon click is what asks for the handles
      onMarker.classList.add('selected');
      emit('select', id);
      e.preventDefault();
      return;
    }

    // EMPTY CANVAS: a click that does not become a drag ends the selection
    // (mouseup decides, so a pan or a stray tremble keeps it).
    if (!onMarker && !handleEl && e.button === 0) {
      bgClick = { x: e.clientX, y: e.clientY };
    }
  });

  window.addEventListener('mousemove', (e) => {
    if (panning) {
      tx = panStart.tx + (e.clientX - panStart.x);
      ty = panStart.ty + (e.clientY - panStart.y);
      applyTransform();
      renderMarkers();
      return;
    }
    if (drawing) {
      const v = viewportPoint(e.clientX, e.clientY);
      const x = Math.min(drawing.startView.x, v.x);
      const y = Math.min(drawing.startView.y, v.y);
      Object.assign(rubber.style, {
        left:   x + 'px',
        top:    y + 'px',
        width:  Math.abs(v.x - drawing.startView.x) + 'px',
        height: Math.abs(v.y - drawing.startView.y) + 'px',
      });
      return;
    }
    if (anchorDrag) {
      // The mouseup was lost (released outside the window, a context menu):
      // drop the drag and snap back rather than follow a button not held.
      if (!(e.buttons & 1)) { anchorDrag = null; syncAnchorBox(); return; }
      // Nothing moves until the pointer leaves the dead zone, so a click on
      // the anchor never journals a move (see DRAG_DEAD_ZONE_PX).
      if (!anchorDrag.active) {
        if (!beyondDeadZone(anchorDrag.startClient, { x: e.clientX, y: e.clientY })) return;
        anchorDrag.active = true;
      }
      // Always from the box at mousedown, so the clamp in dragBox is never
      // compounded across moves and dragging back restores the original.
      const v = viewportPoint(e.clientX, e.clientY);
      const p = viewToPlan(v.x, v.y);
      anchorDrag.box = dragBox(anchorDrag.origin, anchorDrag.handle,
                               p.x - anchorDrag.startPlan.x, p.y - anchorDrag.startPlan.y);
      syncAnchorBox();
      return;
    }
    if (dragging) {
      // Same lost-mouseup guard as the anchor: put the balloon back.
      if (!(e.buttons & 1)) { dragging = null; renderMarkers(); return; }
      // Same dead zone too: the campaign counts "balloon moved", and a
      // trembling click on a balloon must not journal a move_row.
      if (!dragging.moved
          && !beyondDeadZone(dragging.startClient, { x: e.clientX, y: e.clientY })) return;
      dragging.moved = true;
      placeDraggedMarker(viewportPoint(e.clientX, e.clientY));
    }
  });

  window.addEventListener('mouseup', async (e) => {
    if (bgClick) {
      const start = bgClick;
      bgClick = null;
      if (!beyondDeadZone(start, { x: e.clientX, y: e.clientY })) clearSelection();
    }
    if (panning) {
      panning = false;
      viewport.classList.remove('panning');
    }
    if (drawing) {
      const { startView: start, region } = drawing;
      const v = viewportPoint(e.clientX, e.clientY);
      const p0 = viewToPlan(Math.min(start.x, v.x), Math.min(start.y, v.y));
      const p1 = viewToPlan(Math.max(start.x, v.x), Math.max(start.y, v.y));
      rubber.style.display = 'none';
      rubber.classList.remove('region');
      drawing = null;
      const big = (p1.x - p0.x) >= 4 && (p1.y - p0.y) >= 4;
      if (big && region) openRegionPreview([p0.x, p0.y, p1.x, p1.y]);
      else if (big) await runReadRegion([p0.x, p0.y, p1.x, p1.y]);
    }
    if (anchorDrag) {
      const { id, box, origin, active } = anchorDrag;
      anchorDrag = null;
      // One move_target per drag, and none for a click: only a drag that
      // left the dead zone AND changed the box is a correction worth
      // journalling (the grading reads every move_target as one).
      const moved = active && box.some((v, i) => v !== origin[i]);
      const settled = moved ? settleBox(box) : null;
      // At high zoom a drag past the dead zone can round back onto the
      // original box; that is still no correction.
      const changed = settled && settled.some((v, i) => v !== origin[i]);
      if (changed && state.rows.some((r) => r.id === id)) {
        apply(opMoveTarget(id, settled));
      }
      // Regardless: a refused or read-only apply emits no 'change', and the
      // box must not stay where the drag left it.
      syncAnchorBox();
    }
    if (dragging) {
      if (dragging.moved) {
        const planXY = viewToPlan(dragging.lastView.x, dragging.lastView.y);
        apply(opMoveRow(dragging.id, [planXY.x, planXY.y]));
      }
      dragging = null;
    }
  });

  // hover linkage
  markerLayer.addEventListener('mouseover', (e) => {
    const m = e.target.closest('.marker');
    if (!m) return;
    state.hoverId = m.dataset.id;
    emit('hover', state.hoverId);
  });
  markerLayer.addEventListener('mouseout', (e) => {
    const m = e.target.closest('.marker');
    if (!m) return;
    state.hoverId = null;
    emit('hover', null);
  });

  // delete-x click
  markerLayer.addEventListener('click', (e) => {
    const del = regionMode ? null : e.target.closest('.del');
    if (del) {
      const m = del.closest('.marker');
      const id = m?.dataset.id;
      // Applied at once; the card stays for a late pick (reasons.js).
      // Read-only: apply refuses the delete, so the selection must not move.
      if (id && !state.readOnly) {
        // Same landing as the Delete key (review loop).
        const before = navList(state.rows, isVisibleRow);
        openReason('delete', (reason) => opDeleteRow(id, reason), del, reasonIO).commit();
        selectAndCenter(nextAfter(before, id));
      }
      e.stopPropagation();
      return;
    }
    const m = e.target.closest('.marker');
    if (m) {
      state.selectedId = m.dataset.id;
      state.anchorId = m.dataset.id;
      emit('select', state.selectedId);
      emit('change');
    }
  });
}

function bindKeys() {
  window.addEventListener('keydown', (e) => {
    if (typeof e.key !== 'string') return;
    // Not on a hidden drawing, not behind an overlay: Delete/nudge/mode keys
    // would edit it unseen. Escape closes overlays itself, not through here.
    if (reviewKeysBlocked()) return;
    if (isEditingText(e.target)) return;
    if (e.key === ' ' && !spaceDown) {
      spaceDown = true; viewport.classList.add('space-down');
      e.preventDefault();
    }
    if (e.key === 'Alt' && !altDown) {
      altDown = true; viewport.classList.add('alt-down');
    }
    if (e.key === '+' || e.key === '=') { zoomBy(ZOOM_STEP, viewportCenter()); e.preventDefault(); }
    if (e.key === '-' || e.key === '_') { zoomBy(1 / ZOOM_STEP, viewportCenter()); e.preventDefault(); }
    if (e.key === '0') { setZoom(1, viewportCenter()); }
    if (e.key.toLowerCase() === 'w') { fitWidth(); }
    if (e.key.toLowerCase() === 'f') { fitPage(); }
    if (e.key.toLowerCase() === 'a') { toggleAdd(); }
    if (e.key.toLowerCase() === 'h') { togglePan(); }
    // Plain x only: Ctrl/Cmd+X is cut, not a mode.
    if (e.key.toLowerCase() === 'x' && !e.ctrlKey && !e.metaKey && !e.altKey) { toggleRegion(); }
    if (e.key === 'Escape' && regionMode && !regionPreview) { setMode(null); }
    if (e.key === 'Escape' && state.selectedId) { clearSelection(); }
    if (e.key === 'Delete' || e.key === 'Backspace') {
      // A read-only tab journals nothing: no card, no selection move.
      if (state.readOnly) return;
      if (state.selectedId) {
        // Captured now: the selection can move while the prompt is open.
        const id = state.selectedId;
        // The list BEFORE the delete decides where to land (review loop).
        const before = navList(state.rows, isVisibleRow);
        // Anchored on the balloon being deleted, so the prompt sits next to
        // what it asks about rather than in a corner of the window.
        const marker = markerLayer.querySelector(`.marker[data-id="${cssEsc(id)}"]`);
        openReason('delete', (reason) => opDeleteRow(id, reason), marker, reasonIO).commit();
        // The delete is journaled at commit; a digit then labels it through
        // the open card (selection is not an op, so the card stays open).
        selectAndCenter(nextAfter(before, id));
        e.preventDefault();
      }
    }
    // nudge selected: Alt+arrows (Shift = x10). Plain arrows step through the
    // values now (review loop, shortcuts.js).
    if (keyAction(e) === 'nudge') {
      // Always swallowed: Alt+←/→ is browser Back/Forward, and with nothing
      // selected it would leave the drawing.
      e.preventDefault();
      if (!state.selectedId) return;
      const step = (e.shiftKey ? 10 : 1) / zoom;     // step in plan pixels
      const row = state.rows.find((r) => r.id === state.selectedId);
      if (!row || !row.balloon_xy) return;
      const [x, y] = row.balloon_xy;
      const nx = x + (e.key === 'ArrowLeft' ? -step : e.key === 'ArrowRight' ? step : 0);
      const ny = y + (e.key === 'ArrowUp'   ? -step : e.key === 'ArrowDown'  ? step : 0);
      apply(opMoveRow(state.selectedId, [nx, ny]));
    }
  });
  window.addEventListener('keyup', (e) => {
    if (e.key === ' ')   { spaceDown = false; viewport.classList.remove('space-down'); }
    if (e.key === 'Alt') { altDown   = false; viewport.classList.remove('alt-down'); }
  });
  // Alt+Tab etc. steal focus before keyup fires — reset on blur so the
  // grab cursor doesn't get stuck.
  window.addEventListener('blur', () => {
    spaceDown = false; altDown = false;
    viewport.classList.remove('space-down', 'alt-down');
    // A drag in progress loses its mouseup to the other window: abandon it
    // unjournalled and snap the box / balloon back.
    if (anchorDrag) { anchorDrag = null; syncAnchorBox(); }
    if (dragging)   { dragging = null; renderMarkers(); }
  });
}
function isEditingText(el) {
  if (!el) return false;
  if (el.isContentEditable) return true;
  const t = el.tagName;
  return t === 'INPUT' || t === 'TEXTAREA' || t === 'SELECT';
}

// Add, Pan and Remove-region are one exclusive mode (B2): with two at once a
// drag would mean two things.
function setMode(mode) {
  // A or H with a card open is a way out of it. onClose nulls regionPreview
  // BEFORE its own setMode(null), so that inner call sees no preview and does
  // not close again; this outer call then carries on to the requested mode.
  if (regionPreview && mode !== 'region') closeRegionCard?.();
  addMode = mode === 'add';
  panMode = mode === 'pan';
  regionMode = mode === 'region';
  document.getElementById('add-btn').classList.toggle('active', addMode);
  document.getElementById('pan-btn').classList.toggle('active', panMode);
  document.getElementById('region-btn').classList.toggle('active', regionMode);
  viewport.classList.toggle('adding', addMode);
  viewport.classList.toggle('panmode', panMode);
  viewport.classList.toggle('removing', regionMode);
}
function toggleAdd() { setMode(addMode ? null : 'add'); }
function togglePan() { setMode(panMode ? null : 'pan'); }
function toggleRegion() {
  // Read-only: apply() would refuse the delete, so the mode would only
  // preview a removal that can never happen.
  if (state.readOnly) return;
  // With a card open this press is a cancel, not a toggle: onClose leaves the
  // mode off and flipping it again would turn it back on.
  if (regionPreview) { closeRegionCard?.(); return; }
  // A card left open by an earlier edit/delete would steal the digit keys.
  if (!regionMode) settleReasonPrompt();
  setMode(regionMode ? null : 'region');
}

// Navigating away, sealing, or losing the writer must not leave a card that a
// stray digit on another screen could commit against the hidden drawing.
export function cancelRegionPreview() {
  closeRegionCard?.();
  if (regionMode) setMode(null);
}

async function runReadRegion(planBox) {
  const t0 = performance.now();
  // Every attempt is logged BEFORE its add (so the event's row id is in the
  // journal ahead of the row), including a failed request: the hit rate is
  // only honest if the misses are in it (journal.py LOG_ONLY_TYPES). A
  // read-only tab (another tab holds the writer) records nothing, as apply().
  const log = (extra) => {
    if (state.readOnly) return;
    emit('op', { kind: 'log', event: scanEvent({ box: planBox, ms: performance.now() - t0, ...extra }) });
  };
  let row;
  let rotation;
  try {
    row = await readRegion(state.sessionId, planBox);
    // Not a row field: it only feeds the scan_read log, and must not reach
    // the journaled add.
    rotation = row.scan_rotation;
    delete row.scan_rotation;
  } catch (err) {
    log({ failed: true });
    toast({ kind: 'error', title: 'Could not read region', msg: String(err.message || err) });
    return;
  }
  row.reviewed = false;
  log({ row, rotation });
  apply(opAddRow(row));
  // Selected so the reviewer sees what the scan made, then let go: a row
  // that stayed selected kept its box and handles on screen indefinitely.
  setTimeout(() => { if (state.selectedId === row.id && !state.anchorId) clearSelection(); },
             SCAN_SELECT_MS);
  toast({ kind: 'ok', title: `Added Pos ${row.pos}`, msg: row.char_type || row.raw_text || 'manual region' });
}

// ----- marker rendering ----------------------------------------------
function cssEsc(id) {
  return (window.CSS && CSS.escape) ? CSS.escape(id) : String(id).replace(/"/g, '\\"');
}

// ----- remove region (B2 design §4) -----------------------------------
function openRegionPreview(planBox) {
  // A reason card from an earlier edit/delete would register its key handler
  // first and take the digits meant for this one.
  settleReasonPrompt();
  // The region mousedown preventDefaults, so a table cell focused earlier keeps focus and classifyKey would read the digit as typing into it.
  if (isEditingText(document.activeElement)) document.activeElement.blur();
  const caught = rowsInRegion(state.rows, planBox);
  if (!caught.length) {
    // Nothing journaled; the mode stays on so the reviewer can redraw.
    toast({ kind: 'info', title: 'No balloons in this region' });
    return;
  }
  regionPreview = createRegionPreview(planBox, caught,
    { rows: () => state.rows, apply, makeOp: opDeleteRegion, readOnly: () => state.readOnly });
  doomed = new Set(regionPreview.ids);
  renderMarkers();
  // The card is placed once; the box follows a zoom or pan, the card does not.
  const rect = markerLayer.querySelector('.region-box').getBoundingClientRect();
  const summary = regionPreview.summary;
  closeRegionCard = openRegionCard(regionPreview, rect, (committed) => {
    regionPreview = null;
    closeRegionCard = null;
    doomed = new Set();
    setMode(null);                 // one-shot: it is destructive
    renderMarkers();
    if (committed) {
      toast({ kind: 'ok', title: regionTitle(summary).replace(/^Remove/, 'Removed'),
              msg: 'Ctrl+Z restores them' });
    }
  });
}

// The region stays drawn while its card is open, in plan coordinates so a
// zoom or pan keeps it on the drawing.
function syncRegionBox() {
  let el = markerLayer.querySelector('.region-box');
  if (!regionPreview) { el?.remove(); return; }
  if (!el) {
    el = document.createElement('div');
    el.className = 'region-box';
    markerLayer.appendChild(el);
  }
  const [x0, y0, x1, y1] = regionPreview.box;
  const a = planToView(x0, y0), b = planToView(x1, y1);
  Object.assign(el.style, { left: a.x + 'px', top: a.y + 'px',
                            width: (b.x - a.x) + 'px', height: (b.y - a.y) + 'px' });
}

function renderMarkers() {
  if (!img) { markerLayer.innerHTML = ''; return; }
  const existing = new Map();
  markerLayer.querySelectorAll('.marker').forEach((m) => existing.set(m.dataset.id, m));

  const seen = new Set();
  for (const r of state.rows) {
    if (!r.balloon_xy) continue;
    seen.add(r.id);
    const v = planToView(r.balloon_xy[0], r.balloon_xy[1]);
    let m = existing.get(r.id);
    if (!m) {
      m = document.createElement('div');
      m.className = 'marker';
      m.dataset.id = r.id;
      const del = document.createElement('div');
      del.className = 'del'; del.textContent = '×';
      m.appendChild(del);
      const label = document.createElement('span');
      label.className = 'label';
      m.appendChild(label);
      markerLayer.appendChild(m);
    }
    m.style.left = v.x + 'px';
    m.style.top  = v.y + 'px';
    const label = m.querySelector('.label');
    const text = r.suggested ? '?' : String(r.pos);
    if (label && label.textContent !== text) label.textContent = text;
    m.classList.toggle('suggested',    !!r.suggested);
    m.classList.toggle('review',       !r.suggested && r.needs_review && !r.reviewed);
    m.classList.toggle('has-noteref',  !!r.note_ref_pos);
    m.classList.toggle('selected',     r.id === state.selectedId);
    m.classList.toggle('linked',       r.id === state.hoverId && r.id !== state.selectedId);
    m.classList.toggle('region-doomed', doomed.has(r.id));
    m.title = markerTitle(r);
    // The region a suggestion would number, outlined so the reviewer sees
    // WHAT is suggested, not just a floating "?".
    syncSuggestBox(r);
  }
  // remove markers that no longer exist
  for (const [id, el] of existing) {
    if (!seen.has(id)) el.remove();
  }
  markerLayer.querySelectorAll('.suggest-box').forEach((b) => {
    const r = state.rows.find((x) => x.id === b.dataset.id);
    if (!r || !r.suggested) b.remove();
  });
  syncAnchorBox();
  syncRegionBox();
  syncLeaders();
}

// ----- leader lines ---------------------------------------------------
function bindLeaderToggle() {
  try { leadersAll = localStorage.getItem(LEADERS_KEY) === '1'; } catch { /* private window */ }
  const btn = document.getElementById('leaders-btn');
  if (!btn) return;
  const paint = () => btn.classList.toggle('active', leadersAll);
  paint();
  btn.addEventListener('click', () => {
    leadersAll = !leadersAll;
    try { localStorage.setItem(LEADERS_KEY, leadersAll ? '1' : '0'); } catch { /* per-viewer nicety only */ }
    paint();
    syncLeaders();
  });
}

function leaderLayer() {
  let svg = markerLayer.querySelector('svg.leaders');
  if (!svg) {
    svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    svg.setAttribute('class', 'leaders');
    markerLayer.prepend(svg);     // under every marker and the anchor box
  }
  return svg;
}

function syncLeaders() {
  if (!markerLayer || !img) return;
  const svg = leaderLayer();
  const rows = leadersToDraw(state.rows, { selectedId: state.selectedId,
                                           hoverId: state.hoverId, all: leadersAll });
  svg.replaceChildren();
  for (const r of rows) {
    // A balloon mid-drag follows the pointer; its row only updates on mouseup.
    const b = dragging && dragging.id === r.id ? dragging.lastView
      : planToView(r.balloon_xy[0], r.balloon_xy[1]);
    const a = planToView(r.target_region[0], r.target_region[1]);
    const c = planToView(r.target_region[2], r.target_region[3]);
    const seg = leaderSegment(b, [a.x, a.y, c.x, c.y], LEADER_RADIUS_PX, LEADER_MARGIN_PX);
    if (!seg) continue;
    const line = document.createElementNS('http://www.w3.org/2000/svg', 'line');
    line.setAttribute('x1', seg.x1); line.setAttribute('y1', seg.y1);
    line.setAttribute('x2', seg.x2); line.setAttribute('y2', seg.y2);
    svg.appendChild(line);
  }
}

function syncSuggestBox(r) {
  let box = markerLayer.querySelector(`.suggest-box[data-id="${cssEsc(r.id)}"]`);
  if (!r.suggested || !r.target_region) { if (box) box.remove(); return; }
  if (!box) {
    box = document.createElement('div');
    box.className = 'suggest-box';
    box.dataset.id = r.id;
    markerLayer.prepend(box);
  }
  const a = planToView(r.target_region[0], r.target_region[1]);
  const b = planToView(r.target_region[2], r.target_region[3]);
  box.style.left = a.x + 'px';
  box.style.top = a.y + 'px';
  box.style.width = (b.x - a.x) + 'px';
  box.style.height = (b.y - a.y) + 'px';
}

// The selected balloon's anchor -- the feature it points at -- drawn with a
// body and four corner handles (campaign design §3). Separate from the
// bubble: dragging the marker moves the bubble (move_row), dragging this
// moves the anchor (move_target). Not for a suggestion, which already has
// its dashed suggest-box and is confirmed, not re-anchored, in the tray.
function syncAnchorBox() {
  let box = markerLayer.querySelector('.anchor-box');
  const r = showAnchorFor(state.selectedId)
    ? state.rows.find((x) => x.id === state.selectedId) : null;
  if (!r || !r.target_region || r.suggested) {
    if (box) box.remove();
    // The row went away mid-drag (undo, a delete): drop the drag rather
    // than journal a move for a row the reviewer can no longer see.
    if (anchorDrag && (!r || anchorDrag.id !== r.id)) anchorDrag = null;
    return;
  }
  if (!box) {
    box = document.createElement('div');
    box.className = 'anchor-box';
    box.dataset.handle = 'body';
    for (const h of ['nw', 'ne', 'sw', 'se']) {
      const k = document.createElement('div');
      k.className = `anchor-handle ${h}`;
      k.dataset.handle = h;
      box.appendChild(k);
    }
    // Prepended so every marker paints above it: a bubble sitting inside its
    // own anchor stays grabbable as the bubble.
    markerLayer.prepend(box);
  }
  const reg = anchorDrag && anchorDrag.id === r.id ? anchorDrag.box : r.target_region;
  const a = planToView(reg[0], reg[1]);
  const b = planToView(reg[2], reg[3]);
  Object.assign(box.style, { left: a.x + 'px', top: a.y + 'px',
    width: (b.x - a.x) + 'px', height: (b.y - a.y) + 'px' });
}

// ----- exported helpers used by table.js ------------------------------
export function flashAndCenter(id) {
  const row = state.rows.find((r) => r.id === id);
  if (!row || !row.balloon_xy) return;
  const r = viewport.getBoundingClientRect();
  // place this plan-point at viewport center
  const cx = r.width / 2, cy = r.height / 2;
  tx = cx - row.balloon_xy[0] * zoom;
  ty = cy - row.balloon_xy[1] * zoom;
  applyTransform(true);
  renderMarkers();
  const m = markerLayer.querySelector(`.marker[data-id="${cssEsc(id)}"]`);
  if (m) {
    m.classList.remove('flash');
    void m.offsetWidth;                  // restart animation
    m.classList.add('flash');
  }
}

// Select a value the way a balloon click does, scroll its table row into view
// and centre the drawing on it (review loop). null clears the selection.
export function selectAndCenter(id) {
  if (!id) { clearSelection(); return; }
  state.selectedId = id;
  state.anchorId = id;
  emit('select', id);
  emit('change');
  const tr = document.querySelector(`tr[data-id="${cssEsc(id)}"]`);
  tr?.scrollIntoView({ block: 'nearest' });
  flashAndCenter(id);
}
