"""Which papers may be scored, and the same answer everywhere: DOI, PDF, report and API."""
import io
import json
import os
from datetime import date

import numpy as np
import pandas as pd
import pymupdf
import pytest

from src import data_pipeline
from src.config import FEATURE_COLUMNS, METRICS_JSON_PATH, MODEL_ARTIFACT_PATH, PROCESSED_FEATURES_PATH, UPLOADS_DIR
from src.data_pipeline import UpstreamUnavailableError
from src.eligibility import assess_eligibility, exclusion_reason

TODAY = date(2026, 12, 29)


def assess(published=None, year=None, signals=14, **kwargs):
    return assess_eligibility(published, year, signals, today=TODAY, **kwargs)


@pytest.mark.parametrize("published, year, status, mode", [
    ("2016-05-04", 2016, "eligible", "full"),
    ("2012-01-02", 2012, "eligible", "full"), ("2018-12-31", 2018, "eligible", "full"),
    ("2011-12-31", 2011, "outside_period", "exploratory"), ("2019-01-01", 2019, "outside_period", "exploratory"),
    ("2024-12-29", 2024, "outside_period", "exploratory"),  # reaches month 24 today
    ("2024-12-30", 2024, "too_recent", "withheld"),  # one day short
    ("2026-03-01", 2026, "too_recent", "withheld"), ("2027-02-01", 2027, "too_recent", "withheld"),
    (None, 2016, "eligible", "full"),  # every day of 2016 is old enough
    (None, 2024, "unknown_date", "withheld"),  # depends on the day
    (None, 2026, "too_recent", "withheld"),
    (None, None, "unknown_date", "withheld"), ("not a date", None, "unknown_date", "withheld"),
])
def test_publication_date_rules(published, year, status, mode):
    result = assess(published, year)
    assert (result["status"], result["score_mode"]) == (status, mode)
    assert result["summary"] and (status == "eligible") == (not result["reasons"])


def test_too_recent_explains_when_the_paper_becomes_observable():
    result = assess("2026-03-01")
    assert result["observable_from"] == "2028-02-29"
    assert "29 February 2028" in result["reasons"][0]["text"] and "24 months" in result["reasons"][0]["text"]
    assert [r["code"] for r in result["reasons"]] == ["too_recent"]


@pytest.mark.parametrize("signals, status, mode", [
    (13, "eligible", "full"), (12, "limited_data", "exploratory"), (7, "limited_data", "exploratory"),
    (6, "insufficient_data", "withheld"), (0, "insufficient_data", "withheld")])
def test_signal_rules(signals, status, mode):
    result = assess("2016-05-04", signals=signals)
    assert (result["status"], result["score_mode"]) == (status, mode)


def test_the_most_serious_reason_decides_and_all_are_listed():
    result = assess("2021-07-15", signals=3, exclusion="not_a_journal_article")
    assert result["score_mode"] == "withheld" and result["status"] == "unsupported_document"
    assert {r["code"] for r in result["reasons"]} == {"unsupported_document", "insufficient_data", "outside_period"}


@pytest.mark.parametrize("notice, status", [
    ({"retraction_nature": "Retraction", "retraction_date": "2017-01-01"}, "already_retracted"),
    ({"retraction_nature": "Retraction", "retraction_date": "2019-01-01"}, "eligible"),
    ({"retraction_nature": "Correction", "retraction_date": "2017-01-01"}, "eligible"), (None, "eligible")])
def test_papers_retracted_before_month_24_are_not_scored(notice, status):
    assert assess("2016-05-04", retraction_notice=notice)["status"] == status


WORK = {"type": "article", "publication_date": "2016-05-04", "title": "A study", "ids": {"pmid": "1"}, "authorships": [{}],
        "referenced_works": ["w"] * 5, "primary_location": {"source": {"type": "journal"}}}


@pytest.mark.parametrize("change, reason", [
    ({}, None), ({"type": "book-chapter"}, "not_a_journal_article"), ({"primary_location": None}, "not_a_journal_article"),
    ({"title": "Correction to: A study"}, "notice_or_commentary"), ({"title": "RETRACTED: A study"}, None),
    ({"referenced_works": ["w"] * 4}, "too_few_references"), ({"authorships": []}, "no_authors"),
    ({"publication_date": "2016-01-01", "ids": {}}, "imprecise_publication_date"), ({"publication_date": "2021-05-04"}, None)])
def test_live_requests_use_the_study_inclusion_rules(change, reason):
    from src import dataset_builder
    assert dataset_builder.exclusion_reason is exclusion_reason
    assert exclusion_reason({**WORK, **change}, check_years=False) == reason


# --- One answer in every workflow -----------------------------------------------------------

def set_date(assembled, published):
    assembled["metadata"].update(publication_date=published, publication_year=int(published[:4]) if published else None)


