"""
RetractGuard Feature Schema, Engineering, Completeness & Genuine Explainability Module
Shared across offline training, evaluation, and live inference (DOI & PDF) to guarantee
100% schema parity and version compatibility.
"""

import logging
from typing import Dict, List, Any, Optional, Tuple

import numpy as np
import pandas as pd
import shap

from src.config import (
    SCHEMA_VERSION,
    FEATURE_COLUMNS,
    FEATURE_METADATA,
    DEFAULT_RISK_THRESHOLDS,
)

logger = logging.getLogger("RetractGuardFeatures")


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
            if val is None or (isinstance(val, float) and np.isnan(val)):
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
        if val is not None and not (isinstance(val, float) and np.isnan(val)):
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


def _fmt_item(
    key: str,
    value: Any,
    provenance: Dict[str, Any],
    unit_suffix: str = "",
    fmt_fn: Optional[Any] = None,
) -> Dict[str, Any]:
    meta = FEATURE_METADATA.get(key, {})
    prov = provenance.get(key, {})
    is_missing = value is None or (isinstance(value, float) and np.isnan(value))
    if is_missing:
        display_val = "Unavailable"
        status = "unavailable"
    else:
        display_val = fmt_fn(value) if fmt_fn else f"{value}{unit_suffix}"
        status = prov.get("status", "retrieved")

    return {
        "key": key,
        "label": meta.get("label", key),
        "value": None if is_missing else value,
        "display_value": display_val,
        "status": status,
        "source": prov.get("source") or meta.get("source_name", "Unavailable"),
        "calculation": meta.get("calculation", ""),
        "note": prov.get("note"),
    }


def group_signal_details(assembled: Dict[str, Any]) -> Dict[str, Any]:
    """
    Organize retrieved and calculated signals into three clean expandable sections:
    Author Signals, Citation Network, and Journal & Publication Metadata.
    """
    meta = assembled.get("metadata", {})
    raw = assembled.get("raw_features", {})
    prov = assembled.get("provenance", {})
    details = assembled.get("details", {})

    cite_detail = details.get("citation_activity", {})
    author_detail = details.get("author_history", {})
    journal_detail = details.get("journal_baseline", {})
    review_detail = details.get("peer_review", {})
    self_detail = details.get("self_citations", {})

    prior_ret = raw.get("prior_author_retractions")
    author_flag = "Prior Retraction Recorded" if (prior_ret is not None and prior_ret > 0) else (
        "No Prior Retractions Found" if prior_ret == 0 else "History Unavailable"
    )

    trend = cite_detail.get("citation_activity_trend", "unavailable")
    turnaround = raw.get("review_turnaround_days")

    return {
        "author_signals": {
            "summary_status": author_flag,
            "summary_tone": "danger" if (prior_ret and prior_ret > 0) else ("success" if prior_ret == 0 else "neutral"),
            "resolved_author_ids_count": len(author_detail.get("resolved_author_ids") or []),
            "authors_queried": author_detail.get("authors_queried", 0),
            "authors_truncated": bool(author_detail.get("authors_truncated", False)),
            "items": [
                _fmt_item("author_count", raw.get("author_count"), prov, fmt_fn=lambda v: f"{int(v)}"),
                _fmt_item("max_author_works", raw.get("max_author_works"), prov, fmt_fn=lambda v: f"{int(v):,}"),
                _fmt_item("mean_author_works", raw.get("mean_author_works"), prov, fmt_fn=lambda v: f"{float(v):.1f}"),
                _fmt_item("prior_author_retractions", raw.get("prior_author_retractions"), prov, fmt_fn=lambda v: f"{int(v)}"),
            ],
        },
        "citation_network": {
            "summary_status": f"Activity: {trend.capitalize()}" if trend != "unavailable" else "Citation History Unavailable",
            "summary_tone": "warning" if (raw.get("self_citation_ratio") is not None and raw["self_citation_ratio"] >= 0.25) else (
                "neutral" if trend == "unavailable" else "info"
            ),
            "citation_activity_trend": trend,
            "observation_windows": {
                "retrieval_date": cite_detail.get("retrieval_date"),
                "latest_window": cite_detail.get("latest_window"),
                "preceding_window": cite_detail.get("preceding_window"),
                "deduplicated_records_checked": cite_detail.get("deduplicated_records_checked", 0),
                "truncated_at_limit": bool(cite_detail.get("truncated_at_limit", False)),
                "api_reported_24m_total": cite_detail.get("api_reported_24m_total"),
            },
            "refs_checked": self_detail.get("refs_checked", 0),
            "items": [
                _fmt_item("cited_by_count", raw.get("cited_by_count"), prov, fmt_fn=lambda v: f"{int(v):,}"),
                _fmt_item("recent_citations_12m", raw.get("recent_citations_12m"), prov, fmt_fn=lambda v: f"{int(v):,}"),
                _fmt_item("prior_citations_12m", raw.get("prior_citations_12m"), prov, fmt_fn=lambda v: f"{int(v):,}"),
                _fmt_item(
                    "citation_activity_delta",
                    raw.get("citation_activity_delta"),
                    prov,
                    fmt_fn=lambda v: f"{int(v):+d} ({trend})",
                ),
                _fmt_item(
                    "self_citation_ratio",
                    raw.get("self_citation_ratio"),
                    prov,
                    fmt_fn=lambda v: f"{float(v) * 100:.1f}%",
                ),
                _fmt_item(
                    "coauthor_degree_centrality",
                    raw.get("coauthor_degree_centrality"),
                    prov,
                    fmt_fn=lambda v: f"{float(v):.4f}",
                ),
                _fmt_item(
                    "coauthor_clustering_coeff",
                    raw.get("coauthor_clustering_coeff"),
                    prov,
                    fmt_fn=lambda v: f"{float(v):.4f}",
                ),
            ],
        },
        "journal_metadata": {
            "summary_status": (
                f"{int(turnaround)}d Turnaround" if turnaround is not None else "Turnaround Unavailable"
            ),
            "summary_tone": "warning" if (turnaround is not None and turnaround < 14) else "neutral",
            "journal_name": meta.get("journal") or "Unavailable",
            "publisher": meta.get("publisher") or "Unavailable",
            "publication_year": meta.get("publication_year") or "Unavailable",
            "publication_date": meta.get("publication_date") or "Unavailable",
            "received_date": review_detail.get("received_date") or "Unavailable",
            "accepted_date": review_detail.get("accepted_date") or "Unavailable",
            "prior_journal_retractions": journal_detail.get("prior_journal_retractions"),
            "prior_journal_works": journal_detail.get("prior_journal_works"),
            "items": [
                _fmt_item(
                    "journal_retraction_rate",
                    raw.get("journal_retraction_rate"),
                    prov,
                    fmt_fn=lambda v: f"{float(v) * 100:.3f}%",
                ),
                _fmt_item(
                    "review_turnaround_days",
                    raw.get("review_turnaround_days"),
                    prov,
                    fmt_fn=lambda v: f"{int(v)} days",
                ),
                _fmt_item(
                    "is_open_access",
                    raw.get("is_open_access"),
                    prov,
                    fmt_fn=lambda v: "Open Access" if float(v) >= 0.5 else "Closed / Subscription",
                ),
            ],
        },
    }


