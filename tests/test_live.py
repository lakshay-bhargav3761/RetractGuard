"""End-to-end checks against the real scholarly APIs: pytest -m live"""
import pytest

from src.data_pipeline import retrieve_and_assemble_paper

pytestmark = pytest.mark.live


def test_real_paper_is_assembled():
    paper = retrieve_and_assemble_paper("10.1371/journal.pone.0153598")
    assert paper["metadata"]["retrieval_status"] == "complete"
    assert paper["raw_features"]["author_count"] and paper["observation"]["observation_date"].startswith("2018")


def test_unknown_doi_is_reported_as_missing():
    with pytest.raises(LookupError):
        retrieve_and_assemble_paper("10.5555/this-doi-does-not-exist-000")
