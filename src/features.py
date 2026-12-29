"""
Feature matrix construction, data completeness, SHAP explanations and risk categories.
Used by training and live inference.
"""

import logging
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
import shap

from src.api_client import is_missing
from src.config import DEFAULT_RISK_THRESHOLDS, FEATURE_COLUMNS, FEATURE_METADATA, SCHEMA_VERSION

logger = logging.getLogger("retractguard.features")


def format_feature_value(name: str, value: Any) -> str:
    """Human-readable value, shared by the UI, the explanations and the PDF report."""
    if is_missing(value):
        return "Unavailable"
    number = float(value)
    if name == "is_open_access":
        return "Yes" if number >= 0.5 else "No"
    if name == "citation_activity_delta":
        return f"{int(round(number)):+d}"
    if name == "mean_author_works":
        return f"{number:.1f}"
    if name == "self_citation_ratio":
        return f"{number * 100:.1f}%"
    if name == "journal_retraction_rate":
        return f"{number * 100:.3f}%"
    if name.startswith("coauthor_"):
        return f"{number:.3f}"
    if name == "review_turnaround_days":
        return f"{int(round(number)):,} days"
    return f"{int(round(number)):,}"


def signed_log1p(values: Any) -> np.ndarray:
    """Compress heavy-tailed counts while keeping the sign of negative changes."""
    data = np.asarray(values, dtype=float)
    return np.sign(data) * np.log1p(np.abs(data))


def build_feature_dataframe(records: List[Dict[str, Any]]) -> pd.DataFrame:
    """
    Build a DataFrame strictly matching FEATURE_COLUMNS order.
    Missing values remain np.nan (never silently replaced with fabricated constants)
    so the fitted training-fold imputer handles missingness consistently.
    """
    rows = []
    for rec in records:
        row = {}
        for col in FEATURE_COLUMNS:
            val = rec.get(col)
            if is_missing(val):
                row[col] = np.nan
            else:
                try:
                    row[col] = float(val)
                except (TypeError, ValueError):
                    row[col] = np.nan
        rows.append(row)
    return pd.DataFrame(rows, columns=FEATURE_COLUMNS)


def compute_data_completeness(raw_features: Dict[str, Any]) -> Dict[str, Any]:
    """Compute feature availability coverage without hiding missingness."""
    total = len(FEATURE_COLUMNS)
    available = 0
    missing_features: List[Dict[str, str]] = []

    for col in FEATURE_COLUMNS:
        val = raw_features.get(col)
        if not is_missing(val):
            available += 1
        else:
            meta = FEATURE_METADATA.get(col, {})
            missing_features.append({
                "key": col,
                "label": meta.get("label", col),
                "group": meta.get("group", "Other"),
            })

    pct = round(100.0 * available / float(total), 1) if total > 0 else 0.0
    if pct >= 85.0:
        level = "High"
    elif pct >= 60.0:
        level = "Moderate"
    else:
        level = "Limited"

    return {
        "available_count": available,
        "total_count": total,
        "completeness_pct": pct,
        "level": level,
        "missing_features": missing_features,
    }


def _signal_items(names: List[str], raw: Dict[str, Any], provenance: Dict[str, Any]) -> List[Dict[str, Any]]:
    items = []
    for name in names:
        meta, prov = FEATURE_METADATA[name], provenance.get(name, {})
        items.append({
            "key": name,
            "label": meta["label"],
            "description": meta["plain_language"],
            "calculation": meta["calculation"],
            "measured_at": meta["measured_at"],
            "value": None if is_missing(raw.get(name)) else raw[name],
            "display_value": format_feature_value(name, raw.get(name)),
            "status": "unavailable" if is_missing(raw.get(name)) else prov.get("status", "retrieved"),
            "source": prov.get("source") or meta["source_name"],
            "note": prov.get("note"),
        })
    return items


