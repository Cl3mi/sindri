import json

import read_feedback

from .conftest import make_sheet


def _setup(page_builder, tmp_path, rows_in_sheet=(1,)):
    pdfs, sheets, out = tmp_path / "pdfs", tmp_path / "sheets", tmp_path / "out"
    pdfs.mkdir(); sheets.mkdir()
    page_builder.balloon(1, (100, 100), (150, 90, 200, 110)).text((112, 60), "falsch")
    page_builder.save(pdfs / "P1_ballooned_feedback.pdf")
    make_sheet(sheets / "P1_feedback.xlsx",
               [(p, "Distance", "10", None, None, False, None) for p in rows_in_sheet])
    origs = tmp_path / "origs"
    origs.mkdir()
    page_builder.save_original(origs / "P1.pdf")   # a clean original keeps the run verified
    return ["--pdfs", str(pdfs), "--sheets", str(sheets), "--out", str(out),
            "--originals", str(origs)], out


def test_refuses_inside_an_agent_session(monkeypatch, tmp_path):
    """The CLI opens client drawings, so it must refuse in an agent session even if the Bash guard is ever bypassed."""
    monkeypatch.setenv("CLAUDECODE", "1")
    assert read_feedback.main(["--pdfs", str(tmp_path)]) == 2


def test_writes_marks_and_table_and_prints_counts_only(page_builder, tmp_path, monkeypatch, capsys):
    """The terminal is read by agents, so only counts may be printed; the remark text belongs in the output files alone."""
    monkeypatch.delenv("CLAUDECODE", raising=False)
    argv, out = _setup(page_builder, tmp_path)
    assert read_feedback.main(argv) == 0
    data = json.loads((out / "P1.marks.json").read_text(encoding="utf-8"))
    assert data["kind"] == "feedback-marks" and data["checks"]["problems"] == []
    assert (out / "P1.table.md").read_text(encoding="utf-8").startswith("# Feedback P1")
    printed = capsys.readouterr().out
    assert "P1:" in printed and "falsch" not in printed


def test_a_failed_check_exits_1_but_still_writes(page_builder, tmp_path, monkeypatch):
    """A failed check must still write the files, or the operator loses the table exactly when it needs debugging."""
    monkeypatch.delenv("CLAUDECODE", raising=False)
    argv, out = _setup(page_builder, tmp_path, rows_in_sheet=(1, 2))
    assert read_feedback.main(argv) == 1
    assert (out / "P1.table.md").exists()


def test_a_page_without_its_sheet_is_skipped(page_builder, tmp_path, monkeypatch, capsys):
    """A missing workbook must be visible (SKIP and exit 1), not silently dropped from a batch that otherwise looks successful."""
    monkeypatch.delenv("CLAUDECODE", raising=False)
    argv, out = _setup(page_builder, tmp_path)
    (tmp_path / "sheets" / "P1_feedback.xlsx").unlink()
    assert read_feedback.main(argv) == 1
    assert "SKIP P1" in capsys.readouterr().out


def _without_pdfs_flag(argv):
    i = argv.index("--pdfs")
    return argv[:i] + argv[i + 2:]


def test_default_pdf_dir_comes_from_the_client_root_env_var(page_builder, tmp_path, monkeypatch):
    """The client-data root's path must not be written into the repo, so the
    default is read from the environment, never hardcoded."""
    monkeypatch.delenv("CLAUDECODE", raising=False)
    argv, out = _setup(page_builder, tmp_path)
    root = tmp_path / "envroot"
    (root / "feedback").mkdir(parents=True)
    (tmp_path / "pdfs").rename(root / "feedback" / "pdf")
    monkeypatch.setenv("SINDRI_CLIENT_ROOT", str(root))
    assert read_feedback.main(_without_pdfs_flag(argv)) == 0
    assert (out / "P1.table.md").exists()


def test_default_pdf_dir_falls_back_to_the_first_protected_root(page_builder, tmp_path, monkeypatch):
    """Operators already list the client root in the protected-roots file the
    guard reads; reusing it means no second place to configure the path."""
    monkeypatch.delenv("CLAUDECODE", raising=False)
    monkeypatch.delenv("SINDRI_CLIENT_ROOT", raising=False)
    argv, out = _setup(page_builder, tmp_path)
    root = tmp_path / "protected"
    (root / "feedback").mkdir(parents=True)
    (tmp_path / "pdfs").rename(root / "feedback" / "pdf")
    roots_file = tmp_path / "roots.txt"
    roots_file.write_text(f"# client data\n{root}\n")
    monkeypatch.setenv("SINDRI_PROTECTED_PATHS", str(roots_file))
    assert read_feedback.main(_without_pdfs_flag(argv)) == 0
    assert (out / "P1.table.md").exists()


