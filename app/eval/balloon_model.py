"""Arm C: a ballooning-policy classifier learned from train gold.

Registration: docs/plans/2026-12-06-balloon-policy-model-registration.md.
The verifier (2026-10-07) and B-filter (2026-12-06) both closed on the same
finding: the rows the client does not balloon LOOK like callouts, so no
question about one crop separates them. What might is the page around a row,
e.g. the third copy of a value or a callout crowded beside a ballooned one.
This module learns that from train gold and prices it as a final flag.

Fit mode: every scored row of the train split, label 1 = paired with gold, an
L2 logistic regression (numpy Newton; no new dependency), document-grouped
out-of-fold probabilities, and the registered threshold rule. Apply mode: the
FROZEN model flags unflagged rows below tau on a copy of each dump, and the
copy is re-scored. Counts, coefficients and feature statistics only; never a
value of one row."""
import hashlib
import json
import math
from typing import Dict, List, Optional, Sequence

import numpy as np

from app.eval.models import GoldDoc, MatchParams, PredictionDump, ReviewCostWeights
from app.eval.score import score_doc

FEATURES = (
    "kind_dimension", "kind_gdt", "kind_surface", "kind_note", "kind_material",
    "subtype_theoretical",
    "type_diameter", "type_radius", "type_distance", "type_angle",
    "has_tol", "has_both_tol", "log_nominal", "nominal_decimals",
    "raw_len", "n_letters", "count_marker", "limit_word", "confidence",
    "log_w_mm", "log_h_mm", "x_frac", "y_frac", "edge_dist_frac",
    "log_nn_mm", "same_nominal", "log_n_rows",
)
_KINDS = ("dimension", "gdt", "surface", "note", "material")
_TYPES = ("Diameter", "Radius", "Distance", "Angle")
_MM_PER_PT = 25.4 / 72.0
_L2 = 1.0
_NEWTON_STEPS = 25
_K_FOLDS = 5
# Registered threshold rule (§3): the largest tau on this grid with at least
# _MIN_BELOW rows below it, of which at least _MIN_FALSE_FRAC are false.
_TAU_GRID = tuple(round(0.05 * i, 2) for i in range(1, 20))
_MIN_BELOW = 10
_MIN_FALSE_FRAC = 2.0 / 3.0
FLAG_REASON = "ballooning policy"


# ---- features ------------------------------------------------------------------

def page_rows(dump: PredictionDump) -> list:
    """The rows a feature's page context is computed over: the scored ones."""
    return [c for c in dump.result.characteristics if c.target_region is not None]


def _number(s: str) -> Optional[float]:
    try:
        v = float((s or "").replace(",", ".").strip())
    except ValueError:
        return None
    return v if math.isfinite(v) else None


def _decimals(nominal: str) -> int:
    for sep in (",", "."):
        if sep in (nominal or ""):
            return min(3, len(nominal.split(sep, 1)[1].strip()))
    return 0


def _centre_mm(c, dump) -> tuple:
    x0, y0, x1, y1 = c.target_region
    k = _MM_PER_PT / dump.scale
    return ((x0 + x1) / 2.0 * k, (y0 + y1) / 2.0 * k)


def row_features(c, dump: PredictionDump, rows: Sequence) -> List[float]:
    """The 27 registered features of one row, in FEATURES order. Every value
    is finite: a NaN would poison every coefficient through the fit."""
    from app.pipeline.scan_text import find_limit, normalize_scan_text, split_count
    raw = c.raw_text or ""
    nom = (c.nominal or "").strip()
    v = _number(nom)
    x0, y0, x1, y1 = c.target_region
    k = _MM_PER_PT / dump.scale
    w_mm, h_mm = max(0.0, (x1 - x0) * k), max(0.0, (y1 - y0) * k)
    pw = (dump.page_rect[2] - dump.page_rect[0]) * _MM_PER_PT
    ph = (dump.page_rect[3] - dump.page_rect[1]) * _MM_PER_PT
    cx, cy = _centre_mm(c, dump)
    others = [o for o in rows if o is not c]
    dists = [math.dist((cx, cy), _centre_mm(o, dump)) for o in others]
    nn = min(dists) if dists else max(pw, ph)
    same = sum(1 for o in others if nom and (o.nominal or "").strip() == nom)
    conf = float(c.confidence)
    f = {name: 0.0 for name in FEATURES}
    if c.kind in _KINDS:
        f[f"kind_{c.kind}"] = 1.0
    f["subtype_theoretical"] = float(c.subtype == "theoretical")
    if c.char_type in _TYPES:
        f[f"type_{c.char_type.lower()}"] = 1.0
    up, lo = bool((c.upper_tol or "").strip()), bool((c.lower_tol or "").strip())
    f["has_tol"] = float(up or lo)
    f["has_both_tol"] = float(up and lo)
    f["log_nominal"] = math.log1p(abs(v)) if v is not None else 0.0
    f["nominal_decimals"] = float(_decimals(nom))
    f["raw_len"] = min(len(raw), 40) / 40.0
    f["n_letters"] = min(sum(ch.isalpha() for ch in raw), 10) / 10.0
    f["count_marker"] = float(split_count(normalize_scan_text(raw))[1] is not None)
    f["limit_word"] = float(find_limit(raw) is not None)
    f["confidence"] = conf if math.isfinite(conf) else 0.0
    f["log_w_mm"], f["log_h_mm"] = math.log1p(w_mm), math.log1p(h_mm)
    f["x_frac"] = cx / pw if pw else 0.0
    f["y_frac"] = cy / ph if ph else 0.0
    f["edge_dist_frac"] = (min(cx, cy, pw - cx, ph - cy) / min(pw, ph)
                           if min(pw, ph) else 0.0)
    f["log_nn_mm"] = math.log1p(nn)
    f["same_nominal"] = min(same, 5) / 5.0
    f["log_n_rows"] = math.log1p(len(rows))
    return [f[name] for name in FEATURES]


