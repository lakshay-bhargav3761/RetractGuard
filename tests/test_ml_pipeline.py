"""Splits, calibration, metrics, explanations and the released model."""
import json
import os

import joblib
import numpy as np
import pandas as pd
import pytest

from src import evaluation as ev
from src import train
from src.config import (
    DATASET_MANIFEST_PATH, EXTERNAL_FEATURES_PATH, FEATURE_COLUMNS, FEATURE_METADATA, METRICS_JSON_PATH, MODEL_ARTIFACT_PATH,
    PROCESSED_FEATURES_PATH, SCHEMA_VERSION,
)
from src.features import classify_risk_score, compute_model_explanations, compute_shap_matrix


def test_matched_sets_never_cross_folds(toy_data):
    X, y, groups = toy_data
    splits = train.grouped_splits(X, y, groups)
    assert sorted(np.concatenate([v for _, v in splits])) == list(range(len(y)))
    for fit, valid in splits:
        assert not set(groups[fit]) & set(groups[valid])


def test_preprocessing_and_smote_are_fitted_inside_the_pipeline():
    pipeline = train._pipeline(train._xgb(), scale=True, smote=True)
    assert [name for name, _ in pipeline.steps] == ["imputer", "log", "scaler", "smote", "clf"]


def test_imputer_learns_from_training_rows_only(toy_data):
    X, y, _ = toy_data
    fitted = train._pipeline(train._xgb(n_estimators=5)).fit(X.iloc[:100], y[:100])
    column = FEATURE_COLUMNS.index("review_turnaround_days")
    assert fitted.named_steps["imputer"].statistics_[column] == pytest.approx(X["review_turnaround_days"][:100].median())


def test_near_duplicates_are_found_despite_retracted_prefix():
    left = pd.DataFrame({"doi": ["a", "b"], "title": ["RETRACTED: Effects of green tea on liver enzymes", "Deep sea corals"]})
    right = pd.DataFrame({"doi": ["c", "d"], "title": ["Effects of green tea on liver enzymes", "Stellar nurseries in Orion"]})
    pairs = train.near_duplicate_pairs(left, right)
    assert [(p["left"], p["right"]) for p in pairs] == [("a", "c")]


def test_simpler_model_wins_a_statistical_tie():
    scores = {"Logistic Regression": {"cv_pr_auc": 0.50, "cv_pr_auc_se": 0.02}, "XGBoost": {"cv_pr_auc": 0.51, "cv_pr_auc_se": 0.02}}
    assert train.select_model(scores)[0] == "Logistic Regression"
    scores["XGBoost"]["cv_pr_auc"] = 0.60
    assert train.select_model(scores)[0] == "XGBoost"


def test_metrics_match_a_hand_worked_example():
    m = ev.binary_metrics(np.array([1, 1, 0, 0, 0]), np.array([0.9, 0.2, 0.8, 0.1, 0.3]), 0.5)
    assert m["confusion_matrix"] == {"tn": 2, "fp": 1, "fn": 1, "tp": 1}
    assert m["precision"] == m["recall"] == m["f1"] == 0.5
    assert m["roc_auc"] == pytest.approx(4 / 6, abs=1e-4) and m["prevalence"] == 0.4


def test_bootstrap_interval_contains_the_estimate_and_is_reproducible(toy_data):
    _, y, groups = toy_data
    p = np.clip(0.25 + 0.3 * y + np.random.default_rng(1).normal(0, 0.25, len(y)), 0, 1)
    first = ev.cluster_bootstrap(y, p, groups, 0.5, rounds=100)
    assert first == ev.cluster_bootstrap(y, p, groups, 0.5, rounds=100)
    low, high = first["roc_auc"]
    assert low < ev.binary_metrics(y, p, 0.5)["roc_auc"] < high


def test_constant_scores_give_a_flat_precision_recall_curve():
    curve = ev.curve_points(np.array([1, 0, 0, 0]), np.full(4, 0.25))["pr"]
    assert {precision for _, precision, _ in curve} == {0.25}


def test_curves_carry_the_threshold_behind_each_point(toy_data):
    y = toy_data[1]
    p = np.clip(y * 0.3 + np.linspace(0, 0.6, len(y)), 0, 1)
    curves = ev.curve_points(y, p)
    for fpr, tpr, cut in curves["roc"]:
        if cut is not None:
            assert tpr == pytest.approx(np.mean(p[y == 1] >= cut - 1e-4), abs=0.03) and fpr == pytest.approx(np.mean(p[y == 0] >= cut - 1e-4), abs=0.03)
    assert all(len(point) == 3 for point in curves["pr"])