def group_signal_details(assembled: Dict[str, Any]) -> Dict[str, Any]:
    """The 14 signals in three sections, with supporting context for each."""
    meta, raw = assembled.get("metadata", {}), assembled.get("raw_features", {})
    prov, details = assembled.get("provenance", {}), assembled.get("details", {})
    cites, authors = details.get("citation_activity", {}), details.get("author_history", {})
    journal, review = details.get("journal_baseline", {}), details.get("peer_review", {})

    def names(group: str) -> List[str]:
        return [c for c in FEATURE_COLUMNS if FEATURE_METADATA[c]["group"] == group]

    return {
        "author_signals": {
            "authors_queried": authors.get("authors_queried", 0),
            "authors_truncated": bool(authors.get("authors_truncated")),
            "items": _signal_items(names("Author Signals"), raw, prov),
        },
        "citation_network": {
            "citation_activity_trend": cites.get("citation_activity_trend", "unavailable"),
            "observation_date": cites.get("observation_date"),
            "latest_window": cites.get("latest_window"),
            "preceding_window": cites.get("preceding_window"),
            "items": _signal_items(names("Citation Network"), raw, prov),
        },
        "journal_metadata": {
            "journal_name": meta.get("journal"),
            "publisher": meta.get("publisher"),
            "received_date": review.get("received_date"),
            "accepted_date": review.get("accepted_date"),
            "prior_journal_retractions": journal.get("prior_journal_retractions"),
            "prior_journal_works": journal.get("prior_journal_works"),
            "items": _signal_items(names("Journal & Publication Metadata"), raw, prov),
        },
    }


# ---------------------------------------------------------------------------
# SHAP
# ---------------------------------------------------------------------------

TREE_MODELS = ("XGB", "LGBM", "RandomForest", "DecisionTree", "GradientBoosting", "ExtraTrees")


def _split_pipeline(model: Any) -> Tuple[List[Any], Any]:
    """Transformers applied at prediction time, and the final classifier. Samplers are skipped."""
    if hasattr(model, "steps"):
        return [s for _, s in model.steps[:-1] if hasattr(s, "transform")], model.steps[-1][1]
    return [], model


def _transform(steps: List[Any], X: pd.DataFrame) -> np.ndarray:
    data: Any = X
    for step in steps:
        data = step.transform(data)
    return np.asarray(data, dtype=float)


def _positive_class(values: Any, base: Any) -> Tuple[np.ndarray, float]:
    """Normalise SHAP's per-model output shapes to (rows, features) for the positive class."""
    values, base = np.asarray(values, dtype=float), np.asarray(base, dtype=float)
    if values.ndim == 3:
        values = values[:, :, 1]
    return values, float(base.reshape(-1)[-1])


def compute_shap_matrix(
    model: Any, X: pd.DataFrame, background: Optional[pd.DataFrame] = None
) -> Dict[str, Any]:
    """
    SHAP values for each row of ``X`` in original feature order.

    Trees use TreeExplainer and linear models LinearExplainer. Ensembles are explained as a
    whole with a permutation explainer: averaging the members' SHAP values would mix
    log-odds with probabilities.
    """
    steps, clf = _split_pipeline(model)
    kind = type(clf).__name__
    if any(k in kind for k in TREE_MODELS):
        explainer = shap.TreeExplainer(clf)
        values, base = _positive_class(explainer.shap_values(_transform(steps, X)), explainer.expected_value)
        unit = "log-odds" if any(k in kind for k in ("XGB", "LGBM")) else "probability"
        return {"values": values, "base_value": base, "unit": unit, "method": f"SHAP TreeExplainer ({kind})"}
    if background is None or len(background) == 0:
        raise ValueError(f"Explaining {kind} requires a background sample")
    if hasattr(clf, "coef_"):
        explainer = shap.LinearExplainer(clf, _transform(steps, background))
        values, base = _positive_class(explainer.shap_values(_transform(steps, X)), explainer.expected_value)
        return {"values": values, "base_value": base, "unit": "log-odds", "method": f"SHAP LinearExplainer ({kind})"}

    def predict(array: np.ndarray) -> np.ndarray:
        p = model.predict_proba(pd.DataFrame(array, columns=FEATURE_COLUMNS))[:, 1]
        p = np.clip(p, 1e-6, 1 - 1e-6)
        return np.log(p / (1 - p))

    # Missing values are filled as the pipelines would, so the masker works on complete data.
    medians = background.median().fillna(0.0)
    explainer = shap.PermutationExplainer(predict, background.fillna(medians).to_numpy()[:40], seed=42)
    result = explainer(X.fillna(medians).to_numpy(), silent=True)
    return {
        "values": np.asarray(result.values, dtype=float), "base_value": float(np.ravel(result.base_values)[0]),
        "unit": "log-odds", "method": f"SHAP PermutationExplainer ({kind})",
    }


def imputed_values(model: Any) -> Dict[str, float]:
    """What the saved pipeline puts in place of each missing signal (the training median)."""
    for step in _split_pipeline(model)[0]:
        if hasattr(step, "statistics_"):
            return dict(zip(FEATURE_COLUMNS, (float(v) for v in step.statistics_)))
    return {}