def test_no_pdfs_flag_and_no_root_exits_2(tmp_path, monkeypatch, capsys):
    """With no root known the tool must stop and say how to supply one, rather than glob a guessed path or fall back to the working directory."""
    monkeypatch.delenv("CLAUDECODE", raising=False)
    monkeypatch.delenv("SINDRI_CLIENT_ROOT", raising=False)   # conftest leaves protected roots empty
    assert read_feedback.main(["--out", str(tmp_path / "out")]) == 2
    assert "--pdfs" in capsys.readouterr().err


def test_output_is_written_as_utf8_whatever_the_locale(page_builder, tmp_path, monkeypatch):
    """Drawing remarks carry diameter signs and umlauts; on a Windows or C-locale
    shell the default encoding would crash the write or mangle them."""
    import pathlib
    monkeypatch.delenv("CLAUDECODE", raising=False)
    argv, out = _setup(page_builder, tmp_path)
    make_sheet(tmp_path / "sheets" / "P1_feedback.xlsx",
               [(1, "Distance", "10", None, None, False, "⌀ 5 größer")])
    seen = []
    real = pathlib.Path.write_text

    def spy(self, data, encoding=None, **kw):
        seen.append(encoding)
        return real(self, data, encoding=encoding, **kw)
    monkeypatch.setattr(pathlib.Path, "write_text", spy)
    assert read_feedback.main(argv) == 0
    assert seen and set(seen) == {"utf-8"}
    assert "⌀ 5 größer" in (out / "P1.table.md").read_text(encoding="utf-8")
    json.loads((out / "P1.marks.json").read_text(encoding="utf-8"))


def test_out_inside_a_protected_root_is_refused(page_builder, tmp_path, monkeypatch, capsys):
    """The output holds client remark text; written under the protected root it
    would sit beside drawings the guard treats as unreadable to agents, and the
    sentence must not echo the path an agent might read it from."""
    monkeypatch.delenv("CLAUDECODE", raising=False)
    argv, out = _setup(page_builder, tmp_path)
    root = tmp_path / "protected"
    root.mkdir()
    roots_file = tmp_path / "roots.txt"
    roots_file.write_text(f"{root}\n", encoding="utf-8")
    monkeypatch.setenv("SINDRI_PROTECTED_PATHS", str(roots_file))
    bad = root / "reports"
    argv[argv.index("--out") + 1] = str(bad)
    assert read_feedback.main(argv) == 2
    err = capsys.readouterr().err
    assert "refusing --out" in err and str(root) not in err
    assert not bad.exists()


def test_out_inside_the_repo_must_be_git_ignored(page_builder, tmp_path, monkeypatch, capsys):
    """Remark text written to a tracked-looking repo path could be committed by
    the next `git add -A`; only the git-ignored feedback/ may hold it."""
    monkeypatch.delenv("CLAUDECODE", raising=False)
    argv, _ = _setup(page_builder, tmp_path)
    argv[argv.index("--out") + 1] = str(read_feedback.REPO / "docs" / "feedback_out_probe")
    assert read_feedback.main(argv) == 2
    assert "refusing --out" in capsys.readouterr().err
    assert not (read_feedback.REPO / "docs" / "feedback_out_probe").exists()


def test_the_default_out_dir_is_accepted(tmp_path, monkeypatch, capsys):
    """The refusal must not trip on the tool's own default location."""
    monkeypatch.delenv("CLAUDECODE", raising=False)
    empty = tmp_path / "empty"
    empty.mkdir()
    assert read_feedback.main(["--pdfs", str(empty)]) == 2     # nothing to read, but not refused
    assert "refusing" not in capsys.readouterr().err


def test_an_unusable_out_path_exits_2_naming_only_the_error_type(page_builder, tmp_path, monkeypatch, capsys):
    """A traceback here would print the --out path (and for a mangled argument,
    client text); the operator gets a fixed sentence and the exception type."""
    monkeypatch.delenv("CLAUDECODE", raising=False)
    argv, out = _setup(page_builder, tmp_path)
    out.write_text("i am a file", encoding="utf-8")
    assert read_feedback.main(argv) == 2
    err = capsys.readouterr().err
    assert "cannot prepare" in err and "Error)" in err and str(tmp_path) not in err


def _with_original(page_builder, tmp_path):
    """Feedback page = original red note + the client's own remark; originals dir holds the clean drawing."""
    pdfs, sheets, out = tmp_path / "pdfs", tmp_path / "sheets", tmp_path / "out"
    originals = tmp_path / "originals"
    pdfs.mkdir(); sheets.mkdir(); originals.mkdir()
    (page_builder.balloon(1, (100, 100), (150, 90, 200, 110))
     .source_text((300, 300), "DRAWINGNOTE").text((112, 60), "falsch"))
    page_builder.save_original(originals / "P1.pdf")
    page_builder.save(pdfs / "P1_ballooned_feedback.pdf")
    make_sheet(sheets / "P1_feedback.xlsx", [(1, "Distance", "10", None, None, False, None)])
    return ["--pdfs", str(pdfs), "--sheets", str(sheets), "--out", str(out)], originals, out


