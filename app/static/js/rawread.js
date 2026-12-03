// What the reader returned for a row, for the table's "Read" column. The
// columns drop parts of it by design (R -> Radius, MIN -> a tolerance 0, a
// "(2x)" count), so the reviewer can only see what was actually read here.
// Whitespace collapsed because a read can carry newlines.
export function rawRead(row) {
  return String(row?.raw_text ?? '').replace(/\s+/g, ' ').trim();
}

// The text a click on the Read column puts into the nominal cell, or null when
// that would change nothing (nothing was read, or it is already there) or the
// row is a suggestion, which is confirmed in the tray, not edited here.
export function takeover(row) {
  if (!row || row.suggested) return null;
  const raw = rawRead(row);
  return raw && raw !== String(row.nominal ?? '').trim() ? raw : null;
}
