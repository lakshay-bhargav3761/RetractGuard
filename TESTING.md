# Testing

```bash
pip install -r requirements-dev.txt
python -m pytest                        # unit, API, ML and regression tests, no network
python -m pytest -m live                # real OpenAlex, Crossref and PubMed

cd frontend && npm ci
npm test                                # component tests
npm run test:e2e                        # browser tests (Edge on Windows, Chromium elsewhere)
```

| Suite | Covers |
|---|---|
| `tests/test_features_history.py` | DOI and date parsing, point-in-time features, label rules, inclusion criteria, missing values staying missing |
| `tests/test_ml_pipeline.py` | Group-safe folds, in-fold preprocessing, metrics against hand-worked values, SHAP additivity, cut-offs, prevalence estimates, every reported metric recomputed from saved predictions |
| `tests/test_api.py` | Response contract, validation, error shape, rate limits, CORS, path traversal, forged reports, uploads, log privacy |
| `tests/test_eligibility.py` | Date boundaries, inclusion rules, the same status through DOI, PDF and report, withheld scores, filled-in values, source outages, dataset counts, released imputer |
| `tests/test_retractguard.py` | The original version 3 suite, unchanged |
| `tests/test_api_client.py` | Timeouts, retries, unreadable answers and total failure of the scholarly services |
| `tests/test_live.py` | One known and one unknown DOI through the real services |
| `frontend/tests/unit` | Scanner workflow, validation, errors, upload progress, PDF review, chart tooltips by mouse and keyboard, metric switching, error boundary, homepage loading and error states |
| `frontend/tests/e2e` | Complete workflows, homepage and navigation links, charts against API values, the cut-off slider, keyboard use, WCAG A and AA checks with axe, layout at 360, 768 and 1280 px |

## Other checks

```bash
python -m src.verify                    # recompute the reported metrics and check the data rules
ruff check src backend tests            # lint
cd frontend && npm run build            # production build
```

With the study tables present, `src.verify` also runs the saved model again and checks the labels, dates and splits. Without them it uses `models/predictions.csv` only.

## Not covered

- The containers are built and started only in CI.
- Reading scanned PDFs needs Tesseract. Without it, the app says that no text could be read.

## Notes

- Test papers and labels are invented and marked as such. They never reach the study data or a reported metric.
- The network is blocked in tests, so an accidental request fails.
- Browser tests use the real backend and released model. Only paper retrieval is replaced, by fixed records.
- Two integrity tests need the study tables. They are skipped where the tables are absent, as in CI.
- Both notebooks run from start to finish with `jupyter nbconvert --to notebook --execute --inplace notebooks/*.ipynb` after a dataset build.
