"""
Live retrieval for a single paper.

Fetches OpenAlex and Crossref records, then computes the 14 features with the same
point-in-time functions used to build the training data (``src.historical_features``).
"""

import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from typing import Any, Dict, List, Optional, Tuple

from src import historical_features as hf
from src.api_client import (
    DOI_EXTRACT_PATTERN,
    is_valid_doi,
    normalize_doi,
    openalex_list_blocked_seconds,
    parse_date_safe,
    request_json,
    short_openalex_id,
)
from src.config import (
    CROSSREF_BASE_URL,
    FEATURE_COLUMNS,
    FEATURE_METADATA,
    MAX_CITING_RECORDS_PAGES,
    MAX_PUBLICATION_YEAR,
    MIN_PUBLICATION_YEAR,
    OBSERVATION_LAG_DAYS,
    OBSERVATION_WINDOW_DAYS,
    OPENALEX_BASE_URL,
    PREDICTION_HORIZON_DAYS,
)
from src.eligibility import exclusion_reason
from src.retraction_watch import RetractionWatchIndex, get_retraction_watch_index

__all__ = [
    "DOI_EXTRACT_PATTERN", "UpstreamUnavailableError", "build_publication_metadata",
    "classify_citation_activity_trend", "extract_peer_review_turnaround", "fetch_citing_activity_windows",
    "fetch_crossref_work", "fetch_openalex_work", "fetch_publication_records", "get_retraction_watch_index",
    "is_valid_doi", "normalize_doi", "observation_context", "retrieve_and_assemble_paper",
    "search_crossref_by_title", "search_openalex_by_title",
]

logger = logging.getLogger("retractguard.pipeline")

RECORD_CACHE_HOURS = 24 * 14


class UpstreamUnavailableError(RuntimeError):
    """The scholarly APIs could not be reached, so the DOI's existence is unknown."""


# ---------------------------------------------------------------------------
# Record retrieval
# ---------------------------------------------------------------------------

def _fetch_openalex(doi: str) -> Tuple[Optional[Dict[str, Any]], int, Optional[str]]:
    return request_json(
        f"{OPENALEX_BASE_URL}/works/https://doi.org/{doi}", api_name="openalex",
        cache_ns="oa_work", cache_key=doi, cache_max_age_hours=RECORD_CACHE_HOURS,
    )


def _fetch_crossref(doi: str) -> Tuple[Optional[Dict[str, Any]], int, Optional[str]]:
    data, status, error = request_json(
        f"{CROSSREF_BASE_URL}/works/{doi}", api_name="crossref",
        cache_ns="cr_work", cache_key=doi, cache_max_age_hours=RECORD_CACHE_HOURS,
    )
    return (data.get("message", data) if data else None), status, error


def fetch_openalex_work(doi: str) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    norm = normalize_doi(doi)
    if not norm:
        return None, "Invalid DOI format"
    data, _, error = _fetch_openalex(norm)
    return data, error


def fetch_crossref_work(doi: str) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    norm = normalize_doi(doi)
    if not norm:
        return None, "Invalid DOI format"
    data, _, error = _fetch_crossref(norm)
    return data, error


def fetch_publication_records(doi: str) -> Tuple[Optional[Dict[str, Any]], Optional[Dict[str, Any]], Dict[str, Optional[str]]]:
    """
    Fetch both records for a DOI.

    Raises ``LookupError`` when both sources answer that the DOI does not exist and
    ``UpstreamUnavailableError`` when a source failed and neither returned a record.
    """
    with ThreadPoolExecutor(max_workers=2) as pool:
        oa_future, cr_future = pool.submit(_fetch_openalex, doi), pool.submit(_fetch_crossref, doi)
        (oa_work, oa_status, oa_error), (cr_work, cr_status, cr_error) = oa_future.result(), cr_future.result()
    if oa_work is None and cr_work is None:
        if oa_status == 404 and cr_status == 404:
            raise LookupError(f"No record of DOI '{doi}' was found in OpenAlex or Crossref.")
        raise UpstreamUnavailableError(
            "The scholarly metadata services could not be reached. Please try again in a few minutes."
        )
    return oa_work, cr_work, {"openalex": oa_error, "crossref": cr_error}


# ---------------------------------------------------------------------------
# Title search (PDF matching)
# ---------------------------------------------------------------------------

