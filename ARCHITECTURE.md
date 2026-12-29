# Architecture

RetractGuard has two paths that share one feature implementation: an offline path that builds a dataset and trains a model, and an online path that scores one paper at a time.

```mermaid
flowchart LR
  subgraph Sources
    RW[Retraction Watch CSV]
    OA[OpenAlex]
    CR[Crossref]
    PM[PubMed]
  end
  subgraph Offline
    DB[dataset_builder] --> TR[train] --> ART[(model + metrics + figures)]
  end
  subgraph Online
    UI[React app] -->|/api| API[Flask API]
    API --> INF[inference] --> EXP[SHAP explanation]
    API --> DOC[document_processor]
    API --> REP[report_generator]
  end
  HF[historical_features<br/>shared by both paths]
  Sources --> HF
  HF --> DB
  HF --> INF
  ART --> INF
  ART --> API
```

## Modules

| Module | Responsibility |
|---|---|
| `src/config.py` | Paths, target definition, feature schema and the audit record of each feature |
| `src/api_client.py` | DOI and date parsing, HTTP with caching, rate limits, retries and budget handling |
| `src/retraction_watch.py` | In-memory index of retraction notices |
| `src/historical_features.py` | The 14 features as of an observation date, for one paper or thousands |
| `src/dataset_builder.py` | Cohort selection, matching, labels, manifest |
| `src/train.py`, `src/evaluation.py`, `src/figures.py` | Tuning, selection, calibration, metrics, figures |
| `src/verify.py` | Recomputes the reported metrics from saved predictions and checks the data rules |
| `src/data_pipeline.py` | Live retrieval, metadata and provenance for one DOI |
| `src/features.py` | Feature frame, SHAP values, plain-language explanations |
| `src/eligibility.py` | Study inclusion criteria, and whether a scanned paper gets a category, an exploratory score or no score |
| `src/inference.py` | Loads the model bundle and builds the analysis payload |
| `src/document_processor.py` | PDF validation, text extraction, DOI and title matching |
| `src/report_generator.py` | PDF report |
| `backend/` | HTTP API, structured logs, runtime counters, payload signatures, WSGI entry point |
| `frontend/src/` | React app: home (the default page), scanner, analytics, methodology |

## Life of a DOI request

1. The API validates and normalises the DOI, then applies the rate limit.
2. OpenAlex and Crossref records are fetched in parallel. If neither knows the DOI the response is 404. If OpenAlex fails, or both do, it is 503.
3. The observation date is set to 24 months after publication, or today for newer papers.
4. Six lookups run in parallel and compute the features at that date. A failed lookup leaves its feature missing and records the reason.
5. The eligibility check decides whether the paper gets a category, an exploratory score or no score.
6. If a score is allowed, the calibrated model returns it. SHAP values come from the uncalibrated model inside it.
7. The payload is signed, so that `/api/report` can refuse edited analyses.

## Decisions

- **One feature implementation.** Training on batch code and serving with different code is a common source of silent errors. Here a live request is a batch of one.
- **Missing stays missing.** The API client returns errors, not empty results. A count that could not be retrieved is never turned into 0.
- **A versioned bundle.** The model file carries its schema, feature order, thresholds, calibration, library versions and test results. The API refuses a bundle whose schema differs from the code.
- **Evaluation is data.** The interface draws every number and chart from `models/model_metrics.json`, which training writes. No metric is typed into the frontend. The sample result on the homepage is invented and labelled as an illustrative preview.
- **Files, not a database.** The app stores no user data. Uploaded PDFs are deleted after extraction, and only public API responses are cached.

## Known constraints

- Rate limits and runtime counters live in process memory. Run one API process with several threads, or move them to a shared store before scaling out.
- Live requests depend on third-party APIs. An uncached analysis can take several seconds.
