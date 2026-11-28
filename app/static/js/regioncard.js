// The remove-region card (B2 design §4): what the region caught and why it
// goes. Unlike reasons.js's card, nothing is applied until a reason is picked,
// so it borrows that card's look and digit keys but not its session.
import { REGION_LABELS, classifyKey } from './reasons.js';
import { regionTitle } from './region.js';

// Returns close(). onClose(committed) runs exactly once.
export function openRegionCard(preview, anchorRect, onClose) {
  const el = document.createElement('div');
  el.className = 'reason-popover region-card';
  el.setAttribute('role', 'dialog');
  el.setAttribute('aria-label', 'Remove balloons in region');
  const title = document.createElement('div');
  title.className = 'reason-title';
  title.textContent = regionTitle(preview.summary);
  el.appendChild(title);

  const pick = (key) => close(preview.commit(key));
  REGION_LABELS.forEach(([key, label], i) => {
    const b = document.createElement('button');
    b.type = 'button';
    b.className = 'chip';
    b.textContent = `${i + 1} ${label}`;
    b.addEventListener('click', (e) => { e.stopPropagation(); pick(key); });
    el.appendChild(b);
  });
  const cancel = document.createElement('button');
  cancel.type = 'button';
  cancel.className = 'chip region-cancel';
  cancel.textContent = 'Esc Cancel';
  cancel.addEventListener('click', (e) => { e.stopPropagation(); close(false); });
  el.appendChild(cancel);

  Object.assign(el.style, { position: 'fixed',
    left: `${Math.max(8, anchorRect.left)}px`, top: `${anchorRect.bottom + 4}px` });
  document.body.appendChild(el);
  // Flip above the region when it would overflow the bottom; keep it inside
  // the right edge (same placement rule as reasons.js's card).
  const box = el.getBoundingClientRect();
  if (box.bottom > window.innerHeight - 8) {
    el.style.top = `${Math.max(8, anchorRect.top - box.height - 4)}px`;
  }
  if (box.right > window.innerWidth - 8) {
    el.style.left = `${Math.max(8, window.innerWidth - box.width - 8)}px`;
  }

  function onKey(e) {
    const c = classifyKey(e, REGION_LABELS.length);
    if (c === 'ignore') return;
    e.preventDefault(); e.stopImmediatePropagation();
    if (c === 'swallow-dismiss') close(false);
    else pick(REGION_LABELS[c.reason][0]);
  }
  // Any press outside the card is a way out, never a silent commit.
  // A press on the drawing that dismisses the card is only a dismissal: it
  // must not also select a marker or start a drag underneath.
  function onOutside(e) {
    if (el.contains(e.target)) return;
    close(false);
    if (e.target.closest?.('#plan-viewport')) { e.stopPropagation(); e.preventDefault(); }
  }
  const onNav = () => close(false);
  let closed = false;
  function close(committed = false) {
    if (closed) return;
    closed = true;
    preview.cancel();              // a no-op once committed
    document.removeEventListener('keydown', onKey, true);
    document.removeEventListener('mousedown', onOutside, true);
    window.removeEventListener('hashchange', onNav);
    window.removeEventListener('pagehide', onNav);
    el.remove();
    onClose(committed);
  }
  document.addEventListener('keydown', onKey, true);
  document.addEventListener('mousedown', onOutside, true);
  window.addEventListener('hashchange', onNav);
  window.addEventListener('pagehide', onNav);
  return () => close(false);
}
