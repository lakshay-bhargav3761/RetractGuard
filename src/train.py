"""
Training, model selection, calibration and evaluation.

    python -m src.train

Design
------
* Test set: every paper published in TEST_YEAR. It is scored once, after all choices are made.
* Development set: earlier papers, with 5-fold CV that keeps each matched set together.
* Selection: the simplest model whose CV PR-AUC is within one standard error of the best.
* Calibration, the decision threshold and the category boundaries use out-of-fold
  development predictions only.
"""

import hashlib
import importlib.metadata
import json
import logging
import os
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Tuple

import joblib
import numpy as np
import pandas as pd
import xgboost as xgb
from imblearn.over_sampling import SMOTE
from imblearn.pipeline import Pipeline as ImbPipeline
from lightgbm import LGBMClassifier
from sklearn.base import clone
from sklearn.calibration import CalibratedClassifierCV
from sklearn.dummy import DummyClassifier
from sklearn.ensemble import RandomForestClassifier, StackingClassifier, VotingClassifier
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, roc_auc_score
from sklearn.model_selection import GridSearchCV, RandomizedSearchCV, StratifiedGroupKFold
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import FunctionTransformer, StandardScaler
from sklearn.tree import DecisionTreeClassifier

from src import evaluation as ev
from src.config import (
    DATASET_MANIFEST_PATH, EXTERNAL_FEATURES_PATH, FEATURE_COLUMNS, FEATURE_METADATA, METRICS_JSON_PATH,
    MODEL_ARTIFACT_PATH, MODELS_DIR, PROCESSED_FEATURES_PATH, SCHEMA_VERSION,
)
from src.eligibility import STUDY_PAPERS_PATH, doi_digest
from src.features import compute_shap_matrix, signed_log1p

logger = logging.getLogger("retractguard.train")

SEED = 42
TEST_YEAR = 2018
FOLDS = 5
JOBS = min(4, os.cpu_count() or 1)
ROUNDS = 1000  # bootstrap resamples behind every reported interval
PREDICTIONS_PATH = os.path.join(MODELS_DIR, "predictions.csv")
Splits = List[Tuple[np.ndarray, np.ndarray]]

# From simplest to most complex; ties within one standard error go to the earlier entry.
COMPLEXITY_ORDER = [
    "Logistic Regression", "Decision Tree", "Random Forest", "XGBoost", "LightGBM", "Voting Ensemble", "Stacking Ensemble",
]
HISTORY_PATH = os.path.join(MODELS_DIR, "history", "v3_metrics.json")


# ---------------------------------------------------------------------------
# Data
# ---------------------------------------------------------------------------

def load_dataset(path: str) -> pd.DataFrame:
    if not os.path.exists(path):
        raise FileNotFoundError(f"{path} not found. Run `python -m src.dataset_builder` first.")
    df = pd.read_csv(path)
    if df["doi"].duplicated().any():
        raise ValueError(f"{path} contains duplicate DOIs")
    df[FEATURE_COLUMNS] = df[FEATURE_COLUMNS].astype(float)
    return df


def near_duplicate_pairs(left: pd.DataFrame, right: pd.DataFrame, threshold: float = 0.85) -> List[Dict[str, Any]]:
    """Cross-split title pairs with character n-gram cosine similarity above the threshold."""
    clean = lambda s: s.fillna("").str.replace(r"^\s*retracted( article)?\s*:?\s*", "", case=False, regex=True)  # noqa: E731
    a, b = clean(left["title"]), clean(right["title"])
    vec = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), min_df=1).fit(pd.concat([a, b]))
    sims = (vec.transform(a) @ vec.transform(b).T).tocoo()
    return [
        {"left": left["doi"].iloc[i], "right": right["doi"].iloc[j], "similarity": round(float(v), 3)}
        for i, j, v in zip(sims.row, sims.col, sims.data) if v >= threshold
    ]


def author_set(df: pd.DataFrame) -> set:
    return {a for ids in df["author_ids"].dropna() for a in str(ids).split("|") if a}


def shares_author(df: pd.DataFrame, authors: set) -> np.ndarray:
    return np.array([bool(authors.intersection(str(ids).split("|"))) for ids in df["author_ids"].fillna("")])


def grouped_splits(X: pd.DataFrame, y: np.ndarray, groups: np.ndarray, folds: int = FOLDS) -> Splits:
    return list(StratifiedGroupKFold(n_splits=folds, shuffle=True, random_state=SEED).split(X, y, groups))


def file_digest(path: str) -> str:
    with open(path, "rb") as handle:
        return hashlib.sha256(handle.read()).hexdigest()