def _unwrap_pipeline_and_estimator(model: Any) -> Tuple[Optional[Any], Any]:
    """
    Extract preprocessing steps and underlying classifier from sklearn/imblearn pipelines
    or CalibratedClassifierCV wrappers.
    """
    target = model
    # If CalibratedClassifierCV, inspect the first calibrated estimator
    if hasattr(target, "calibrated_classifiers_") and target.calibrated_classifiers_:
        cal = target.calibrated_classifiers_[0]
        target = getattr(cal, "estimator", getattr(cal, "base_estimator", target))

    if hasattr(target, "named_steps"):
        steps = list(target.named_steps.items())
        clf = steps[-1][1]
        preprocessors = [s for _, s in steps[:-1] if hasattr(s, "transform")]
        return preprocessors, clf

    return [], target


def _apply_preprocessors(preprocessors: List[Any], X_df: pd.DataFrame) -> np.ndarray:
    arr = X_df.values.astype(float)
    for step in preprocessors:
        arr = step.transform(arr)
    return arr


def _single_estimator_shap(
    estimator: Any,
    X_df: pd.DataFrame,
    background_df: Optional[pd.DataFrame] = None,
) -> Tuple[np.ndarray, str]:
    """Compute genuine SHAP values for a single pipeline or estimator."""
    preprocessors, clf = _unwrap_pipeline_and_estimator(estimator)
    X_proc = _apply_preprocessors(preprocessors, X_df)
    cls_name = type(clf).__name__

    # Tree-based models (XGBClassifier, RandomForestClassifier, DecisionTreeClassifier, GradientBoosting)
    if any(k in cls_name for k in ("XGB", "RandomForest", "DecisionTree", "GradientBoosting")):
        explainer = shap.TreeExplainer(clf)
        shap_vals = explainer.shap_values(X_proc)
        if isinstance(shap_vals, list):
            # Binary classifier returning [class0, class1]
            vals = np.asarray(shap_vals[1])[0]
        else:
            arr = np.asarray(shap_vals)
            if arr.ndim == 3:
                vals = arr[0, :, 1]
            else:
                vals = arr[0]
        return vals.astype(float), f"SHAP TreeExplainer ({cls_name})"

    # Linear models (LogisticRegression)
    if hasattr(clf, "coef_"):
        if background_df is not None and len(background_df) > 0:
            bg_proc = _apply_preprocessors(preprocessors, background_df)
        else:
            bg_proc = np.zeros_like(X_proc)
        explainer = shap.LinearExplainer(clf, bg_proc)
        shap_vals = explainer.shap_values(X_proc)
        vals = np.asarray(shap_vals)[0]
        return vals.astype(float), f"SHAP LinearExplainer ({cls_name})"

    # Ensemble VotingClassifier / StackingClassifier: decompose across base estimators
    if hasattr(clf, "estimators_"):
        sub_vals = []
        weights = getattr(clf, "weights", None) or [1.0] * len(clf.estimators_)
        for sub_est, w in zip(clf.estimators_, weights):
            v, _ = _single_estimator_shap(sub_est, X_df, background_df=background_df)
            sub_vals.append(v * float(w))
        avg_vals = np.sum(sub_vals, axis=0) / float(sum(weights))
        return avg_vals.astype(float), f"SHAP Ensemble Decomposition ({cls_name})"

    raise RuntimeError(f"Unsupported model type for SHAP explainability: {cls_name}")


