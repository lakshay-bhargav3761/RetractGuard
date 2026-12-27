"""
Shared fixtures. Everything generated here is invented test data: it checks the software
and never reaches the study dataset, the trained model or a reported metric.
"""
import os
import sys
import tempfile
from datetime import date

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from tests.fixtures.make_retraction_watch_sample import write  # noqa: E402

# Must be set before src.config is imported: a small index keeps tests fast and lets CI run
# without the full Retraction Watch file.
_CSV = os.path.join(tempfile.gettempdir(), f"retractguard_test_{os.getpid()}", "retraction_watch.csv")
write(_CSV)
os.environ["RETRACTGUARD_RETRACTION_WATCH_CSV"] = _CSV
os.environ.setdefault("LOG_FORMAT", "text")

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import pymupdf  # noqa: E402
import pytest  # noqa: E402

from src.config import FEATURE_COLUMNS, FEATURE_METADATA, SCHEMA_VERSION  # noqa: E402


@pytest.fixture(autouse=True)
def no_network(monkeypatch, request):
    """Fail loudly when a test would reach the internet by accident."""
    if request.node.get_closest_marker("live"):
        return
    import requests

    def blocked(self, method, url, **kwargs):
        raise requests.ConnectionError(f"Network is disabled in tests: {url}")

    monkeypatch.setattr(requests.Session, "request", blocked)
    monkeypatch.setattr("src.api_client.time.sleep", lambda _s: None)


@pytest.fixture
def make_pdf():
    def build(text, pages=1):
        doc = pymupdf.open()
        for _ in range(pages):
            doc.new_page().insert_text((72, 72), text, fontsize=11)
        data = doc.tobytes()
        doc.close()
        return data
    return build


@pytest.fixture(scope="session")
def toy_data():
    """240 invented papers in matched sets of four, with a learnable signal and gaps."""
    rng = np.random.default_rng(0)
    n = 240
    X = pd.DataFrame(rng.gamma(2.0, 2.0, size=(n, len(FEATURE_COLUMNS))), columns=FEATURE_COLUMNS)
    y = np.tile([1, 0, 0, 0], n // 4)
    X.loc[y == 1, "prior_author_retractions"] += 3
    X.loc[rng.random(n) < 0.3, "review_turnaround_days"] = np.nan
    return X, y, np.repeat(np.arange(n // 4), 4)


@pytest.fixture(scope="session")
def toy_bundle(toy_data):
    from src.train import _pipeline, _xgb, calibrated
    X, y, groups = toy_data
    final = calibrated(_pipeline(_xgb(n_estimators=30)), X, y, groups)
    return {
        "schema_version": SCHEMA_VERSION, "feature_columns": FEATURE_COLUMNS, "model_name": "Test model",
        "base_model_name": "XGBoost", "estimator": final, "raw_estimator": final.calibrated_classifiers_[0].estimator,
        "background_sample": X.head(40), "trained_at": "2026-01-01T00:00:00+00:00", "calibration_method": "Platt scaling",
        "operating_thresholds": {"moderate_min": 20.0, "high_min": 50.0},
        "category_evidence": [{"category": c, "papers": 10, "retracted": 2, "observed_rate": 0.2, "ci": [0.06, 0.51]}
                              for c in ("Low", "Moderate", "High")],
        "evaluation_context": None,
    }


@pytest.fixture
def assembled():
    """What the retrieval layer returns for one paper, with one signal missing."""
    from src.data_pipeline import observation_context
    values = [4, 120, 60.5, 0, 12, 7, 5, 2, 0.1, 0.2, 0.6, 0.0004, None, 1]
    raw = dict(zip(FEATURE_COLUMNS, values))
    return {
        "metadata": {"doi": "10.5555/example", "title": "A <b>test</b> paper & more", "authors": ["Ana One", "Bo Two"],
                     "authors_display": "Ana One, Bo Two", "journal": "Test Journal", "publisher": "Test Press",
                     "publication_year": 2016, "publication_date": "2016-05-04", "open_access_status": "Gold",
                     "metadata_sources": ["OpenAlex", "Crossref"], "retrieval_status": "complete", "known_retraction_notice": None},
        "observation": observation_context(date(2016, 5, 4)),
        "raw_features": raw,
        "provenance": {c: {"status": "unavailable" if raw[c] is None else FEATURE_METADATA[c]["kind"],
                           "source": FEATURE_METADATA[c]["source_name"], "note": "Not supplied" if raw[c] is None else None}
                       for c in FEATURE_COLUMNS},
        "details": {"citation_activity": {"citation_activity_trend": "increasing"}},
    }


@pytest.fixture
def client(monkeypatch, toy_bundle, assembled):
    """API client with a small test model and no external calls."""
    from backend import app as backend
    from src import inference
    monkeypatch.setattr(backend.predictor, "model_bundle", toy_bundle)
    monkeypatch.setattr(backend.predictor, "load_error", None)
    monkeypatch.setattr(inference, "retrieve_and_assemble_paper", lambda doi, rw_index=None: assembled)
    backend._RATE_BUCKETS.clear()
    return backend.app.test_client()
