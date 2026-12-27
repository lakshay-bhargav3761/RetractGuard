"""Static figures for the notebooks, documentation and the figures endpoint."""

import os
from typing import Any, Dict, List

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import seaborn as sns
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler

from src.config import FEATURE_COLUMNS, FEATURE_METADATA, FIGURES_DIR
from src.features import signed_log1p

CONTROL, RETRACTED, ACCENT, MUTED = "#5b7c99", "#b5654a", "#2f5d8a", "#9aa3ad"
STYLE = {
    "figure.dpi": 100, "savefig.dpi": 160, "font.size": 9.5, "axes.titlesize": 11, "axes.titleweight": "bold",
    "axes.titlelocation": "left", "axes.spines.top": False, "axes.spines.right": False, "axes.edgecolor": "#c3c9d0",
    "axes.grid": True, "grid.color": "#e8ebee", "axes.axisbelow": True, "legend.frameon": False,
}


def _save(fig: plt.Figure, name: str) -> None:
    fig.savefig(os.path.join(FIGURES_DIR, name), bbox_inches="tight", facecolor="white")
    plt.close(fig)


def _label(name: str) -> str:
    return FEATURE_METADATA[name]["label"]


def _class_distribution(study, external):
    fig, ax = plt.subplots(figsize=(6.5, 3))
    for i, (name, df) in enumerate((("Study", study), ("External", external))):
        pos, neg = int(df.is_retracted.sum()), int((df.is_retracted == 0).sum())
        ax.barh(i, neg, color=CONTROL, label="Not retracted" if i == 0 else None)
        ax.barh(i, pos, left=neg, color=RETRACTED, label="Retracted" if i == 0 else None)
        ax.text(neg + pos, i, f"  {neg} + {pos}", va="center")
    ax.set_yticks([0, 1], ["Study", "External"])
    ax.set_xlabel("Papers")
    ax.margins(x=0.15)
    ax.set_title("Class distribution", pad=24)
    ax.legend(ncols=2, loc="lower left", bbox_to_anchor=(0, 1.0))
    _save(fig, "class_distribution.png")


def _reasons(study):
    reasons = study.loc[study.is_retracted == 1, "retraction_reason"].dropna().str.split(";").explode().str.strip(" +")
    top = reasons[reasons.str.len() > 2].value_counts().head(12)[::-1]
    fig, ax = plt.subplots(figsize=(7, 4.2))
    ax.barh(top.index, top.values, color=ACCENT)
    ax.set_title("Most common Retraction Watch reasons")
    ax.set_xlabel("Retracted study papers (a paper can have several reasons)")
    _save(fig, "retraction_reasons_barchart.png")


def _years(study):
    table = study.groupby(["publication_year", "is_retracted"]).size().unstack(fill_value=0)
    fig, ax = plt.subplots(figsize=(6.5, 3.4))
    ax.bar(table.index - 0.2, table[0], 0.4, color=CONTROL, label="Not retracted")
    ax.bar(table.index + 0.2, table[1], 0.4, color=RETRACTED, label="Retracted")
    ax.set_title("Study papers by publication year")
    ax.legend()
    _save(fig, "retractions_by_year.png")


def _missingness(study):
    rates = study.groupby("is_retracted")[FEATURE_COLUMNS].agg(lambda s: 100 * s.isna().mean()).T.sort_values(0)
    fig, ax = plt.subplots(figsize=(7, 4.6))
    pos = np.arange(len(rates))
    ax.barh(pos - 0.2, rates[0], 0.4, color=CONTROL, label="Not retracted")
    ax.barh(pos + 0.2, rates[1], 0.4, color=RETRACTED, label="Retracted")
    ax.set_yticks(pos, [_label(c) for c in rates.index])
    ax.set_xlabel("Missing (%)")
    ax.set_title("Missing data by class")
    ax.legend(loc="lower right")
    _save(fig, "missing_values_analysis.png")


def _distributions(study):
    fig, ax = plt.subplots(figsize=(5.5, 3.6))
    data = study.dropna(subset=["review_turnaround_days"])
    counts = data.is_retracted.value_counts()
    sns.boxplot(data=data, x="is_retracted", y="review_turnaround_days", hue="is_retracted", palette=[CONTROL, RETRACTED],
                width=0.45, legend=False, showfliers=False, ax=ax)
    ax.set_xticks([0, 1], [f"Not retracted\n(n={counts.get(0, 0)})", f"Retracted\n(n={counts.get(1, 0)})"])
    ax.set(xlabel="", ylabel="Received to accepted (days)")
    ax.set_title("Review time (outliers hidden)")
    _save(fig, "review_turnaround_boxplot.png")

    fig, axes = plt.subplots(1, 2, figsize=(9, 3.4), sharey=True)
    for ax, col in zip(axes, ("prior_citations_12m", "recent_citations_12m")):
        for label, color, name in ((0, CONTROL, "Not retracted"), (1, RETRACTED, "Retracted")):
            values = np.sort(np.log1p(study.loc[study.is_retracted == label, col].dropna()))
            ax.plot(np.expm1(values), np.arange(1, len(values) + 1) / len(values), color=color, lw=2, label=name)
        ax.set_xscale("symlog")
        ax.set_title(_label(col))
        ax.set_xlabel("Citations")
    axes[0].set_ylabel("Share of papers at or below")
    axes[0].legend()
    _save(fig, "citation_activity_comparison.png")

    fig, ax = plt.subplots(figsize=(8.5, 7))
    corr = study[FEATURE_COLUMNS].corr(method="spearman")
    corr.index = corr.columns = [_label(c) for c in FEATURE_COLUMNS]
    sns.heatmap(corr, mask=np.triu(np.ones_like(corr, dtype=bool)), annot=True, fmt=".2f", cmap="vlag", center=0,
                vmin=-1, vmax=1, annot_kws={"size": 7}, ax=ax, cbar_kws={"shrink": 0.6})
    ax.set_title("Spearman correlation between features")
    _save(fig, "feature_correlation_heatmap.png")


