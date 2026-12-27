"""
RetractGuard Training, Calibration, Validation & Evaluation Pipeline
Strictly leakage-free training over genuine Retraction Watch + matched OpenAlex/Crossref data:
- Stratified hold-out test split (untouched until final evaluation)
- Temporal validation split (earlier years -> later years)
- Group-aware cross-validation (StratifiedGroupKFold by Journal)
- SMOTE (inside training folds only) vs. class-weighted alternatives comparison
- Logistic Regression (Unregularized, L1 Lasso, L2 Ridge), Decision Tree (Unpruned & Pruned),
  Random Forest, XGBoost (Default & RandomizedSearchCV PR-AUC Tuned),
  Soft VotingClassifier, and StackingClassifier
- Out-of-fold probability calibration (CalibratedClassifierCV) & threshold validation
- Publication-grade EDA & evaluation figures in reports/figures/
- Versioned model bundle & honest evaluation JSON in models/
"""

import os
import json
import logging
from datetime import datetime, timezone
from typing import Dict, Any, List, Tuple

import joblib
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import seaborn as sns

from sklearn.model_selection import (
    train_test_split,
    StratifiedKFold,
    StratifiedGroupKFold,
    RandomizedSearchCV,
    cross_val_predict,
)
from sklearn.preprocessing import StandardScaler
from sklearn.impute import SimpleImputer
from sklearn.pipeline import Pipeline as SkPipeline
from sklearn.linear_model import LogisticRegression
from sklearn.tree import DecisionTreeClassifier
from sklearn.ensemble import RandomForestClassifier, VotingClassifier, StackingClassifier
from sklearn.calibration import CalibratedClassifierCV, calibration_curve
from sklearn.metrics import (
    precision_score,
    recall_score,
    f1_score,
    roc_auc_score,
    average_precision_score,
    brier_score_loss,
    confusion_matrix,
    precision_recall_curve,
    roc_curve,
)
import xgboost as xgb
import shap
from imblearn.over_sampling import SMOTE
from imblearn.pipeline import Pipeline as ImbPipeline

