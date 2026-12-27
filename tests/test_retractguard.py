"""
RetractGuard Comprehensive Automated Test Suite
NOTE: Any mock or synthetic PDF/API payloads constructed inside this test file are strictly
isolated software-testing fixtures and are never mixed into training or evaluation datasets.
"""

import io
import os
import json
from datetime import date
from unittest.mock import patch

import pymupdf
import joblib
import pytest

from src.config import FEATURE_COLUMNS, SCHEMA_VERSION
from src.data_pipeline import (
    normalize_doi,
    is_valid_doi,
    classify_citation_activity_trend,
    extract_peer_review_turnaround,
    fetch_citing_activity_windows,
)
from src.document_processor import (
    DocumentProcessingError,
    sanitize_and_save_upload,
    cleanup_temp_file,
    extract_and_verify_pdf,
)
from src.features import build_feature_dataframe, compute_data_completeness
from src.inference import RetractionPredictor
from src.report_generator import generate_analysis_pdf_report
from backend.app import app


def _make_test_pdf_bytes(text: str, encrypt: bool = False) -> bytes:
    """Create a synthetic in-memory PDF strictly for software unit testing."""
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), text, fontsize=11)
    if encrypt:
        out = doc.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_128, owner_pw="secret", user_pw="secret")
    else:
        out = doc.tobytes()
    doc.close()
    return out


class _MockFileStorage:
    def __init__(self, filename: str, content: bytes):
        self.filename = filename
        self.stream = io.BytesIO(content)


def test_doi_normalization_and_validation():
    assert normalize_doi("https://doi.org/10.1038/S41586-021-03819-2.") == "10.1038/s41586-021-03819-2"
    assert normalize_doi("doi: 10.7759/cureus.28875") == "10.7759/cureus.28875"
    assert normalize_doi("Unavailable") is None
    assert normalize_doi("not-a-doi") is None
    assert is_valid_doi("10.1103/PhysRevLett.124.041101")
    assert not is_valid_doi("10.12/bad")


def test_feature_schema_excludes_citation_velocity():
    assert "citation_velocity" not in FEATURE_COLUMNS
    assert "recent_citations_12m" in FEATURE_COLUMNS
    assert "prior_citations_12m" in FEATURE_COLUMNS
    assert "citation_activity_delta" in FEATURE_COLUMNS


def test_citation_activity_windows_dedup_and_trend():
    assert classify_citation_activity_trend(15, 5) == "increasing"
    assert classify_citation_activity_trend(5, 15) == "decreasing"
    assert classify_citation_activity_trend(10, 10) == "stable"
    assert classify_citation_activity_trend(0, 0) == "stable"
    assert classify_citation_activity_trend(None, 5) == "unavailable"

    # Mock OpenAlex citing records with duplicate IDs and boundary dates
    fake_records = [
        {"id": "https://openalex.org/W1", "doi": "10.1000/a", "publication_date": "2026-06-01"},
        {"id": "https://openalex.org/W1", "doi": "10.1000/a", "publication_date": "2026-06-01"},  # duplicate
        {"id": "https://openalex.org/W2", "doi": "10.1000/b", "publication_date": "2026-02-15"},
        {"id": "https://openalex.org/W3", "doi": "10.1000/c", "publication_date": "2026-01-10"},
        {"id": "https://openalex.org/W4", "doi": "10.1000/d", "publication_date": "2025-05-01"},
        {"id": "https://openalex.org/W5", "doi": "10.1000/e", "publication_date": "invalid-date"},
    ]
    with patch("src.data_pipeline._fetch_citing_records_window", return_value=(fake_records, 5, False, None)):
        res = fetch_citing_activity_windows({"id": "https://openalex.org/W999"}, reference_date=date(2026, 12, 16))
        assert res["status"] == "retrieved"
        assert res["recent_citations_12m"] == 3
        assert res["prior_citations_12m"] == 1
        assert res["citation_activity_delta"] == 2
        assert res["citation_activity_trend"] == "increasing"
        assert res["invalid_date_records_skipped"] == 1


def test_peer_review_turnaround_strict_no_substitution():
    cr_valid = {
        "assertion": [
            {"name": "received", "value": "11 May 2021"},
            {"name": "accepted", "value": "12 July 2021"},
        ]
    }
    res_ok = extract_peer_review_turnaround(cr_valid)
    assert res_ok["status"] == "retrieved"
    assert res_ok["review_turnaround_days"] == 62

    cr_missing_accepted = {
        "created": {"date-parts": [[2022, 1, 1]]},
        "published": {"date-parts": [[2022, 5, 1]]},
        "assertion": [{"name": "received", "value": "2022-01-01"}],
    }
    res_miss = extract_peer_review_turnaround(cr_missing_accepted)
    assert res_miss["status"] == "unavailable"
    assert res_miss["review_turnaround_days"] is None


def test_pdf_validation_security_and_error_handling(tmp_path):
    # Unsupported extension
    with pytest.raises(DocumentProcessingError) as exc1:
        sanitize_and_save_upload(_MockFileStorage("paper.txt", b"hello"), upload_dir=str(tmp_path))
    assert exc1.value.status_code == 415

    # Fake PDF header
    with pytest.raises(DocumentProcessingError) as exc2:
        sanitize_and_save_upload(_MockFileStorage("../../evil.pdf", b"not a real pdf"), upload_dir=str(tmp_path))
    assert exc2.value.status_code == 415

    # Oversized PDF
    with pytest.raises(DocumentProcessingError) as exc3:
        sanitize_and_save_upload(_MockFileStorage("big.pdf", b"%PDF-" + b"0" * 500), upload_dir=str(tmp_path), max_bytes=100)
    assert exc3.value.status_code == 413

    # Corrupted PDF
    corrupt_path = tmp_path / "corrupt.pdf"
    corrupt_path.write_bytes(b"%PDF-1.4\n%%%broken-stream")
    with pytest.raises(DocumentProcessingError) as exc4:
        extract_and_verify_pdf(str(corrupt_path), "corrupt.pdf", 25)
    assert exc4.value.code == "corrupted_pdf"

    # Encrypted / password-protected PDF
    enc_bytes = _make_test_pdf_bytes("Encrypted paper text", encrypt=True)
    enc_path = tmp_path / "enc.pdf"
    enc_path.write_bytes(enc_bytes)
    with pytest.raises(DocumentProcessingError) as exc5:
        extract_and_verify_pdf(str(enc_path), "enc.pdf", len(enc_bytes))
    assert exc5.value.code == "encrypted_pdf"