def analyses(client):
    """The same paper through the DOI and the PDF workflow."""
    doi = client.post("/api/predict", json={"doi": "10.5555/example"})
    pdf = client.post("/api/analyze-document", json={"doi": "10.5555/example", "confirmed_metadata": {"doi": "10.5555/example"}})
    assert doi.status_code == pdf.status_code == 200
    return doi.get_json(), pdf.get_json()


def report_text(client, analysis):
    response = client.post("/api/report", json={"analysis": analysis})
    assert response.status_code == 200
    return " ".join("".join(page.get_text() for page in pymupdf.open(stream=response.data)).split())


@pytest.mark.parametrize("published, status", [("2016-05-04", "eligible"), ("2021-07-15", "outside_period"), ("2099-01-01", "too_recent"), (None, "unknown_date")])
def test_doi_pdf_and_report_agree(client, assembled, published, status):
    set_date(assembled, published)
    by_doi, by_pdf = analyses(client)
    assert by_doi["eligibility"] == by_pdf["eligibility"] and by_doi["eligibility"]["status"] == status
    assert by_doi["prediction"]["risk_score"] == by_pdf["prediction"]["risk_score"]
    for analysis in (by_doi, by_pdf):
        text = report_text(client, analysis)
        assert by_doi["eligibility"]["label"] in text
        for reason in by_doi["eligibility"]["reasons"]:
            assert reason["text"][:40] in text


@pytest.mark.parametrize("published", ["2099-01-01", None])
def test_a_withheld_score_appears_nowhere(client, assembled, published):
    set_date(assembled, published)
    body = analyses(client)[0]
    p = body["prediction"]
    assert [p[k] for k in ("risk_score", "calibrated_probability", "risk_level", "category_evidence")] == [None] * 4
    assert body["explanations"] is None and len(body["signals"]) == 3
    text = report_text(client, body)
    assert "Not scored" in text and "out of 100" not in text


def test_an_exploratory_score_has_no_category(client, assembled):
    set_date(assembled, "2021-07-15")
    body = analyses(client)[0]
    p = body["prediction"]
    assert p["risk_score"] is not None and p["risk_level"] is None and p["category_evidence"] is None
    text = report_text(client, body)
    assert "Exploratory, no category" in text and f"{p['risk_score']:.1f}" in text


def test_eligibility_is_part_of_the_signature(client, assembled):
    set_date(assembled, "2021-07-15")
    body = analyses(client)[0]
    body["eligibility"].update(status="eligible", score_mode="full")
    assert client.post("/api/report", json={"analysis": body}).get_json()["code"] == "analysis_not_verified"


def test_a_confirmed_date_fills_a_gap_but_never_replaces_the_record(client, assembled):
    send = lambda: client.post("/api/analyze-document", json={"doi": "10.5555/example", "confirmed_metadata": {"publication_date": "2015-02-03"}}).get_json()  # noqa: E731
    set_date(assembled, "2099-01-01")
    assert send()["eligibility"]["status"] == "too_recent"
    set_date(assembled, None)
    assert send()["eligibility"]["status"] == "eligible"


def test_a_pdf_without_a_record_is_not_scored(client):
    body = client.post("/api/analyze-document", json={"confirmed_metadata": {"title": "Shopping list", "authors": ["A"], "publication_date": "2016-01-05"}}).get_json()
    assert body["prediction"]["risk_score"] is None and body["eligibility"]["status"] == "insufficient_data"


def test_no_unvalidated_real_world_rate_is_returned(client):
    assert "estimated_rate" not in json.dumps(analyses(client)[0])


# --- Filled-in values -----------------------------------------------------------------------

def test_filled_in_values_are_never_shown_as_measurements(client, toy_bundle):
    body = analyses(client)[0]
    factor = next(f for f in body["explanations"]["all_factors"] if f["feature"] == "review_turnaround_days")
    median = toy_bundle["raw_estimator"][0].statistics_[FEATURE_COLUMNS.index("review_turnaround_days")]
    assert factor["value"] is None and factor["formatted_value"] == "Unavailable" and factor["imputed"] is True
    assert factor["imputed_value"] == pytest.approx(median) and "not a measurement" in factor["explanation"]
    others = [f for f in body["explanations"]["all_factors"] if f is not factor]
    assert all(f["imputed"] is False and f["imputed_value"] is None for f in others)
    zero = next(f for f in others if f["feature"] == "prior_author_retractions")
    assert zero["value"] == 0 and zero["formatted_value"] != "Unavailable"
    text = report_text(client, body)
    assert "model used" in text and all(f["label"][:12] in text for f in body["explanations"]["all_factors"])


def test_report_can_print_names_from_other_alphabets(client, assembled):
    names = "\u0141ukasz Dvo\u0159\u00e1k, \u015eule Y\u0131lmaz, \u7814\u7a76"
    assembled["metadata"].update(authors_display=names, title="Study of \u03b2-catenin <i>& more</i>")
    text = report_text(client, analyses(client)[0])
    assert names in text and "\u03b2-catenin <i>& more</i>" in text