def _shrinkage(X, y):
    data = StandardScaler().fit_transform(signed_log1p(SimpleImputer(strategy="median").fit_transform(X)))
    alphas = np.logspace(-1, 2.3, 14)
    fig, axes = plt.subplots(1, 2, figsize=(10, 3.8), sharey=True)
    for ax, ratio, name in ((axes[0], 1.0, "L1"), (axes[1], 0.0, "L2")):
        path = [LogisticRegression(alpha=a, l1_ratio=ratio, solver="saga", max_iter=3000, tol=1e-3).fit(data, y).coef_[0] for a in alphas]
        ax.plot(alphas, path, lw=1.4)
        ax.set_xscale("log")
        ax.set(title=f"{name} penalty", xlabel="Regularisation strength")
    axes[0].set_ylabel("Standardised coefficient")
    _save(fig, "coefficient_shrinkage.png")


def _curves(metrics):
    fig, axes = plt.subplots(1, 2, figsize=(10.5, 4.3))
    for row in metrics["model_comparison"]:
        style = dict(color=ACCENT, lw=2.6, zorder=5) if row["selected"] else dict(
            color=MUTED, lw=1.1, ls="--" if row["kind"] == "baseline" else "-", alpha=0.8)
        name = row["model"] if row["selected"] or row["kind"] == "baseline" else None
        for ax, key, metric in ((axes[0], "roc", "roc_auc"), (axes[1], "pr", "pr_auc")):
            points = np.array(row["curves"][key])
            ax.plot(points[:, 0], points[:, 1], label=f"{name} ({row[metric]:.2f})" if name else None, **style)
    axes[0].plot([0, 1], [0, 1], color="#d5dade", lw=1)
    axes[0].set(title="ROC", xlabel="False positive rate", ylabel="True positive rate")
    axes[1].set(title="Precision-recall", xlabel="Recall", ylabel="Precision", ylim=(0, 1.02))
    axes[1].axhline(metrics["headline"]["prevalence"], color="#d5dade", lw=1)
    axes[0].legend(fontsize=8, loc="lower right")
    axes[1].legend(fontsize=8, loc="upper right")
    _save(fig, "pr_roc_curves.png")

    rows = [r for r in metrics["model_comparison"] if r["kind"] == "candidate"]
    fig, axes = plt.subplots(1, len(rows), figsize=(2.2 * len(rows), 2.5))
    for ax, row in zip(axes, rows):
        cm = row["confusion_matrix"]
        sns.heatmap([[cm["tn"], cm["fp"]], [cm["fn"], cm["tp"]]], annot=True, fmt="d", cmap="Blues", cbar=False, ax=ax,
                    xticklabels=["Not", "Retr."], yticklabels=["Not", "Retr."])
        ax.set_title(row["model"], fontsize=8.5)
        ax.set_xlabel("Predicted", fontsize=8)
    axes[0].set_ylabel("Actual", fontsize=8)
    fig.tight_layout()
    _save(fig, "confusion_matrices.png")

    fig, ax = plt.subplots(figsize=(5, 4.3))
    ax.plot([0, 1], [0, 1], color="#d5dade")
    for name, color in (("Uncalibrated", MUTED), ("Platt scaling", ACCENT)):
        cal = metrics["calibration"]["test"][name]
        ax.plot([p["predicted"] for p in cal["points"]], [p["observed"] for p in cal["points"]], "o-", color=color,
                label=f"{name} (Brier {cal['brier_score']:.3f})")
    ax.set(title="Calibration on the test set", xlabel="Mean predicted probability", ylabel="Observed retraction rate")
    ax.legend(loc="upper left")
    _save(fig, "calibration_curve.png")


