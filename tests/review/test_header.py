"""The header says under which configuration a session was proposed, so a
grade is never pooled across policies without anyone knowing (the r3/r4/r5
lesson: compare only like with like)."""
import hashlib

from app.pipeline import policy_rules as pr
from app.pipeline import review as pipeline_review
from app.pipeline.extract import active_crop_knobs
from app.review.header import REVIEW_SCHEMA_VERSION, build_header


def test_header_records_drawing_and_pipeline_config(sample_pdf, monkeypatch):
    monkeypatch.setenv("SINDRI_VERSION", "abc123")
    h = build_header(sample_pdf, consent=True)
    assert h["review_schema_version"] == REVIEW_SCHEMA_VERSION == 1
    assert h["app_version"] == "abc123"
    assert h["drawing_sha256"] == hashlib.sha256(sample_pdf.read_bytes()).hexdigest()
    assert h["pages"] >= 1
    assert h["consent"] is True
    assert h["pipeline"]["flag_rules"] == list(pr.ACTIVE_FLAG_RULES)
    assert h["pipeline"]["drop_stages"] == [list(s) for s in pr.ACTIVE_DROP_STAGES]
    assert h["pipeline"]["low_conf"] == pipeline_review.LOW_CONF
    # Pinned, not just presence: the shipped pad (24) differs from the frozen
    # baseline, so this is non-empty today. A bare "in" check would not catch
    # a change that made every header record {}, which would make pad-24
    # sessions indistinguishable from baseline ones.
    assert h["pipeline"]["crop_knobs"] == active_crop_knobs()
    assert h["created_at"].endswith("+00:00")


def test_sampling_is_none_not_a_rate_of_zero(sample_pdf):
    # Phase 1 has no audit design. None says so; 0.0 would claim a design
    # that sampled nothing, and a grade would read "0 audited" as a result.
    assert build_header(sample_pdf, consent=False)["sampling"] is None


def test_app_version_defaults_to_unknown(sample_pdf, monkeypatch):
    monkeypatch.delenv("SINDRI_VERSION", raising=False)
    assert build_header(sample_pdf, consent=False)["app_version"] == "unknown"


def test_header_records_the_value_conventions(sample_pdf):
    """So grading can tell which nominal / O-TOL / U-TOL rules produced a
    proposal: the parse differs, not just the flags."""
    from app.pipeline import conventions as conv
    h = build_header(sample_pdf, consent=True)
    assert h["pipeline"]["conventions"] == list(conv.ACTIVE)


def test_header_records_the_balloon_style(sample_pdf, monkeypatch):
    """C2 grades placement in mm, so it must know which style placed it; None
    means the pre-F2 baseline."""
    h = build_header(sample_pdf, consent=True)
    assert h["pipeline"]["balloon_style"] == {
        "radius_pt": 9.0, "circle_pt": 1.75, "leader_pt": 1.25,
        "font_pt": 10.0, "ref_format": "A3", "scaling": "sqrt"}
    monkeypatch.setenv("SINDRI_BALLOON_CIRCLE_PT", "1.5")
    monkeypatch.setenv("SINDRI_BALLOON_LEADER_PT", "1.0")
    monkeypatch.setenv("SINDRI_BALLOON_SCALING", "off")
    assert build_header(sample_pdf, consent=True)["pipeline"]["balloon_style"] is None


def test_header_records_the_numbering_order(sample_pdf):
    from app.pipeline.numbering import NUMBERING
    assert build_header(sample_pdf, consent=False)["pipeline"]["numbering"] == NUMBERING


def test_header_records_the_placement_rule(sample_pdf):
    from app.pipeline.ring import PLACEMENT
    got = build_header(sample_pdf, consent=False)["pipeline"]["placement"]
    assert got == PLACEMENT == "ring-v3"