def _crossref_authors(record: Dict[str, Any]) -> List[str]:
    names = (" ".join(p for p in (a.get("given"), a.get("family")) if p).strip() for a in record.get("author") or [])
    return [n for n in names if n]


def _openalex_authors(work: Dict[str, Any]) -> List[str]:
    names = (((a.get("author") or {}).get("display_name") or "").strip() for a in work.get("authorships") or [])
    return [n for n in names if n]


def _crossref_year(record: Dict[str, Any]) -> Optional[int]:
    for key in ("published", "published-print", "published-online", "created"):
        parts = (record.get(key) or {}).get("date-parts") or []
        if parts and parts[0] and parts[0][0]:
            return int(parts[0][0])
    return None


def search_openalex_by_title(
    title: str, author_hint: Optional[str] = None, year_hint: Optional[int] = None, limit: int = 5
) -> Optional[List[Dict[str, Any]]]:
    """Records with a similar title, or None when OpenAlex did not answer."""
    if not title or len(title.strip()) < 5:
        return []
    params: Dict[str, Any] = {
        "search": title.strip()[:300],
        "per-page": max(1, min(10, limit)),
        "select": "id,doi,title,publication_year,publication_date,primary_location,authorships",
    }
    if year_hint and 1900 <= int(year_hint) <= date.today().year + 1:
        params["filter"] = f"publication_year:{int(year_hint) - 1}-{int(year_hint) + 1}"
    data, _, _ = request_json(f"{OPENALEX_BASE_URL}/works", api_name="openalex", params=params)
    if data is None:
        return None
    results = []
    for item in (data or {}).get("results") or []:
        source = (item.get("primary_location") or {}).get("source") or {}
        results.append({
            "source": "OpenAlex", "doi": normalize_doi(item.get("doi")), "title": item.get("title"),
            "publication_year": item.get("publication_year"), "publication_date": item.get("publication_date"),
            "journal": source.get("display_name"), "publisher": source.get("host_organization_name"),
            "authors": _openalex_authors(item),
        })
    return results


def search_crossref_by_title(title: str, author_hint: Optional[str] = None, limit: int = 5) -> Optional[List[Dict[str, Any]]]:
    """Records with a similar title, or None when Crossref did not answer."""
    if not title or len(title.strip()) < 5:
        return []
    params: Dict[str, Any] = {
        "query.title": title.strip()[:300],
        "rows": max(1, min(10, limit)),
        "select": "DOI,title,author,container-title,publisher,published,published-print,published-online,created",
    }
    if author_hint:
        params["query.author"] = author_hint.strip()[:120]
    data, _, _ = request_json(f"{CROSSREF_BASE_URL}/works", api_name="crossref", params=params)
    if data is None:
        return None
    return [
        {
            "source": "Crossref", "doi": normalize_doi(item.get("DOI")), "title": (item.get("title") or [None])[0],
            "publication_year": _crossref_year(item), "publication_date": None,
            "journal": (item.get("container-title") or [None])[0], "publisher": item.get("publisher"),
            "authors": _crossref_authors(item),
        }
        for item in ((data or {}).get("message") or {}).get("items") or []
    ]


# ---------------------------------------------------------------------------
# Citation activity and editorial dates
# ---------------------------------------------------------------------------

def classify_citation_activity_trend(recent_12m: Optional[int], prior_12m: Optional[int]) -> str:
    """Describe the change between the two 12-month windows."""
    if recent_12m is None or prior_12m is None:
        return "unavailable"
    diff = recent_12m - prior_12m
    if abs(diff) < 2:
        return "stable"
    if prior_12m == 0:
        return "increasing"
    change = diff / prior_12m
    return "increasing" if change >= 0.20 else "decreasing" if change <= -0.20 else "stable"


