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
  D -->|2018| F[Test: later papers]
  E --> F
  E --> G[External sample]
```

Sampling, labels and features are described in [DATASET.md](DATASET.md).

## Eligibility of a scanned paper

The score answers the question above, so it is only given where the question makes sense. The rules are in [src/eligibility.py](src/eligibility.py). Dataset construction uses the same inclusion criteria.

| Check | Result if it fails |
|---|---|
| Month 24 has been reached | No score. Citation history is incomplete, and the model has never seen such papers |
| The publication date is known | No score. A year alone is enough when every day in it is old enough |
| Not retracted before month 24 | No score. The study excluded these papers, because the outcome was already known |
| A journal article or review, not a notice or letter | No score |
| At least 7 signals available | No score. No study paper had fewer |
| Published from 2012 to 2018 | Exploratory score, no category |
| At least 5 references and no placeholder date | Exploratory score, no category |
| At least 13 signals available | Exploratory score, no category. This holds for 2,473 of the 2,480 study and external papers |

Only papers whose 36-month window has closed can have verified outcomes, so every fully eligible paper is assessed in retrospect. Extending the eligible years needs newer complete labels and a new test.

If the released model was trained on the scanned paper, the result says so. `models/study_papers.json` holds shortened hashes of the study DOIs for this check.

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
- **Selection rule:** the simplest model whose cross-validated PR-AUC is within one standard error of the best.
- PR-AUC is the criterion because retracted papers are the minority and the class of interest. Accuracy rewards never flagging anything.
- Tuning and scoring share the same folds, so the cross-validated scores of tuned models are slightly optimistic. The test set does not have this problem.
- The stacking ensemble's inner folds also keep matched sets together. Before version 4.1 they did not. The fix changed its cross-validated PR-AUC from 0.4855 to 0.4864 and left the selection as it was.

## Test set disclosure

While the dataset was still being collected, a rehearsal run on incomplete features scored the test and external sets. The rule for handling class imbalance was changed to the one-standard-error rule after that run. The model, its settings, the cut-off and the category boundaries were always derived from development papers, but the results are not from a fully blind test. A blind estimate needs new papers, for example those published in 2019, once their 60 months are covered by a complete label file.

## Calibration, threshold and categories

These are four separate things:

| Term | Meaning |
|---|---|
| Calibration | Platt scaling on grouped out-of-fold scores. Compared with no calibration and isotonic regression |
| Risk score | Calibrated probability times 100 |
| Classification threshold | Maximises F1 on out-of-fold development predictions. Used only for precision, recall and similar metrics |
| Category boundaries | High: the lowest score above which at least twice the study's rate was observed. Low: the highest score below which at most 60% of it was observed |

Each category is reported with its paper count, observed rate and 95% Wilson interval, including on the test and external sets.

**Prevalence.** Scores are calibrated to a study in which about a quarter of papers were retracted. The share among comparable articles is 3,480 retractions among 14,007,313 comparable articles, or 0.025%. The interface therefore reports study statistics only:

| Category | Retracted in the test set | Likelihood ratio |
|---|---|---|
| Low | 9% | 0.31 |
| Moderate | 30% | 1.29 |
| High | 48% | 2.81 |

[`deployment_estimates`](src/evaluation.py) can rescale these to the real share of retractions, and `model_metrics.json` still holds the result. Earlier versions displayed it. It assumes that study papers resemble the wider literature within each class, which matching breaks and nobody has tested, so it is not shown any more.

RetractGuard does not claim calibrated real-world probabilities. That would need an unmatched sample drawn at the true rate, with hundreds of thousands of papers.

## Uncertainty

Intervals are 95% percentile bootstrap intervals that resample whole matched sets (or journals), because matched papers are not independent. Differences between models use the same resamples for both.

All intervals use 1,000 resamples and a fixed seed. Precision, recall and F1 intervals keep the cut-off fixed.

## Leakage checks

- Point-in-time definition and audit record for each feature
- A model given only the pattern of missing values, to show whether missingness reveals the label
- Unit tests that place citations, notices and papers just after the cut-off and require them to be ignored
- An integrity test that every retraction in the data falls inside its prediction window

### Audit of each signal

| Signal | Can its value at month 24 be recovered? | What remains |
|---|---|---|
| Citations: total, latest 12 months, previous 12, change | Yes, from the dates of citing papers | Citing papers added to OpenAlex later carry their original date |
| Author output: maximum, average | By calendar year | OpenAlex merges and splits author profiles over time, possibly also after a retraction |
| Earlier retractions by the authors | Yes, from dated notices | Depends on author matching, as above |
| Co-author connectedness and clustering | By publication date of earlier papers | Author matching, as above |
| Self-citation share, number of authors | Fixed at publication | Reference lists can be corrected |
| Journal's earlier retraction rate | Yes, from dated notices and earlier output | Journals are matched by name |
| Review time | Fixed at publication | Missing more often for papers that were not retracted |
| Open access at publication | No, only today's status exists | Bronze access is excluded. The signal has almost no effect on the model |

Removing the remaining risk needs dated OpenAlex snapshots. They would show each record as it stood at month 24.

## Explanations

SHAP values are computed on the uncalibrated model. For the released random forest they are in probability units, shown as points on the 0 to 100 scale. They start from the average model output and add up to the output for the paper, which calibration then turns into the score. Other models use log-odds where possible: `TreeExplainer` for tree models, `LinearExplainer` for logistic regression and a permutation explainer for ensembles. Contributions are signed and add up to the model output. A missing value is labelled as filled in: its contribution describes the training median that the saved pipeline used, and not the paper. The interface and the report state that contributions are not causes.

## Reproducing

```bash
python -m src.download_labels
python -m src.dataset_builder --wait-for-budget
python -m src.train
python -m src.verify
```

Seeds are fixed. Exact numbers can still change, because the source databases are updated and random journal samples are drawn again when the cache is empty. The manifest records what was used.
