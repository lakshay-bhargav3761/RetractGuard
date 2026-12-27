"""API contract, validation, security and the PDF workflow. No external calls."""
import io
import json
import os

import pytest

from backend import app as backend
from src import data_pipeline, inference
from src.config import FEATURE_COLUMNS, UPLOADS_DIR
from src.data_pipeline import UpstreamUnavailableError

DOI = "10.5555/example"


def predict(client):
    response = client.post("/api/predict", json={"doi": DOI})
    assert response.status_code == 200
    return response.get_json()


def test_prediction_contract(client):
    body = predict(client)
    p = body["prediction"]
    assert 0 <= p["risk_score"] <= 100 and p["risk_level"] in ("Low", "Moderate", "High")
    assert p["risk_score"] == pytest.approx(100 * p["calibrated_probability"], abs=0.06)
    assert "not proof of misconduct" in p["disclaimer"]
    assert body["data_completeness"]["available_count"] == 13
    assert body["data_completeness"]["total_count"] == len(FEATURE_COLUMNS)
    assert sum(len(s["items"]) for s in body["signals"].values()) == len(FEATURE_COLUMNS)
    json.dumps(body, allow_nan=False)


@pytest.mark.parametrize("payload, code", [({"doi": "nope"}, "invalid_doi"), ({}, "missing_doi"), ({"doi": ["x"]}, "invalid_doi")])
def test_bad_predict_input(client, payload, code):
    response = client.post("/api/predict", json=payload)
    assert response.status_code == 400 and response.get_json()["code"] == code


@pytest.mark.parametrize("body", [b"not json", b"[1,2]", b""])
def test_malformed_json(client, body):
    response = client.post("/api/predict", data=body, content_type="application/json")
    assert response.status_code == 400 and response.get_json()["code"] == "invalid_json"


@pytest.mark.parametrize("error, status, code", [
    (LookupError("No record was found."), 404, "doi_not_found"), (UpstreamUnavailableError("Sources are down."), 503, "upstream_unavailable"),
    (KeyError("secret_internal_name"), 500, "internal_error"), (RuntimeError("C:/private/path"), 500, "internal_error"),
])
def test_failures_have_one_shape_and_leak_nothing(client, monkeypatch, error, status, code):
    def boom(*_a, **_k):
        raise error
    monkeypatch.setattr(inference, "retrieve_and_assemble_paper", boom)
    response = client.post("/api/predict", json={"doi": DOI}, headers={"X-Request-ID": "abc-123"})
    body = response.get_json()
    assert response.status_code == status and body["code"] == code
    assert body["request_id"] == response.headers["X-Request-ID"]
    assert "secret_internal_name" not in response.text and "private" not in response.text


def test_missing_model_returns_503(client, monkeypatch):
    monkeypatch.setattr(backend.predictor, "model_bundle", None)
    monkeypatch.setattr(backend.predictor, "load_error", "C:/private/model.joblib missing")
    response = client.post("/api/predict", json={"doi": DOI})
    assert response.status_code == 503 and "private" not in response.text
    health = client.get("/api/health")
    assert health.get_json()["status"] == "degraded" and "private" not in health.text


def test_unknown_routes_and_methods_return_json(client):
    assert client.get("/api/nothing").get_json()["code"] == "not_found"
    assert client.get("/api/predict").get_json()["code"] == "method_not_allowed"


def test_rate_limit(client):
    codes = [client.post("/api/predict", json={"doi": "bad"}).status_code for _ in range(41)]
    assert codes[:40] == [400] * 40 and codes[40] == 429


def test_forwarded_address_cannot_bypass_the_rate_limit(client):
    for i in range(40):
        client.post("/api/predict", json={}, headers={"X-Forwarded-For": f"10.0.0.{i}"})
    assert client.post("/api/predict", json={}, headers={"X-Forwarded-For": "9.9.9.9"}).status_code == 429


def test_cross_origin_requests_are_limited(client):
    ok = client.get("/api/health", headers={"Origin": "http://localhost:5173"})
    other = client.get("/api/health", headers={"Origin": "https://evil.example"})
    assert ok.headers.get("Access-Control-Allow-Origin") == "http://localhost:5173"
    assert "Access-Control-Allow-Origin" not in other.headers
    assert ok.headers["X-Content-Type-Options"] == "nosniff"


@pytest.mark.parametrize("name", ["..%2f..%2fREADME.md", "%2e%2e%5csecret.png", "model.joblib", "missing.png"])
def test_figures_cannot_leave_their_folder(client, name):
    assert client.get(f"/api/figures/{name}").status_code in (400, 404)


# --- Report ---------------------------------------------------------------------------------

def test_report_round_trip(client):
    # Re-serialise the way a browser does: 14.0 becomes 14.
    analysis = json.loads(json.dumps(predict(client)), parse_float=lambda s: int(float(s)) if float(s).is_integer() else float(s))
    response = client.post("/api/report", json={"analysis": analysis})
    assert response.status_code == 200 and response.data.startswith(b"%PDF-")
    assert response.headers["Content-Type"] == "application/pdf" and "10.5555_example" in response.headers["Content-Disposition"]


def test_report_contains_the_required_parts(client):
    import pymupdf
    data = client.post("/api/report", json={"analysis": predict(client)}).data
    text = " ".join("".join(page.get_text() for page in pymupdf.open(stream=data)).split())
    for part in ("A <b>test</b> paper & more", "Ana One", "Test Journal", DOI, "Retraction Risk Indicator", "Test model", "not proof of misconduct",
                 "Author Signals", "Citation Network", "Journal & Publication Metadata", "13 of 14"):
        assert part in text, part