from src.config import (
    SCHEMA_VERSION,
    APP_VERSION,
    FEATURE_COLUMNS,
    FEATURE_METADATA,
    DEFAULT_RISK_THRESHOLDS,
    CORPUS_RAW_PATH,
    PROCESSED_FEATURES_PATH,
    MODEL_ARTIFACT_PATH,
    METRICS_JSON_PATH,
    FIGURES_DIR,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("RetractGuardTrainer")

os.makedirs(FIGURES_DIR, exist_ok=True)
os.makedirs(os.path.dirname(MODEL_ARTIFACT_PATH), exist_ok=True)

# Clean Obsidian-compatible publication chart theme
plt.rcParams.update({
    "figure.facecolor": "#131722",
    "axes.facecolor": "#171b26",
    "axes.edgecolor": "#313540",
    "axes.labelcolor": "#dfe2f1",
    "axes.titlecolor": "#dfe2f1",
    "xtick.color": "#c7c4d7",
    "ytick.color": "#c7c4d7",
    "text.color": "#dfe2f1",
    "grid.color": "#262a35",
    "grid.linestyle": "--",
    "grid.alpha": 0.8,
    "legend.facecolor": "#1c1f2a",
    "legend.edgecolor": "#464554",
    "font.family": "sans-serif",
    "font.sans-serif": ["DejaVu Sans", "Arial", "Helvetica"],
})


def _clean_reason_series(corpus_df: pd.DataFrame) -> pd.Series:
    if "Reason" not in corpus_df.columns:
        return pd.Series(dtype=str)
    s = (
        corpus_df[corpus_df["is_retracted"] == 1]["Reason"]
        .dropna()
        .astype(str)
        .str.split(";")
        .explode()
        .str.strip()
        .str.lstrip("+")
        .str.strip()
    )
    return s[s.str.len() > 2]


def generate_eda_figures(df: pd.DataFrame, corpus_df: pd.DataFrame) -> Dict[str, Any]:
    """Generate genuine EDA plots directly from the processed real dataset."""
    palette = ["#4edea3", "#ffb4ab"]

    # 1. Class Distribution
    counts = df["is_retracted"].value_counts().sort_index()
    fig, ax = plt.subplots(figsize=(7.5, 4.6), dpi=220)
    bars = ax.bar(
        ["Non-Retracted (Matched Controls)", "Retracted (Retraction Watch)"],
        [counts.get(0, 0), counts.get(1, 0)],
        color=palette,
        width=0.45,
        edgecolor="#464554",
    )
    ax.set_title("RetractGuard Corpus Class Distribution", fontsize=12, fontweight="bold", pad=12)
    ax.set_ylabel("Publication Count")
    for bar in bars:
        h = bar.get_height()
        ax.text(
            bar.get_x() + bar.get_width() / 2.0,
            h + max(1, len(df) * 0.015),
            f"{int(h)} ({h / max(1, len(df)) * 100:.1f}%)",
            ha="center",
            va="bottom",
            fontsize=9.5,
            fontweight="bold",
        )
    ax.set_ylim(0, max(counts.values) * 1.18)
    ax.grid(axis="y", alpha=0.5)
    fig.savefig(os.path.join(FIGURES_DIR, "class_distribution.png"), bbox_inches="tight")
    plt.close(fig)

    # 2. Retraction Reasons Barchart
    reasons = _clean_reason_series(corpus_df)
    if len(reasons) > 0:
        top_reasons = reasons.value_counts().head(10)
        fig, ax = plt.subplots(figsize=(9, 5), dpi=220)
        bars = ax.barh(top_reasons.index[::-1], top_reasons.values[::-1], color="#8083ff", edgecolor="#464554")
        ax.set_title("Top Retraction Watch Reason Categories in Corpus", fontsize=12, fontweight="bold", pad=12)
        ax.set_xlabel("Occurrences in Retracted Sample")
        for bar in bars:
            w = bar.get_width()
            ax.text(w + 0.3, bar.get_y() + bar.get_height() / 2.0, f"{int(w)}", va="center", fontsize=8.5)
        ax.grid(axis="x", alpha=0.5)
        fig.savefig(os.path.join(FIGURES_DIR, "retraction_reasons_barchart.png"), bbox_inches="tight")
        plt.close(fig)

    # 3. Retractions by Publication Year
    if "PublicationYear" in df.columns:
        ret_yr = df[df["is_retracted"] == 1]["PublicationYear"].dropna().astype(int).value_counts().sort_index()
        ctrl_yr = df[df["is_retracted"] == 0]["PublicationYear"].dropna().astype(int).value_counts().sort_index()
        years = sorted(set(ret_yr.index).union(set(ctrl_yr.index)))
        fig, ax = plt.subplots(figsize=(8.5, 4.6), dpi=220)
        x = np.arange(len(years))
        w = 0.36
        ax.bar(x - w / 2, [ctrl_yr.get(y, 0) for y in years], width=w, color="#4edea3", label="Matched Controls (0)")
        ax.bar(x + w / 2, [ret_yr.get(y, 0) for y in years], width=w, color="#ffb4ab", label="Retracted (1)")
        ax.set_xticks(x)
        ax.set_xticklabels([str(y) for y in years])
        ax.set_title("Matched Corpus Distribution by Publication Year", fontsize=12, fontweight="bold", pad=12)
        ax.set_xlabel("Publication Year")
        ax.set_ylabel("Paper Count")
        ax.legend()
        ax.grid(axis="y", alpha=0.5)
        fig.savefig(os.path.join(FIGURES_DIR, "retractions_by_year.png"), bbox_inches="tight")
        plt.close(fig)

    # 4. Missing-Value Analysis across Real Retrieved Features
    miss_pct = (df[FEATURE_COLUMNS].isna().mean() * 100.0).sort_values(ascending=True)
    fig, ax = plt.subplots(figsize=(9, 5.2), dpi=220)
    labels = [FEATURE_METADATA[c]["label"] for c in miss_pct.index]
    bar_colors = ["#ffb4ab" if v > 30 else ("#f59e0b" if v > 5 else "#4edea3") for v in miss_pct.values]
    bars = ax.barh(labels, miss_pct.values, color=bar_colors, edgecolor="#464554")
    ax.set_title("Real-Data Missingness Audit Across Engineered Features", fontsize=12, fontweight="bold", pad=12)
    ax.set_xlabel("Missing Values (%)")
    ax.set_xlim(0, max(15.0, float(miss_pct.max()) * 1.18))
    for bar in bars:
        w = bar.get_width()
        ax.text(w + 0.8, bar.get_y() + bar.get_height() / 2.0, f"{w:.1f}%", va="center", fontsize=8.5)
    ax.grid(axis="x", alpha=0.5)
    fig.savefig(os.path.join(FIGURES_DIR, "missing_values_analysis.png"), bbox_inches="tight")
    plt.close(fig)

    # 5. Peer-Review Turnaround Distribution (only genuine non-missing records)
    turn_df = df[df["review_turnaround_days"].notna()][["is_retracted", "review_turnaround_days"]].copy()
    fig, ax = plt.subplots(figsize=(8, 4.8), dpi=220)
    if len(turn_df) >= 5 and turn_df["is_retracted"].nunique() == 2:
        sns.boxplot(x="is_retracted", y="review_turnaround_days", hue="is_retracted", data=turn_df, palette=palette, ax=ax, width=0.4, legend=False)
        ax.set_xticks([0, 1])
        ax.set_xticklabels([f"Non-Retracted (n={int((turn_df['is_retracted']==0).sum())})", f"Retracted (n={int((turn_df['is_retracted']==1).sum())})"])
        ax.set_title("Verified Crossref Peer-Review Turnaround Distribution", fontsize=12, fontweight="bold", pad=12)
        ax.set_ylabel("Received-to-Accepted Days")
        ax.set_xlabel("Publication Status (Excludes Unavailable Dates)")
    else:
        ax.text(0.5, 0.5, f"Insufficient genuine Crossref turnaround pairs (n={len(turn_df)})", ha="center", va="center", transform=ax.transAxes)
        ax.set_title("Verified Crossref Peer-Review Turnaround Distribution", fontsize=12, fontweight="bold", pad=12)
    ax.grid(axis="y", alpha=0.5)
    fig.savefig(os.path.join(FIGURES_DIR, "review_turnaround_boxplot.png"), bbox_inches="tight")
    plt.close(fig)

    # 6. Observed 12-Month Citation Activity Comparison (New Feature Definition)
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12.5, 4.8), dpi=220)
    cit_df = df[df["recent_citations_12m"].notna() & df["prior_citations_12m"].notna()].copy()
    if len(cit_df) > 0:
        for cls_val, lbl, clr in [(0, "Non-Retracted", "#4edea3"), (1, "Retracted", "#ffb4ab")]:
            sub = cit_df[cit_df["is_retracted"] == cls_val]
            vals = np.log1p(sub["recent_citations_12m"].values)
            if len(vals) > 2 and np.std(vals) > 0:
                sns.kdeplot(vals, ax=ax1, label=f"{lbl} (n={len(sub)})", color=clr, fill=True, alpha=0.3, linewidth=2)
        ax1.set_title("Latest 12-Month Observed Citations (log1p)", fontsize=11, fontweight="bold")
        ax1.set_xlabel("log(1 + recent_citations_12m)")
        ax1.set_ylabel("Density")
        ax1.legend()
        ax1.grid(alpha=0.4)

        # Trend breakdown stacked bar by class
        if "citation_activity_trend" in cit_df.columns:
            trend_order = ["increasing", "stable", "decreasing"]
            ct = pd.crosstab(cit_df["is_retracted"], cit_df["citation_activity_trend"], normalize="index") * 100.0
            for t in trend_order:
                if t not in ct.columns:
                    ct[t] = 0.0
            ct = ct[trend_order]
            bottom = np.zeros(len(ct))
            trend_colors = {"increasing": "#8083ff", "stable": "#4edea3", "decreasing": "#f59e0b"}
            x_lbls = ["Non-Retracted" if idx == 0 else "Retracted" for idx in ct.index]
            for t in trend_order:
                vals = ct[t].values
                ax2.bar(x_lbls, vals, bottom=bottom, label=t.capitalize(), color=trend_colors[t], width=0.45)
                bottom += vals
            ax2.set_title("12m vs. Preceding 12m Activity Trend (%)", fontsize=11, fontweight="bold")
            ax2.set_ylabel("Share of Papers (%)")
            ax2.legend()
            ax2.grid(axis="y", alpha=0.4)

    fig.suptitle("Observation-Based Citation Activity (Equal 12-Month OpenAlex Windows)", fontsize=12.5, fontweight="bold", y=1.02)
    fig.savefig(os.path.join(FIGURES_DIR, "citation_activity_comparison.png"), bbox_inches="tight")
    plt.close(fig)

    # 7. Feature Correlation Heatmap
    fig, ax = plt.subplots(figsize=(10.5, 8.5), dpi=220)
    corr = df[FEATURE_COLUMNS].corr()
    mask = np.triu(np.ones_like(corr, dtype=bool))
    sns.heatmap(
        corr,
        mask=mask,
        annot=True,
        fmt=".2f",
        cmap="coolwarm",
        center=0,
        vmin=-0.8,
        vmax=0.8,
        ax=ax,
        cbar_kws={"shrink": 0.8},
        annot_kws={"size": 7.5},
    )
    ax.set_title("Engineered Bibliometric & Network Feature Correlation Matrix", fontsize=12, fontweight="bold", pad=12)
    plt.xticks(rotation=40, ha="right", fontsize=8.5)
    plt.yticks(fontsize=8.5)
    fig.savefig(os.path.join(FIGURES_DIR, "feature_correlation_heatmap.png"), bbox_inches="tight")
    plt.close(fig)

    missing_summary = {
        col: {
            "missing_count": int(df[col].isna().sum()),
            "missing_pct": round(float(df[col].isna().mean() * 100.0), 1),
        }
        for col in FEATURE_COLUMNS
    }
    return missing_summary