def _shap(metrics):
    info = metrics["explainability"]
    rows = info["importance"][::-1]
    fig, ax = plt.subplots(figsize=(7, 4.4))
    ax.barh([r["label"] for r in rows], [r["mean_abs_shap"] for r in rows], color=ACCENT)
    ax.set(title="Global feature importance", xlabel=f"Mean |SHAP| ({info['unit']}, test papers)")
    _save(fig, "feature_importance.png")

    rng = np.random.default_rng(0)
    fig, ax = plt.subplots(figsize=(7.5, 4.8))
    dots = None
    for i, row in enumerate(info["summary"][::-1]):
        points = np.array([[v, np.nan if r is None else r] for v, r in row["points"]], dtype=float)
        dots = ax.scatter(points[:, 0], i + rng.uniform(-0.28, 0.28, len(points)), c=points[:, 1], cmap="viridis", s=8, vmin=0, vmax=1)
    ax.set_yticks(range(len(info["summary"])), [r["label"] for r in info["summary"][::-1]])
    ax.axvline(0, color=MUTED, lw=1)
    ax.set(title="SHAP summary", xlabel=f"Contribution to the score ({info['unit']})")
    fig.colorbar(dots, label="Feature value (percentile)")
    _save(fig, "shap_summary.png")

    fig, axes = plt.subplots(2, 3, figsize=(11, 6))
    for ax, row in zip(axes.ravel(), info["dependence"]):
        points = np.array(row["points"])
        ax.scatter(points[:, 0], points[:, 1], s=8, color=ACCENT, alpha=0.5)
        if points[:, 0].max() > 20:
            ax.set_xscale("symlog")
        ax.axhline(0, color=MUTED, lw=1)
        ax.set_title(row["label"], fontsize=9.5)
    fig.supylabel("SHAP contribution")
    fig.tight_layout()
    _save(fig, "shap_dependence.png")


def _validation(metrics):
    rows = metrics["validation"][::-1]
    fig, axes = plt.subplots(1, 2, figsize=(10, 3.4), sharey=True)
    for ax, key, title in ((axes[0], "roc_auc", "ROC-AUC"), (axes[1], "pr_auc", "PR-AUC")):
        for i, row in enumerate(rows):
            ax.plot(row["ci"][key], [i, i], color=ACCENT, lw=2)
            ax.plot(row[key], i, "o", color=ACCENT)
            if key == "pr_auc":
                ax.plot(row["prevalence"], i, "|", color=MUTED, ms=12)
        ax.set_title(f"{title} (95% interval)")
    axes[0].axvline(0.5, color=MUTED, lw=1, ls="--")
    axes[0].set_yticks(range(len(rows)), [r["name"] for r in rows])
    axes[1].set_xlabel("Grey tick: share of retracted papers")
    _save(fig, "validation_comparison.png")

    fig, ax = plt.subplots(figsize=(6, 3.4))
    for offset, (name, color) in zip((-0.2, 0.2), (("development", MUTED), ("test", ACCENT))):
        for i, row in enumerate(metrics["categories"][name]):
            if row["observed_rate"] is None:
                continue
            ax.bar(i + offset, row["observed_rate"], 0.36, color=color, label=name.capitalize() if i == 0 else None)
            ax.plot([i + offset] * 2, row["ci"], color="#3a4148", lw=1.2)
            ax.text(i + offset, row["ci"][1] + 0.01, f"n={row['papers']}", ha="center", fontsize=8)
    ax.set_xticks(range(3), ["Low", "Moderate", "High"])
    ax.set(title="Observed retraction rate by category", ylabel="Share retracted")
    ax.legend(loc="upper left")
    _save(fig, "risk_categories.png")


CATALOGUE = [
    ("class_distribution.png", "Class distribution", "Data"),
    ("retraction_reasons_barchart.png", "Retraction reasons", "Data"),
    ("retractions_by_year.png", "Papers by year", "Data"),
    ("missing_values_analysis.png", "Missing data by class", "Data"),
    ("review_turnaround_boxplot.png", "Review time", "Data"),
    ("citation_activity_comparison.png", "Citation activity", "Data"),
    ("feature_correlation_heatmap.png", "Feature correlation", "Data"),
    ("coefficient_shrinkage.png", "Regularisation paths", "Model"),
    ("pr_roc_curves.png", "ROC and precision-recall", "Model"),
    ("confusion_matrices.png", "Confusion matrices", "Model"),
    ("calibration_curve.png", "Calibration", "Model"),
    ("feature_importance.png", "Feature importance", "Explainability"),
    ("shap_summary.png", "SHAP summary", "Explainability"),
    ("shap_dependence.png", "SHAP dependence", "Explainability"),
    ("validation_comparison.png", "Validation settings", "Validation"),
    ("risk_categories.png", "Risk categories", "Validation"),
]


def generate_all(study: pd.DataFrame, external: pd.DataFrame, metrics: Dict[str, Any], X, y) -> List[Dict[str, str]]:
    """Draw every figure and return the catalogue served by the API."""
    os.makedirs(FIGURES_DIR, exist_ok=True)
    with plt.rc_context(STYLE):
        _class_distribution(study, external)
        _reasons(study)
        _years(study)
        _missingness(study)
        _distributions(study)
        _shrinkage(X, y)
        _curves(metrics)
        _shap(metrics)
        _validation(metrics)
    return [{"filename": f, "title": t, "category": c} for f, t, c in CATALOGUE]