def test_operating_points_and_histogram_count_every_paper():
    y, p = np.array([1, 1, 0, 0]), np.array([0.9, 0.2, 0.8, 0.1])
    points = {t: (tp, fp) for t, tp, fp in ev.operating_points(y, p)}
    assert points[0.0] == (2, 2) and points[0.5] == (1, 1) and points[0.85] == (1, 0) and points[1.0] == (0, 0)
    bands = ev.score_histogram(y, p)
    assert sum(b["retracted"] for b in bands) == 2 and sum(b["not_retracted"] for b in bands) == 2


def test_deployment_estimate_matches_bayes_rule():
    rows = [{"category": "Low", "papers": 80, "retracted": 5}, {"category": "High", "papers": 20, "retracted": 15}]
    high = ev.deployment_estimates(rows, 0.01)[1]
    assert high["likelihood_ratio"] == pytest.approx((15 / 20) / (5 / 80), abs=1e-3)
    assert high["estimated_rate"] == pytest.approx(0.75 * 0.01 / (0.75 * 0.01 + 0.0625 * 0.99), abs=1e-6)


def test_small_subgroups_are_listed_without_a_score():
    y, p = np.array([1, 0] * 15 + [1, 0]), np.linspace(0, 1, 32)
    rows = ev.subgroup_performance(y, p, np.arange(32), np.array(["big"] * 30 + ["small"] * 2), rounds=50)
    assert rows[0]["roc_auc"] is not None and rows[1]["roc_auc"] is None


def test_stacking_keeps_matched_sets_together_in_its_inner_folds(toy_data):
    X, y, groups = toy_data
    keep = np.flatnonzero(groups % 3 > 0)  # an outer training fold: labels are no longer 0..n
    folds = train.MatchedSetFolds(pd.Series(groups, index=X.index))
    for fit, valid in folds.split(X.iloc[keep], y[keep]):
        assert not set(groups[keep][fit]) & set(groups[keep][valid])


def test_wilson_interval_known_values():
    assert ev.wilson_interval(0, 0) is None
    assert ev.wilson_interval(5, 10) == pytest.approx([0.2366, 0.7634], abs=1e-3)


def test_prevalence_adjustment():
    p = np.array([0.2, 0.5, 0.8])
    assert ev.adjust_for_prevalence(p, 0.25, 0.25) == pytest.approx(p)
    assert ev.adjust_for_prevalence(np.array([0.25]), 0.25, 0.001)[0] == pytest.approx(0.001)


def test_category_table_covers_every_paper_once():
    y, p = np.array([0, 0, 1, 1]), np.array([0.0, 0.2, 0.5, 1.0])
    rows = ev.category_table(y, p, {"moderate_min": 20.0, "high_min": 50.0})
    assert [r["papers"] for r in rows] == [1, 1, 2]


@pytest.mark.parametrize("score, level", [(0, "Low"), (19.9, "Low"), (20, "Moderate"), (49.9, "Moderate"), (50, "High"), (100, "High")])
def test_category_edges(score, level):
    assert classify_risk_score(score, {"moderate_min": 20.0, "high_min": 50.0})["risk_level"] == level


def test_shap_contributions_add_up_to_the_model_output(toy_bundle, toy_data):
    X = toy_data[0].head(8)
    model = toy_bundle["raw_estimator"]
    result = compute_shap_matrix(model, X, toy_bundle["background_sample"])
    margin = model.named_steps["clf"].predict(model[:-1].transform(X), output_margin=True)
    assert result["values"].sum(axis=1) + result["base_value"] == pytest.approx(margin, abs=1e-3)


def test_explanations_keep_sign_and_mark_missing_values(toy_bundle, toy_data, assembled):
    X, _, _ = toy_data
    raw = assembled["raw_features"]
    row = pd.DataFrame([raw], columns=FEATURE_COLUMNS).astype(float)
    out = compute_model_explanations(toy_bundle["raw_estimator"], row, raw, assembled["provenance"], background_df=X.head(40))
    assert len(out["all_factors"]) == len(FEATURE_COLUMNS)
    sizes = [f["abs_contribution"] for f in out["factors"]]
    assert sizes == sorted(sizes, reverse=True)
    missing = next(f for f in out["all_factors"] if f["feature"] == "review_turnaround_days")
    assert missing["availability_status"] == "unavailable"


def test_explanation_reports_base_value_and_output_on_one_scale(toy_bundle, toy_data, assembled):
    row = toy_data[0].iloc[[5]]
    x = compute_model_explanations(toy_bundle["raw_estimator"], row, row.iloc[0].to_dict(), assembled["provenance"])
    total = x["base_value"] + sum(f["contribution"] for f in x["all_factors"])
    assert x["model_output"] == pytest.approx(total, abs=2e-3)
    p = toy_bundle["raw_estimator"].predict_proba(row)[0, 1]
    assert x["model_output"] == pytest.approx(np.log(p / (1 - p)), abs=2e-2)
    assert all(f["description"] for f in x["all_factors"])


