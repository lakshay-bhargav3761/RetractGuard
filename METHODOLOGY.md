# Methodology

## Question

> Given what was known 24 months after publication, will the paper be retracted within the next 36 months?

A fixed observation date and horizon give every paper the same amount of history and the same follow-up. Without them, a model can learn a paper's age, or citations that arrived after its retraction.

## Pipeline

```mermaid
flowchart LR
  A[Sample retracted papers] --> B[Match controls] --> C[Compute 14 signals at month 24]
  C --> D{Publication year}
  D -->|2012 to 2017| E[Development: tune, select, calibrate]
  D -->|2018| F[Test: scored once]
  E --> F
  E --> G[External sample]
```

Sampling, labels and features are described in [DATASET.md](DATASET.md).

## Splits

| Split | Rule | Question it answers |
|---|---|---|
| Development folds | 5 folds, matched sets kept whole | Which model and settings? |
| Test | All study papers from 2018 | Does it work on later papers? |
| Unseen journals | No journal in both training and validation | Does it only memorise journals? |
| No shared authors | Test papers without an author from development | Does it only memorise people? |
| Matured labels | Trained on papers up to 2015 only | Does it work when outcomes had to be known at the time? |
| External | Separate retractions, random unmatched articles | Does it work outside the matched design? |

Near-duplicate titles (character n-gram cosine similarity of 0.85 or more) are removed across splits.

## Models

Logistic regression, decision tree, random forest, XGBoost, LightGBM, soft voting and stacking, against three baselines: majority class, journal retraction rate alone and citation count alone.

- Median imputation, log scaling, standardisation and SMOTE sit inside the pipeline and are refitted in every fold.
- No correction, class weights and SMOTE are compared on the same folds. The simplest option within one standard error of the best is used for every model.
- **Selection rule, fixed before the test set was scored:** the simplest model whose cross-validated PR-AUC is within one standard error of the best.
- PR-AUC is the criterion because retracted papers are the minority and the class of interest. Accuracy rewards never flagging anything.

## Calibration, threshold and categories

These are four separate things:

| Term | Meaning |
|---|---|
| Calibration | Platt scaling on grouped out-of-fold scores. Compared with no calibration and isotonic regression |
| Risk score | Calibrated probability times 100 |
| Classification threshold | Maximises F1 on out-of-fold development predictions. Used only for precision, recall and similar metrics |
| Category boundaries | High: the lowest score above which at least twice the study's rate was observed. Low: the highest score below which at most 60% of it was observed |

Each category is reported with its paper count, observed rate and 95% Wilson interval, including on the test and external sets.

**Prevalence.** Scores are calibrated to a study in which about a quarter of papers were retracted. [`adjust_for_prevalence`](src/evaluation.py) rescales the odds to an estimated rate among comparable articles. This is approximate, because it assumes that study papers resemble the wider literature within each class.

## Uncertainty

Intervals are 95% percentile bootstrap intervals that resample whole matched sets (or journals), because matched papers are not independent. Differences between models use the same resamples for both.

## Leakage checks

- Point-in-time definition and audit record for each feature
- A model given only the pattern of missing values, to show whether missingness reveals the label
- Unit tests that place citations, notices and papers just after the cut-off and require them to be ignored
- An integrity test that every retraction in the data falls inside its prediction window

## Explanations

SHAP values are computed on the uncalibrated model, in log-odds where the model allows it: `TreeExplainer` for tree models, `LinearExplainer` for logistic regression and a permutation explainer for ensembles. Contributions are signed and add up to the model output. The interface shows whether each value was available and states that contributions are not causes.

## Reproducing

```bash
python -m src.download_labels
python -m src.dataset_builder --wait-for-budget
python -m src.train
```

Seeds are fixed. Exact numbers can still change, because the source databases are updated and random journal samples are drawn again when the cache is empty. The manifest records what was used.