def _fetch_citing_records_window(
    short_work_id: str, win_start: Optional[date], win_end: date, max_pages: int = MAX_CITING_RECORDS_PAGES
) -> Tuple[Optional[List[Dict[str, Any]]], Optional[int], bool, Optional[str]]:
    """Citing works published up to ``win_end``: ``(records, reported_total, truncated, error)``."""
    records: List[Dict[str, Any]] = []
    total: Optional[int] = None
    filters = [f"cites:{short_work_id}", f"to_publication_date:{win_end.isoformat()}"]
    if win_start:
        filters.append(f"from_publication_date:{win_start.isoformat()}")
    for page in range(1, max_pages + 1):
        data, _, error = request_json(
            f"{OPENALEX_BASE_URL}/works", api_name="openalex",
            params={"filter": ",".join(filters), "select": "id,doi,publication_date", "per-page": 200, "page": page},
            cache_ns="oa_cites_v4", cache_key=f"{short_work_id}:{win_start}:{win_end}:{page}", cache_max_age_hours=24 * 7,
        )
        if data is None:
            return (records, total, True, error) if records else (None, None, False, error)
        batch = data.get("results") or []
        total = int((data.get("meta") or {}).get("count") or 0)
        records.extend(batch)
        if len(records) >= total or not batch:
            return records, total, False, None
    return records, total, True, None


def fetch_citing_activity_windows(
    oa_work: Optional[Dict[str, Any]], reference_date: Optional[date] = None
) -> Dict[str, Any]:
    """Citation counts up to ``reference_date``, split into two equal 365-day windows."""
    end = reference_date or date.today()
    recent_start = end - timedelta(days=OBSERVATION_WINDOW_DAYS - 1)
    prior_start = recent_start - timedelta(days=OBSERVATION_WINDOW_DAYS)
    result: Dict[str, Any] = {
        "observation_date": end.isoformat(),
        "latest_window": {"start": recent_start.isoformat(), "end": end.isoformat()},
        "preceding_window": {
            "start": prior_start.isoformat(), "end": (recent_start - timedelta(days=1)).isoformat(),
        },
        "cited_by_count": None, "recent_citations_12m": None, "prior_citations_12m": None,
        "citation_activity_delta": None, "citation_activity_trend": "unavailable", "status": "unavailable",
        "deduplicated_records_checked": 0, "invalid_date_records_skipped": 0, "truncated_at_limit": False,
        "reason": None,
    }
    work_id = short_openalex_id((oa_work or {}).get("id"))
    if not work_id:
        return {**result, "reason": "No OpenAlex record for this paper"}

    if oa_work.get("cited_by_count") == 0:
        records, truncated = [], False
    else:
        records, _, truncated, error = _fetch_citing_records_window(work_id, None, end)
        if records is None or truncated:
            # A truncated list would undercount, so it is reported as unavailable instead.
            return {**result, "truncated_at_limit": truncated, "reason": error or "The paper has more than 2,000 citing works, too many to count here"}

    counts = hf.count_citation_windows(
        ((short_openalex_id(r.get("id")) or normalize_doi(r.get("doi")), parse_date_safe(r.get("publication_date")))
         for r in records), end,
    )
    return {
        **result,
        **{k: counts[k] for k in ("cited_by_count", "recent_citations_12m", "prior_citations_12m", "citation_activity_delta")},
        "citation_activity_trend": classify_citation_activity_trend(
            counts["recent_citations_12m"], counts["prior_citations_12m"]),
        "status": "retrieved",
        "deduplicated_records_checked": counts["unique_records"],
        "invalid_date_records_skipped": counts["undated_records"],
    }