def test_every_feature_is_documented():
    needed = {"label", "group", "source_name", "calculation", "measured_at", "historical_availability", "leakage_risk", "missing_handling"}
    assert list(FEATURE_METADATA) == FEATURE_COLUMNS and len(FEATURE_COLUMNS) == 14
    assert all(needed <= set(m) for m in FEATURE_METADATA.values())


@pytest.mark.parametrize("linear", [True, False])
def test_calibrated_scores_match_the_fitted_calibrator(toy_data, linear):
    from sklearn.linear_model import LogisticRegression
    X, y, groups = toy_data
    model = train._pipeline(LogisticRegression(), scale=True) if linear else train._pipeline(train._xgb(n_estimators=20))
    fitted = train.calibrated(model, X, y, groups)
    raw = fitted.calibrated_classifiers_[0].estimator.predict_proba(X)[:, 1]
    assert train.calibrated_scores(fitted, raw) == pytest.approx(fitted.predict_proba(X)[:, 1], abs=1e-6)


# --- Regression checks on the released artifacts -------------------------------------------

@pytest.fixture(scope="module")
def released():
    with open(METRICS_JSON_PATH, encoding="utf-8") as handle:
        return joblib.load(MODEL_ARTIFACT_PATH), json.load(handle)


def test_released_model_and_metrics_belong_together(released):
    bundle, metrics = released
    assert bundle["schema_version"] == metrics["schema_version"] == SCHEMA_VERSION
    assert bundle["feature_columns"] == FEATURE_COLUMNS and bundle["trained_at"] == metrics["generated_at"]
    assert bundle["base_model_name"] == metrics["selection"]["model"] == metrics["headline"]["model"]
    assert bundle["operating_thresholds"] == metrics["categories"]["boundaries"]


def test_released_metrics_are_internally_consistent(released):
    metrics = released[1]
    for row in metrics["model_comparison"]:
        c = row["confusion_matrix"]
        assert c["tn"] + c["fp"] + c["fn"] + c["tp"] == row["n"] == metrics["dataset"]["splits"]["test"]["n"]
        assert c["tp"] + c["fn"] == row["positives"]
    assert sum(r["papers"] for r in metrics["categories"]["test"]) == metrics["headline"]["n"]
    with open(DATASET_MANIFEST_PATH, encoding="utf-8") as handle:
        assert metrics["dataset"]["study"]["papers"] == json.load(handle)["study"]["papers"]


def test_released_model_beats_guessing_and_scores_missing_values(released):
    bundle, metrics = released
    assert metrics["headline"]["ci"]["roc_auc"][0] > 0.5
    empty = pd.DataFrame([{c: np.nan for c in FEATURE_COLUMNS}]).astype(float)
    assert 0 < bundle["estimator"].predict_proba(empty)[0, 1] < 1


def test_reported_numbers_follow_from_the_saved_predictions(released):
    """Every test, development and external metric is recomputed from models/predictions.csv."""
    from src import verify
    failed = [name for name, passed, _ in verify.check_predictions(released[1]) if not passed]
    assert failed == []


def test_calibration_changes_scores_but_not_their_order(released):
    model = released[0]["estimator"].calibrated_classifiers_[0]
    raw = np.linspace(0.02, 0.9, 40)
    shifted = train.calibrated_scores(released[0]["estimator"], raw)
    assert (np.diff(shifted) > 0).all() and len(model.calibrators) == 1


def test_splits_and_external_sample_are_reported_as_separate(released):
    data = released[1]["dataset"]
    assert data["matched_sets_split_across_development_and_test"] == 0
    assert data["external_overlap"]["dois_in_study"] == 0


@pytest.mark.skipif(not os.path.exists(PROCESSED_FEATURES_PATH), reason="study data is not distributed with the repository")
def test_study_data_integrity_and_reproduced_test_score(released):
    bundle, metrics = released
    study, external = train.load_dataset(PROCESSED_FEATURES_PATH), train.load_dataset(EXTERNAL_FEATURES_PATH)
    assert not set(study.doi) & set(external.doi)
    assert (study.groupby("match_set").publication_year.nunique() == 1).all()
    assert (study.groupby("match_set").is_retracted.sum() == 1).all()
    cases = study[study.is_retracted == 1]
    assert ((cases.retraction_date > cases.observation_date) & (cases.retraction_date <= cases.horizon_end)).all()
    later = study[(study.is_retracted == 0) & study.retraction_date.notna()]
    assert (later.retraction_date > later.horizon_end).all()
    test = study[study.publication_year == train.TEST_YEAR]
    p = bundle["estimator"].predict_proba(test[FEATURE_COLUMNS])[:, 1]
    again = ev.binary_metrics(test.is_retracted.to_numpy(), p, metrics["headline"]["threshold"])
    assert again["roc_auc"] == metrics["headline"]["roc_auc"] and again["pr_auc"] == metrics["headline"]["pr_auc"]
