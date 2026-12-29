"""
Can the model score this paper, and how far can the score be trusted?

The study's inclusion criteria live here, so that dataset construction and live analysis
apply the same rules. A paper gets one of three treatments:

``full``         inside the studied population: score and risk category
``exploratory``  a score can be computed, but the paper is unlike the studied ones: no category
``withheld``     the question the model answers does not apply, or too little is known: no score
"""

import hashlib
import json
import os
import re
from datetime import date, timedelta
from functools import lru_cache
from typing import Any, Dict, List, Optional, Tuple

from src.api_client import parse_date_safe
from src.config import FEATURE_COLUMNS, MAX_PUBLICATION_YEAR, MIN_PUBLICATION_YEAR, MODELS_DIR, OBSERVATION_LAG_DAYS

MIN_REFERENCES = 5
NOTICE_TITLE = re.compile(
    r"^\W*(correction|corrigend|errat|retraction|withdraw|expression of concern|editorial|"
    r"letter to|reply to|response to|comment on|book review|in memoriam|obituary)", re.IGNORECASE,
)

# Of the 2,480 study and external papers, 2,473 have at least 13 signals and none has fewer than 7.
MIN_SIGNALS_FOR_CATEGORY = 13
MIN_SIGNALS_FOR_SCORE = 7

PERIOD = f"{MIN_PUBLICATION_YEAR} to {MAX_PUBLICATION_YEAR}"
LABELS = {
    "eligible": "Eligible", "outside_period": "Outside the studied period", "outside_study": "Outside the study criteria",
    "limited_data": "Too few signals for a category", "too_recent": "Too recent to score",
    "unknown_date": "Publication date unknown", "already_retracted": "Retracted before month 24",
    "unsupported_document": "Not a research article", "insufficient_data": "Not enough data to score",
}
# Shortened hashes of the study DOIs, written by training, so a paper the model learned from is recognised.
STUDY_PAPERS_PATH = os.path.join(MODELS_DIR, "study_papers.json")
STUDY_ROLES = {
    "development": "The model was trained on this paper, so the score is not an independent check.",
    "test": "This paper was in the test set. The model did not learn from it.",
    "external": "This paper was in the external sample. The model did not learn from it.",
}
EXPLORATORY = {"outside_period", "outside_study", "limited_data"}


def exclusion_reason(work: Optional[Dict[str, Any]], check_years: bool = True) -> Optional[str]:
    """Inclusion criteria applied identically to retracted papers, controls and live requests."""
    if not work:
        return "not_in_openalex"
    source = (work.get("primary_location") or {}).get("source") or {}
    if work.get("type") not in {"article", "review"} or source.get("type") != "journal":
        return "not_a_journal_article"
    pub_date = parse_date_safe(work.get("publication_date"))
    if check_years and (not pub_date or not MIN_PUBLICATION_YEAR <= pub_date.year <= MAX_PUBLICATION_YEAR):
        return "outside_publication_years"
    if pub_date and pub_date.month == 1 and pub_date.day == 1 and not (work.get("ids") or {}).get("pmid"):
        return "imprecise_publication_date"
    if not work.get("authorships"):
        return "no_authors"
    if len(work.get("referenced_works") or []) < MIN_REFERENCES:
        return "too_few_references"
    if NOTICE_TITLE.match(work.get("title") or "") and not (work.get("title") or "").upper().startswith("RETRACTED"):
        return "notice_or_commentary"
    return None


def doi_digest(doi: str) -> str:
    return hashlib.sha256(doi.lower().encode()).hexdigest()[:16]


@lru_cache(maxsize=1)
def _study_papers() -> Dict[str, str]:
    if not os.path.exists(STUDY_PAPERS_PATH):
        return {}
    with open(STUDY_PAPERS_PATH, encoding="utf-8") as handle:
        return {digest: role for role, digests in json.load(handle).items() for digest in digests}


def study_role(doi: Optional[str]) -> Optional[Dict[str, str]]:
    """Whether the released model was trained or tested on this paper."""
    role = _study_papers().get(doi_digest(doi)) if doi else None
    return {"role": role, "text": STUDY_ROLES[role]} if role else None


def _long(day: date) -> str:
    return f"{day.day} {day:%B %Y}"


