"""fate_overlay.py (docs/plans/2026-12-13-missed-values-diagnosis-design.md §2,
step A): on each drawing's clean page at the dump's scale, draw where every
stored row ended up -- delivered, in the tray, under a mask, in a table -- so
the operator can say for each missed value which stage lost it. Synthetic
drawings and dumps only, built as tests/test_plain_rect.py builds them."""
import fitz
import pytest
from PIL import Image

from app.eval.anon import Anonymizer
from app.eval.models import PredictionDump, RunConfig
from app.models import Characteristic, ExtractionResult, MarkBlock, NoteBlock
from app.pipeline.extract import SUGGESTION_REASON
from app.pipeline.policy_rules import DROP_REASONS
from app.pipeline.tables import TABLE_REASON

SCALE = 300 / 72.0
DOC = "IPB_99-0001"


def _px(x0, y0, x1, y1):
    """PDF points -> render pixels at SCALE."""
    return (x0 * SCALE, y0 * SCALE, x1 * SCALE, y1 * SCALE)


def _pdf(path):
    doc = fitz.open()
    page = doc.new_page(width=300, height=200)
    page.insert_text((150, 120), "8.6", fontsize=10)
    doc.save(path)
    doc.close()


def _result(full=True):
    row = Characteristic(pos=1, kind="dimension", raw_text="8.6",
                         target_region=_px(40, 40, 80, 55))
    in_table = Characteristic(pos=0, suggested=True, kind="dimension",
                              raw_text="3", target_region=_px(40, 120, 70, 135),
                              review_reasons=[TABLE_REASON])
    low_conf = Characteristic(pos=0, suggested=True, kind="dimension",
                              raw_text="5", target_region=_px(120, 40, 150, 55),
                              review_reasons=["no tolerance read", SUGGESTION_REASON])
    count = Characteristic(pos=0, suggested=True, kind="dimension", raw_text="4x",
                           target_region=_px(120, 80, 150, 95),
                           review_reasons=[DROP_REASONS["count_multiplier"]])
    res = ExtractionResult(characteristics=[row],
                           suggestions=[in_table, low_conf, count],
                           render_scale=SCALE)
    if full:
        res.title_box = _px(200, 150, 300, 200)
        res.notes = NoteBlock(region=_px(200, 0, 300, 30))
        res.marks = MarkBlock(region=_px(0, 170, 30, 200))
        res.table_regions = [_px(30, 110, 100, 145)]
        res.views = [_px(10, 10, 180, 100)]
        res.view_outlines = [[[10 * SCALE, 10 * SCALE], [180 * SCALE, 10 * SCALE],
                              [180 * SCALE, 100 * SCALE], [10 * SCALE, 100 * SCALE]]]
        res.detect_stats = {"tiles": 6, "ok": 3, "salvaged": 2, "failed": 0,
                            "empty": 1, "unknown": 0, "error": 0, "capped": 1}
    return res


def _dump(full=True):
    return PredictionDump(doc_id=DOC, config=RunConfig(model_id="s", dpi=300),
                          scale=SCALE, page_rect=(0.0, 0.0, 300.0, 200.0),
                          result=_result(full))


def _write(tmp_path, full=True):
    import fate_overlay
    root = tmp_path / "root"
    run = root / "runs" / "run-a"
    run.mkdir(parents=True)
    pdfs = tmp_path / "drawings"
    pdfs.mkdir()
    _pdf(pdfs / (DOC + ".pdf"))
    (run / f"{DOC}{fate_overlay._PRED}").write_text(_dump(full).model_dump_json())
    return root, pdfs


def _rgb(im, xy_pt):
    return im.getpixel((round(xy_pt[0] * SCALE), round(xy_pt[1] * SCALE)))[:3]


def test_each_stored_layer_is_drawn_in_its_own_colour(tmp_path):
    import fate_overlay
    root, pdfs = _write(tmp_path)
    png = tmp_path / "o.png"
    line = fate_overlay.overlay_one(
        root / "runs" / "run-a" / f"{DOC}{fate_overlay._PRED}",
        pdfs / (DOC + ".pdf"), png, label="h")
    im = Image.open(png).convert("RGB")
    # Box outlines sit ON the box edge; sample the left edge at mid height.
    assert _rgb(im, (40, 47.5)) == fate_overlay.BLUE            # confirmed row
    assert _rgb(im, (120, 47.5)) == fate_overlay.VIOLET         # tray row
    assert _rgb(im, (30, 127.5)) == fate_overlay.ORANGE         # table region
    # Masks are grey and see-through: tinted, not painted over.
    r, g, b = _rgb(im, (250, 190))                               # title box
    assert r == g == b and 100 < r < 255
    r, g, b = _rgb(im, (250, 15))                                # notes region
    assert r == g == b and 100 < r < 255
    assert _rgb(im, (95, 10)) == fate_overlay.GREEN             # view outline
    assert "missing=tile_grid" in line


