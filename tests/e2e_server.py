"""
API for browser tests: the real backend and released model, with retrieval replaced by a
fixed, invented paper so the tests do not depend on external services.
"""
import copy
import os
import sys
from datetime import date

import tests.conftest  # noqa: F401  (sets the test label file)
from waitress import serve

from backend import app as backend
from src import document_processor, inference
from src.config import FEATURE_COLUMNS, FEATURE_METADATA
from src.data_pipeline import observation_context, parse_date_safe

VALUES = [4, 120, 60.5, 1, 12, 7, 5, 2, 0.1, 0.2, 0.6, 0.0004, None, 1]
DATES = {"later": "2021-07-15", "recent": f"{date.today().year}-01-02"}  # DOI ending: publication date


def fake_paper(doi, rw_index=None):
    if doi.endswith("missing"):
        raise LookupError("No record was found for this DOI in OpenAlex or Crossref.")
    raw = dict(zip(FEATURE_COLUMNS, VALUES))
    published = next((day for name, day in DATES.items() if doi.endswith(name)), "2016-05-04")
    return copy.deepcopy({
        "metadata": {"doi": doi, "title": "An invented paper for browser tests", "authors": ["Ana One", "Bo Two"],
                     "authors_display": "Ana One, Bo Two", "journal": "Test Journal", "publisher": "Test Press",
                     "publication_year": int(published[:4]), "publication_date": published, "metadata_sources": ["OpenAlex", "Crossref"],
                     "retrieval_status": "complete", "known_retraction_notice": None},
        "observation": observation_context(parse_date_safe(published)),
        "raw_features": raw,
        "provenance": {c: {"status": "unavailable" if raw[c] is None else FEATURE_METADATA[c]["kind"],
                           "source": FEATURE_METADATA[c]["source_name"], "note": "No dates found" if raw[c] is None else None} for c in FEATURE_COLUMNS},
        "details": {"citation_activity": {"citation_activity_trend": "increasing"}},
    })


inference.retrieve_and_assemble_paper = fake_paper
document_processor.search_openalex_by_title = document_processor.search_crossref_by_title = lambda *a, **k: []

if __name__ == "__main__":
    serve(backend.app, host="127.0.0.1", port=int(sys.argv[1] if len(sys.argv) > 1 else os.environ.get("PORT", 5055)))