def _date_problem(pub_date: Optional[date], year: Optional[int], today: date) -> Optional[Tuple[str, str]]:
    lag = timedelta(days=OBSERVATION_LAG_DAYS)
    if pub_date is None and year is None:
        return "unknown_date", "The publication date is unknown, so it cannot be checked whether the paper has reached month 24."
    earliest, latest = (pub_date, pub_date) if pub_date else (date(year, 1, 1), date(year, 12, 31))
    if latest + lag <= today:
        return None
    if earliest + lag <= today:
        return "unknown_date", f"Only the year {year} is known. An exact date is needed to check whether the paper has reached month 24."
    when = f"on {_long(pub_date + lag)}" if pub_date else f"in {year + 2} at the earliest"
    return "too_recent", (
        f"The model reads a paper's record 24 months after publication. This paper reaches that point {when}. "
        "Until then its citation history is incomplete, and a score would not be comparable with the study.")


def assess_eligibility(
    publication_date: Any, publication_year: Any, available_signals: int, exclusion: Optional[str] = None,
    doi: Optional[str] = None, retraction_notice: Optional[Dict[str, Any]] = None, today: Optional[date] = None,
) -> Dict[str, Any]:
    """Every reason that applies, most serious first. The first one decides the status."""
    today = today or date.today()
    pub_date = parse_date_safe(publication_date)
    try:
        year = pub_date.year if pub_date else int(publication_year)
    except (TypeError, ValueError):
        year = None

    reasons: List[Tuple[str, str]] = []
    problem = _date_problem(pub_date, year, today)
    if problem:
        reasons.append(problem)
    if exclusion in ("not_a_journal_article", "notice_or_commentary", "no_authors"):
        reasons.append(("unsupported_document", {
            "not_a_journal_article": "The record is not a journal article. The model was built for journal articles and reviews only.",
            "notice_or_commentary": "The title looks like a notice, letter or editorial, which the study left out.",
            "no_authors": "The record lists no authors, and author signals carry most of the information.",
        }[exclusion]))
    notice = retraction_notice or {}
    retracted_on = parse_date_safe(notice.get("retraction_date")) if notice.get("retraction_nature") == "Retraction" else None
    if pub_date and retracted_on and retracted_on <= pub_date + timedelta(days=OBSERVATION_LAG_DAYS):
        reasons.append(("already_retracted", (
            "The paper was retracted before month 24. The model predicts later retractions, so there is nothing left to predict.")))
    if available_signals < MIN_SIGNALS_FOR_SCORE:
        reasons.append(("insufficient_data", (
            f"Only {available_signals} of {len(FEATURE_COLUMNS)} signals {'is' if available_signals == 1 else 'are'} available. "
            f"No paper in the study had fewer than {MIN_SIGNALS_FOR_SCORE}, so a score would mostly reflect filled-in values.")))
    if year is not None and not MIN_PUBLICATION_YEAR <= year <= MAX_PUBLICATION_YEAR and not (problem and problem[0] == "too_recent"):
        reasons.append(("outside_period", (
            f"It was published in {year}. The model was built and tested on papers from {PERIOD}, so its accuracy here is unknown.")))
    if exclusion in ("too_few_references", "imprecise_publication_date"):
        reasons.append(("outside_study", {
            "too_few_references": f"OpenAlex lists fewer than {MIN_REFERENCES} references for it. The study left such papers out.",
            "imprecise_publication_date": "Its recorded date, 1 January, is often a placeholder. The study left such papers out.",
        }[exclusion]))
    if MIN_SIGNALS_FOR_SCORE <= available_signals < MIN_SIGNALS_FOR_CATEGORY:
        reasons.append(("limited_data", (
            f"Only {available_signals} of {len(FEATURE_COLUMNS)} signals are available. Nearly every paper in the study had at least "
            f"{MIN_SIGNALS_FOR_CATEGORY}.")))

    status = reasons[0][0] if reasons else "eligible"
    # A reason for withholding outranks one that only limits the score.
    status = next((code for code, _ in reasons if code not in EXPLORATORY), status)
    mode = "full" if status == "eligible" else "exploratory" if status in EXPLORATORY else "withheld"
    summary = {
        "full": f"This paper meets the study's criteria: a journal article from {PERIOD}, observed 24 months after publication.",
        "exploratory": "The score is exploratory. No risk category is given, because the model was not tested on papers like this one.",
        "withheld": "No score is given for this paper.",
    }[mode]
    reaches = pub_date + timedelta(days=OBSERVATION_LAG_DAYS) if pub_date else None
    ordered = sorted(reasons, key=lambda r: r[0] != status)
    return {
        "status": status, "label": LABELS[status], "score_mode": mode, "summary": summary,
        "reasons": [{"code": code, "text": text} for code, text in ordered],
        "study_role": study_role(doi), "observable_from": reaches.isoformat() if reaches else None,
    }
