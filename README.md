# RetractGuard

Explainable screening of scholarly papers. Enter a DOI or a PDF, and RetractGuard estimates how closely the paper's authorship, citation and journal record resembles that of papers that were later retracted.

> A statistical indicator, not proof of misconduct and not a prediction guarantee. See [LIMITATIONS.md](LIMITATIONS.md).

![Homepage](docs/images/home.png)

![Analysis of one paper](docs/images/result.png)

| Page | What it offers |
|---|---|
| Home | What the tool does, how it works, the headline test results from the API, and its limits |
| Paper Risk Scanner | Eligibility check, score, category, the 14 signals behind it with their sources, SHAP contributions, PDF report |
| Model Analytics | Interactive model comparison, ROC and precision-recall curves with an adjustable cut-off, calibration, validation, SHAP, data coverage |
| Methodology | Target, features, leakage audit, evaluation and limits in plain language |

![Model comparison](docs/images/analytics.png)

![Adjustable cut-off on the ROC and precision-recall curves](docs/images/curves.png)

## Results

The question: given what was known 24 months after publication, will the paper be retracted within the next 36 months? The study has 2,000 papers (500 retracted, 1,500 matched controls) from 850 journals.

The released model is a calibrated random forest, tested on 620 papers from 2018 (155 retracted):

| Metric | Result | 95% interval | Guessing |
|---|---|---|---|
| ROC-AUC | 0.755 | 0.714 to 0.792 | 0.5 |
| PR-AUC | 0.456 | 0.404 to 0.521 | 0.25 |
| Precision at the cut-off | 0.362 | 0.339 to 0.386 | 0.25 |
| Recall at the cut-off | 0.852 | 0.794 to 0.903 | |
| Brier score (lower is better) | 0.164 | 0.157 to 0.173 | 0.188 |

| Model | CV PR-AUC | Test ROC-AUC | Test PR-AUC |
|---|---|---|---|
| Logistic regression | 0.469 | 0.694 | 0.415 |
| Decision tree | 0.400 | 0.692 | 0.390 |
| **Random forest (selected)** | 0.473 | 0.755 | 0.456 |
| XGBoost | 0.477 | 0.763 | 0.470 |
| LightGBM | 0.478 | 0.757 | 0.457 |
| Voting ensemble | 0.488 | 0.747 | 0.461 |
| Stacking ensemble | 0.486 | 0.751 | 0.462 |
| Journal retraction rate only (baseline) | | 0.600 | 0.306 |

The random forest is the simplest model within one standard error of the best cross-validated score. Test scores played no part in the choice. It was a close call: logistic regression, which is simpler still, scored 0.4690 against a limit of 0.4694.

What these numbers do not show:

- **Real-world performance is far lower.** A quarter of the study's papers were retracted, against about 0.025% of comparable articles. The score is a relative screening indicator, and no real-world probability has been validated.
- **The fairer estimate for real use is a ROC-AUC of 0.726** (0.676 to 0.769), from a model trained only on outcomes already known when the test papers were observed.
- **The task is harder within a journal:** ROC-AUC is 0.709 against papers from the same journal and 0.813 against papers from other journals in the same field.
- **The test is not fully blind.** See [METHODOLOGY.md](METHODOLOGY.md#test-set-disclosure).

Check every number yourself with `python -m src.verify`, which recomputes them from the saved predictions.

## Which papers can be scored

The model answers its question only for papers like those it was tested on, so every paper is checked first. The scanner, the API and the PDF report show the same status.

| Result | Papers |
|---|---|
| Score and category | Journal articles from 2012 to 2018 that meet the study's criteria, with at least 13 of 14 signals |
| Exploratory score, no category | Other years, fewer than 5 listed references, a placeholder date, or 7 to 12 signals |
| No score | Less than 24 months old, unknown date, retracted before month 24, not a research article, or fewer than 7 signals |

For every paper in the first row, the 36-month prediction window has already closed. A full result is therefore a retrospective assessment. Forecasts for newer papers are exploratory only.

## How it works

```mermaid
flowchart LR
  A[DOI or PDF] --> B[OpenAlex, Crossref, PubMed, Retraction Watch]
  B --> C[14 signals at month 24] --> Q{Eligible?} --> D[Random forest] --> E[Calibration] --> F[Score and category]
  D --> G[SHAP explanation] --> H[Report]
  F --> H
```

React and Vite in front, Flask and Waitress behind, scikit-learn and SHAP for the model. The same code computes the signals for training and for live analysis. See [ARCHITECTURE.md](ARCHITECTURE.md).

## Run it

You need Python 3.12 and Node 22 or later. The label file is not in the repository; the first command below fetches it (about 60 MB).

```bash
python -m venv .venv
.venv\Scripts\activate            # macOS and Linux: source .venv/bin/activate
pip install -r requirements-dev.txt
python -m src.download_labels     # skip if data/retractions.csv exists
```

Then start two terminals:

```bash
python -m backend.app             # terminal 1: API on port 5000
```

```bash
cd frontend                       # terminal 2: site on port 5173
npm install
npm run dev
```

Open http://localhost:5173. For containers and production, see [DEPLOYMENT.md](DEPLOYMENT.md).

## Test it

```bash
python -m pytest
cd frontend
npm test
npm run test:e2e
```

Details: [TESTING.md](TESTING.md).

## Rebuild the model

```bash
python -m src.dataset_builder --wait-for-budget
python -m src.train
python -m src.verify
```

Without an OpenAlex key, a first build can need more than one day of the free query budget. It resumes from its cache.

## Documentation

[Architecture](ARCHITECTURE.md) | [Dataset](DATASET.md) | [Methodology](METHODOLOGY.md) | [API](API.md) | [Deployment](DEPLOYMENT.md) | [Testing](TESTING.md) | [Model card](MODEL_CARD.md) | [Limitations](LIMITATIONS.md)
