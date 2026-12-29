# API

Base path `/api`. Requests and responses are JSON unless noted. Every response has an `X-Request-ID` header.

| Method | Path | Purpose | Limit per minute |
|---|---|---|---|
| GET | `/health` | Model, label data and configuration status | none |
| GET | `/monitoring` | Runtime counters since start | none |
| GET | `/paper/{doi}` | Metadata only | 90 |
| POST | `/predict` | Full analysis for a DOI | 40 |
| POST | `/upload` | Read a PDF and look for its record | 30 |
| POST | `/analyze-document` | Analysis for a PDF or confirmed details | 30 |
| POST | `/report` | PDF report for an analysis | 30 |
| GET | `/metrics` | Evaluation results of the released model | none |
| GET | `/figures/{name}` | Evaluation figures (PNG) | none |

## Errors

```json
{"error": "That is not a valid DOI. A DOI looks like 10.1038/s41586-021-03819-2.", "code": "invalid_doi", "request_id": "..."}
```

| Status | Codes |
|---|---|
| 400 | `invalid_json`, `missing_doi`, `invalid_doi`, `missing_metadata`, `missing_file`, `invalid_payload`, `analysis_not_verified` |
| 404 | `doi_not_found`, `figure_not_found`, `not_found` |
| 409 | `confirmation_required`: the PDF matches several records, or its DOI belongs to another title |
| 413, 415, 422 | `file_too_large`, unsupported type, `corrupted_pdf`, `encrypted_pdf`, `empty_pdf` |
| 429 | `rate_limited`, with a `Retry-After` header |
| 500 | `internal_error`. Details are only in the server log |
| 503 | `model_unavailable`, `upstream_unavailable` (also when only OpenAlex, the main source, fails), `metrics_unavailable`, `metrics_schema_mismatch` |

## POST /predict

```bash
curl -X POST localhost:5000/api/predict -H "Content-Type: application/json" -d '{"doi": "10.1371/journal.pone.0153598"}'
```

| Field | Content |
|---|---|
| `paper_metadata` | Title, authors, journal, dates, sources, `retrieval_status` (`complete`, `partial`, `pdf_only`), known retraction notice |
| `eligibility` | `status`, `label`, `score_mode` (`full`, `exploratory`, `withheld`), `summary`, `reasons`, `study_role`, `observable_from` |
| `observation` | Date the signals describe, and whether the paper is inside the tested range |
| `prediction` | `risk_score` (0 to 100), `calibrated_probability`, `risk_level`, thresholds, model and version, test evidence for the category, disclaimer |
| `data_completeness` | How many of the 14 signals were available |
| `explanations` | Signed SHAP contributions with plain-language text, `base_value`, and `model_output` before calibration |
| `signals` | Every signal with value, source and reason if unavailable, in three groups |
| `signature` | Needed by `/report` |

### Eligibility (changed in 4.2)

Before 4.2, every paper received a score and a category. Now a paper that the model was not built for does not:

| `score_mode` | `status` | `risk_score` | `risk_level`, `category_evidence` | `explanations` |
|---|---|---|---|---|
| `full` | `eligible` | number | present | present |
| `exploratory` | `outside_period`, `outside_study`, `limited_data` | number | `null` | present |
| `withheld` | `too_recent`, `unknown_date`, `already_retracted`, `unsupported_document`, `insufficient_data` | `null` | `null` | `null` |

These are successful analyses (status 200): metadata and signals are still returned. `reasons` lists everything that applies, the decisive one first. `study_role` says whether the model was trained or tested on the paper.

A signal without a value has `"value": null` and `"imputed": true` in `explanations`. `imputed_value` is what the model used instead, the median of its training papers.

`calibrated_probability` is calibrated to the study, which over-samples retractions. It is not a real-world probability. See [METHODOLOGY.md](METHODOLOGY.md).

## GET /metrics

The content of `models/model_metrics.json`. The charts in the interface use only this.

Changed in 4.1, all additions except the first:

- `model_comparison[].curves`: each point is now `[x, y, threshold]` instead of `[x, y]`. The interface needs the cut-off behind each point. The first two values are unchanged.
- `model_comparison[].operating_points`: `[threshold, true positives, false positives]` for cut-offs from 0 to 1.
- `model_version`, `evaluation_config` (seed, folds, resamples, data checksums), `subgroups`, `categories.score_histogram`, `dataset.external_overlap`, `robustness.missingness_audit`.
- `likelihood_ratio` and `estimated_rate` for each risk category. `estimated_rate` is an untested extrapolation. Since 4.2 it is no longer shown in the interface or returned by `/predict`.

## POST /upload and /analyze-document

`/upload` takes `multipart/form-data` with a `file` field and returns extracted details, `match_status` and up to five candidate records. Send the confirmed result to `/analyze-document`:

```json
{"doi": "10.1000/xyz", "confirmed_metadata": {"title": "...", "authors": ["..."], "journal": "...", "publication_date": "2016-05-04"}}
```

`publication_date` or `publication_year` is used when the DOI record has no date, and never replaces the date in the record. Without a DOI the signals cannot be looked up, so the answer has the status `insufficient_data` or `unknown_date` and no score. `match_status` is `lookup_failed` when a source did not answer, which is different from `no_match_found`. `/analyze-document` also accepts a PDF directly and answers 409 when the match needs confirmation.

## POST /report

Send `{"analysis": <response of /predict>}` unchanged, or `{"doi": "..."}` to run a new analysis. Edited analyses are refused.