def compute_model_explanations(
    model: Any,
    feature_df: pd.DataFrame,
    raw_features: Dict[str, Any],
    provenance: Dict[str, Any],
    background_df: Optional[pd.DataFrame] = None,
    top_k: int = 6,
) -> Dict[str, Any]:
    """Signed contributions for one paper, with availability and plain-language text."""
    result = compute_shap_matrix(model, feature_df, background_df)
    vector = result["values"][0]
    total = float(np.abs(vector).sum()) or 1.0
    medians = imputed_values(model)

    factors: List[Dict[str, Any]] = []
    for name, contribution in zip(FEATURE_COLUMNS, vector):
        meta, value = FEATURE_METADATA[name], raw_features.get(name)
        missing, share = is_missing(value), abs(contribution) / total
        if share < 0.005:
            direction, effect = "neutral", "had almost no effect on the score"
        elif contribution > 0:
            direction, effect = "increases_risk", "raised the score"
        else:
            direction, effect = "decreases_risk", "lowered the score"
        shown = format_feature_value(name, value)
        filled = format_feature_value(name, medians[name]) if missing and name in medians else None
        text = (
            f"This signal was unavailable. The model used {filled or 'a typical value'} instead, the median of its training "
            f"papers, which {effect}. This is not a measurement of this paper."
            if missing else f"{meta['plain_language'].rstrip('.')}: {shown}. This {effect}."
        )
        factors.append({
            "feature": name, "label": meta["label"], "group": meta["group"],
            "value": None if missing else float(value), "formatted_value": shown,
            "imputed": missing, "imputed_value": medians.get(name) if missing else None, "formatted_imputed_value": filled,
            "availability_status": "unavailable" if missing else provenance.get(name, {}).get("status", "retrieved"),
            "source": provenance.get(name, {}).get("source") or meta["source_name"],
            "description": meta["plain_language"],
            "contribution": round(float(contribution), 4), "abs_contribution": round(abs(float(contribution)), 4),
            "relative_share_pct": round(100 * share, 1), "direction": direction, "explanation": text,
        })
    factors.sort(key=lambda f: f["abs_contribution"], reverse=True)
    return {
        "method": result["method"],
        "unit": result["unit"],
        "base_value": round(result["base_value"], 4),
        # Contributions add up from the base value to this output, before calibration.
        "model_output": round(result["base_value"] + float(vector.sum()), 4),
        "schema_version": SCHEMA_VERSION,
        "factors": factors[:top_k],
        "all_factors": factors,
        "summary": _summarise(factors),
        "caveat": (
            "Contributions describe how the model used each signal. They do not show that a signal caused "
            "a retraction, and they are not evidence of misconduct."
        ),
    }


def _summarise(factors: List[Dict[str, Any]]) -> str:
    def top(direction: str) -> List[str]:
        return [f["label"].lower() for f in factors if f["direction"] == direction][:2]

    raised, lowered = top("increases_risk"), top("decreases_risk")
    parts = []
    if raised:
        parts.append(f"Raised most by {' and '.join(raised)}")
    if lowered:
        parts.append(f"{'lowered' if parts else 'Lowered'} most by {' and '.join(lowered)}")
    missing = sum(f["availability_status"] == "unavailable" for f in factors)
    text = ("; ".join(parts) + ".") if parts else "No signal moved the score noticeably."
    if missing:
        text += f" {missing} of {len(factors)} signals {'was' if missing == 1 else 'were'} unavailable and replaced by training medians."
    return text


# ---------------------------------------------------------------------------
# Risk categories
# ---------------------------------------------------------------------------

def classify_risk_score(risk_score: float, thresholds: Optional[Dict[str, float]] = None) -> Dict[str, Any]:
    """Map a 0-100 score to a category using the boundaries stored with the model."""
    limits = thresholds or DEFAULT_RISK_THRESHOLDS
    if risk_score >= limits["high_min"]:
        return {"risk_level": "High", "tone": "high",
                "guidance": "The signals resemble those of papers in the study that were later retracted. Check the paper and its sources by hand."}
    if risk_score >= limits["moderate_min"]:
        return {"risk_level": "Moderate", "tone": "moderate",
                "guidance": "Some signals resemble those of papers that were later retracted. Review the contributions below."}
    return {"risk_level": "Low", "tone": "low",
            "guidance": "The signals resemble those of papers that were not retracted. This does not certify the paper."}
