"""`score --table-check`: price B3b (docs/plans/2026-12-07-b3b-table-drop-registration.md).

Table regions are a property of the PAGE, which no dump stores, so each scored
original is rendered at the dump's scale (refused on a scale or page-rect
mismatch, as second_read does) and `tables.table_regions` runs on the unmasked
page. The rule (`tables.table_drop`) is then applied to class_check's pinned
B3 control as stage 4, dropped rows go to the tray, and the copy is re-scored,
matching included, under B3a's keep rule. Counts only; never a value."""
import tempfile
from pathlib import Path
from typing import Dict, Sequence

from PIL import Image

from app.eval.class_check import (B3_BASE_FLAGS, B3_BASE_STAGES, _classify,
                                  _control, _identified, passes_b3)
from app.eval.drop_check import _stats
from app.eval.policy_check import _score_all
from app.eval.second_read import _PAGE_TOL, _SCALE_TOL
from app.pipeline.render import render_page
from app.pipeline.tables import in_table, table_drop, table_regions


def _regions(dump, pdf_path):
    """(regions, status) for one document's page."""
    scale = dump.result.render_scale or dump.scale
    with tempfile.TemporaryDirectory() as tmp:
        r = render_page(pdf_path, dpi=scale * 72.0, out_dir=Path(tmp))
        if abs(r.scale - scale) > _SCALE_TOL * scale:
            return [], "scale_mismatch"
        if any(abs(a - b) > _PAGE_TOL for a, b in zip(r.page_rect, dump.page_rect)):
            return [], "page_mismatch"
        with Image.open(r.png_path) as im:
            return table_regions(im.convert("RGB")), "ok"


def table_check(dumps, golds, doc_ids: Sequence[str], drawings: Dict[str, Path],
                weights, params) -> Dict:
    from app.pipeline.policy_rules import FLAG_RULES
    n = len(doc_ids)
    dumps = {i: _identified(dumps[i]) for i in doc_ids}
    control = _control(dumps, doc_ids, flags=B3_BASE_FLAGS, stages=B3_BASE_STAGES)
    c_scores = _score_all(control, golds, doc_ids, weights, params)
    out: Dict = {"n_docs": n, "base_flags": list(B3_BASE_FLAGS),
                 "base_stages": [list(s) for s in B3_BASE_STAGES],
                 "no_drawing": 0, "scale_mismatch": 0, "page_mismatch": 0,
                 "tables": 0, "docs_with_tables": 0, "fired_by_kind": {},
                 "exempt": {"material_core": 0, "gdt": 0}}
    arm, dropped = {}, {}
    for i in doc_ids:
        if i in drawings:
            regions, status = _regions(dumps[i], drawings[i])
            if status != "ok":
                out[status] += 1
        else:
            regions = []
            out["no_drawing"] += 1
        out["tables"] += len(regions)
        out["docs_with_tables"] += bool(regions)
        a = control[i].model_copy(deep=True)
        kept, gone = [], []
        for c in a.result.characteristics:
            if table_drop(c, regions):
                gone.append(c)
                out["fired_by_kind"][c.kind or "unset"] = \
                    out["fired_by_kind"].get(c.kind or "unset", 0) + 1
            else:
                if c.target_region is not None and in_table(c.target_region, regions):
                    # Inside a table but spared: say which exemption held.
                    key = "gdt" if c.kind == "gdt" else (
                        "material_core" if FLAG_RULES["material_core"](c) else None)
                    if key:
                        out["exempt"][key] += 1
                kept.append(c)
        a.result.characteristics = kept
        a.result.suggestions = [*a.result.suggestions, *gone]
        arm[i], dropped[i] = a, gone
    c_stats = _stats(c_scores, n)
    a_stats = _stats(_score_all(arm, golds, doc_ids, weights, params), n)
    out["control"], out["after"] = c_stats, a_stats
    out["dropped"] = _classify(("in_table",), dropped, c_scores, golds, doc_ids)
    out["passes"] = passes_b3(c_stats, a_stats, fired=out["dropped"]["fired"])
    return out
