"""Point-in-time features, labels and sampling rules."""
from datetime import date, timedelta

import pytest

from src import dataset_builder as db
from src import historical_features as hf
from src.api_client import normalize_doi, parse_date_safe
from src.data_pipeline import observation_context
from src.features import build_feature_dataframe
from src.retraction_watch import get_retraction_watch_index

OBS = date(2017, 1, 14)


def work(doi="10.5555/ok", published="2015-01-15", **changes):
    base = {
        "id": "https://openalex.org/W1", "doi": f"https://doi.org/{doi}", "title": "A study", "type": "article",
        "publication_date": published, "is_retracted": False,
        "authorships": [{"author": {"id": f"https://openalex.org/A{i}"}} for i in range(3)],
        "referenced_works": [f"https://openalex.org/W{i}" for i in range(10, 20)],
        "primary_location": {"source": {"id": "https://openalex.org/S1", "display_name": "Test Journal", "issn_l": "1", "type": "journal"}},
        "field": "Medicine", "field_id": "27", "open_access": {"oa_status": "gold"}, "ids": {"pmid": "https://pubmed.ncbi.nlm.nih.gov/123"},
    }
    return {**base, **changes}


@pytest.mark.parametrize("raw, expected", [
    ("https://dx.doi.org/10.1000/ABC", "10.1000/abc"), (" doi:10.1000/x). ", "10.1000/x"), ("10.1000/a(b)c", "10.1000/a(b)c"),
    ("", None), (None, None), ("http://example.com", None), ("10.1/x", None),
])
def test_doi_normalisation(raw, expected):
    assert normalize_doi(raw) == expected


def test_only_day_precise_dates_are_accepted():
    assert parse_date_safe("2015-03-02") == date(2015, 3, 2)
    assert parse_date_safe("2015") is None and parse_date_safe("not a date") is None


def test_citations_after_the_observation_date_are_ignored():
    citing = [("a", OBS), ("b", OBS + timedelta(days=1)), ("c", OBS - timedelta(days=364)),
              ("d", OBS - timedelta(days=365)), ("a", OBS), ("e", None)]
    counts = hf.count_citation_windows(citing, OBS)
    assert (counts["cited_by_count"], counts["recent_citations_12m"], counts["prior_citations_12m"]) == (3, 2, 1)
    assert counts["citation_activity_delta"] == 1 and counts["undated_records"] == 1


def test_author_output_excludes_publication_year_and_later():
    author = {"total": 100, "by_year": {2014: 5, 2015: 7, 2016: 30, 2020: 40}}
    assert hf.prior_works(author, 2015) == 23


def test_merged_author_profiles_are_detected():
    assert hf.is_merged_profile({"total": 900, "by_year": {2014: 400}}, 2015)
    assert not hf.is_merged_profile({"total": 90, "by_year": {2014: 10}}, 2015)


def test_collaboration_ignores_works_outside_the_window():
    pub = date(2015, 1, 15)
    inside, future, old = date(2014, 1, 1), date(2015, 2, 1), date(2010, 1, 1)
    result = hf._collaboration_metrics(["A1", "A2"], [(inside, ["A1", "A2", "X"]), (future, ["A1", "Y"]), (old, ["A1", "Z"])], pub)
    assert result["graph_nodes"] == 3 and result["prior_works_used"] == 1
    assert result["coauthor_clustering_coeff"] == 1.0


def test_author_retractions_use_only_earlier_notices(monkeypatch):
    paper = hf.PaperRef(doi="10.5555/new", work_id="W1", pub_date=date(2016, 7, 1), obs_date=date(2018, 7, 1), author_ids=["A1"], author_count=1)
    rows = [["10.5555/in-window", ["A1"]], ["10.5555/too-late", ["A1"]], ["10.5555/new", ["A1"]], ["10.5555/not-listed", ["A1"]]]
    monkeypatch.setattr(hf, "_query_all", lambda *a, **k: rows)
    assert hf.author_retraction_features([paper], get_retraction_watch_index()) == {"10.5555/new": 1}


