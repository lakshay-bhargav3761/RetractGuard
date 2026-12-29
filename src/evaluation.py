"""Metrics, resampling, threshold rules and prevalence adjustment."""

from typing import Any, Callable, Dict, List, Optional

import numpy as np
from sklearn.metrics import (
    accuracy_score, average_precision_score, brier_score_loss, confusion_matrix, f1_score, log_loss,
    matthews_corrcoef, precision_recall_curve, precision_score, recall_score, roc_auc_score, roc_curve,
)


def binary_metrics(y: np.ndarray, p: np.ndarray, threshold: float) -> Dict[str, Any]:
    """Threshold and ranking metrics, always reported with the sample size and prevalence."""
    pred = (p >= threshold).astype(int)
    tn, fp, fn, tp = confusion_matrix(y, pred, labels=[0, 1]).ravel()
    values = {
        "accuracy": accuracy_score(y, pred),
        "precision": precision_score(y, pred, zero_division=0),
        "recall": recall_score(y, pred, zero_division=0),
        "f1": f1_score(y, pred, zero_division=0),
        "roc_auc": roc_auc_score(y, p),
        "pr_auc": average_precision_score(y, p),
        "mcc": matthews_corrcoef(y, pred),
        "brier_score": brier_score_loss(y, p),
        "log_loss": log_loss(y, np.clip(p, 1e-6, 1 - 1e-6), labels=[0, 1]),
        "prevalence": float(np.mean(y)),
        "threshold": threshold,
    }
    return {
        **{k: round(float(v), 4) for k, v in values.items()},
        "n": int(len(y)), "positives": int(np.sum(y)),
        "confusion_matrix": {"tn": int(tn), "fp": int(fp), "fn": int(fn), "tp": int(tp)},
    }


def cluster_bootstrap(
    y: np.ndarray, p: np.ndarray, groups: np.ndarray, threshold: float, rounds: int = 1000, seed: int = 42
) -> Dict[str, List[float]]:
    """95% intervals from resampling whole groups, because matched papers are not independent."""
    rng = np.random.default_rng(seed)
    labels, inverse = np.unique(groups, return_inverse=True)
    members = [np.flatnonzero(inverse == g) for g in range(len(labels))]
    draws: Dict[str, List[float]] = {k: [] for k in ("roc_auc", "pr_auc", "brier_score", "precision", "recall", "f1", "mcc", "accuracy")}
    for _ in range(rounds):
        idx = np.concatenate([members[g] for g in rng.integers(0, len(labels), len(labels))])
        yb, pb = y[idx], p[idx]
        if yb.min() == yb.max():
            continue
        hit = pb >= threshold
        tp, fp = np.sum(hit & (yb == 1)), np.sum(hit & (yb == 0))
        fn, tn = np.sum(~hit & (yb == 1)), np.sum(~hit & (yb == 0))
        draws["roc_auc"].append(roc_auc_score(yb, pb))
        draws["pr_auc"].append(average_precision_score(yb, pb))
        draws["brier_score"].append(np.mean((pb - yb) ** 2))
        draws["precision"].append(tp / (tp + fp) if tp + fp else 0.0)
        draws["recall"].append(tp / (tp + fn))
        draws["accuracy"].append((tp + tn) / len(yb))
        draws["f1"].append(2 * tp / (2 * tp + fp + fn))
        scale = np.sqrt(float((tp + fp) * (tp + fn) * (tn + fp) * (tn + fn)))
        draws["mcc"].append((tp * tn - fp * fn) / scale if scale else 0.0)
    return {k: [round(float(q), 4) for q in np.percentile(v, [2.5, 97.5])] for k, v in draws.items()}


def paired_difference(
    y: np.ndarray, p_a: np.ndarray, p_b: np.ndarray, groups: np.ndarray,
    metric: Callable = average_precision_score, rounds: int = 1000, seed: int = 42,
) -> Dict[str, Any]:
    """Bootstrap interval for metric(a) - metric(b) on the same resamples."""
    rng = np.random.default_rng(seed)
    labels, inverse = np.unique(groups, return_inverse=True)
    members = [np.flatnonzero(inverse == g) for g in range(len(labels))]
    diffs = []
    for _ in range(rounds):
        idx = np.concatenate([members[g] for g in rng.integers(0, len(labels), len(labels))])
        if y[idx].min() != y[idx].max():
            diffs.append(metric(y[idx], p_a[idx]) - metric(y[idx], p_b[idx]))
    low, high = np.percentile(diffs, [2.5, 97.5])
    return {"difference": round(float(metric(y, p_a) - metric(y, p_b)), 4), "ci": [round(float(low), 4), round(float(high), 4)]}


