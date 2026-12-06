"""Arm C (docs/plans/2026-12-06-balloon-policy-model-registration.md): a
ballooning-policy classifier learned from train gold. The verifier and B-filter
both showed that the rows the client does not balloon look like callouts; what
might separate them is CONTEXT (a repeated value, a crowded neighbourhood),
which no single crop shows. These tests pin the features, the fit, the
document-grouped folds, the registered threshold rule, and the apply step
that re-scores. Synthetic drawings only."""
import math

import numpy as np
import pytest

from app.eval.balloon_model import (FEATURES, apply_check, auc, choose_tau,
                                    fit, fit_check, folds, page_rows,
                                    predict, row_features)
from app.eval.models import (GoldCharacteristic, GoldDoc, MatchParams,
                             PredictionDump, ReviewCostWeights, RunConfig)
from app.eval.score import score_doc
from app.models import Characteristic, ExtractionResult

SCALE = 300 / 72.0
RECT = (0.0, 0.0, 1191.0, 842.0)          # A3 landscape, points


def _box(x, y, w=15, h=5):
    return (SCALE * (x - w), SCALE * (y - h), SCALE * (x + w), SCALE * (y + h))


def _char(pos, x, y, nominal="20", flagged=False, **kw):
    return Characteristic(pos=pos, nominal=nominal, raw_text=kw.pop("raw", nominal),
                          kind=kw.pop("kind", "dimension"),
                          char_type=kw.pop("char_type", "Distance"),
                          confidence=kw.pop("confidence", 0.99),
                          needs_review=flagged, target_region=_box(x, y), **kw)


def _dump(chars, doc="D"):
    return PredictionDump(doc_id=doc, config=RunConfig(model_id="s", dpi=300),
                          scale=SCALE, page_rect=RECT,
                          result=ExtractionResult(characteristics=chars))


def test_there_are_27_registered_features():
    assert len(FEATURES) == 27 == len(set(FEATURES))


def test_context_features_see_repeats_and_neighbours():
    """The registered mechanism lives here: a repeated value and a crowded
    neighbourhood are page facts no single crop shows."""
    chars = [_char(1, 100, 100, "20"), _char(2, 130, 100, "20"),
             _char(3, 600, 400, "20"), _char(4, 900, 700, "7")]
    d = _dump(chars)
    f = dict(zip(FEATURES, row_features(chars[0], d, page_rows(d))))
    assert f["same_nominal"] == pytest.approx(2 / 5)       # two OTHER rows read 20
    assert f["log_nn_mm"] == pytest.approx(math.log1p(30 * 25.4 / 72), rel=1e-6)
    assert f["kind_dimension"] == 1 and f["kind_gdt"] == 0
    assert f["type_distance"] == 1
    assert f["log_n_rows"] == pytest.approx(math.log1p(4))
    assert f["x_frac"] == pytest.approx(100 / 1191, rel=1e-6)
    f4 = dict(zip(FEATURES, row_features(chars[3], d, page_rows(d))))
    assert f4["same_nominal"] == 0


def test_text_features_and_a_nan_confidence():
    c = _char(1, 100, 100, "12,5", raw="4x Ø12.5 +0.1 MIN", upper_tol="0.1",
              confidence=float("nan"))
    d = _dump([c])
    f = dict(zip(FEATURES, row_features(c, d, page_rows(d))))
    assert f["count_marker"] == 1 and f["limit_word"] == 1
    assert f["has_tol"] == 1 and f["has_both_tol"] == 0
    assert f["nominal_decimals"] == 1
    assert f["log_nominal"] == pytest.approx(math.log1p(12.5))
    # NaN would poison every coefficient through the fit (CLAUDE.md §5).
    assert f["confidence"] == 0.0
    assert all(math.isfinite(v) for v in f.values())


def test_fit_separates_separable_data_deterministically():
    rng = np.random.default_rng(0)
    X = rng.normal(size=(200, 3))
    y = (X[:, 0] + 0.5 * X[:, 1] > 0).astype(float)
    m1, m2 = fit(X, y), fit(X, y)
    assert m1 == m2                                        # Newton, no randomness
    assert auc(predict(m1, X), y) > 0.97
    assert m1["coef"][0] > m1["coef"][1] > abs(m1["coef"][2])


def test_a_constant_feature_does_not_divide_by_zero():
    X = np.column_stack([np.ones(20), np.arange(20.0)])
    y = (np.arange(20) >= 10).astype(float)
    p = predict(fit(X, y), X)
    assert np.all(np.isfinite(p))


def test_folds_keep_each_document_whole():
    groups = ["b", "a", "c", "a", "d", "b", "e", "f"]
    fs = folds(groups, k=5)
    for doc in set(groups):
        assert len({fs[i] for i, g in enumerate(groups) if g == doc}) == 1
    # Sorted ids round-robin: a b c d e f -> 0 1 2 3 4 0.
    assert [fs[groups.index(d)] for d in "abcdef"] == [0, 1, 2, 3, 4, 0]


def test_auc_with_ties():
    assert auc(np.array([0.1, 0.4, 0.35, 0.8]), np.array([0, 0, 1, 1])) == 0.75
    assert auc(np.array([0.5, 0.5]), np.array([0, 1])) == 0.5


