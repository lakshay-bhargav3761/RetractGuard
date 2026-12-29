# Model card: RetractGuard 4.2

| | |
|---|---|
| Model | Random forest with Platt scaling, 14 metadata signals |
| Application | 4.2, with the model released in 4.1 |
| Trained | 29 December 2026, feature schema 4.0.0 |
| Files | `models/best_retraction_model.joblib`, `models/model_metrics.json`, `models/predictions.csv` |

## Purpose and users

The model helps editors, librarians, research-integrity staff and researchers choose which papers to look at first. It is a portfolio and research project, not a validated product.

**Intended use:** ordering papers for human review, teaching, and research on retraction patterns.

**Do not use it** to accuse anyone, to decide on hiring, funding or publication, to rank people or institutions, or as the only reason for any action.

## Target

Will a paper be retracted in the 36 months that start 24 months after publication? Papers retracted earlier are excluded.

## Data

The study has 2,000 papers from 850 journals, published from 2012 to 2018: 500 retracted papers with three matched controls each. Sources are Retraction Watch, OpenAlex, Crossref and PubMed. See [DATASET.md](DATASET.md).

## Inputs

Fourteen signals about the authors, the citation network and the journal, as they stood at month 24. The model does not read the paper. In the test set, self-citation share and earlier retractions by the authors have the largest average effect.

## Selection

Seven model types were compared by cross-validated PR-AUC, with matched sets kept whole. The simplest model within one standard error of the best was chosen. It was a close call: logistic regression, which is simpler still, scored 0.4690 against a limit of 0.4694. On the test set, the random forest's PR-AUC is 0.040 higher (95% interval 0.000 to 0.083), so its advantage is probable but not firmly established.

## Evaluation

| Evaluation | Papers | ROC-AUC (95% interval) | PR-AUC (95% interval) |
|---|---|---|---|
| Cross-validation, 2012 to 2017 | 1,380 | 0.691 (0.659 to 0.722) | 0.463 (0.421 to 0.511) |
| Unseen journals | 1,380 | 0.703 (0.673 to 0.734) | 0.470 (0.421 to 0.521) |
| Test, 2018 | 620 | 0.755 (0.714 to 0.792) | 0.456 (0.404 to 0.521) |
| Test, only outcomes known at the time | 620 | 0.726 (0.676 to 0.769) | 0.442 (0.384 to 0.509) |
| Test, no shared authors | 599 | 0.752 (0.707 to 0.792) | 0.432 (0.378 to 0.503) |
| External sample | 480 | 0.779 (0.728 to 0.829) | 0.622 (0.532 to 0.712) |

About a quarter of the papers in each row were retracted, so guessing gives a PR-AUC of about 0.25. At the released cut-off of 0.228, test precision is 0.362 and recall is 0.852.

**External validation.** The external sample is separate from the study but comes from the same databases, and its controls are not matched. It is therefore an easier task, and it does not test other data sources. No paper is in both. The test and external sets were also scored in an earlier rehearsal, as [METHODOLOGY.md](METHODOLOGY.md#test-set-disclosure) explains.

## Calibration and prevalence

Scores are calibrated to the study, where 25% of papers were retracted. The calibration error is 0.066 on the test set. Among comparable real articles the rate is about 0.025%, so a score is **not** the chance that a paper will be retracted. No real-world rate has been validated, so none is shown.

| Category | Score | Test papers | Retracted (95% interval) |
|---|---|---|---|
| Low | below 23 | 259 | 9% (6% to 13%) |
| Moderate | 23 to below 39 | 239 | 30% (25% to 36%) |
| High | 39 and above | 122 | 48% (40% to 57%) |

## Limitations and biases

- Retraction reflects scrutiny as well as problems, so the model partly learns who gets investigated.
- Signals can stand for a country, field, language or career stage. Authors with few earlier papers tend to score higher. Fairness by author characteristics was not measured, because reliable attributes are not available.
- Performance varies by field and period, and most fields are too small to judge.
- Author records are read as they are today, which leaves some room for leakage.
- Papers from outside 2012 to 2018 get no category. Papers under 24 months old get no score. See [METHODOLOGY.md](METHODOLOGY.md#eligibility-of-a-scanned-paper).

More in [LIMITATIONS.md](LIMITATIONS.md).

## Responsible use

Show the score together with its signals, missing data and this card. Let a person check the paper before anyone acts. An explanation shows how the model used a signal, not why papers are retracted.

## Checking and updating

`python -m src.verify` recomputes the results above. Retrain when newer complete labels are available, and update this card with the new results.