# ---- the model -------------------------------------------------------------------

def _sigmoid(z):
    return 1.0 / (1.0 + np.exp(-np.clip(z, -35, 35)))


def fit(X, y, l2: float = _L2) -> Dict:
    """L2 logistic regression on standardised features, bias unpenalised,
    by Newton's method: deterministic, no search, no dependency."""
    X, y = np.asarray(X, float), np.asarray(y, float)
    mean = X.mean(axis=0)
    std = X.std(axis=0)
    std[std == 0] = 1.0                 # a constant feature contributes nothing
    Z = np.column_stack([np.ones(len(X)), (X - mean) / std])
    w = np.zeros(Z.shape[1])
    pen = np.full(Z.shape[1], l2)
    pen[0] = 0.0
    for _ in range(_NEWTON_STEPS):
        p = _sigmoid(Z @ w)
        grad = Z.T @ (p - y) + pen * w
        H = (Z * (p * (1 - p))[:, None]).T @ Z + np.diag(pen) + 1e-9 * np.eye(len(w))
        w = w - np.linalg.solve(H, grad)
    return {"mean": [round(float(m), 6) for m in mean],
            "std": [round(float(s), 6) for s in std],
            "bias": round(float(w[0]), 6),
            "coef": [round(float(c), 6) for c in w[1:]]}


def predict(model: Dict, X) -> np.ndarray:
    X = np.asarray(X, float)
    Z = (X - np.asarray(model["mean"])) / np.asarray(model["std"])
    return _sigmoid(Z @ np.asarray(model["coef"]) + model["bias"])


def folds(groups: Sequence[str], k: int = _K_FOLDS) -> List[int]:
    """Fold per row: sorted document ids dealt round-robin, so a drawing is
    never scored by a model that saw it."""
    order = {g: i % k for i, g in enumerate(sorted(set(groups)))}
    return [order[g] for g in groups]


def auc(p, y) -> Optional[float]:
    """Mann-Whitney AUC with ties counted half."""
    p, y = np.asarray(p, float), np.asarray(y)
    pos, neg = p[y == 1], p[y == 0]
    if not len(pos) or not len(neg):
        return None
    gt = (pos[:, None] > neg[None, :]).sum()
    eq = (pos[:, None] == neg[None, :]).sum()
    return round(float((gt + 0.5 * eq) / (len(pos) * len(neg))), 4)


def choose_tau(p, y) -> Optional[float]:
    p, y = np.asarray(p, float), np.asarray(y)
    for tau in reversed(_TAU_GRID):
        below = p < tau
        n = int(below.sum())
        if n >= _MIN_BELOW and (y[below] == 0).mean() >= _MIN_FALSE_FRAC:
            return tau
    return None


def model_sha256(model: Dict) -> str:
    keys = ("features", "mean", "std", "bias", "coef", "tau")
    blob = json.dumps({k: model[k] for k in keys}, sort_keys=True)
    return hashlib.sha256(blob.encode()).hexdigest()


# ---- fit mode ----------------------------------------------------------------------

def _design(dumps: Dict[str, PredictionDump], scores) -> tuple:
    X, y, groups, unflagged = [], [], [], []
    for s in scores:
        d = dumps[s.doc_id]
        rows = page_rows(d)
        matched = {p.pred_pos for p in s.pairs}
        for c in rows:
            X.append(row_features(c, d, rows))
            y.append(1.0 if c.pos in matched else 0.0)
            groups.append(s.doc_id)
            unflagged.append(not c.needs_review)
    return np.asarray(X, float), np.asarray(y), groups, np.asarray(unflagged, bool)