def test_failed_lookup_stays_missing_instead_of_zero(monkeypatch):
    paper = hf.paper_ref_from_openalex(work(), OBS)
    monkeypatch.setattr(hf, "_query_all", lambda *a, **k: None)
    index = get_retraction_watch_index()
    assert hf.author_retraction_features([paper], index) == {}
    assert hf.citation_features([paper]) == {} and hf.self_citation_features([paper]) == {}
    assert build_feature_dataframe([{}]).isna().all(axis=None)


def test_self_citation_ratio_uses_all_references_as_denominator(monkeypatch):
    paper = hf.paper_ref_from_openalex(work(), OBS)
    monkeypatch.setattr(hf, "_query_all", lambda *a, **k: [["W10", ["A1"]], ["W11", ["A2"]], ["W99", ["A1"]], ["W12", ["A9"]]])
    assert hf.self_citation_features([paper])[paper.doi]["self_citation_ratio"] == 0.2


def test_large_teams_use_first_nine_and_last_author():
    paper = hf.PaperRef("10.1/x", "W1", OBS, OBS, author_ids=[f"A{i}" for i in range(30)])
    assert paper.team == [f"A{i}" for i in range(9)] + ["A29"]


def test_review_time_rejects_reversed_and_implausible_dates():
    ok = hf.turnaround_from_dates(date(2015, 1, 1), date(2015, 3, 1), "Crossref")
    assert ok["review_turnaround_days"] == 59
    assert hf.turnaround_from_dates(date(2015, 3, 1), date(2015, 1, 1), "Crossref")["review_turnaround_days"] is None
    assert hf.turnaround_from_dates(date(2005, 1, 1), date(2015, 1, 1), "Crossref")["review_turnaround_days"] is None


@pytest.mark.parametrize("status, flag", [("gold", 1), ("hybrid", 1), ("bronze", 0), ("green", 0), ("closed", 0), (None, None)])
def test_open_access_counts_only_access_at_publication(status, flag):
    assert hf.open_access_flag(status) == flag


@pytest.mark.parametrize("doi, label, reason", [
    ("10.5555/in-window", 1, "retracted_in_horizon"), ("10.5555/too-early", None, "retracted_before_observation"),
    ("10.5555/too-late", 0, "retracted_after_horizon"), ("10.5555/twice", 1, "retracted_in_horizon"),
    ("10.5555/clean", 0, "not_retracted_by_horizon"),
])
def test_labels_follow_the_fixed_horizon(doi, label, reason):
    assert db.assign_label(work(doi), get_retraction_watch_index()) == (label, reason)


def test_papers_without_full_follow_up_or_with_undated_retractions_get_no_label():
    index = get_retraction_watch_index()
    assert db.assign_label(work(published="2019-06-01"), index)[0] is None
    assert db.assign_label(work("10.5555/flagged", is_retracted=True), index) == (None, "retraction_date_unknown")


@pytest.mark.parametrize("changes, reason", [
    ({}, None), ({"type": "editorial"}, "not_a_journal_article"), ({"publication_date": "2011-05-05"}, "outside_publication_years"),
    ({"publication_date": "2015-01-01", "ids": {"pmid": None}}, "imprecise_publication_date"), ({"authorships": []}, "no_authors"),
    ({"referenced_works": []}, "too_few_references"), ({"title": "Retraction notice: A study"}, "notice_or_commentary"),
    ({"title": "RETRACTED: A study"}, None),
])
def test_inclusion_criteria(changes, reason):
    assert db.exclusion_reason(work(**changes)) == reason


def test_journal_counts_stop_at_the_cutoff():
    index = get_retraction_watch_index()
    assert index.count_journal_retractions_before("Test Journal", date(2018, 6, 1)) == 2
    assert index.count_journal_retractions_before("Test Journal", date(2022, 1, 1)) == 5
    assert "10.5555/concern" not in index.retracted_dois


@pytest.mark.parametrize("published, stage, valid", [
    (date(2026, 6, 1), "early", False), (date(2023, 6, 1), "active", False), (date(2015, 6, 1), "retrospective", True), (None, "unknown", False)])
def test_observation_context_flags_papers_outside_the_tested_range(published, stage, valid):
    context = observation_context(published, today=date(2026, 12, 27))
    assert context["stage"] == stage and context["within_validated_range"] is valid