def test_choose_tau_takes_the_largest_threshold_meeting_the_rule():
    # 12 low-p rows, 9 of them false (0.75 >= 2/3); above 0.3 it gets mixed.
    p = np.array([0.05] * 9 + [0.06] * 3 + [0.35] * 10 + [0.9] * 20)
    y = np.array([0] * 9 + [1] * 3 + [1] * 10 + [1] * 20)
    assert choose_tau(p, y) == pytest.approx(0.35)       # 0.35 is p<tau's edge
    # Fewer than 10 rows below any useful tau -> None.
    assert choose_tau(np.array([0.05] * 5 + [0.9] * 20),
                      np.array([0] * 5 + [1] * 20)) is None
    # Plenty of rows, but never 2/3 false -> None.
    assert choose_tau(np.linspace(0, 1, 40), np.array([0, 1] * 20)) is None


def _scored(chars, gold_rows, doc="D"):
    d = _dump(chars, doc)
    g = GoldDoc(doc_id=doc, pdf="d", excel="d", page_rect=RECT,
                characteristics=gold_rows)
    return d, g, score_doc(d, g, ReviewCostWeights(), MatchParams())


def _two_docs():
    """Per doc: two rows the client balloons (unique values) and two it does
    not (the third copy of a repeated value, crowded beside a real one)."""
    out = {}
    for doc in ("A", "B", "C", "D", "E"):
        chars = [_char(1, 100, 100, "20"), _char(2, 500, 500, "7"),
                 _char(3, 112, 104, "20"), _char(4, 124, 108, "20")]
        gold = [GoldCharacteristic(balloon=1, position_pt=(100, 100), nominal="20"),
                GoldCharacteristic(balloon=2, position_pt=(500, 500), nominal="7")]
        out[doc] = _scored(chars, gold, doc)
    return out


def test_fit_check_labels_rows_by_their_gold_pair_and_freezes_a_model():
    docs = _two_docs()
    r = fit_check({k: v[0] for k, v in docs.items()},
                  [v[2] for v in docs.values()])
    assert r["mode"] == "fit"
    assert (r["n_rows"], r["n_positive"], r["n_docs"]) == (20, 10, 5)
    assert r["model"]["features"] == list(FEATURES)
    assert len(r["model"]["coef"]) == 27
    assert "oof_auc" in r and "tau" in r and "model_sha256" in r


def _model(bias, tau=0.5):
    z = [0.0] * len(FEATURES)
    return {"features": list(FEATURES), "mean": z, "std": [1.0] * len(FEATURES),
            "coef": z, "bias": bias, "tau": tau}


def test_apply_check_flags_unflagged_rows_below_tau_and_rescores():
    chars = [_char(1, 100, 100, "20"), _char(2, 700, 500, "9")]   # 2 = phantom
    gold = [GoldCharacteristic(balloon=1, position_pt=(100, 100), nominal="20")]
    d, g, _ = _scored(chars, gold)
    params, w = MatchParams(), ReviewCostWeights()

    every = apply_check(_model(bias=-5.0), {"D": d}, {"D": g}, ["D"], w, params,
                        split="dev")
    assert every["base"]["delivered_precision"] == 0.5     # 1 correct, 1 phantom
    assert every["arm"]["false_unflagged"] == 0
    assert (every["flagged"]["phantoms"], every["flagged"]["correct"]) == (1, 1)
    assert every["arm"]["delivered_precision"] is None     # nothing delivered
    # The dev clause needs delivered precision UP; "nothing delivered" is
    # unmeasured, never a win.
    assert every["keep"]["passes"] is False

    none = apply_check(_model(bias=5.0), {"D": d}, {"D": g}, ["D"], w, params,
                       split="dev")
    assert none["flagged"] == {"phantoms": 0, "correct": 0, "escaped": 0}
    assert none["arm"] == none["base"]
    # The stored dump is never modified: the arm works on a copy.
    assert not any(c.needs_review for c in d.result.characteristics)


def test_apply_check_flags_only_unflagged_rows():
    chars = [_char(1, 100, 100, "20", flagged=True), _char(2, 700, 500, "9")]
    gold = [GoldCharacteristic(balloon=1, position_pt=(100, 100), nominal="20")]
    d, g, _ = _scored(chars, gold)
    r = apply_check(_model(bias=-5.0), {"D": d}, {"D": g}, ["D"],
                    ReviewCostWeights(), MatchParams(), split="dev")
    assert r["n_flagged_by_model"] == 1


def test_the_test_split_clause_is_do_no_harm():
    chars = [_char(1, 100, 100, "20")]
    gold = [GoldCharacteristic(balloon=1, position_pt=(100, 100), nominal="20")]
    d, g, _ = _scored(chars, gold)
    params, w = MatchParams(), ReviewCostWeights()
    assert apply_check(_model(bias=5.0), {"D": d}, {"D": g}, ["D"], w, params,
                       split="test")["keep"]["passes"] is True
    # Flagging the one correct value is within "at most 2", but the delivered
    # set empties: unmeasured precision is not "not down".
    r = apply_check(_model(bias=-5.0), {"D": d}, {"D": g}, ["D"], w, params,
                    split="test")
    assert r["keep"]["passes"] is False


def test_fit_check_refuses_fewer_documents_than_folds():
    """With fewer than 5 drawings a fold trains on nothing, and the out-of-fold
    threshold would be chosen on an in-sample guess."""
    docs = dict(list(_two_docs().items())[:4])
    with pytest.raises(ValueError, match="at least 5 documents"):
        fit_check({k: v[0] for k, v in docs.items()},
                  [v[2] for v in docs.values()])