def _format_feature_value_short(col: str, val: Optional[float]) -> str:
    if val is None or (isinstance(val, float) and np.isnan(val)):
        return "Unavailable"
    if col in ("author_count", "max_author_works", "prior_author_retractions", "cited_by_count", "recent_citations_12m", "prior_citations_12m", "review_turnaround_days"):
        return f"{int(round(val)):,}"
    if col == "citation_activity_delta":
        return f"{int(round(val)):+d}"
    if col == "mean_author_works":
        return f"{val:.1f}"
    if col == "self_citation_ratio":
        return f"{val * 100:.1f}%"
    if col == "journal_retraction_rate":
        return f"{val * 100:.3f}%"
    if col == "is_open_access":
        return "Open Access" if val >= 0.5 else "Closed Access"
    return f"{val:.4f}"


def compute_model_explanations(
    model: Any,
    feature_df: pd.DataFrame,
    raw_features: Dict[str, Any],
    provenance: Dict[str, Any],
    background_df: Optional[pd.DataFrame] = None,
    top_k: int = 8,
) -> Dict[str, Any]:
    """
    Generate genuine model-specific explanations (no hardcoded weights or fabricated values).
    Every explanation reports actual feature value, direction, contribution, availability status,
    and plain-language non-causal interpretation.
    """
    shap_vector, method_name = _single_estimator_shap(model, feature_df, background_df=background_df)
    total_abs = float(np.sum(np.abs(shap_vector))) or 1e-9

    items: List[Dict[str, Any]] = []
    for idx, col in enumerate(FEATURE_COLUMNS):
        contrib = float(shap_vector[idx])
        meta = FEATURE_METADATA.get(col, {})
        prov = provenance.get(col, {})
        raw_val = raw_features.get(col)
        is_missing = raw_val is None or (isinstance(raw_val, float) and np.isnan(raw_val))
        avail_status = "unavailable" if is_missing else prov.get("status", "retrieved")
        formatted_val = _format_feature_value_short(col, None if is_missing else float(raw_val))

        if abs(contrib) < 1e-4:
            direction = "neutral"
            dir_phrase = "had negligible effect on"
        elif contrib > 0:
            direction = "increases_risk"
            dir_phrase = "is associated with higher predicted retraction risk in"
        else:
            direction = "decreases_risk"
            dir_phrase = "is associated with lower predicted retraction risk in"

        if is_missing:
            simple_text = (
                f"{meta.get('label', col)} was unavailable from upstream sources; "
                f"median imputation was applied and {dir_phrase} the model's score."
            )
        else:
            simple_text = (
                f"Observed value ({formatted_val}) {dir_phrase} the trained model "
                f"(non-causal statistical association)."
            )

        items.append({
            "feature": col,
            "label": meta.get("label", col),
            "group": meta.get("group", "Other"),
            "value": None if is_missing else float(raw_val),
            "formatted_value": formatted_val,
            "availability_status": avail_status,
            "source": prov.get("source") or meta.get("source_name", "Unavailable"),
            "contribution": round(contrib, 4),
            "abs_contribution": round(abs(contrib), 4),
            "relative_share_pct": round(100.0 * abs(contrib) / total_abs, 1),
            "direction": direction,
            "explanation": simple_text,
        })

    items.sort(key=lambda x: x["abs_contribution"], reverse=True)
    return {
        "method": method_name,
        "unit": "log-odds SHAP contribution",
        "schema_version": SCHEMA_VERSION,
        "factors": items[:top_k],
        "all_factors": items,
    }


def classify_risk_score(
    risk_score: float,
    thresholds: Optional[Dict[str, float]] = None,
) -> Dict[str, Any]:
    """Classify a 0-100 calibrated risk score using documented operating thresholds."""
    t = thresholds or DEFAULT_RISK_THRESHOLDS
    high_min = float(t.get("high_min", 60.0))
    mod_max = float(t.get("moderate_max", 59.9))
    low_max = float(t.get("low_max", 29.9))

    if risk_score >= high_min:
        return {
            "risk_level": "High",
            "tone": "danger",
            "guidance": "Elevated statistical risk profile; manual editorial verification recommended. Not proof of misconduct.",
        }
    if risk_score > low_max:
        return {
            "risk_level": "Moderate",
            "tone": "warning",
            "guidance": "Moderate statistical risk indicators present; review individual feature sources and missingness. Not proof of misconduct.",
        }
    return {
        "risk_level": "Low",
        "tone": "success",
        "guidance": "Lower statistical risk profile relative to training cohort; still subject to data completeness and model limitations.",
    }
