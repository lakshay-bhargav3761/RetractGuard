# Testing

```bash
pip install -r requirements-dev.txt
python -m pytest                        # unit, API, ML and regression tests, no network
python -m pytest -m live                # real OpenAlex, Crossref and PubMed

cd frontend && npm ci
npm test                                # component tests
npm run test:e2e                        # browser tests (Edge on Windows, Chromium elsewhere)
```

<!-- RESULTS:tests -->

| Suite | Covers |
|---|---|
| `tests/test_features_history.py` | DOI and date parsing, point-in-time features, label rules, inclusion criteria, missing values staying missing |
| `tests/test_ml_pipeline.py` | Group-safe folds, in-fold preprocessing, metrics against hand-worked values, SHAP additivity, released model against its reported scores |
| `tests/test_api.py` | Response contract, validation, error shape, rate limits, CORS, path traversal, forged reports, uploads, log privacy |
| `tests/test_retractguard.py` | The original version 3 suite, unchanged |
| `tests/test_live.py` | One known and one unknown DOI through the real services |
| `frontend/tests/unit` | Scanner workflow, validation, errors, PDF review |
| `frontend/tests/e2e` | Complete workflows, keyboard use, WCAG A and AA checks with axe, layout at 360, 768 and 1280 px |

## Notes

- Test papers and labels are invented and marked as such. They never reach the study data or a reported metric.
- The network is blocked in tests, so an accidental request fails.
- Browser tests use the real backend and released model. Only paper retrieval is replaced, by a fixed record.
- One integrity test needs the study tables. It is skipped where they are absent, as in CI.
- Both notebooks run from start to finish with `jupyter nbconvert --to notebook --execute --inplace notebooks/*.ipynb` after a dataset build.