def wilson_interval(successes: int, n: int, z: float = 1.96) -> Optional[List[float]]:
    if n == 0:
        return None
    rate = successes / n
    centre = (rate + z * z / (2 * n)) / (1 + z * z / n)
    half = z * np.sqrt(rate * (1 - rate) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return [round(float(centre - half), 4), round(float(centre + half), 4)]


def best_f1_threshold(y: np.ndarray, p: np.ndarray) -> float:
    precision, recall, thresholds = precision_recall_curve(y, p)
    f1 = 2 * precision[:-1] * recall[:-1] / np.maximum(precision[:-1] + recall[:-1], 1e-12)
    return round(float(thresholds[int(np.argmax(f1))]), 4)


def derive_category_boundaries(y: np.ndarray, p: np.ndarray) -> Dict[str, float]:
    """
    Category boundaries on the 0-100 score, from out-of-fold predictions only.

    High starts at the lowest score above which the observed rate is at least twice the
    prevalence (at least 5% of papers). Moderate starts at the highest score below which the
    rate is at most 60% of the prevalence (at least 15% of papers).
    """
    prevalence, score = float(np.mean(y)), np.round(p * 100, 1)
    grid = np.arange(1, 100)
    high = [t for t in grid if np.mean(score >= t) >= 0.05 and np.mean(y[score >= t]) >= 2 * prevalence]
    low = [t for t in grid if np.mean(score < t) >= 0.15 and np.mean(y[score < t]) <= 0.6 * prevalence]
    high_min = float(min(high)) if high else float(np.ceil(np.percentile(score, 90)))
    moderate_min = float(max(low)) if low else float(np.floor(np.percentile(score, 33)))
    if moderate_min >= high_min:
        moderate_min = float(np.floor(high_min / 2))
    return {"moderate_min": moderate_min, "high_min": high_min}


def category_table(y: np.ndarray, p: np.ndarray, limits: Dict[str, float]) -> List[Dict[str, Any]]:
    score = np.round(p * 100, 1)
    rows = []
    for name, low, high in (
        ("Low", 0.0, limits["moderate_min"]), ("Moderate", limits["moderate_min"], limits["high_min"]),
        ("High", limits["high_min"], 100.1),
    ):
        inside = (score >= low) & (score < high)
        n, positives = int(inside.sum()), int(y[inside].sum())
        rows.append({
            "category": name, "score_min": low, "score_max": min(high, 100.0), "papers": n, "retracted": positives,
            "observed_rate": round(positives / n, 4) if n else None, "ci": wilson_interval(positives, n),
        })
    return rows


def adjust_for_prevalence(p: np.ndarray, sample_rate: float, population_rate: float) -> np.ndarray:
    """Shift matched-sample probabilities to a population base rate by rescaling the odds."""
    p = np.clip(np.asarray(p, dtype=float), 1e-9, 1 - 1e-9)
    odds = p / (1 - p) * (population_rate / (1 - population_rate)) / (sample_rate / (1 - sample_rate))
    return odds / (1 + odds)


def calibration_summary(y: np.ndarray, p: np.ndarray, bins: int = 8) -> Dict[str, Any]:
    """Reliability points and expected calibration error over equal-count bins."""
    edges = np.unique(np.quantile(p, np.linspace(0, 1, bins + 1)))
    which = np.clip(np.searchsorted(edges, p, side="right") - 1, 0, max(len(edges) - 2, 0))
    points, error = [], 0.0
    for b in np.unique(which):
        inside = which == b
        predicted, observed, n = float(p[inside].mean()), float(y[inside].mean()), int(inside.sum())
        points.append({"predicted": round(predicted, 4), "observed": round(observed, 4), "n": n,
                       "ci": wilson_interval(int(y[inside].sum()), n)})
        error += n / len(y) * abs(predicted - observed)
    return {
        "points": points, "expected_calibration_error": round(error, 4),
        "brier_score": round(float(brier_score_loss(y, p)), 4),
        "log_loss": round(float(log_loss(y, np.clip(p, 1e-6, 1 - 1e-6), labels=[0, 1])), 4),
        "mean_predicted": round(float(p.mean()), 4), "observed_rate": round(float(y.mean()), 4),
    }


def _thin(x: np.ndarray, y: np.ndarray, thresholds: np.ndarray, limit: int = 120) -> List[List[Optional[float]]]:
    keep = np.unique(np.linspace(0, len(x) - 1, min(limit, len(x))).astype(int))
    return [[round(float(x[i]), 4), round(float(y[i]), 4),
             round(float(thresholds[i]), 4) if np.isfinite(thresholds[i]) else None] for i in keep]


def curve_points(y: np.ndarray, p: np.ndarray) -> Dict[str, List[List[Optional[float]]]]:
    """
    ROC as [fpr, tpr, threshold] and PR as [recall, precision, threshold], thinned for the
    browser. The threshold is None at the end of a curve where nothing is flagged.
    """
    fpr, tpr, roc_cuts = roc_curve(y, p)
    precision, recall, pr_cuts = precision_recall_curve(y, p)
    precision[-1] = precision[-2]  # scikit-learn's closing point (recall 0, precision 1) is not an observation
    pr_cuts = np.append(pr_cuts, np.inf)
    return {"roc": _thin(fpr, tpr, roc_cuts), "pr": _thin(recall[::-1], precision[::-1], pr_cuts[::-1])}


def operating_points(y: np.ndarray, p: np.ndarray) -> List[List[float]]:
    """[threshold, true positives, false positives] at every whole-percent threshold."""
    return [[round(t / 100, 2), int(np.sum((p >= t / 100) & (y == 1))), int(np.sum((p >= t / 100) & (y == 0)))]
            for t in range(101)]


def score_histogram(y: np.ndarray, p: np.ndarray, width: int = 5) -> List[Dict[str, int]]:
    """Papers per class in equal bands of the 0-100 score, up to the highest occupied band."""
    band = np.minimum(np.round(p * 100, 1) // width, 100 // width - 1).astype(int)
    return [{"from": b * width, "to": (b + 1) * width, "retracted": int(np.sum((band == b) & (y == 1))),
             "not_retracted": int(np.sum((band == b) & (y == 0)))} for b in range(int(band.max()) + 1)]


def subgroup_performance(
    y: np.ndarray, p: np.ndarray, groups: np.ndarray, labels: np.ndarray, min_class: int = 10, rounds: int = 500
) -> List[Dict[str, Any]]:
    """Ranking performance per subgroup. Subgroups with too few papers of either class are listed without one."""
    rows = []
    for label in sorted(set(labels)):
        inside = labels == label
        n, positives = int(inside.sum()), int(y[inside].sum())
        row: Dict[str, Any] = {"group": str(label), "n": n, "positives": positives, "roc_auc": None, "ci": None}
        if min(positives, n - positives) >= min_class:
            row["roc_auc"] = round(float(roc_auc_score(y[inside], p[inside])), 4)
            row["ci"] = cluster_bootstrap(y[inside], p[inside], groups[inside], 0.5, rounds=rounds)["roc_auc"]
        rows.append(row)
    return rows


def deployment_estimates(categories: List[Dict[str, Any]], population_rate: float) -> List[Dict[str, Any]]:
    """
    What each category would mean at a realistic retraction rate.

    The likelihood ratio, P(category | retracted) / P(category | not retracted), does not depend
    on how many retracted papers the study contains. It is only transportable if study papers
    resemble the wider literature within each class, which matching does not guarantee.
    """
    positives = sum(c["retracted"] for c in categories)
    negatives = sum(c["papers"] - c["retracted"] for c in categories)
    odds, rows = population_rate / (1 - population_rate), []
    for c in categories:
        false = c["papers"] - c["retracted"]
        ratio = (c["retracted"] / positives) / (false / negatives) if false else None
        rows.append({
            "category": c["category"], "likelihood_ratio": round(ratio, 3) if ratio is not None else None,
            "estimated_rate": round(ratio * odds / (1 + ratio * odds), 7) if ratio is not None else None,
        })
    return rows
