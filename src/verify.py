"""
Recompute the reported results and check them against models/model_metrics.json.

    python -m src.verify

The metrics are recomputed from models/predictions.csv, which is in the repository. When the
study tables are present, the saved model is also run again and the data rules are checked.
Exits with status 1 if anything disagrees.
"""

import json
import os
import sys
from typing import List, Tuple

import joblib
import numpy as np
import pandas as pd

from src import evaluation as ev
from src.config import (
    EXTERNAL_FEATURES_PATH, FEATURE_COLUMNS, METRICS_JSON_PATH, MODEL_ARTIFACT_PATH, PROCESSED_FEATURES_PATH,
)
from src.eligibility import STUDY_PAPERS_PATH
from src.train import PREDICTIONS_PATH, TEST_YEAR, file_digest, study_papers

METRICS = ("roc_auc", "pr_auc", "precision", "recall", "f1", "accuracy", "mcc", "brier_score", "log_loss")
Check = Tuple[str, bool, str]


def same_metrics(row, y, p, tolerance: float = 2e-4) -> Tuple[bool, str]:
    again = ev.binary_metrics(y, p, row["threshold"])
    gap = max(abs(again[k] - row[k]) for k in METRICS)
    return gap <= tolerance and again["confusion_matrix"] == row["confusion_matrix"], f"largest difference {gap:.5f}"


def check_predictions(metrics) -> List[Check]:
    frame, chosen, checks = pd.read_csv(PREDICTIONS_PATH), metrics["selection"]["model"], []
    parts = {name: part for name, part in frame.groupby("split")}
    test = parts["test"]
    for row in metrics["model_comparison"]:
        checks.append((f"Test metrics: {row['model']}", *same_metrics(row, test.retracted.to_numpy(), test[row["model"]].to_numpy())))
    rows = {v["name"]: v for v in metrics["validation"]}
    for name, split in (("Matched-set cross-validation", "development"), ("External sample", "external")):
        checks.append((name, *same_metrics(rows[name], parts[split].retracted.to_numpy(), parts[split][chosen].to_numpy())))
    y, p = test.retracted.to_numpy(), test[chosen].to_numpy()
    interval = ev.cluster_bootstrap(y, p, test.group.to_numpy(), metrics["headline"]["threshold"], rounds=metrics["evaluation_config"]["bootstrap_rounds"])
    gap = max(abs(a - b) for k, v in interval.items() for a, b in zip(v, metrics["headline"]["ci"][k]))
    checks.append(("Test confidence intervals", gap <= 0.002, f"largest difference {gap:.4f}"))
    dev = parts["development"]
    limits = ev.derive_category_boundaries(dev.retracted.to_numpy(), dev[chosen].to_numpy())
    checks.append(("Category boundaries follow from development scores", limits == metrics["categories"]["boundaries"], str(limits)))
    cut = ev.best_f1_threshold(dev.retracted.to_numpy(), dev[chosen].to_numpy())
    checks.append(("Threshold follows from development scores", abs(cut - metrics["headline"]["threshold"]) <= 1e-4, str(cut)))
    for split in ("development", "test", "external"):
        table = ev.category_table(parts[split].retracted.to_numpy(), parts[split][chosen].to_numpy(), metrics["categories"]["boundaries"])
        reported = [(c["papers"], c["retracted"]) for c in metrics["categories"][split]]
        checks.append((f"Category counts: {split}", [(c["papers"], c["retracted"]) for c in table] == reported, str(reported)))
    return checks


def check_data(metrics) -> List[Check]:
    study, external = pd.read_csv(PROCESSED_FEATURES_PATH), pd.read_csv(EXTERNAL_FEATURES_PATH)
    config, bundle = metrics["evaluation_config"], joblib.load(MODEL_ARTIFACT_PATH)
    dev, test = study[study.publication_year < TEST_YEAR], study[study.publication_year == TEST_YEAR]
    with open(STUDY_PAPERS_PATH, encoding="utf-8") as handle:
        listed = json.load(handle)
    by_year = metrics["dataset"]["study"]["by_year"]
    counted = {str(y): {"controls": int((g == 0).sum()), "retracted": int((g == 1).sum())} for y, g in study.groupby("publication_year").is_retracted}
    checks: List[Check] = [
        ("The year chart matches the study table", {y: {k: v[k] for k in ("controls", "retracted")} for y, v in by_year.items()} == counted, f"{sum(map(sum, (c.values() for c in counted.values())))} papers"),
        ("No paper appears twice", not study.doi.str.lower().duplicated().any() and not external.doi.str.lower().duplicated().any(), ""),
        ("Study membership list matches the tables", listed == study_papers(study, external), ""),
        ("Study table is the one used in training", file_digest(PROCESSED_FEATURES_PATH) == config["study_sha256"], ""),
        ("External table is the one used in training", file_digest(EXTERNAL_FEATURES_PATH) == config["external_sha256"], ""),
        ("No matched set crosses development and test", not set(dev.match_set) & set(test.match_set), ""),
        ("No external DOI is in the study", not set(external.doi) & set(study.doi), ""),
    ]
    for name, frame in (("study", study), ("external", external)):
        published, observed, end, retracted = (pd.to_datetime(frame[c]) for c in ("publication_date", "observation_date", "horizon_end", "retraction_date"))
        case = frame.is_retracted == 1
        checks += [
            (f"Observation is 730 days after publication: {name}", ((observed - published).dt.days == 730).all(), ""),
            (f"Every retraction falls in the following 1,095 days: {name}", ((retracted > observed) & (retracted <= end))[case].all(), f"{int(case.sum())} papers"),
            (f"No control was retracted in the window: {name}", not (retracted <= end)[~case].any(), f"{int((~case).sum())} papers"),
        ]
    rows = {v["name"]: v for v in metrics["validation"]}
    for name, frame in (("Later papers (test set)", test), ("External sample", external)):
        p = bundle["estimator"].predict_proba(frame[FEATURE_COLUMNS].astype(float))[:, 1]
        checks.append((f"Saved model reproduces: {name}", *same_metrics(rows[name], frame.is_retracted.to_numpy(), p)))
    return checks


def main() -> int:
    with open(METRICS_JSON_PATH, encoding="utf-8") as handle:
        metrics = json.load(handle)
    checks = check_predictions(metrics)
    if os.path.exists(PROCESSED_FEATURES_PATH) and os.path.exists(EXTERNAL_FEATURES_PATH):
        checks += check_data(metrics)
    else:
        print("Study tables not found, so only the saved predictions were checked.")
    for name, passed, detail in checks:
        print(f"{'ok  ' if passed else 'FAIL'} {name}{f' ({detail})' if detail else ''}")
    failed = sum(not passed for _, passed, _ in checks)
    print(f"\n{len(checks) - failed} of {len(checks)} checks passed.")
    return int(np.sign(failed))


if __name__ == "__main__":
    sys.exit(main())