def test_red_drawing_text_is_filtered_when_the_original_is_found(page_builder, tmp_path, monkeypatch, capsys):
    """Red text printed on the drawing itself is client drawing content; it must not reach the files
    an agent reads, and the run must say how many spans it removed."""
    monkeypatch.delenv("CLAUDECODE", raising=False)
    argv, originals, out = _with_original(page_builder, tmp_path)
    assert read_feedback.main(argv + ["--originals", str(originals)]) == 0
    blob = (out / "P1.table.md").read_text(encoding="utf-8") + (out / "P1.marks.json").read_text(encoding="utf-8")
    assert "DRAWINGNOTE" not in blob and "falsch" in blob
    chk = json.loads((out / "P1.marks.json").read_text(encoding="utf-8"))["checks"]
    assert chk["red_drawing_spans_dropped"] == 1 and chk["red_text_unverified"] is False
    printed = capsys.readouterr().out
    assert "red_dropped=1" in printed and "unverified" not in printed


def test_a_part_without_an_original_is_unverified_and_fails_the_run(page_builder, tmp_path, monkeypatch, capsys):
    """No original means red drawing text could remain in the output; the run
    must say so on the terminal and fail, so it cannot pass as clean."""
    monkeypatch.delenv("CLAUDECODE", raising=False)
    argv, originals, out = _with_original(page_builder, tmp_path)
    (originals / "P1.pdf").unlink()
    assert read_feedback.main(argv + ["--originals", str(originals)]) == 1
    chk = json.loads((out / "P1.marks.json").read_text(encoding="utf-8"))["checks"]
    assert chk["red_text_unverified"] is True and len(chk["problems"]) == 1
    assert "unverified" in capsys.readouterr().out


def test_default_originals_dir_comes_from_the_client_root(page_builder, tmp_path, monkeypatch):
    """Operators should not have to repeat the root: the originals sit in its corpus folder."""
    monkeypatch.delenv("CLAUDECODE", raising=False)
    argv, originals, out = _with_original(page_builder, tmp_path)
    root = tmp_path / "envroot"
    (root / "corpus").mkdir(parents=True)
    originals.rename(root / "corpus" / "originals")
    monkeypatch.setenv("SINDRI_CLIENT_ROOT", str(root))
    assert read_feedback.main(argv) == 0
    chk = json.loads((out / "P1.marks.json").read_text(encoding="utf-8"))["checks"]
    assert chk["red_drawing_spans_dropped"] == 1


def _bad_pairs(tmp_path):
    """Corrupt and zero-page drawings, each with a workbook, sorting BEFORE the good pair."""
    pdfs, sheets = tmp_path / "pdfs", tmp_path / "sheets"
    (pdfs / "A_ballooned_feedback.pdf").write_bytes(b"this is not a drawing")
    (pdfs / "B_ballooned_feedback.pdf").write_bytes(
        b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"
        b"2 0 obj<</Type/Pages/Kids[]/Count 0>>endobj\n"
        b"trailer<</Root 1 0 R/Size 3>>\n%%EOF\n")
    for part in ("A", "B"):
        make_sheet(sheets / f"{part}_feedback.xlsx", [(1, "Distance", "10", None, None, False, None)])


def test_an_unreadable_pair_is_reported_by_type_and_the_rest_still_run(
        page_builder, tmp_path, monkeypatch, capsys):
    """One bad file must not hide the other pairs, and the message may carry only
    the exception TYPE: its text can contain client paths and file content."""
    monkeypatch.delenv("CLAUDECODE", raising=False)
    argv, out = _setup(page_builder, tmp_path)
    _bad_pairs(tmp_path)
    assert read_feedback.main(argv) == 1
    printed = capsys.readouterr().out
    lines = printed.splitlines()
    for part in ("A", "B"):
        err = next(l for l in lines if l.startswith(f"ERROR {part}:"))
        assert err.startswith(f"ERROR {part}: could not read (") and err.endswith(")")
        assert "\\" not in err and "/" not in err
    assert "P1:" in printed and (out / "P1.table.md").exists()


def test_terminal_line_counts_unused_annotations(page_builder, tmp_path, monkeypatch, capsys):
    """An annotation the tool could not use (here: no stroke colour) is a silent
    loss unless the operator sees its count without opening the files."""
    monkeypatch.delenv("CLAUDECODE", raising=False)
    page_builder.rect((10, 10, 50, 50), color=None)
    argv, out = _setup(page_builder, tmp_path)
    read_feedback.main(argv)
    assert "unused_annots=1" in capsys.readouterr().out