def test_the_counts_line_says_what_the_drawing_holds(tmp_path):
    import fate_overlay
    root, pdfs = _write(tmp_path)
    line = fate_overlay.overlay_one(
        root / "runs" / "run-a" / f"{DOC}{fate_overlay._PRED}",
        pdfs / (DOC + ".pdf"), tmp_path / "o.png", label="h")
    assert line.startswith("fate h: ")
    assert "rows=1 suggestions=3" in line
    # Short reason names, one count each, sorted.
    assert "by_reason=count_multiplier:1,stage2:1,table:1" in line
    assert "title_box_frac=0.083" in line          # 100x50 pt of 300x200 pt
    assert "tables=1" in line
    assert "tiles=6 tiles_capped=1 tiles_salvaged=2" in line


def test_layers_a_dump_does_not_store_are_reported_never_drawn_as_empty(tmp_path):
    """An old dump has no title box, tables, outlines or tile counts. "n/a"
    is not "none found": a zero here would read as "nothing was masked"."""
    import fate_overlay
    root, pdfs = _write(tmp_path, full=False)
    line = fate_overlay.overlay_one(
        root / "runs" / "run-a" / f"{DOC}{fate_overlay._PRED}",
        pdfs / (DOC + ".pdf"), tmp_path / "o.png", label="h")
    assert "title_box_frac=n/a" in line
    assert "tables=n/a" in line
    assert "tiles=n/a" in line
    missing = line.split("missing=")[1].split()[0].split(",")
    assert set(missing) == {"title_box", "table_regions", "view_outlines",
                            "detect_stats", "tile_grid"}


def test_main_prints_only_the_salted_hash(tmp_path, monkeypatch, capsys):
    """The counts line is what the operator pastes to the agent: the doc id
    (a client part number) must never be in it, only the salted hash."""
    import fate_overlay
    monkeypatch.delenv("CLAUDECODE", raising=False)
    root, pdfs = _write(tmp_path)
    out = tmp_path / "out"
    assert fate_overlay.main(["--root", str(root), "--pdfs", str(pdfs),
                              "--run", "run-a", "--ids", DOC,
                              "--out", str(out)]) == 0
    text = capsys.readouterr()
    assert DOC not in text.out and DOC not in text.err
    assert f"fate {Anonymizer()(DOC)}" in text.out
    assert len(list(out.glob("*.png"))) == 1


def test_main_resolves_hashes_like_export_share(tmp_path, monkeypatch, capsys):
    import fate_overlay
    monkeypatch.delenv("CLAUDECODE", raising=False)
    root, pdfs = _write(tmp_path)
    out = tmp_path / "out"
    h = Anonymizer()(DOC)
    assert fate_overlay.main(["--root", str(root), "--pdfs", str(pdfs),
                              "--run", "run-a", "--hashes", h,
                              "--out", str(out)]) == 0
    assert f"fate {h}" in capsys.readouterr().out
    assert fate_overlay.main(["--root", str(root), "--pdfs", str(pdfs),
                              "--run", "run-a", "--hashes", "00000000",
                              "--out", str(out)]) == 1


def test_out_inside_the_root_a_git_tree_or_a_protected_root_is_refused(
        tmp_path, monkeypatch):
    """The images are client pixels: never where a commit or the guarded
    root could take them."""
    import fate_overlay
    monkeypatch.delenv("CLAUDECODE", raising=False)
    root, pdfs = _write(tmp_path)
    args = ["--root", str(root), "--pdfs", str(pdfs), "--run", "run-a",
            "--ids", DOC, "--out"]
    assert fate_overlay.main([*args, str(root / "fate")]) == 2
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    (repo / ".git" / "HEAD").write_text("ref: refs/heads/main\n")
    assert fate_overlay.main([*args, str(repo / "fate")]) == 2
    other = tmp_path / "other-root"
    other.mkdir()
    roots = tmp_path / "roots"
    roots.write_text(f"{other}\n")
    monkeypatch.setenv("SINDRI_PROTECTED_PATHS", str(roots))
    assert fate_overlay.main([*args, str(other / "fate")]) == 2
    assert not (root / "fate").exists() and not (other / "fate").exists()


def test_an_agent_session_is_refused_before_anything_is_read(monkeypatch):
    import fate_overlay
    monkeypatch.setenv("CLAUDECODE", "1")
    assert fate_overlay.main(["--out", "/nowhere", "--run", "x",
                              "--ids", DOC]) == 2


def test_nothing_to_draw_is_an_error(tmp_path, monkeypatch):
    import fate_overlay
    monkeypatch.delenv("CLAUDECODE", raising=False)
    with pytest.raises(SystemExit):
        fate_overlay.main(["--out", str(tmp_path / "o"), "--ids", DOC])