class MatchedSetFolds:
    """
    Group-aware folds for estimators that split their own training data, such as stacking.

    scikit-learn does not pass groups to those inner splits, so they are looked up by row label.
    """

    def __init__(self, groups: pd.Series, folds: int = FOLDS):
        self.groups, self.folds = groups, folds

    def get_n_splits(self, X=None, y=None, groups=None) -> int:
        return self.folds

    def split(self, X, y, groups=None):
        return iter(grouped_splits(X, y, self.groups.loc[X.index].to_numpy(), self.folds))


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------

def _pipeline(clf: Any, scale: bool = False, smote: bool = False) -> Any:
    """Imputation, scaling and SMOTE live inside the pipeline so they are refitted per fold."""
    steps: List[Tuple[str, Any]] = [("imputer", SimpleImputer(strategy="median", keep_empty_features=True))]
    if scale:
        steps += [("log", FunctionTransformer(signed_log1p)), ("scaler", StandardScaler())]
    if smote:
        steps.append(("smote", SMOTE(random_state=SEED)))
    steps.append(("clf", clf))
    return ImbPipeline(steps) if smote else Pipeline(steps)


def _xgb(**params: Any) -> xgb.XGBClassifier:
    base = dict(n_estimators=200, max_depth=3, learning_rate=0.05, subsample=0.85, colsample_bytree=0.85,
                reg_lambda=2.0, eval_metric="logloss", random_state=SEED, n_jobs=1)
    return xgb.XGBClassifier(**{**base, **params})


def compare_imbalance_handling(X, y, splits: Splits) -> Dict[str, Any]:
    """No correction, class weights and in-fold SMOTE for the same XGBoost settings."""
    ratio = float((y == 0).sum() / (y == 1).sum())
    rows = []
    for name, model in (
        ("None", _pipeline(_xgb())),
        ("Class weights", _pipeline(_xgb(scale_pos_weight=ratio))),
        ("SMOTE in folds", _pipeline(_xgb(), smote=True)),
    ):
        rows.append({"strategy": name, **fold_scores(y, out_of_fold(model, X, y, splits), splits)})
    # Same rule as model selection: extra machinery has to win by more than one standard error.
    top = max(rows, key=lambda r: r["cv_pr_auc"])
    best = next(r["strategy"] for r in rows if r["cv_pr_auc"] >= top["cv_pr_auc"] - top["cv_pr_auc_se"])
    return {"rows": rows, "selected": best}


def tune_models(X, y, splits: Splits, strategy: str, sets: np.ndarray) -> Dict[str, Tuple[Any, Dict[str, Any]]]:
    """Tune each family on the development folds with the chosen imbalance strategy."""
    ratio = float((y == 0).sum() / (y == 1).sum())
    weighted, smote = strategy == "Class weights", strategy == "SMOTE in folds"
    class_weight = "balanced" if weighted else None
    boost = {"scale_pos_weight": ratio} if weighted else {}
    common = dict(scoring="average_precision", cv=splits, n_jobs=JOBS)
    random = dict(**common, random_state=SEED)

    searches = {
        "Logistic Regression": GridSearchCV(
            _pipeline(LogisticRegression(class_weight=class_weight, solver="saga", max_iter=5000, random_state=SEED), True, smote),
            {"clf__alpha": [0.1, 1.0, 5.0, 20.0, 50.0], "clf__l1_ratio": [0.0, 0.5, 1.0]}, **common),
        "Decision Tree": GridSearchCV(
            _pipeline(DecisionTreeClassifier(class_weight=class_weight, random_state=SEED), smote=smote),
            {"clf__max_depth": [3, 4, 5, 6], "clf__min_samples_leaf": [10, 20, 40], "clf__ccp_alpha": [0.0, 0.002]}, **common),
        "Random Forest": RandomizedSearchCV(
            _pipeline(RandomForestClassifier(n_estimators=300, class_weight=class_weight, random_state=SEED, n_jobs=1), smote=smote),
            {"clf__max_depth": [4, 6, 8, 12, None], "clf__min_samples_leaf": [2, 4, 8, 15], "clf__max_features": ["sqrt", 0.5, 0.8]},
            n_iter=14, **random),
        "XGBoost": RandomizedSearchCV(
            _pipeline(_xgb(**boost), smote=smote),
            {"clf__max_depth": [2, 3, 4, 5], "clf__learning_rate": [0.02, 0.04, 0.08], "clf__n_estimators": [100, 200, 350],
             "clf__min_child_weight": [1, 3, 6, 10], "clf__subsample": [0.7, 0.85, 1.0], "clf__colsample_bytree": [0.5, 0.7, 0.9],
             "clf__reg_lambda": [1.0, 3.0, 8.0], "clf__reg_alpha": [0.0, 0.5, 2.0]}, n_iter=40, **random),
        "LightGBM": RandomizedSearchCV(
            _pipeline(LGBMClassifier(random_state=SEED, n_jobs=1, verbose=-1, subsample_freq=1, **boost), smote=smote),
            {"clf__num_leaves": [4, 8, 15, 31], "clf__learning_rate": [0.02, 0.04, 0.08], "clf__n_estimators": [100, 200, 350],
             "clf__min_child_samples": [10, 25, 50], "clf__subsample": [0.7, 0.9], "clf__colsample_bytree": [0.5, 0.8],
             "clf__reg_lambda": [0.0, 3.0, 8.0]}, n_iter=30, **random),
    }
    tuned = {}
    for name, search in searches.items():
        started = time.time()
        search.set_params(refit=False)
        search.fit(X, y)
        params = search.best_params_
        tuned[name] = (clone(search.estimator).set_params(**params), {k.replace("clf__", ""): v for k, v in params.items()})
        logger.info("Tuned %-20s CV PR-AUC %.4f (%.0fs)", name, search.best_score_, time.time() - started)

    members = [(n.lower().replace(" ", "_"), tuned[n][0]) for n in ("Logistic Regression", "Random Forest", "XGBoost")]
    tuned["Voting Ensemble"] = (VotingClassifier(members, voting="soft"), {})
    tuned["Stacking Ensemble"] = (
        StackingClassifier(members, final_estimator=LogisticRegression(max_iter=1000), stack_method="predict_proba",
                           cv=MatchedSetFolds(pd.Series(sets, index=X.index))), {})
    return tuned