def test_pdf_ambiguous_title_matching_requires_confirmation(tmp_path):
    pdf_bytes = _make_test_pdf_bytes(
        "SYNTHETIC TEST PAPER TITLE ABOUT PROTEIN FOLDING\n"
        "Alice Researcher, Bob Scientist\n"
        "Abstract\nThis synthetic test abstract describes a study for unit testing extraction.\n"
        "1. Introduction\nBody text here.\n"
    )
    path, safe_name, sz = sanitize_and_save_upload(_MockFileStorage("test_paper.pdf", pdf_bytes), upload_dir=str(tmp_path))
    try:
        ambiguous_oa = [
            {"source": "OpenAlex", "doi": "10.1000/match1", "title": "Synthetic Test Paper Title About Protein Folding", "publication_year": 2022, "journal": "J1", "authors": ["Alice"]},
            {"source": "OpenAlex", "doi": "10.1000/match2", "title": "Synthetic Test Paper Title About Protein Folding Part II", "publication_year": 2022, "journal": "J2", "authors": ["Alice"]},
        ]
        with patch("src.document_processor.search_openalex_by_title", return_value=ambiguous_oa), \
             patch("src.document_processor.search_crossref_by_title", return_value=[]):
            out = extract_and_verify_pdf(path, safe_name, sz)
            assert out["match_status"] == "ambiguous_matches"
            assert len(out["candidate_matches"]) == 2
            assert out["requires_user_confirmation"] is True
    finally:
        cleanup_temp_file(path)


def test_schema_version_incompatibility_guard(tmp_path):
    bad_bundle = {
        "schema_version": "1.0.0",
        "feature_columns": ["author_count", "citation_velocity"],
        "estimator": object(),
        "raw_estimator": object(),
    }
    bad_path = tmp_path / "legacy_model.joblib"
    joblib.dump(bad_bundle, bad_path)
    pred = RetractionPredictor(model_path=str(bad_path))
    assert not pred.is_ready
    assert "mismatch" in (pred.load_error or "").lower()


def test_missingness_preservation_and_completeness():
    df = build_feature_dataframe([{"author_count": 3, "cited_by_count": 10}])
    assert list(df.columns) == FEATURE_COLUMNS
    assert df.loc[0, "author_count"] == 3.0
    assert df.loc[0, "review_turnaround_days"] != df.loc[0, "review_turnaround_days"]  # NaN preserved

    comp = compute_data_completeness({"author_count": 3, "cited_by_count": 10})
    assert comp["available_count"] == 2
    assert comp["total_count"] == len(FEATURE_COLUMNS)


def test_pdf_report_generation():
    sample_analysis = {
        "paper_metadata": {
            "title": "Sample Paper Title",
            "doi": "10.1038/s41586-021-03819-2",
            "authors_display": "Author A, Author B",
            "journal": "Nature",
            "publisher": "Nature Portfolio",
            "publication_year": 2021,
            "publication_date": "2021-07-15",
            "open_access_status": "Open Access",
            "metadata_sources": ["OpenAlex", "Crossref"],
            "retrieval_status": "complete",
        },
        "prediction": {
            "risk_score": 14.2,
            "risk_level": "Low",
            "model_name": "Calibrated XGBoost",
            "schema_version": SCHEMA_VERSION,
            "prediction_timestamp": "2026-12-17T00:00:00Z",
            "calibration_note": "Platt Scaling",
            "thresholds_note": "0-29.9 Low, 30-59.9 Moderate, 60-100 High",
        },
        "data_completeness": {"available_count": 14, "total_count": 14, "completeness_pct": 100.0, "level": "High"},
        "explanations": {
            "method": "SHAP TreeExplainer",
            "factors": [
                {
                    "label": "Verified Prior Author Retractions",
                    "formatted_value": "0",
                    "availability_status": "calculated",
                    "contribution": -0.45,
                    "explanation": "Observed value (0) is associated with lower predicted retraction risk.",
                }
            ],
        },
        "signals": {
            "author_signals": {"items": []},
            "citation_network": {"observation_windows": {}, "items": []},
            "journal_metadata": {"items": []},
        },
    }
    pdf_bytes = generate_analysis_pdf_report(sample_analysis)
    assert pdf_bytes.startswith(b"%PDF-")
    assert len(pdf_bytes) > 1500


def test_flask_api_validation_and_error_codes():
    client = app.test_client()

    r_health = client.get("/api/health")
    assert r_health.status_code == 200
    assert r_health.get_json()["schema_version"] == SCHEMA_VERSION

    r_bad_doi = client.post("/api/predict", json={"doi": "invalid-doi"})
    assert r_bad_doi.status_code in (400, 503)

    r_bad_fig = client.get("/api/figures/../../etc/passwd")
    assert r_bad_fig.status_code in (400, 404)

    r_empty_upload = client.post("/api/upload", data={})
    assert r_empty_upload.status_code == 400