def extract_peer_review_turnaround(cr_data: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Received-to-accepted days from Crossref. Publication or deposit dates are never substituted."""
    result = hf.turnaround_from_dates(*hf.parse_crossref_dates(cr_data or {}), source="Crossref")
    available = result["review_turnaround_days"] is not None
    return {
        **result,
        "status": "retrieved" if available else "unavailable",
        "reason": None if available else "The publisher has not deposited both a received and an accepted date",
    }


# ---------------------------------------------------------------------------
# Assembly
# ---------------------------------------------------------------------------

def build_publication_metadata(
    doi: str, oa_work: Optional[Dict[str, Any]], cr_work: Optional[Dict[str, Any]], rw_index: RetractionWatchIndex
) -> Dict[str, Any]:
    """Merge bibliographic fields, preferring OpenAlex. Missing values stay None."""
    oa, cr = oa_work or {}, cr_work or {}
    source = (oa.get("primary_location") or {}).get("source") or {}
    authors = _openalex_authors(oa) or _crossref_authors(cr)
    pub_date = parse_date_safe(oa.get("publication_date")) or parse_date_safe(cr.get("published"))
    oa_status = (oa.get("open_access") or {}).get("oa_status")
    notice = rw_index.lookup_doi(doi)
    display = ", ".join(authors[:5]) + (f" and {len(authors) - 5} more" if len(authors) > 5 else "")
    return {
        "doi": doi,
        "title": oa.get("title") or (cr.get("title") or [None])[0],
        "authors": authors,
        "authors_display": display or None,
        "journal": source.get("display_name") or (cr.get("container-title") or [None])[0],
        "publisher": source.get("host_organization_name") or cr.get("publisher"),
        "publication_year": oa.get("publication_year") or _crossref_year(cr),
        "publication_date": pub_date.isoformat() if pub_date else None,
        "publication_type": oa.get("type") or cr.get("type"),
        "open_access_status": oa_status.capitalize() if oa_status else None,
        "metadata_sources": [
            name for name, record in (("OpenAlex", oa_work), ("Crossref", cr_work), ("Retraction Watch", notice)) if record
        ],
        "retrieval_status": "complete" if (oa_work and cr_work) else "partial",
        "openalex_id": short_openalex_id(oa.get("id")),
        "known_retraction_notice": notice,
        "openalex_is_retracted_flag": oa.get("is_retracted"),
    }


def observation_context(pub_date: Optional[date], today: Optional[date] = None) -> Dict[str, Any]:
    """Explain which date the features describe and whether the model was validated for it."""
    today = today or date.today()
    if pub_date is None:
        return {
            "observation_date": None, "horizon_end": None, "stage": "unknown", "within_validated_range": False,
            "note": "The publication date is unknown, so time-based signals could not be measured.",
        }
    landmark = pub_date + timedelta(days=OBSERVATION_LAG_DAYS)
    horizon_end = landmark + timedelta(days=PREDICTION_HORIZON_DAYS)
    validated_years = MIN_PUBLICATION_YEAR <= pub_date.year <= MAX_PUBLICATION_YEAR
    if today < landmark:
        stage = "early"
        note = (
            "This paper is less than 24 months old. The signals describe it as of today and will still change."
        )
    elif today <= horizon_end:
        stage = "active"
        note = "Signals are measured 24 months after publication. The 36-month prediction window is still open."
    else:
        stage = "retrospective"
        note = (
            "Signals are measured 24 months after publication. The 36-month prediction window has already "
            "closed, so this is a retrospective score, not a forecast."
        )
    if not validated_years:
        note += f" The model was trained and tested on papers from {MIN_PUBLICATION_YEAR} to {MAX_PUBLICATION_YEAR}."
    return {
        "publication_date": pub_date.isoformat(),
        "observation_date": min(landmark, today).isoformat(),
        "horizon_end": horizon_end.isoformat(),
        "stage": stage,
        "within_validated_range": stage != "early" and validated_years,
        "note": note,
    }


def _unavailable_reason(feature: str, paper: Optional[hf.PaperRef], rw_loaded: bool) -> str:
    if paper is None:
        return "OpenAlex has no dated record for this paper"
    if feature in ("prior_author_retractions", "journal_retraction_rate") and not rw_loaded:
        return "The Retraction Watch dataset is not installed on this server"
    if feature == "review_turnaround_days":
        return "Neither Crossref nor PubMed has both a received and an accepted date"
    if feature == "self_citation_ratio" and not paper.reference_ids:
        return "OpenAlex lists no references for this paper"
    if feature == "journal_retraction_rate":
        return "The journal has no usable publication history in OpenAlex"
    if openalex_list_blocked_seconds() > 0:
        return "The daily OpenAlex query budget is used up; it resets at 00:00 UTC"
    if FEATURE_METADATA[feature]["group"] == "Author Signals" and not paper.team:
        return "OpenAlex has no author identifiers for this paper"
    return "The source did not return usable data"


def retrieve_and_assemble_paper(doi: str, rw_index: Optional[RetractionWatchIndex] = None) -> Dict[str, Any]:
    """Metadata, the 14 raw features, and per-feature provenance for one DOI."""
    norm_doi = normalize_doi(doi)
    if not norm_doi:
        raise ValueError("That is not a valid DOI. A DOI looks like 10.1038/s41586-021-03819-2.")
    rw_index = rw_index or get_retraction_watch_index()
    oa_work, cr_work, errors = fetch_publication_records(norm_doi)
    if oa_work is None and "not found" not in (errors["openalex"] or "").lower():
        # Nearly every signal comes from OpenAlex. An outage must not look like a paper without a record.
        raise UpstreamUnavailableError("OpenAlex, the main data source, did not answer. Please try again in a few minutes.")
    metadata = build_publication_metadata(norm_doi, oa_work, cr_work, rw_index)
    context = observation_context(parse_date_safe(metadata["publication_date"]))
    paper = hf.paper_ref_from_openalex(oa_work) if oa_work else None

    citations: Dict[str, Any] = {"citation_activity_trend": "unavailable"}
    author_info: Dict[str, Any] = {}
    self_cites: Dict[str, Any] = {}
    journal: Dict[str, Any] = {}
    editorial = extract_peer_review_turnaround(cr_work)

    if paper is not None:
        key = paper.doi
        crossref_dates = {key: hf.parse_crossref_dates(cr_work or {})}
        with ThreadPoolExecutor(max_workers=6) as pool:
            f_cites = pool.submit(fetch_citing_activity_windows, oa_work, paper.obs_date)
            f_authors = pool.submit(hf.fetch_author_yearly_counts, paper.team)
            f_retractions = pool.submit(hf.author_retraction_features, [paper], rw_index)
            f_self = pool.submit(hf.self_citation_features, [paper])
            f_journal = pool.submit(hf.journal_retraction_features, [paper], rw_index)
            f_editorial = pool.submit(hf.editorial_features, [paper], crossref_dates)
            authors = f_authors.result()
            network = hf.collaboration_features([paper], authors).get(key, {})
            citations = f_cites.result()
            author_info = {
                **hf.author_output_features([paper], authors).get(key, {}), **network,
                "prior_author_retractions": f_retractions.result().get(key),
                "resolved_author_ids": paper.author_ids, "authors_queried": len(paper.team),
                "authors_truncated": len(paper.author_ids) > len(paper.team),
            }
            self_cites = f_self.result().get(key, {})
            journal = f_journal.result().get(key, {})
            editorial = f_editorial.result()[key]

    raw_features: Dict[str, Any] = {
        "author_count": (paper.author_count if paper else None) or len(metadata["authors"]) or None,
        "max_author_works": author_info.get("max_author_works"),
        "mean_author_works": author_info.get("mean_author_works"),
        "prior_author_retractions": author_info.get("prior_author_retractions"),
        "cited_by_count": citations.get("cited_by_count"),
        "recent_citations_12m": citations.get("recent_citations_12m"),
        "prior_citations_12m": citations.get("prior_citations_12m"),
        "citation_activity_delta": citations.get("citation_activity_delta"),
        "self_citation_ratio": self_cites.get("self_citation_ratio"),
        "coauthor_degree_centrality": author_info.get("coauthor_degree_centrality"),
        "coauthor_clustering_coeff": author_info.get("coauthor_clustering_coeff"),
        "journal_retraction_rate": journal.get("journal_retraction_rate"),
        "review_turnaround_days": editorial.get("review_turnaround_days"),
        "is_open_access": hf.open_access_flag(paper.oa_status) if paper else None,
    }
    provenance = {}
    for name in FEATURE_COLUMNS:
        available = raw_features[name] is not None
        source = FEATURE_METADATA[name]["source_name"]
        if name == "review_turnaround_days" and available:
            source = editorial["source"]
        # Too many citing works is a limit of this tool, not a gap in the source.
        reason = citations.get("reason") if "citation" in name and "self" not in name or name == "cited_by_count" else None
        provenance[name] = {
            "status": FEATURE_METADATA[name]["kind"] if available else "unavailable",
            "source": source,
            "note": None if available else reason or _unavailable_reason(name, paper, rw_index.loaded),
        }
    return {
        "metadata": metadata,
        "study_exclusion": exclusion_reason(oa_work, check_years=False) if oa_work else None,
        "observation": context,
        "raw_features": raw_features,
        "provenance": provenance,
        "details": {
            "citation_activity": citations, "author_history": author_info, "self_citations": self_cites,
            "journal_baseline": journal, "peer_review": editorial,
        },
    }