def test_heavily_cited_papers_say_why_citations_are_missing(monkeypatch):
    monkeypatch.setattr(data_pipeline, "_fetch_citing_records_window", lambda *a, **k: ([], 50000, True, None))
    result = data_pipeline.fetch_citing_activity_windows({"id": "https://openalex.org/W1", "cited_by_count": 50000}, date(2018, 1, 1))
    assert result["cited_by_count"] is None and "too many" in result["reason"]


# --- Source failures ------------------------------------------------------------------------

def test_an_openalex_outage_is_an_error_and_not_a_paper_without_signals(monkeypatch):
    record = {"title": ["T"], "author": [{"given": "A", "family": "B"}], "published": {"date-parts": [[2016, 5, 4]]}}
    monkeypatch.setattr(data_pipeline, "fetch_publication_records", lambda d: (None, record, {"openalex": "openalex timed out after 15s", "crossref": None}))
    with pytest.raises(UpstreamUnavailableError):
        data_pipeline.retrieve_and_assemble_paper("10.5555/x")
    monkeypatch.setattr(data_pipeline, "fetch_publication_records", lambda d: (None, record, {"openalex": "Resource not found", "crossref": None}))
    paper = data_pipeline.retrieve_and_assemble_paper("10.5555/x")
    assert paper["raw_features"]["cited_by_count"] is None and paper["metadata"]["publication_date"] == "2016-05-04"


def test_a_failed_search_is_not_reported_as_no_match(client, make_pdf):
    # The network is disabled in tests, so both searches fail.
    before = set(os.listdir(UPLOADS_DIR))
    pdf = make_pdf("A Careful Study of Invented Test Documents\nAna One, Bo Two\nAbstract\nThis text exists only for a test of the upload.\n")
    send = lambda path: client.post(path, data={"file": (io.BytesIO(pdf), "a.pdf")}, content_type="multipart/form-data")  # noqa: E731
    assert send("/api/upload").get_json()["match_status"] == "lookup_failed"
    response = send("/api/analyze-document")
    assert response.status_code == 503 and response.get_json()["code"] == "upstream_unavailable"
    assert set(os.listdir(UPLOADS_DIR)) == before


def test_an_ambiguous_pdf_asks_for_confirmation(client, make_pdf, monkeypatch):
    from src import document_processor as dp
    title = "A Careful Study of Invented Test Documents"
    found = [{"source": "OpenAlex", "doi": f"10.5555/{i}", "title": title + " " + "x" * i, "authors": []} for i in (1, 2)]
    monkeypatch.setattr(dp, "search_openalex_by_title", lambda *a, **k: found)
    monkeypatch.setattr(dp, "search_crossref_by_title", lambda *a, **k: [])
    pdf = make_pdf(title + "\nAna One, Bo Two\nAbstract\nThis text exists only for a test of the upload.\n")
    response = client.post("/api/analyze-document", data={"file": (io.BytesIO(pdf), "a.pdf")}, content_type="multipart/form-data")
    body = response.get_json()
    assert response.status_code == 409 and body["code"] == "confirmation_required"
    assert len(body["extraction"]["candidate_matches"]) == 2


# --- Released files -------------------------------------------------------------------------

def test_dataset_counts_agree_everywhere():
    with open(METRICS_JSON_PATH, encoding="utf-8") as handle:
        data = json.load(handle)["dataset"]
    years, splits, study = data["study"]["by_year"], data["splits"], data["study"]
    total = lambda rows, k: sum(r[k] for r in rows)  # noqa: E731
    assert (total(years.values(), "retracted"), total(years.values(), "controls")) == (study["retracted"], study["controls"])
    assert years["2018"]["retracted"] == splits["test"]["positives"]
    assert years["2018"]["retracted"] + years["2018"]["controls"] == splits["test"]["n"]
    assert splits["development"]["n"] + splits["test"]["n"] == study["papers"]


@pytest.mark.skipif(not (os.path.exists(MODEL_ARTIFACT_PATH) and os.path.exists(PROCESSED_FEATURES_PATH)), reason="needs the released model and study tables")
def test_released_imputer_was_fitted_on_development_papers_only():
    import joblib

    from src.features import imputed_values
    bundle, study = joblib.load(MODEL_ARTIFACT_PATH), pd.read_csv(PROCESSED_FEATURES_PATH)
    dev = study[study.publication_year < 2018][FEATURE_COLUMNS].median()
    filled = imputed_values(bundle["raw_estimator"])
    assert list(filled) == bundle["feature_columns"] == FEATURE_COLUMNS
    assert np.allclose([filled[c] for c in FEATURE_COLUMNS], dev.to_numpy())
    assert not np.allclose(dev.to_numpy(), study[FEATURE_COLUMNS].median().to_numpy())


def test_a_paper_used_in_training_is_recognised():
    from src.eligibility import _study_papers, study_role
    assert {r: list(_study_papers().values()).count(r) for r in ("development", "test", "external")} == {"development": 1380, "test": 620, "external": 480}
    assert study_role("10.1371/journal.pone.0202987")["role"] == "test" and study_role("10.5555/x") is None