def _eval_binary(y_true: np.ndarray, y_prob: np.ndarray, threshold: float = 0.5) -> Dict[str, float]:
    y_pred = (y_prob >= threshold).astype(int)
    return {
        "precision": round(float(precision_score(y_true, y_pred, zero_division=0)), 4),
        "recall": round(float(recall_score(y_true, y_pred, zero_division=0)), 4),
        "f1": round(float(f1_score(y_true, y_pred, zero_division=0)), 4),
        "roc_auc": round(float(roc_auc_score(y_true, y_prob)), 4),
        "pr_auc": round(float(average_precision_score(y_true, y_prob)), 4),
        "brier_score": round(float(brier_score_loss(y_true, y_prob)), 4),
    }


def _find_optimal_f1_threshold(y_true: np.ndarray, oof_probs: np.ndarray) -> float:
    precisions, recalls, thresholds = precision_recall_curve(y_true, oof_probs)
    best_t = 0.5
    best_f1 = -1.0
    for p, r, t in zip(precisions[:-1], recalls[:-1], thresholds):
        if p + r > 0:
            f1 = 2 * p * r / (p + r)
            if f1 > best_f1:
                best_f1 = f1
                best_t = float(t)
    return round(best_t, 4)


def run_training_pipeline() -> Dict[str, Any]:
    if not os.path.exists(PROCESSED_FEATURES_PATH):
        raise FileNotFoundError(
            f"Processed real dataset not found at {PROCESSED_FEATURES_PATH}. "
            "Run build_real_dataset() in src.data_pipeline first."
        )

    df = pd.read_csv(PROCESSED_FEATURES_PATH)
    corpus_df = pd.read_csv(CORPUS_RAW_PATH) if os.path.exists(CORPUS_RAW_PATH) else df.copy()

    # Validate required columns and drop invalid labels
    df = df.dropna(subset=["is_retracted"]).drop_duplicates(subset=["OriginalPaperDOI"]).reset_index(drop=True)
    df["is_retracted"] = df["is_retracted"].astype(int)

    logger.info(
        f"Training corpus loaded: {len(df)} unique real papers "
        f"(Retracted={int(df['is_retracted'].sum())}, Controls={int((df['is_retracted']==0).sum())})"
    )

    missing_summary = generate_eda_figures(df, corpus_df)

    X = df[FEATURE_COLUMNS].copy()
    y = df["is_retracted"].values
    groups = df["Journal"].fillna("Unknown_Journal").astype(str).values
    years = df["PublicationYear"].fillna(2020).astype(int).values

    # 1. Leakage-free Stratified 80/20 Hold-Out Split (Test set untouched until final evaluation!)
    X_train, X_test, y_train, y_test, g_train, g_test, yr_train, yr_test = train_test_split(
        X, y, groups, years, test_size=0.20, random_state=42, stratify=y
    )

    # Guard against asymmetric missingness caused by upstream API daily quota limits
    asymmetric_masked_features: List[str] = []
    for col in FEATURE_COLUMNS:
        m0 = float(X_train.loc[y_train == 0, col].isna().mean())
        m1 = float(X_train.loc[y_train == 1, col].isna().mean())
        if abs(m0 - m1) > 0.45 and max(m0, m1) > 0.70:
            asymmetric_masked_features.append(col)
            X_train[col] = np.nan
            X_test[col] = np.nan
            X[col] = np.nan
    if asymmetric_masked_features:
        logger.warning(
            f"Masked {asymmetric_masked_features} in training/eval due to >45% class-asymmetric "
            "missingness (prevents models from exploiting API-quota imputation constants)."
        )

    pos_count = int(y_train.sum())
    neg_count = int((y_train == 0).sum())
    scale_pos_weight = float(neg_count) / float(max(1, pos_count))
    cv_strat = StratifiedKFold(n_splits=5, shuffle=True, random_state=42)

    # 2. L1 vs L2 Regularization Shrinkage Plot (fitted strictly on X_train)
    X_tr_scaled = StandardScaler().fit_transform(SimpleImputer(strategy="median", keep_empty_features=True).fit_transform(X_train))
    alphas = np.logspace(-2, 2, 16)
    l1_coefs, l2_coefs = [], []
    for a in alphas:
        m1 = LogisticRegression(alpha=float(a), l1_ratio=1.0, solver="saga", class_weight="balanced", max_iter=4000, random_state=42)
        m1.fit(X_tr_scaled, y_train)
        l1_coefs.append(m1.coef_[0])

        m2 = LogisticRegression(alpha=float(a), l1_ratio=0.0, solver="lbfgs", class_weight="balanced", max_iter=1000, random_state=42)
        m2.fit(X_tr_scaled, y_train)
        l2_coefs.append(m2.coef_[0])

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13.5, 5), dpi=220)
    ax1.plot(alphas, l1_coefs, linewidth=1.6)
    ax1.set_xscale("log")
    ax1.set_title("L1 Lasso Coefficient Shrinkage (Feature Sparsity)", fontsize=11, fontweight="bold")
    ax1.set_xlabel("Regularization Strength (1 / C)")
    ax1.set_ylabel("Standardized Coefficient")
    ax1.grid(alpha=0.4)

    ax2.plot(alphas, l2_coefs, linewidth=1.6)
    ax2.set_xscale("log")
    ax2.set_title("L2 Ridge Coefficient Shrinkage (Collinearity Attenuation)", fontsize=11, fontweight="bold")
    ax2.set_xlabel("Regularization Strength (1 / C)")
    ax2.set_ylabel("Standardized Coefficient")
    ax2.grid(alpha=0.4)
    fig.savefig(os.path.join(FIGURES_DIR, "coefficient_shrinkage.png"), bbox_inches="tight")
    plt.close(fig)

    # 3. Compare SMOTE vs Class-Weighted Imbalance Handling via 5-Fold Stratified CV on Training Set
    smote_k = min(5, max(1, pos_count - 1))
    xgb_smote_pipe = ImbPipeline([
        ("imputer", SimpleImputer(strategy="median", keep_empty_features=True)),
        ("smote", SMOTE(k_neighbors=smote_k, random_state=42)),
        ("classifier", xgb.XGBClassifier(
            n_estimators=100, max_depth=3, learning_rate=0.06,
            subsample=0.85, colsample_bytree=0.85, reg_alpha=0.5, reg_lambda=2.0,
            eval_metric="logloss", random_state=42, n_jobs=1,
        )),
    ])
    xgb_weighted_pipe = SkPipeline([
        ("imputer", SimpleImputer(strategy="median", keep_empty_features=True)),
        ("classifier", xgb.XGBClassifier(
            n_estimators=100, max_depth=3, learning_rate=0.06,
            subsample=0.85, colsample_bytree=0.85, reg_alpha=0.5, reg_lambda=2.0,
            scale_pos_weight=scale_pos_weight,
            eval_metric="logloss", random_state=42, n_jobs=1,
        )),
    ])

    oof_smote = cross_val_predict(xgb_smote_pipe, X_train, y_train, cv=cv_strat, method="predict_proba")[:, 1]
    oof_weighted = cross_val_predict(xgb_weighted_pipe, X_train, y_train, cv=cv_strat, method="predict_proba")[:, 1]
    smote_cv_pr = float(average_precision_score(y_train, oof_smote))
    weighted_cv_pr = float(average_precision_score(y_train, oof_weighted))
    use_smote_for_xgb = smote_cv_pr >= weighted_cv_pr

    imbalance_comparison = {
        "smote_in_fold_cv_pr_auc": round(smote_cv_pr, 4),
        "smote_in_fold_cv_roc_auc": round(float(roc_auc_score(y_train, oof_smote)), 4),
        "class_weighted_cv_pr_auc": round(weighted_cv_pr, 4),
        "class_weighted_cv_roc_auc": round(float(roc_auc_score(y_train, oof_weighted)), 4),
        "selected_strategy": "SMOTE (inside training folds)" if use_smote_for_xgb else "Class-Weighted (scale_pos_weight)",
    }
    logger.info(f"Imbalance comparison (Train CV PR-AUC): SMOTE={smote_cv_pr:.4f}, Weighted={weighted_cv_pr:.4f}")

    # 4. Build All Candidate Models (Strict In-Fold Preprocessing)
    lr_unreg = SkPipeline([
        ("imputer", SimpleImputer(strategy="median", keep_empty_features=True)),
        ("scaler", StandardScaler()),
        ("classifier", LogisticRegression(alpha=1e-4, l1_ratio=0.0, solver="lbfgs", class_weight="balanced", max_iter=1500, random_state=42)),
    ])
    lr_l1 = ImbPipeline([
        ("imputer", SimpleImputer(strategy="median", keep_empty_features=True)),
        ("scaler", StandardScaler()),
        ("smote", SMOTE(k_neighbors=smote_k, random_state=42)),
        ("classifier", LogisticRegression(alpha=2.5, l1_ratio=1.0, solver="saga", max_iter=4000, random_state=42)),
    ])
    lr_l2 = SkPipeline([
        ("imputer", SimpleImputer(strategy="median", keep_empty_features=True)),
        ("scaler", StandardScaler()),
        ("classifier", LogisticRegression(alpha=2.0, l1_ratio=0.0, solver="lbfgs", class_weight="balanced", max_iter=1500, random_state=42)),
    ])
    dt_unpruned = SkPipeline([
        ("imputer", SimpleImputer(strategy="median", keep_empty_features=True)),
        ("classifier", DecisionTreeClassifier(max_depth=None, min_samples_split=2, class_weight="balanced", random_state=42)),
    ])
    dt_pruned = SkPipeline([
        ("imputer", SimpleImputer(strategy="median", keep_empty_features=True)),
        ("classifier", DecisionTreeClassifier(max_depth=4, min_samples_leaf=5, ccp_alpha=0.012, class_weight="balanced", random_state=42)),
    ])
    rf_model = ImbPipeline([
        ("imputer", SimpleImputer(strategy="median", keep_empty_features=True)),
        ("smote", SMOTE(k_neighbors=smote_k, random_state=42)),
        ("classifier", RandomForestClassifier(n_estimators=200, max_depth=5, min_samples_leaf=3, max_features="sqrt", random_state=42)),
    ])

    # XGBoost Default + RandomizedSearchCV PR-AUC Tuned
    if use_smote_for_xgb:
        xgb_default = ImbPipeline([
            ("imputer", SimpleImputer(strategy="median", keep_empty_features=True)),
            ("smote", SMOTE(k_neighbors=smote_k, random_state=42)),
            ("classifier", xgb.XGBClassifier(n_estimators=100, max_depth=4, learning_rate=0.08, eval_metric="logloss", random_state=42, n_jobs=1)),
        ])
    else:
        xgb_default = SkPipeline([
            ("imputer", SimpleImputer(strategy="median", keep_empty_features=True)),
            ("classifier", xgb.XGBClassifier(n_estimators=100, max_depth=4, learning_rate=0.08, scale_pos_weight=scale_pos_weight, eval_metric="logloss", random_state=42, n_jobs=1)),
        ])

    param_dist = {
        "classifier__max_depth": [2, 3, 4],
        "classifier__learning_rate": [0.03, 0.05, 0.08, 0.12],
        "classifier__n_estimators": [80, 120, 160],
        "classifier__subsample": [0.75, 0.85, 1.0],
        "classifier__colsample_bytree": [0.7, 0.85, 1.0],
        "classifier__min_child_weight": [1, 2, 3, 5],
        "classifier__gamma": [0.0, 0.1, 0.3],
        "classifier__reg_alpha": [0.1, 0.5, 1.0, 2.0],
        "classifier__reg_lambda": [1.0, 2.5, 5.0],
    }
    search = RandomizedSearchCV(
        xgb_default,
        param_distributions=param_dist,
        n_iter=25,
        scoring="average_precision",
        cv=cv_strat,
        random_state=42,
        n_jobs=1,
    )
    search.fit(X_train, y_train)
    xgb_tuned = search.best_estimator_
    xgb_best_params = {k.replace("classifier__", ""): v for k, v in search.best_params_.items()}
    logger.info(f"XGBoost RandomizedSearchCV best 5-Fold PR-AUC: {search.best_score_:.4f} | params={xgb_best_params}")

    # Soft Voting Classifier vs. Genuine Stacking Classifier
    voting_clf = VotingClassifier(
        estimators=[("lr_l2", lr_l2), ("rf", rf_model), ("xgb_tuned", xgb_tuned)],
        voting="soft",
    )
    stacking_clf = StackingClassifier(
        estimators=[("lr_l2", lr_l2), ("rf", rf_model), ("xgb_tuned", xgb_tuned)],
        final_estimator=LogisticRegression(alpha=1.0, l1_ratio=0.0, class_weight="balanced", max_iter=1000, random_state=42),
        cv=cv_strat,
        stack_method="predict_proba",
        passthrough=False,
    )

    candidate_models: Dict[str, Any] = {
        "Logistic Regression (Unregularized)": lr_unreg,
        "Logistic Regression (L1 Lasso)": lr_l1,
        "Logistic Regression (L2 Ridge)": lr_l2,
        "Decision Tree (Unpruned)": dt_unpruned,
        "Decision Tree (Pruned & Regularized)": dt_pruned,
        "Random Forest (Bagging)": rf_model,
        "XGBoost (Default)": xgb_default,
        "XGBoost (Tuned & Regularized)": xgb_tuned,
        "Soft Voting Ensemble": voting_clf,
        "Stacking Ensemble (Meta-Learner)": stacking_clf,
    }

    # Fit all candidates strictly on X_train, select thresholds from OOF CV predictions on X_train
    model_rows: List[Dict[str, Any]] = []
    test_curves: Dict[str, Dict[str, Any]] = {}
    fitted_models: Dict[str, Any] = {}
    oof_thresholds: Dict[str, float] = {}

    for name, est in candidate_models.items():
        oof_probs = cross_val_predict(est, X_train, y_train, cv=cv_strat, method="predict_proba")[:, 1]
        cv_metrics = _eval_binary(y_train, oof_probs, threshold=0.5)
        opt_thresh = _find_optimal_f1_threshold(y_train, oof_probs)
        oof_thresholds[name] = opt_thresh

        est.fit(X_train, y_train)
        fitted_models[name] = est

        # Untouched Hold-Out Test Evaluation
        test_probs = est.predict_proba(X_test)[:, 1]
        test_metrics_default = _eval_binary(y_test, test_probs, threshold=0.5)
        test_metrics_opt = _eval_binary(y_test, test_probs, threshold=opt_thresh)

        model_rows.append({
            "model": name,
            "cv_pr_auc": cv_metrics["pr_auc"],
            "cv_roc_auc": cv_metrics["roc_auc"],
            "precision": test_metrics_opt["precision"],
            "recall": test_metrics_opt["recall"],
            "f1": test_metrics_opt["f1"],
            "roc_auc": test_metrics_opt["roc_auc"],
            "pr_auc": test_metrics_opt["pr_auc"],
            "brier_score": test_metrics_opt["brier_score"],
            "oof_threshold": opt_thresh,
            "f1_at_0_50": test_metrics_default["f1"],
        })

        p_curve, r_curve, _ = precision_recall_curve(y_test, test_probs)
        fpr, tpr, _ = roc_curve(y_test, test_probs)
        test_curves[name] = {
            "precision": p_curve,
            "recall": r_curve,
            "fpr": fpr,
            "tpr": tpr,
            "pr_auc": test_metrics_opt["pr_auc"],
            "roc_auc": test_metrics_opt["roc_auc"],
            "y_prob": test_probs,
            "y_pred": (test_probs >= opt_thresh).astype(int),
        }

    results_df = pd.DataFrame(model_rows).sort_values("pr_auc", ascending=False).reset_index(drop=True)
    logger.info("\nUntouched Test Set Benchmark:\n" + results_df[["model", "precision", "recall", "f1", "roc_auc", "pr_auc", "brier_score"]].to_string(index=False))

    # 5. Select Winning Regularized/Ensemble Model by Training CV PR-AUC (test set remains untouched!)
    deploy_candidates = [
        r for r in model_rows
        if r["model"] not in ("Logistic Regression (Unregularized)", "Decision Tree (Unpruned)")
    ]
    cv_sorted = pd.DataFrame(deploy_candidates).sort_values("cv_pr_auc", ascending=False).reset_index(drop=True)
    winning_name = str(cv_sorted.iloc[0]["model"])
    winning_raw_pipeline = fitted_models[winning_name]
    logger.info(f"Selected winning model by 5-Fold CV PR-AUC (without test snooping): {winning_name}")

    # 6. Probability Calibration (CalibratedClassifierCV fitted strictly on X_train via CV)
    calibrated_model = CalibratedClassifierCV(
        estimator=winning_raw_pipeline,
        method="sigmoid",
        cv=cv_strat,
    )
    calibrated_model.fit(X_train, y_train)

    oof_cal_probs = cross_val_predict(calibrated_model, X_train, y_train, cv=cv_strat, method="predict_proba")[:, 1]
    oof_uncal_probs = cross_val_predict(winning_raw_pipeline, X_train, y_train, cv=cv_strat, method="predict_proba")[:, 1]
    test_cal_probs = calibrated_model.predict_proba(X_test)[:, 1]
    test_uncal_probs = winning_raw_pipeline.predict_proba(X_test)[:, 1]

    cal_eval_test = _eval_binary(y_test, test_cal_probs, threshold=0.5)
    cal_eval_oof = _eval_binary(y_train, oof_cal_probs, threshold=0.5)

    # Validate Operating Thresholds (0-29 Low, 30-59 Moderate, 60-100 High) on OOF Validation Predictions
    band_stats = []
    for label, lo, hi in [
        ("Low (0-29)", 0.0, 0.30),
        ("Moderate (30-59)", 0.30, 0.60),
        ("High (60-100)", 0.60, 1.01),
    ]:
        mask_oof = (oof_cal_probs >= lo) & (oof_cal_probs < hi)
        mask_test = (test_cal_probs >= lo) & (test_cal_probs < hi)
        band_stats.append({
            "band": label,
            "oof_count": int(mask_oof.sum()),
            "oof_observed_retraction_rate": round(float(y_train[mask_oof].mean()), 4) if mask_oof.sum() > 0 else None,
            "test_count": int(mask_test.sum()),
            "test_observed_retraction_rate": round(float(y_test[mask_test].mean()), 4) if mask_test.sum() > 0 else None,
        })

    cutoff_validation = {}
    for cutoff in (0.30, 0.50, 0.60):
        cutoff_validation[f"cutoff_{int(cutoff*100)}"] = {
            "oof": _eval_binary(y_train, oof_cal_probs, threshold=cutoff),
            "test": _eval_binary(y_test, test_cal_probs, threshold=cutoff),
        }

    # 7. Temporal Validation & Group-Aware Cross-Validation (Journal Grouping)
    temporal_results = {}
    unique_years = sorted(df["PublicationYear"].dropna().astype(int).unique())
    if len(unique_years) >= 3:
        split_year = int(np.percentile(unique_years, 65))
        tr_mask = df["PublicationYear"].astype(int) <= split_year
        te_mask = df["PublicationYear"].astype(int) > split_year
        if tr_mask.sum() >= 30 and te_mask.sum() >= 15 and df.loc[tr_mask, "is_retracted"].nunique() == 2 and df.loc[te_mask, "is_retracted"].nunique() == 2:
            temp_pipe = CalibratedClassifierCV(estimator=winning_raw_pipeline, method="sigmoid", cv=3)
            temp_pipe.fit(X.loc[tr_mask], y[tr_mask])
            temp_probs = temp_pipe.predict_proba(X.loc[te_mask])[:, 1]
            temporal_results = {
                "train_years": f"<= {split_year} (n={int(tr_mask.sum())}, pos={int(y[tr_mask].sum())})",
                "validation_years": f"> {split_year} (n={int(te_mask.sum())}, pos={int(y[te_mask].sum())})",
                **_eval_binary(y[te_mask], temp_probs, threshold=0.5),
            }

    group_cv_results = {}
    if len(np.unique(g_train)) >= 5:
        sgkf = StratifiedGroupKFold(n_splits=5)
        grp_probs = cross_val_predict(winning_raw_pipeline, X_train, y_train, cv=sgkf, groups=g_train, method="predict_proba")[:, 1]
        group_cv_results = {
            "grouping_variable": "Journal",
            "n_splits": 5,
            "unique_journals_in_train": int(len(np.unique(g_train))),
            **_eval_binary(y_train, grp_probs, threshold=0.5),
        }

    # 8. Evaluation Figures
    # 8A. PR & ROC Curves
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(14, 5.8), dpi=220)
    curve_colors = ["#8083ff", "#4edea3", "#ffb4ab", "#f59e0b", "#38bdf8", "#a78bfa", "#fb7185", "#34d399", "#e879f9", "#94a3b8"]
    for idx, (mname, cdata) in enumerate(test_curves.items()):
        c = curve_colors[idx % len(curve_colors)]
        ax1.plot(cdata["recall"], cdata["precision"], label=f"{mname} ({cdata['pr_auc']:.3f})", color=c, linewidth=1.7)
        ax2.plot(cdata["fpr"], cdata["tpr"], label=f"{mname} ({cdata['roc_auc']:.3f})", color=c, linewidth=1.7)

    ax1.axhline(y=float(y_test.mean()), color="#908fa0", linestyle="--", label=f"No-Skill Baseline ({y_test.mean():.2f})")
    ax1.set_title("Precision-Recall Curves (Untouched Test Set)", fontsize=11.5, fontweight="bold")
    ax1.set_xlabel("Recall")
    ax1.set_ylabel("Precision")
    ax1.legend(loc="lower left", fontsize=7.2)
    ax1.grid(alpha=0.4)

    ax2.plot([0, 1], [0, 1], color="#908fa0", linestyle="--", label="Random Chance (0.50)")
    ax2.set_title("ROC Curves (Untouched Test Set)", fontsize=11.5, fontweight="bold")
    ax2.set_xlabel("False Positive Rate")
    ax2.set_ylabel("True Positive Rate")
    ax2.legend(loc="lower right", fontsize=7.2)
    ax2.grid(alpha=0.4)
    fig.savefig(os.path.join(FIGURES_DIR, "pr_roc_curves.png"), bbox_inches="tight")
    plt.close(fig)

    # 8B. Confusion Matrices
    fig, axes = plt.subplots(1, 3, figsize=(14.5, 4.4), dpi=220)
    cm_models = [
        "Logistic Regression (L2 Ridge)",
        "Random Forest (Bagging)",
        winning_name,
    ]
    for idx, mname in enumerate(cm_models):
        ax = axes[idx]
        cm = confusion_matrix(y_test, test_curves[mname]["y_pred"])
        sns.heatmap(cm, annot=True, fmt="d", cmap="Blues", cbar=False, ax=ax, annot_kws={"size": 13, "weight": "bold"})
        ax.set_title(mname, fontsize=10, fontweight="bold")
        ax.set_xlabel("Predicted")
        ax.set_ylabel("Actual" if idx == 0 else "")
        ax.set_xticklabels(["Control", "Retracted"])
        ax.set_yticklabels(["Control", "Retracted"])
    fig.suptitle("Untouched Test Set Confusion Matrices", fontsize=12.5, fontweight="bold", y=1.03)
    fig.savefig(os.path.join(FIGURES_DIR, "confusion_matrices.png"), bbox_inches="tight")
    plt.close(fig)

    # 8C. Calibration Curve (Reliability Diagram)
    fig, ax = plt.subplots(figsize=(7.5, 5), dpi=220)
    n_bins = min(8, max(4, int(y_test.sum() // 3)))
    prob_true_uncal, prob_pred_uncal = calibration_curve(y_test, test_uncal_probs, n_bins=n_bins, strategy="quantile")
    prob_true_cal, prob_pred_cal = calibration_curve(y_test, test_cal_probs, n_bins=n_bins, strategy="quantile")
    ax.plot([0, 1], [0, 1], "--", color="#908fa0", label="Perfect Calibration")
    ax.plot(prob_pred_uncal, prob_true_uncal, "s-", color="#f59e0b", label=f"Uncalibrated (Brier={brier_score_loss(y_test, test_uncal_probs):.3f})")
    ax.plot(prob_pred_cal, prob_true_cal, "o-", color="#4edea3", linewidth=2, label=f"Platt-Calibrated (Brier={brier_score_loss(y_test, test_cal_probs):.3f})")
    ax.set_title(f"Probability Calibration Curve ({winning_name})", fontsize=11.5, fontweight="bold")
    ax.set_xlabel("Mean Predicted Probability")
    ax.set_ylabel("Observed Fraction of Retracted Papers")
    ax.legend()
    ax.grid(alpha=0.4)
    fig.savefig(os.path.join(FIGURES_DIR, "calibration_curve.png"), bbox_inches="tight")
    plt.close(fig)

    # 8D. Feature Importance (Global SHAP Mean |value| on Tuned XGBoost)
    xgb_imputer = xgb_tuned.named_steps["imputer"]
    X_test_imp = xgb_imputer.transform(X_test)
    xgb_clf = xgb_tuned.named_steps["classifier"]
    explainer = shap.TreeExplainer(xgb_clf)
    shap_vals = np.asarray(explainer.shap_values(X_test_imp))
    if shap_vals.ndim == 3:
        shap_vals = shap_vals[:, :, 1]
    mean_abs_shap = np.mean(np.abs(shap_vals), axis=0)
    total_shap = float(np.sum(mean_abs_shap)) or 1.0
    norm_shap = mean_abs_shap / total_shap

    feat_imp_df = pd.DataFrame({
        "feature": FEATURE_COLUMNS,
        "label": [FEATURE_METADATA[c]["label"] for c in FEATURE_COLUMNS],
        "importance": np.round(norm_shap, 4),
        "mean_abs_shap": np.round(mean_abs_shap, 4),
    }).sort_values("importance", ascending=True)

    fig, ax = plt.subplots(figsize=(9, 5.8), dpi=220)
    bars = ax.barh(feat_imp_df["label"], feat_imp_df["importance"], color="#8083ff", edgecolor="#464554")
    ax.set_title("Global Feature Importance (Normalized Mean |SHAP| on Test Set)", fontsize=11.5, fontweight="bold", pad=12)
    ax.set_xlabel("Normalized Mean |SHAP Value| Share")
    for bar in bars:
        w = bar.get_width()
        ax.text(w + 0.004, bar.get_y() + bar.get_height() / 2.0, f"{w:.3f}", va="center", fontsize=8.5)
    ax.set_xlim(0, max(feat_imp_df["importance"]) * 1.18)
    ax.grid(axis="x", alpha=0.5)
    fig.savefig(os.path.join(FIGURES_DIR, "feature_importance.png"), bbox_inches="tight")
    plt.close(fig)

    # 9. Save Versioned Model Bundle & Genuine Metrics JSON
    trained_at = datetime.now(timezone.utc).isoformat()
    model_bundle = {
        "schema_version": SCHEMA_VERSION,
        "model_version": APP_VERSION,
        "feature_columns": FEATURE_COLUMNS,
        "model_name": f"Calibrated {winning_name}",
        "base_model_name": winning_name,
        "estimator": calibrated_model,
        "raw_estimator": winning_raw_pipeline,
        "background_sample": X_train.iloc[:min(100, len(X_train))].copy(),
        "trained_at": trained_at,
        "calibration_method": "Platt Scaling (Sigmoid CalibratedClassifierCV, 5-Fold Stratified CV on Training Set)",
        "operating_thresholds": DEFAULT_RISK_THRESHOLDS,
        "validated_optimal_f1_threshold": oof_thresholds[winning_name],
        "threshold_validation": {
            "bands": band_stats,
            "cutoffs": cutoff_validation,
        },
        "xgb_best_params": xgb_best_params,
    }
    joblib.dump(model_bundle, MODEL_ARTIFACT_PATH)
    logger.info(f"Saved versioned calibrated model bundle to {MODEL_ARTIFACT_PATH}")

    best_test_row = results_df[results_df["model"] == winning_name].iloc[0]
    metrics_payload = {
        "schema_version": SCHEMA_VERSION,
        "generated_at": trained_at,
        "dataset_summary": {
            "total_papers": int(len(df)),
            "retracted_papers": int(df["is_retracted"].sum()),
            "control_papers": int((df["is_retracted"] == 0).sum()),
            "train_size": int(len(X_train)),
            "test_size": int(len(X_test)),
            "class_imbalance_ratio": f"1 : {round(neg_count / max(1, pos_count), 2)}",
            "positive_source": "Retraction Watch Database (data/retractions.csv)",
            "control_source": "Crossref (Journal ISSN + Year Matched) & EuropePMC (Field + Year Matched)",
            "asymmetric_quota_masked_features": asymmetric_masked_features,
            "missingness": missing_summary,
        },
        "kpis": {
            "best_model": f"Calibrated {winning_name}",
            "selection_criterion": "5-Fold Stratified CV PR-AUC (Training Set)",
            "pr_auc": float(cal_eval_test["pr_auc"]),
            "roc_auc": float(cal_eval_test["roc_auc"]),
            "f1_score": float(best_test_row["f1"]),
            "brier_score": float(cal_eval_test["brier_score"]),
            "class_imbalance_ratio": f"1 : {round(neg_count / max(1, pos_count), 2)}",
        },
        "calibration": {
            "method": "Sigmoid (Platt Scaling) via 5-Fold Stratified CV on Training Set",
            "oof_metrics": cal_eval_oof,
            "test_metrics": cal_eval_test,
            "uncalibrated_test_brier": round(float(brier_score_loss(y_test, test_uncal_probs)), 4),
            "calibrated_test_brier": round(float(brier_score_loss(y_test, test_cal_probs)), 4),
        },
        "threshold_validation": {
            "operating_thresholds": DEFAULT_RISK_THRESHOLDS,
            "oof_optimal_f1_threshold": oof_thresholds[winning_name],
            "bands": band_stats,
            "cutoffs": cutoff_validation,
        },
        "imbalance_comparison": imbalance_comparison,
        "temporal_validation": temporal_results,
        "group_cv_validation": group_cv_results,
        "xgb_best_params": xgb_best_params,
        "model_comparison": results_df.to_dict(orient="records"),
        "feature_importances": feat_imp_df.sort_values("importance", ascending=False)[["feature", "label", "importance", "mean_abs_shap"]].to_dict(orient="records"),
        "figures": [
            {"id": "class_dist", "title": "Corpus Class Distribution", "filename": "class_distribution.png", "category": "EDA"},
            {"id": "reasons_bar", "title": "Top Retraction Watch Reason Categories", "filename": "retraction_reasons_barchart.png", "category": "EDA"},
            {"id": "ret_years", "title": "Matched Corpus by Publication Year", "filename": "retractions_by_year.png", "category": "EDA"},
            {"id": "missing_vals", "title": "Real-Data Missingness Analysis", "filename": "missing_values_analysis.png", "category": "EDA"},
            {"id": "turnaround_box", "title": "Verified Peer-Review Turnaround Distribution", "filename": "review_turnaround_boxplot.png", "category": "EDA"},
            {"id": "citation_act", "title": "Observed 12-Month Citation Activity Comparison", "filename": "citation_activity_comparison.png", "category": "EDA"},
            {"id": "corr_heatmap", "title": "Feature Correlation Matrix", "filename": "feature_correlation_heatmap.png", "category": "EDA"},
            {"id": "shrinkage_path", "title": "L1 vs L2 Regularization Shrinkage Paths", "filename": "coefficient_shrinkage.png", "category": "Modeling"},
            {"id": "pr_roc_curves", "title": "Precision-Recall & ROC Curves", "filename": "pr_roc_curves.png", "category": "Evaluation"},
            {"id": "confusion_matrices", "title": "Untouched Test Set Confusion Matrices", "filename": "confusion_matrices.png", "category": "Evaluation"},
            {"id": "calibration_curve", "title": "Probability Calibration Reliability Curve", "filename": "calibration_curve.png", "category": "Evaluation"},
            {"id": "feature_importance", "title": "Global SHAP Feature Importance", "filename": "feature_importance.png", "category": "Evaluation"},
        ],
    }

    with open(METRICS_JSON_PATH, "w", encoding="utf-8") as f:
        json.dump(metrics_payload, f, indent=2)
    logger.info(f"Exported genuine evaluation metrics JSON to {METRICS_JSON_PATH}")
    return metrics_payload


if __name__ == "__main__":
    run_training_pipeline()