def fit_check(dumps: Dict[str, PredictionDump], scores) -> Dict:
    X, y, groups, unflagged = _design(dumps, scores)
    if len(set(groups)) < _K_FOLDS:
        # A fold would train on nothing, and tau would be chosen in-sample.
        raise ValueError(f"the fit needs at least {_K_FOLDS} documents")
    fold = np.asarray(folds(groups))
    oof = np.zeros(len(y))
    for f in sorted(set(fold.tolist())):
        held = fold == f
        oof[held] = predict(fit(X[~held], y[~held]), X[held])
    tau = choose_tau(oof, y)
    model = {"features": list(FEATURES), **fit(X, y), "tau": tau}
    out = {"mode": "fit", "n_rows": int(len(y)), "n_positive": int(y.sum()),
           "n_docs": len(set(groups)), "oof_auc": auc(oof, y), "tau": tau}
    if tau is not None:
        below = oof < tau
        out["oof_below_tau"] = {"false": int(((y == 0) & below).sum()),
                                "matched": int(((y == 1) & below).sum())}
        ub = below & unflagged
        out["oof_below_tau_unflagged"] = {"false": int(((y == 0) & ub).sum()),
                                          "matched": int(((y == 1) & ub).sum())}
    out["model"] = model
    out["model_sha256"] = model_sha256(model)
    return out


# ---- apply mode --------------------------------------------------------------------

def _flagged_copy(model: Dict, dump: PredictionDump) -> tuple:
    d = dump.model_copy(deep=True)
    rows = page_rows(d)
    n = 0
    if rows:
        p = predict(model, [row_features(c, d, rows) for c in rows])
        for c, pc in zip(rows, p):
            if not c.needs_review and pc < model["tau"]:
                c.needs_review = True
                c.review_reasons = [*c.review_reasons, FLAG_REASON]
                n += 1
    return d, n


def _stats(scores) -> Dict:
    counts: Dict[str, int] = {}
    for s in scores:
        for k, v in s.counts.items():
            counts[k] = counts.get(k, 0) + v
    n_gold = sum(s.n_gold for s in scores)
    correct, escaped = counts.get("correct", 0), counts.get("escaped_error", 0)
    fu = (None if any(s.false_unflagged is None for s in scores)
          else sum(s.false_unflagged for s in scores))
    n_auto = correct + escaped
    n_del = None if fu is None else n_auto + fu
    return {"correct": correct, "escaped": escaped, "false_unflagged": fu,
            "false_detection": counts.get("false_detection", 0),
            "precision": round(correct / n_auto, 4) if n_auto else None,
            "rate": round(correct / n_gold, 4) if n_gold else None,
            "delivered_precision": round(correct / n_del, 4) if n_del else None}


def _keep(split: str, base: Dict, arm: Dict, flagged: Dict) -> Dict:
    bd, ad = base["delivered_precision"], arm["delivered_precision"]
    escaped_ok = arm["escaped"] <= base["escaped"]
    if split == "test":
        clauses = {"delivered_not_down": bd is not None and ad is not None and ad >= bd,
                   "escaped_not_up": escaped_ok,
                   "correct_flagged_le_2": flagged["correct"] <= 2}
    else:
        bp, ap = base["precision"], arm["precision"]
        clauses = {"delivered_up": bd is not None and ad is not None and ad > bd,
                   "precision_not_down": bp is None or (ap is not None and ap >= bp),
                   "escaped_not_up": escaped_ok,
                   "correct_le_2x_phantoms":
                       flagged["correct"] <= 2 * flagged["phantoms"]}
    return {**clauses, "passes": all(clauses.values())}


def apply_check(model: Dict, dumps: Dict[str, PredictionDump],
                golds: Dict[str, GoldDoc], doc_ids: Sequence[str],
                weights: ReviewCostWeights, params: MatchParams,
                split: str) -> Dict:
    base_scores = [score_doc(dumps[i], golds[i], weights, params) for i in doc_ids]
    arm_scores, n_flag = [], 0
    for i in doc_ids:
        d, n = _flagged_copy(model, dumps[i])
        n_flag += n
        arm_scores.append(score_doc(d, golds[i], weights, params))
    base, arm = _stats(base_scores), _stats(arm_scores)
    flagged = {"phantoms": (base["false_unflagged"] or 0) - (arm["false_unflagged"] or 0),
               "correct": base["correct"] - arm["correct"],
               "escaped": base["escaped"] - arm["escaped"]}
    return {"mode": "apply", "split": split, "model_sha256": model_sha256(model),
            "tau": model["tau"], "docs": len(doc_ids),
            "n_flagged_by_model": n_flag, "flagged": flagged,
            "base": base, "arm": arm, "keep": _keep(split, base, arm, flagged)}