def out_of_fold(model: Any, X: pd.DataFrame, y: np.ndarray, splits: Splits) -> np.ndarray:
    def one(train: np.ndarray, valid: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
        return valid, clone(model).fit(X.iloc[train], y[train]).predict_proba(X.iloc[valid])[:, 1]

    out = np.full(len(y), np.nan)
    for valid, p in joblib.Parallel(n_jobs=JOBS)(joblib.delayed(one)(a, b) for a, b in splits):
        out[valid] = p
    return out


def fold_scores(y: np.ndarray, p: np.ndarray, splits: Splits) -> Dict[str, float]:
    ap = [average_precision_score(y[v], p[v]) for _, v in splits]
    auc = [roc_auc_score(y[v], p[v]) for _, v in splits]
    return {
        "cv_pr_auc": round(float(np.mean(ap)), 4), "cv_pr_auc_se": round(float(np.std(ap, ddof=1) / np.sqrt(len(ap))), 4),
        "cv_roc_auc": round(float(np.mean(auc)), 4),
    }


def select_model(scores: Dict[str, Dict[str, float]]) -> Tuple[str, str]:
    """One-standard-error rule: prefer the simplest model that is statistically tied with the best."""
    best = max(scores, key=lambda n: scores[n]["cv_pr_auc"])
    floor = scores[best]["cv_pr_auc"] - scores[best]["cv_pr_auc_se"]
    chosen = next(n for n in COMPLEXITY_ORDER if n in scores and scores[n]["cv_pr_auc"] >= floor)
    if chosen == best:
        return chosen, f"{chosen} has the highest cross-validated PR-AUC ({scores[best]['cv_pr_auc']:.3f}), and no simpler model is within one standard error."
    return chosen, (
        f"{best} has the highest cross-validated PR-AUC ({scores[best]['cv_pr_auc']:.3f}), but {chosen} "
        f"({scores[chosen]['cv_pr_auc']:.3f}) is within one standard error ({scores[best]['cv_pr_auc_se']:.3f}). "
        "The simpler model is preferred when the data cannot separate them."
    )


def calibrated(model: Any, X, y, groups, method: str = "sigmoid", n_jobs: int = 1) -> CalibratedClassifierCV:
    """One model fitted on all rows, plus a calibrator fitted on its group-aware out-of-fold scores."""
    return CalibratedClassifierCV(
        clone(model), method=method, cv=grouped_splits(X, y, groups), ensemble=False, n_jobs=n_jobs).fit(X, y)


def calibrated_scores(fitted: CalibratedClassifierCV, oof: np.ndarray) -> np.ndarray:
    """Put uncalibrated out-of-fold probabilities on the scale of a fitted calibrator."""
    clipped = np.clip(oof, 1e-9, 1 - 1e-9)
    # Platt scaling in scikit-learn is fitted on the logit of predict_proba.
    return np.asarray(fitted.calibrated_classifiers_[0].calibrators[0].predict(np.log(clipped / (1 - clipped))))


def nested_calibrated_oof(model: Any, X, y, groups, splits: Splits, method: str) -> np.ndarray:
    """Calibrated predictions for rows that neither the model nor its calibrator has seen."""
    def one(train, valid):
        fitted = calibrated(model, X.iloc[train], y[train], groups[train], method)
        return valid, fitted.predict_proba(X.iloc[valid])[:, 1]

    out = np.full(len(y), np.nan)
    for valid, p in joblib.Parallel(n_jobs=JOBS)(joblib.delayed(one)(a, b) for a, b in splits):
        out[valid] = p
    return out


# ---------------------------------------------------------------------------
# Supporting analyses
# ---------------------------------------------------------------------------

def group_ablation(model: Any, X, y, splits: Splits, full_score: float) -> List[Dict[str, Any]]:
    """Cross-validated PR-AUC change when one signal group is blanked out."""
    rows = []
    for group in dict.fromkeys(m["group"] for m in FEATURE_METADATA.values()):
        reduced = X.copy()
        reduced[[c for c in FEATURE_COLUMNS if FEATURE_METADATA[c]["group"] == group]] = np.nan
        score = fold_scores(y, out_of_fold(model, reduced, y, splits), splits)["cv_pr_auc"]
        rows.append({"removed": group, "cv_pr_auc": score, "change": round(score - full_score, 4)})
    return rows


def missingness_shortcut_test(X, y, splits: Splits) -> Dict[str, Any]:
    """Can the label be predicted from which values are missing? About 0.5 means no shortcut."""
    flags = X.isna().astype(float)
    p = out_of_fold(LogisticRegression(max_iter=1000), flags, y, splits)
    return {"cv_roc_auc": round(float(roc_auc_score(y, p)), 4), "cv_pr_auc": round(float(average_precision_score(y, p)), 4),
            "prevalence": round(float(y.mean()), 4)}


def missingness_audit(dev: pd.DataFrame, model: Any, X, y, splits: Splits, full: Dict[str, float], p: np.ndarray) -> Dict[str, Any]:
    """Where review time is missing, and whether the model leans on that."""
    gone = dev.review_turnaround_days.isna()

    def table(column: str, minimum: int = 0) -> List[Dict[str, Any]]:
        rows = [{"group": str(k), "n": len(part), "missing_pct": round(100 * float(gone[part.index].mean()), 1),
                 "retracted_pct": round(100 * float(gone[part.index[part.is_retracted == 1]].mean()), 1),
                 "control_pct": round(100 * float(gone[part.index[part.is_retracted == 0]].mean()), 1)}
                for k, part in dev.groupby(column) if len(part) >= minimum]
        return sorted(rows, key=lambda r: r["group"] if column == "publication_year" else -r["n"])

    without = X.copy()
    without["review_turnaround_days"] = np.nan
    by_control = [{"group": label, "n": int((dev.match_type == kind).sum()),
                   "missing_pct": round(100 * float(gone[dev.match_type == kind].mean()), 1)}
                  for kind, label in (("case", "Retracted papers"), ("journal_year", "Same-journal controls"), ("field_year", "Same-field controls"))]
    return {
        "feature": "review_turnaround_days", "by_year": table("publication_year"), "by_field": table("field", 60)[:8], "by_control_type": by_control,
        "roc_auc_when_available": round(float(roc_auc_score(y[~gone], p[~gone])), 4),
        "roc_auc_when_missing": round(float(roc_auc_score(y[gone], p[gone])), 4),
        "cv_with_feature": full, "cv_without_feature": fold_scores(y, out_of_fold(model, without, y, splits), splits),
    }


def control_type_performance(y: np.ndarray, p: np.ndarray, sets: np.ndarray, kinds: np.ndarray) -> List[Dict[str, Any]]:
    """The same retracted papers against each kind of matched control."""
    rows = []
    for kind, label in (("journal_year", "Against controls from the same journal"), ("field_year", "Against controls from the same field")):
        use = (y == 1) | (kinds == kind)
        rows.append({"group": label, "n": int(use.sum()), "positives": int(y[use].sum()), "roc_auc": round(float(roc_auc_score(y[use], p[use])), 4),
                     "ci": ev.cluster_bootstrap(y[use], p[use], sets[use], 0.5, rounds=ROUNDS)["roc_auc"]})
    return rows


def shap_analysis(model: Any, X: pd.DataFrame, background: pd.DataFrame, limit: int = 250) -> Dict[str, Any]:
    sample = X.sample(min(limit, len(X)), random_state=SEED)
    result = compute_shap_matrix(model, sample, background)
    values = result["values"]
    strength = np.abs(values).mean(axis=0)
    order = np.argsort(strength)[::-1]
    importance = [{
        "feature": FEATURE_COLUMNS[i], "label": FEATURE_METADATA[FEATURE_COLUMNS[i]]["label"],
        "group": FEATURE_METADATA[FEATURE_COLUMNS[i]]["group"], "mean_abs_shap": round(float(strength[i]), 4),
        "importance": round(float(strength[i] / strength.sum()), 4),
    } for i in order]
    ranks = sample.rank(pct=True)
    summary = [{
        "feature": FEATURE_COLUMNS[i], "label": FEATURE_METADATA[FEATURE_COLUMNS[i]]["label"],
        "points": [[round(float(v), 4), None if np.isnan(r) else round(float(r), 3)]
                   for v, r in zip(values[:, i], ranks.iloc[:, i])],
    } for i in order[:10]]
    dependence = [{
        "feature": FEATURE_COLUMNS[i], "label": FEATURE_METADATA[FEATURE_COLUMNS[i]]["label"],
        "points": [[round(float(x), 5), round(float(v), 4)] for x, v in zip(sample.iloc[:, i], values[:, i]) if not np.isnan(x)],
    } for i in order[:6]]
    return {"method": result["method"], "unit": result["unit"], "n": len(sample),
            "importance": importance, "summary": summary, "dependence": dependence}


# ---------------------------------------------------------------------------
# Pipeline
# ---------------------------------------------------------------------------

def study_papers(study: pd.DataFrame, external: pd.DataFrame) -> Dict[str, List[str]]:
    held_out = study.publication_year == TEST_YEAR
    parts = {"development": study[~held_out], "test": study[held_out], "external": external}
    return {role: sorted(doi_digest(d) for d in part.doi) for role, part in parts.items()}


def write_study_papers(study: pd.DataFrame, external: pd.DataFrame) -> None:
    with open(STUDY_PAPERS_PATH, "w", encoding="utf-8", newline="\n") as handle:
        json.dump(study_papers(study, external), handle, indent=0)


def run_training_pipeline(make_figures: bool = True) -> Dict[str, Any]:
    study, external = load_dataset(PROCESSED_FEATURES_PATH), load_dataset(EXTERNAL_FEATURES_PATH)
    with open(DATASET_MANIFEST_PATH, encoding="utf-8") as handle:
        manifest = json.load(handle)

    dev, test = study[study.publication_year < TEST_YEAR], study[study.publication_year == TEST_YEAR]
    duplicates = near_duplicate_pairs(dev, test)
    dev = dev[~dev.doi.isin({d["left"] for d in duplicates})].reset_index(drop=True)
    ext_duplicates = near_duplicate_pairs(dev, external)
    external = external[~external.doi.isin({d["right"] for d in ext_duplicates})].reset_index(drop=True)
    test = test.reset_index(drop=True)

    X, y, sets = dev[FEATURE_COLUMNS], dev.is_retracted.to_numpy(), dev.match_set.to_numpy()
    X_test, y_test, test_sets = test[FEATURE_COLUMNS], test.is_retracted.to_numpy(), test.match_set.to_numpy()
    X_ext, y_ext = external[FEATURE_COLUMNS], external.is_retracted.to_numpy()
    splits = grouped_splits(X, y, sets)
    logger.info("Development %d (%d retracted), test %d (%d), external %d (%d)",
                len(y), y.sum(), len(y_test), y_test.sum(), len(y_ext), y_ext.sum())

    # 1. Choices made on development folds only.
    imbalance = compare_imbalance_handling(X, y, splits)
    models = tune_models(X, y, splits, imbalance["selected"], sets)
    oof = {name: out_of_fold(model, X, y, splits) for name, (model, _) in models.items()}
    cv = {name: fold_scores(y, p, splits) for name, p in oof.items()}
    chosen, reason = select_model(cv)
    logger.info("Selected %s. %s", chosen, reason)
    chosen_model = models[chosen][0]

    calibration_options = {"Uncalibrated": oof[chosen]}
    for label, method in (("Platt scaling", "sigmoid"), ("Isotonic", "isotonic")):
        calibration_options[label] = nested_calibrated_oof(chosen_model, X, y, sets, splits, method)
    calibration_cv = {k: ev.calibration_summary(y, p) for k, p in calibration_options.items()}
    oof_cal = calibration_options["Platt scaling"]
    threshold = ev.best_f1_threshold(y, oof_cal)
    limits = ev.derive_category_boundaries(y, oof_cal)

    # 2. Final fits and the single test evaluation.
    comparison, test_scores = [], {}
    for name, (model, params) in models.items():
        started = time.time()
        fitted = calibrated(model, X, y, sets, n_jobs=JOBS)
        logger.info("Calibrated %-20s (%.0fs)", name, time.time() - started)
        p = fitted.predict_proba(X_test)[:, 1]
        cut = threshold if name == chosen else ev.best_f1_threshold(y, calibrated_scores(fitted, oof[name]))
        test_scores[name] = p
        comparison.append({
            "model": name, "kind": "candidate", "selected": name == chosen, **cv[name],
            **ev.binary_metrics(y_test, p, cut), "ci": ev.cluster_bootstrap(y_test, p, test_sets, cut, rounds=ROUNDS),
            "curves": ev.curve_points(y_test, p), "operating_points": ev.operating_points(y_test, p), "params": params,
        })
        if name == chosen:
            final = fitted
    journal_only = _pipeline(LogisticRegression(), scale=True)
    for name, model, columns in (
        ("Majority class", DummyClassifier(strategy="prior"), FEATURE_COLUMNS),
        ("Journal retraction rate only", journal_only, ["journal_retraction_rate"]),
        ("Citation count only", clone(journal_only), ["cited_by_count"]),
    ):
        scores = fold_scores(y, out_of_fold(model, X[columns], y, splits), splits)
        p = clone(model).fit(X[columns], y).predict_proba(X_test[columns])[:, 1]
        cut = 0.5 if name == "Majority class" else ev.best_f1_threshold(y, out_of_fold(model, X[columns], y, splits))
        test_scores[name] = p
        comparison.append({"model": name, "kind": "baseline", "selected": False, **scores, **ev.binary_metrics(y_test, p, cut),
                           "ci": ev.cluster_bootstrap(y_test, p, test_sets, cut, rounds=ROUNDS), "curves": ev.curve_points(y_test, p),
                           "operating_points": ev.operating_points(y_test, p)})

    # 3. Robustness of the selected model.
    p_test, raw_model = test_scores[chosen], final.calibrated_classifiers_[0].estimator
    p_test_raw, p_ext = raw_model.predict_proba(X_test)[:, 1], final.predict_proba(X_ext)[:, 1]

    def validation(name: str, note: str, truth, p, groups) -> Dict[str, Any]:
        return {"name": name, "note": note, **ev.binary_metrics(truth, p, threshold),
                "ci": ev.cluster_bootstrap(truth, p, groups, threshold, rounds=ROUNDS), "calibration": ev.calibration_summary(truth, p)}

    journal_groups = dev.source_id.to_numpy()
    p_journal = nested_calibrated_oof(chosen_model, X, y, journal_groups, grouped_splits(X, y, journal_groups), "sigmoid")
    early = dev.publication_year.to_numpy() <= TEST_YEAR - 3
    p_mature = calibrated(chosen_model, X[early], y[early], sets[early]).predict_proba(X_test)[:, 1]
    overlap = shares_author(test, author_set(dev))
    ext_groups = np.arange(len(y_ext))
    validations = [
        validation("Matched-set cross-validation", "Development papers; each matched set stays in one fold.", y, oof_cal, sets),
        validation("Unseen journals", "Development papers; no journal appears in both training and validation folds.", y, p_journal, journal_groups),
        validation("Later papers (test set)", f"Trained on 2012 to {TEST_YEAR - 1}, tested on {TEST_YEAR}.", y_test, p_test, test_sets),
        validation("Later papers, matured labels", f"Trained only on papers up to {TEST_YEAR - 3}, whose outcomes were fully known when the {TEST_YEAR} papers were observed.", y_test, p_mature, test_sets),
        validation("No shared authors", f"Test papers with no author in the development set ({int(overlap.sum())} of {len(test)} removed).", y_test[~overlap], p_test[~overlap], test_sets[~overlap]),
        validation("External sample", "Separately sampled retractions and random, unmatched journal articles.", y_ext, p_ext, ext_groups),
    ]
    dev_authors, study_authors = author_set(dev), author_set(study)
    external_overlap = {
        "papers": len(external), "dois_in_study": int(external.doi.isin(study.doi).sum()),
        "papers_in_a_development_journal": int(external.source_id.isin(dev.source_id).sum()),
        "papers_sharing_a_development_author": int(shares_author(external, dev_authors).sum()),
        "papers_sharing_a_study_author": int(shares_author(external, study_authors).sum()),
    }
    period = lambda years: np.where(years <= 2014, "2012 to 2014", np.where(years <= 2016, "2015 to 2016", "2017 to 2018"))  # noqa: E731
    subgroups = {
        "external_by_period": ev.subgroup_performance(y_ext, p_ext, ext_groups, period(external.publication_year.to_numpy())),
        "external_by_field": ev.subgroup_performance(y_ext, p_ext, ext_groups, external.field.fillna("Unknown").to_numpy()),
        "test_by_field": ev.subgroup_performance(y_test, p_test, test_sets, test.field.fillna("Unknown").to_numpy()),
        "test_by_control_type": control_type_performance(y_test, p_test, test_sets, test.match_type.to_numpy()),
    }
    baseline = "Journal retraction rate only"
    comparisons = {
        "versus_journal_baseline": ev.paired_difference(y_test, p_test, test_scores[baseline], test_sets),
        "versus_logistic_regression": ev.paired_difference(y_test, p_test, test_scores["Logistic Regression"], test_sets),
    }

    population = manifest.get("population_estimate")
    prevalence = None
    if population:
        adjusted = ev.adjust_for_prevalence(np.array([0.1, 0.25, 0.5, 0.75]), float(y.mean()), population["rate"])
        prevalence = {**population, "study_rate": round(float(y.mean()), 4), "examples": [
            {"score": s, "adjusted_probability": round(float(a), 6)} for s, a in zip((10, 25, 50, 75), adjusted)]}

    background = X.sample(min(100, len(X)), random_state=SEED)
    explanations = shap_analysis(raw_model, X_test, background)
    chosen_row = next(r for r in comparison if r["model"] == chosen)
    categories = {"development": ev.category_table(y, oof_cal, limits), "test": ev.category_table(y_test, p_test, limits),
                  "external": ev.category_table(y_ext, p_ext, limits)}
    if prevalence:
        flagged = chosen_row["recall"] / (1 - chosen_row["confusion_matrix"]["tn"] / (chosen_row["n"] - chosen_row["positives"]))
        odds = flagged * population["rate"] / (1 - population["rate"])
        prevalence["precision_at_threshold"] = {"study": chosen_row["precision"], "estimated": round(odds / (1 + odds), 7)}
        prevalence["categories"] = ev.deployment_estimates(categories["test"], population["rate"])
        for row, estimate in zip(categories["test"], prevalence["categories"]):
            row.update({k: estimate[k] for k in ("likelihood_ratio", "estimated_rate")})
    # Scores without identifiers, so that anyone can recompute the reported metrics (python -m src.verify).
    frames = [pd.DataFrame({"split": "development", "group": sets, "retracted": y, chosen: oof_cal}),
              pd.DataFrame({"split": "test", "group": test_sets, "retracted": y_test, **test_scores}),
              pd.DataFrame({"split": "external", "group": ext_groups, "retracted": y_ext, chosen: p_ext})]
    pd.concat(frames).to_csv(PREDICTIONS_PATH, index=False, float_format="%.6f", lineterminator="\n")
    write_study_papers(study, external)
    trained_at = datetime.now(timezone.utc).isoformat()
    versions = {p: importlib.metadata.version(p) for p in ("scikit-learn", "xgboost", "lightgbm", "shap", "numpy", "pandas", "imbalanced-learn")}
    context = {
        "evaluated_on": f"{len(y_test)} papers published in {TEST_YEAR} ({int(y_test.sum())} retracted)",
        "test_n": len(y_test), "test_positives": int(y_test.sum()), "prevalence": chosen_row["prevalence"],
        **{k: chosen_row[k] for k in ("roc_auc", "pr_auc", "brier_score", "precision", "recall")},
        "roc_auc_ci": chosen_row["ci"]["roc_auc"], "pr_auc_ci": chosen_row["ci"]["pr_auc"],
    }

    bundle = {
        "schema_version": SCHEMA_VERSION, "model_version": trained_at[:10], "feature_columns": FEATURE_COLUMNS,
        "model_name": f"Calibrated {chosen}", "base_model_name": chosen, "estimator": final, "raw_estimator": raw_model,
        "background_sample": background, "trained_at": trained_at, "library_versions": versions,
        "calibration_method": "Platt scaling on matched-set out-of-fold predictions",
        "operating_thresholds": limits, "decision_threshold": threshold,
        "category_evidence": categories["test"], "evaluation_context": context,
        "population_rate": population["rate"] if population else None,
    }
    joblib.dump(bundle, MODEL_ARTIFACT_PATH, compress=3)

    with open(HISTORY_PATH, encoding="utf-8") as handle:
        v3 = json.load(handle)
    metrics = {
        "schema_version": SCHEMA_VERSION, "generated_at": trained_at, "library_versions": versions, "model_version": bundle["model_version"],
        "evaluation_config": {
            "seed": SEED, "folds": FOLDS, "test_year": TEST_YEAR, "bootstrap_rounds": ROUNDS, "interval": "95% percentile, whole matched sets resampled",
            "study_sha256": file_digest(PROCESSED_FEATURES_PATH), "external_sha256": file_digest(EXTERNAL_FEATURES_PATH),
            "predictions_sha256": file_digest(PREDICTIONS_PATH),
        },
        "target": manifest["target_definition"],
        "dataset": {
            "study": manifest["study"], "external": manifest["external"], "selection_flow": manifest["selection_flow"],
            "retraction_watch": manifest["retraction_watch"], "built_at": manifest["built_at"], "sources": manifest["sources"],
            "splits": {
                "development": {"n": len(y), "positives": int(y.sum()), "years": f"2012 to {TEST_YEAR - 1}"},
                "test": {"n": len(y_test), "positives": int(y_test.sum()), "years": str(TEST_YEAR)},
                "external": {"n": len(y_ext), "positives": int(y_ext.sum()), "years": "2012 to 2018"},
            },
            "near_duplicates_removed": {"development_vs_test": duplicates, "development_vs_external": ext_duplicates},
            "author_overlap": {"test_papers_sharing_an_author": int(overlap.sum()), "test_papers": len(test)},
            "matched_sets_split_across_development_and_test": len(set(dev.match_set) & set(test.match_set)),
            "external_overlap": external_overlap,
            "fields": [{"field": k, "papers": len(part), "retracted": int(part.is_retracted.sum())} for k, part in
                       sorted(study.groupby("field"), key=lambda kv: -len(kv[1]))],
        },
        "selection": {"model": chosen, "criterion": "Cross-validated PR-AUC, one-standard-error rule", "reason": reason,
                      "imbalance": imbalance},
        "headline": chosen_row, "model_comparison": comparison, "paired_differences": comparisons,
        "calibration": {
            "method": bundle["calibration_method"], "development": calibration_cv,
            "test": {"Uncalibrated": ev.calibration_summary(y_test, p_test_raw), "Platt scaling": ev.calibration_summary(y_test, p_test)},
            "prevalence_adjustment": prevalence,
        },
        "categories": {"boundaries": limits, "decision_threshold": threshold, **categories, "score_histogram": ev.score_histogram(y_test, p_test),
                       "rule": "High: at least twice the study's retraction rate. Low: at most 60% of it. Set on out-of-fold development predictions."},
        "validation": validations, "subgroups": subgroups,
        "robustness": {"missingness_shortcut": missingness_shortcut_test(X, y, splits),
                       "missingness_audit": missingness_audit(dev, chosen_model, X, y, splits, cv[chosen], oof[chosen]),
                       "group_ablation": group_ablation(chosen_model, X, y, splits, cv[chosen]["cv_pr_auc"])},
        "explainability": explanations,
        "feature_definitions": [{"feature": c, **FEATURE_METADATA[c]} for c in FEATURE_COLUMNS],
        "history": [{
            "version": "3.0.0", "model": v3["kpis"]["best_model"], "generated_at": v3["generated_at"],
            "n": v3["dataset_summary"]["total_papers"], "test_n": v3["dataset_summary"]["test_size"],
            "roc_auc": v3["kpis"]["roc_auc"], "pr_auc": v3["kpis"]["pr_auc"], "brier_score": v3["kpis"]["brier_score"],
            "note": "Not comparable with v4: different target and sample, random split, and features that used information recorded after retraction.",
        }],
    }
    if make_figures:
        from src.figures import generate_all
        metrics["figures"] = generate_all(study, external, metrics, X, y)
    with open(METRICS_JSON_PATH, "w", encoding="utf-8") as handle:
        json.dump(metrics, handle, indent=1, allow_nan=False)
    logger.info("Test ROC-AUC %.3f, PR-AUC %.3f, Brier %.3f", *(chosen_row[k] for k in ("roc_auc", "pr_auc", "brier_score")))
    return metrics


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    run_training_pipeline()