@pytest.mark.parametrize("change", [
    lambda a: a["prediction"].update(risk_score=99.9), lambda a: a["paper_metadata"].update(title="Someone else"), lambda a: a.pop("signature")])
def test_edited_analyses_cannot_become_reports(client, change):
    analysis = predict(client)
    change(analysis)
    response = client.post("/api/report", json={"analysis": analysis})
    assert response.status_code == 400 and response.get_json()["code"] == "analysis_not_verified"


@pytest.mark.parametrize("payload", [{}, {"analysis": "x"}, {"analysis": {}}])
def test_report_needs_an_analysis(client, payload):
    assert client.post("/api/report", json=payload).get_json()["code"] == "invalid_payload"


# --- PDF upload -----------------------------------------------------------------------------

def upload(client, data, name="paper.pdf", path="/api/upload", **form):
    return client.post(path, data={"file": (io.BytesIO(data), name), **form}, content_type="multipart/form-data")


@pytest.fixture
def no_matches(monkeypatch):
    from src import document_processor as dp
    monkeypatch.setattr(dp, "search_openalex_by_title", lambda *a, **k: [])
    monkeypatch.setattr(dp, "search_crossref_by_title", lambda *a, **k: [])


PAPER = "A Careful Study of Invented Test Documents\nAna One, Bo Two\nAbstract\nThis text exists only for a test.\n1. Introduction\nBody.\n"


def test_upload_without_doi_then_metadata_only_analysis(client, make_pdf, no_matches):
    before = set(os.listdir(UPLOADS_DIR))
    response = upload(client, make_pdf(PAPER), name="../../../etc/pässwörd.pdf")
    body = response.get_json()
    assert response.status_code == 200 and body["match_status"] == "no_match_found"
    assert "/" not in body["file_info"]["filename"] and set(os.listdir(UPLOADS_DIR)) == before

    result = client.post("/api/analyze-document", json={
        "doi": None, "confirmed_metadata": {"title": "My title", "authors": ["A", "B", "C"], "publication_year": "2016"},
        "document_extraction": body}).get_json()
    assert result["input_mode"] == "pdf" and result["data_completeness"]["available_count"] == 1
    assert result["paper_metadata"]["retrieval_status"] == "pdf_only"
    assert "This text exists only" not in json.dumps(result)


@pytest.mark.parametrize("data, name, status, code", [
    (b"%PDF-1.4 broken", "x.pdf", None, "corrupted_pdf"), (b"hello", "x.pdf", 415, None), (b"%PDF-", "x.exe", 415, None), (b"", "x.pdf", 400, None)])
def test_bad_uploads(client, data, name, status, code):
    before = set(os.listdir(UPLOADS_DIR))
    response = upload(client, data, name)
    assert 400 <= response.status_code < 500 and response.get_json()["error"]
    if status:
        assert response.status_code == status
    if code:
        assert response.get_json()["code"] == code
    assert set(os.listdir(UPLOADS_DIR)) == before


def test_upload_requires_a_file(client):
    assert client.post("/api/upload", data={}).get_json()["code"] == "missing_file"


def test_oversized_upload_is_refused(client, monkeypatch):
    monkeypatch.setitem(backend.app.config, "MAX_CONTENT_LENGTH", 1000)
    response = upload(client, b"%PDF-" + b"0" * 5000)
    assert response.status_code == 413 and response.get_json()["code"] == "file_too_large"


def test_logs_do_not_contain_document_text(client, make_pdf, no_matches, caplog):
    with caplog.at_level("DEBUG"):
        upload(client, make_pdf(PAPER))
    assert "exists only for a test" not in caplog.text


def test_analyse_document_needs_a_doi_or_title(client):
    response = client.post("/api/analyze-document", json={"confirmed_metadata": {"journal": "J"}})
    assert response.get_json()["code"] == "missing_metadata"


# --- Metrics and monitoring -----------------------------------------------------------------

def test_metrics_and_figures_are_served(client):
    metrics = client.get("/api/metrics")
    assert metrics.status_code == 200
    figure = metrics.get_json()["figures"][0]["filename"]
    assert client.get(f"/api/figures/{figure}").data.startswith(b"\x89PNG")


def test_stale_metrics_are_refused(client, monkeypatch, tmp_path):
    old = tmp_path / "m.json"
    old.write_text('{"schema_version": "3.0.0"}')
    monkeypatch.setattr(backend, "METRICS_JSON_PATH", str(old))
    assert client.get("/api/metrics").get_json()["code"] == "metrics_schema_mismatch"
    old.write_text("{broken")
    assert client.get("/api/metrics").get_json()["code"] == "metrics_corrupted"


def test_monitoring_counts_predictions(client):
    before = client.get("/api/monitoring").get_json()
    predict(client)
    after = client.get("/api/monitoring").get_json()
    assert json.dumps(before) != json.dumps(after)


def test_paper_lookup_when_every_source_is_down(client):
    response = client.get("/api/paper/10.5555/never-cached-anywhere")
    assert response.status_code == 503 and response.get_json()["code"] == "upstream_unavailable"


def test_live_and_training_features_share_one_implementation():
    from src import dataset_builder, historical_features
    assert data_pipeline.hf is dataset_builder.hf is historical_features
