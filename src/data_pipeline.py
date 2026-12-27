"""
RetractGuard Data Pipeline Module
Genuine academic metadata ingestion from Retraction Watch (local ground-truth CSV),
OpenAlex API, and Crossref REST API with DOI normalization, rate limiting, retries,
exponential backoff, disk caching, and strict temporal leakage prevention.
"""

import os
import re
import json
import time
import random
import hashlib
import logging
import threading
from datetime import date, datetime, timedelta
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Dict, List, Optional, Tuple, Any, Set

import numpy as np
import pandas as pd
import requests
import networkx as nx

from src.config import (
    CACHE_DIR,
    RETRACTION_WATCH_RAW_PATH,
    CORPUS_RAW_PATH,
    PROCESSED_FEATURES_PATH,
    OPENALEX_BASE_URL,
    CROSSREF_BASE_URL,
    API_TIMEOUT_SECONDS,
    API_MAX_RETRIES,
    API_HEADERS,
    OBSERVATION_WINDOW_DAYS,
    MAX_CITING_RECORDS_PAGES,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("RetractGuardDataPipeline")

os.makedirs(CACHE_DIR, exist_ok=True)

DOI_PATTERN = re.compile(r"^10\.\d{4,9}/[-._;()/:A-Za-z0-9]+$")
DOI_EXTRACT_PATTERN = re.compile(r"(10\.\d{4,9}/[^\s\"'<>\]\)]+)", re.IGNORECASE)

_RATE_LOCK = threading.Lock()
_LAST_REQUEST_TIME: Dict[str, float] = {"openalex": 0.0, "crossref": 0.0}
_MIN_INTERVALS: Dict[str, float] = {"openalex": 0.11, "crossref": 0.16}
_SESSION_LOCAL = threading.local()


def _get_session() -> requests.Session:
    if not hasattr(_SESSION_LOCAL, "session"):
        sess = requests.Session()
        sess.headers.update(API_HEADERS)
        _SESSION_LOCAL.session = sess
    return _SESSION_LOCAL.session


def _respect_rate_limit(api_name: str) -> None:
    min_interval = _MIN_INTERVALS.get(api_name, 0.15)
    with _RATE_LOCK:
        now = time.monotonic()
        elapsed = now - _LAST_REQUEST_TIME.get(api_name, 0.0)
        if elapsed < min_interval:
            time.sleep(min_interval - elapsed)
        _LAST_REQUEST_TIME[api_name] = time.monotonic()


def normalize_doi(raw_doi: Optional[str]) -> Optional[str]:
    """Normalize and validate a DOI string; returns lowercase DOI or None if invalid."""
    if raw_doi is None or (isinstance(raw_doi, float) and np.isnan(raw_doi)):
        return None
    text = str(raw_doi).strip()
    if not text or text.lower() in {"unavailable", "nan", "none", "n/a", "null"}:
        return None

    for prefix in ("https://doi.org/", "http://doi.org/", "https://dx.doi.org/", "http://dx.doi.org/", "doi:"):
        if text.lower().startswith(prefix):
            text = text[len(prefix):].strip()

    # Strip trailing punctuation often picked up from PDFs or citations
    text = text.rstrip(".,;)]}>\"'")
    text = text.strip()
    if DOI_PATTERN.match(text):
        return text.lower()

    # Attempt inner extraction if wrapped
    match = DOI_EXTRACT_PATTERN.search(text)
    if match:
        candidate = match.group(1).rstrip(".,;)]}>\"'")
        if DOI_PATTERN.match(candidate):
            return candidate.lower()
    return None


def is_valid_doi(raw_doi: Optional[str]) -> bool:
    return normalize_doi(raw_doi) is not None


def parse_date_safe(value: Any) -> Optional[date]:
    """Parse common date formats into a datetime.date object, returning None if invalid."""
    if value is None or (isinstance(value, float) and np.isnan(value)):
        return None

    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, datetime):
        return value.date()

    # Crossref date-parts format: [[YYYY, M, D]]
    if isinstance(value, dict) and "date-parts" in value:
        parts_list = value.get("date-parts") or []
        if parts_list and isinstance(parts_list[0], list) and len(parts_list[0]) >= 3:
            try:
                y, m, d = int(parts_list[0][0]), int(parts_list[0][1]), int(parts_list[0][2])
                return date(y, m, d)
            except Exception:
                return None
        return None

    s = str(value).strip()
    if not s or s.lower() in {"nan", "none", "unavailable", "nat"}:
        return None

    # ISO prefix fast path
    iso_match = re.match(r"^(\d{4})-(\d{2})-(\d{2})", s)
    if iso_match:
        try:
            return date(int(iso_match.group(1)), int(iso_match.group(2)), int(iso_match.group(3)))
        except ValueError:
            pass

    for fmt in ("%Y-%m-%d", "%m/%d/%Y %H:%M", "%m/%d/%Y", "%d %B %Y", "%d %b %Y", "%B %d, %Y", "%b %d, %Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue

    try:
        ts = pd.to_datetime(s, errors="coerce")
        if pd.notna(ts):
            return ts.date()
    except Exception:
        pass
    return None


def _cache_path(namespace: str, key: str) -> str:
    digest = hashlib.sha256(f"{namespace}:{key}".encode("utf-8")).hexdigest()[:32]
    return os.path.join(CACHE_DIR, f"{namespace}_{digest}.json")


def _read_cache(namespace: str, key: str, max_age_hours: Optional[int] = None) -> Optional[Any]:
    path = _cache_path(namespace, key)
    if not os.path.exists(path):
        return None
    try:
        if max_age_hours is not None:
            age_hours = (time.time() - os.path.getmtime(path)) / 3600.0
            if age_hours > max_age_hours:
                return None
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def _write_cache(namespace: str, key: str, payload: Any) -> None:
    path = _cache_path(namespace, key)
    tmp_path = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"
    try:
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(payload, f)
        os.replace(tmp_path, path)
    except Exception:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass


def _request_json(
    url: str,
    api_name: str,
    params: Optional[Dict[str, Any]] = None,
    cache_ns: Optional[str] = None,
    cache_key: Optional[str] = None,
    cache_max_age_hours: Optional[int] = None,
    timeout: float = API_TIMEOUT_SECONDS,
    max_retries: int = API_MAX_RETRIES,
) -> Tuple[Optional[Dict[str, Any]], int, Optional[str]]:
    """
    Execute an HTTP GET request with disk caching, rate limiting, and exponential backoff.
    Returns (json_payload, status_code, error_message).
    """
    if cache_ns and cache_key:
        cached = _read_cache(cache_ns, cache_key, max_age_hours=cache_max_age_hours)
        if cached is not None:
            if isinstance(cached, dict) and cached.get("_not_found"):
                return None, 404, "Not found (cached)"
            return cached, 200, None

    sess = _get_session()
    last_err = None
    last_status = 0

    for attempt in range(max_retries + 1):
        _respect_rate_limit(api_name)
        try:
            resp = sess.get(url, params=params, timeout=timeout)
            last_status = resp.status_code

            if resp.status_code == 200:
                data = resp.json()
                if cache_ns and cache_key:
                    _write_cache(cache_ns, cache_key, data)
                return data, 200, None

            if resp.status_code == 404:
                if cache_ns and cache_key:
                    _write_cache(cache_ns, cache_key, {"_not_found": True})
                return None, 404, "Resource not found"

            if resp.status_code == 429:
                retry_after = resp.headers.get("Retry-After")
                if retry_after and retry_after.isdigit() and int(retry_after) > 60:
                    logger.warning(f"{api_name} daily budget/rate limit exhausted (Retry-After={retry_after}s).")
                    return None, 429, f"{api_name} daily budget exhausted (HTTP 429)"
                wait_s = float(retry_after) if (retry_after and retry_after.isdigit()) else (1.0 * (2 ** attempt))
                wait_s = min(15.0, wait_s + random.uniform(0.1, 0.5))
                logger.warning(f"{api_name} rate-limited (429). Backing off {wait_s:.2f}s...")
                time.sleep(wait_s)
                last_err = "Rate limited (HTTP 429)"
                continue

            if resp.status_code >= 500:
                wait_s = min(10.0, 0.5 * (2 ** attempt) + random.uniform(0.05, 0.3))
                last_err = f"Upstream HTTP {resp.status_code}"
                time.sleep(wait_s)
                continue

            return None, resp.status_code, f"HTTP {resp.status_code}"

        except requests.Timeout:
            last_err = f"{api_name} request timed out after {timeout}s"
            time.sleep(min(8.0, 0.4 * (2 ** attempt)))
        except requests.RequestException as exc:
            last_err = f"{api_name} network error: {exc}"
            time.sleep(min(8.0, 0.4 * (2 ** attempt)))
        except ValueError as exc:
            last_err = f"{api_name} invalid JSON response: {exc}"
            break

    return None, last_status, last_err or "Request failed"


# ---------------------------------------------------------------------------
# Retraction Watch Local Ground-Truth Index
# ---------------------------------------------------------------------------

def _normalize_journal_name(name: Optional[str]) -> str:
    if not name or (isinstance(name, float) and np.isnan(name)):
        return ""
    return re.sub(r"\s+", " ", str(name).strip().lower())


class RetractionWatchIndex:
    """In-memory normalized index over the real Retraction Watch CSV dataset."""

    def __init__(self, csv_path: str = RETRACTION_WATCH_RAW_PATH):
        self.csv_path = csv_path
        self.loaded = False
        self.total_rows = 0
        self.retracted_dois: Dict[str, Dict[str, Any]] = {}
        self.all_notice_dois: Dict[str, Dict[str, Any]] = {}
        self.journal_retraction_dates: Dict[str, List[date]] = {}
        self.df: Optional[pd.DataFrame] = None
        self._load()

    def _load(self) -> None:
        if not os.path.exists(self.csv_path):
            logger.warning(f"Retraction Watch CSV not found at {self.csv_path}")
            return

        df = None
        for enc in ("utf-8", "latin1", "cp1252"):
            try:
                df = pd.read_csv(self.csv_path, encoding=enc, low_memory=False)
                break
            except UnicodeDecodeError:
                continue

        if df is None:
            logger.error(f"Could not decode {self.csv_path}")
            return

        self.total_rows = len(df)
        df = df.copy()
        df["norm_doi"] = df.get("OriginalPaperDOI", pd.Series(dtype=str)).apply(normalize_doi)
        df["norm_ret_doi"] = df.get("RetractionDOI", pd.Series(dtype=str)).apply(normalize_doi)
        df["orig_date_parsed"] = df.get("OriginalPaperDate", pd.Series(dtype=str)).apply(parse_date_safe)
        df["ret_date_parsed"] = df.get("RetractionDate", pd.Series(dtype=str)).apply(parse_date_safe)
        df["norm_journal"] = df.get("Journal", pd.Series(dtype=str)).apply(_normalize_journal_name)
        self.df = df

        for _, row in df.iterrows():
            nature = str(row.get("RetractionNature", "") or "").strip()
            ret_dt = row["ret_date_parsed"] if isinstance(row["ret_date_parsed"], date) else None
            orig_dt = row["orig_date_parsed"] if isinstance(row["orig_date_parsed"], date) else None
            rec = {
                "record_id": None if pd.isna(row.get("Record ID")) else row.get("Record ID"),
                "title": None if pd.isna(row.get("Title")) else row.get("Title"),
                "journal": None if pd.isna(row.get("Journal")) else row.get("Journal"),
                "publisher": None if pd.isna(row.get("Publisher")) else row.get("Publisher"),
                "retraction_nature": nature,
                "reason": None if pd.isna(row.get("Reason")) else row.get("Reason"),
                "retraction_date": ret_dt.isoformat() if ret_dt else None,
                "original_paper_date": orig_dt.isoformat() if orig_dt else None,
            }
            for doi_key in (row["norm_doi"], row["norm_ret_doi"]):
                if doi_key and doi_key not in self.all_notice_dois:
                    self.all_notice_dois[doi_key] = rec

            if nature == "Retraction" and row["norm_doi"]:
                self.retracted_dois[row["norm_doi"]] = rec

            if nature == "Retraction" and row["norm_journal"] and ret_dt:
                self.journal_retraction_dates.setdefault(row["norm_journal"], []).append(ret_dt)

        for j in self.journal_retraction_dates:
            self.journal_retraction_dates[j].sort()

        self.loaded = True
        logger.info(
            f"Loaded Retraction Watch index: {self.total_rows:,} rows, "
            f"{len(self.retracted_dois):,} unique retracted DOIs."
        )

    def lookup_doi(self, doi: Optional[str]) -> Optional[Dict[str, Any]]:
        norm = normalize_doi(doi)
        if not norm:
            return None
        return self.retracted_dois.get(norm) or self.all_notice_dois.get(norm)

    def count_journal_retractions_before(self, journal_name: Optional[str], cutoff_date: date) -> int:
        norm_j = _normalize_journal_name(journal_name)
        if not norm_j:
            return 0
        dates = self.journal_retraction_dates.get(norm_j, [])
        return sum(1 for d in dates if d < cutoff_date)

    def count_author_prior_retractions(self, prior_dois: List[str], cutoff_date: date) -> int:
        """Count verified retracted DOIs among an author's prior works strictly before cutoff_date."""
        count = 0
        seen: Set[str] = set()
        for raw_d in prior_dois:
            nd = normalize_doi(raw_d)
            if not nd or nd in seen:
                continue
            seen.add(nd)
            rec = self.retracted_dois.get(nd)
            if not rec:
                continue
            ret_dt = parse_date_safe(rec.get("retraction_date"))
            if ret_dt is not None and ret_dt < cutoff_date:
                count += 1
        return count


_RW_INDEX_SINGLETON: Optional[RetractionWatchIndex] = None
_RW_LOCK = threading.Lock()


def get_retraction_watch_index() -> RetractionWatchIndex:
    global _RW_INDEX_SINGLETON
    with _RW_LOCK:
        if _RW_INDEX_SINGLETON is None:
            _RW_INDEX_SINGLETON = RetractionWatchIndex()
        return _RW_INDEX_SINGLETON


# ---------------------------------------------------------------------------
# OpenAlex & Crossref Retrieval Functions
# ---------------------------------------------------------------------------

def _short_oa_id(oa_id: Optional[str]) -> Optional[str]:
    if not oa_id:
        return None
    return oa_id.rstrip("/").split("/")[-1]


def fetch_openalex_work(doi: str) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    norm = normalize_doi(doi)
    if not norm:
        return None, "Invalid DOI format"
    url = f"{OPENALEX_BASE_URL}/works/https://doi.org/{norm}"
    data, status, err = _request_json(
        url, api_name="openalex", cache_ns="oa_work", cache_key=norm, cache_max_age_hours=24 * 14
    )
    if data:
        return data, None
    return None, err or f"OpenAlex lookup failed (HTTP {status})"


def fetch_openalex_works_batch(dois: List[str]) -> Dict[str, Dict[str, Any]]:
    """Batch-fetch OpenAlex works (up to 50 DOIs per HTTP call)."""
    results: Dict[str, Dict[str, Any]] = {}
    cleaned = [d for d in (normalize_doi(x) for x in dois) if d]
    missing: List[str] = []

    for d in cleaned:
        cached = _read_cache("oa_work", d)
        if cached is not None:
            if not cached.get("_not_found"):
                results[d] = cached
        else:
            missing.append(d)

    for i in range(0, len(missing), 50):
        chunk = missing[i:i + 50]
        filter_expr = "doi:" + "|".join(f"https://doi.org/{d}" for d in chunk)
        url = f"{OPENALEX_BASE_URL}/works"
        data, status_code, _ = _request_json(
            url,
            api_name="openalex",
            params={"filter": filter_expr, "per-page": 50},
        )
        found_set: Set[str] = set()
        if data and isinstance(data.get("results"), list):
            for w in data["results"]:
                wd = normalize_doi(w.get("doi"))
                if wd:
                    results[wd] = w
                    found_set.add(wd)
                    _write_cache("oa_work", wd, w)
            for d in chunk:
                if d not in found_set:
                    _write_cache("oa_work", d, {"_not_found": True})
        elif status_code == 429:
            # Free single-entity /works/https://doi.org/{d} fallback
            for d in chunk:
                w_single, _ = fetch_openalex_work(d)
                if w_single:
                    results[d] = w_single
    return results


def fetch_crossref_work(doi: str) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    norm = normalize_doi(doi)
    if not norm:
        return None, "Invalid DOI format"
    url = f"{CROSSREF_BASE_URL}/works/{norm}"
    data, status, err = _request_json(
        url, api_name="crossref", cache_ns="cr_work", cache_key=norm, cache_max_age_hours=24 * 14
    )
    if data and "message" in data:
        return data["message"], None
    if data and isinstance(data, dict) and "DOI" in data:
        return data, None
    return None, err or f"Crossref lookup failed (HTTP {status})"


def search_openalex_by_title(
    title: str,
    author_hint: Optional[str] = None,
    year_hint: Optional[int] = None,
    limit: int = 5,
) -> List[Dict[str, Any]]:
    if not title or len(title.strip()) < 5:
        return []
    params: Dict[str, Any] = {
        "search": title.strip()[:300],
        "per-page": max(1, min(10, limit)),
        "select": "id,doi,title,publication_year,publication_date,primary_location,authorships,open_access,cited_by_count",
    }
    if year_hint and 1900 <= int(year_hint) <= date.today().year + 1:
        params["filter"] = f"publication_year:{int(year_hint)-1}-{int(year_hint)+1}"

    data, _, _ = _request_json(f"{OPENALEX_BASE_URL}/works", api_name="openalex", params=params)
    candidates: List[Dict[str, Any]] = []
    if not data or not isinstance(data.get("results"), list):
        return candidates

    for item in data["results"]:
        doi = normalize_doi(item.get("doi"))
        loc = item.get("primary_location") or {}
        src = loc.get("source") or {}
        auth_names = [
            a.get("author", {}).get("display_name", "")
            for a in (item.get("authorships") or [])
            if a.get("author")
        ]
        candidates.append({
            "source": "OpenAlex",
            "doi": doi,
            "title": item.get("title"),
            "publication_year": item.get("publication_year"),
            "publication_date": item.get("publication_date"),
            "journal": src.get("display_name"),
            "publisher": src.get("host_organization_name"),
            "authors": auth_names,
            "cited_by_count": item.get("cited_by_count"),
        })
    return candidates


def search_crossref_by_title(
    title: str,
    author_hint: Optional[str] = None,
    limit: int = 5,
) -> List[Dict[str, Any]]:
    if not title or len(title.strip()) < 5:
        return []
    params: Dict[str, Any] = {
        "query.title": title.strip()[:300],
        "rows": max(1, min(10, limit)),
        "select": "DOI,title,author,container-title,publisher,published,published-print,published-online,created",
    }
    if author_hint:
        params["query.author"] = author_hint.strip()[:120]

    data, _, _ = _request_json(f"{CROSSREF_BASE_URL}/works", api_name="crossref", params=params)
    items = (data or {}).get("message", {}).get("items", [])
    candidates: List[Dict[str, Any]] = []
    for item in items:
        doi = normalize_doi(item.get("DOI"))
        titles = item.get("title") or []
        journals = item.get("container-title") or []
        authors = []
        for a in item.get("author") or []:
            full = " ".join(p for p in [a.get("given", ""), a.get("family", "")] if p).strip()
            if full:
                authors.append(full)
        pub_year = None
        for key in ("published", "published-print", "published-online", "created"):
            parts = (item.get(key) or {}).get("date-parts") or []
            if parts and parts[0]:
                pub_year = parts[0][0]
                break
        candidates.append({
            "source": "Crossref",
            "doi": doi,
            "title": titles[0] if titles else None,
            "publication_year": pub_year,
            "publication_date": None,
            "journal": journals[0] if journals else None,
            "publisher": item.get("publisher"),
            "authors": authors,
            "cited_by_count": None,
        })
    return candidates


def extract_peer_review_turnaround(cr_data: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """
    Extract genuine submission/received and acceptance dates from Crossref metadata.
    Never substitutes publication, created, or deposited dates.
    """
    if not cr_data:
        return {
            "review_turnaround_days": None,
            "received_date": None,
            "accepted_date": None,
            "status": "unavailable",
            "reason": "Crossref metadata unavailable",
        }

    received_dt: Optional[date] = None
    accepted_dt: Optional[date] = None

    # 1. Check Crossref assertions (e.g., Springer Nature, Elsevier, Wiley ArticleHistory)
    for item in cr_data.get("assertion") or []:
        name = str(item.get("name", "")).strip().lower()
        label = str(item.get("label", "")).strip().lower()
        val = item.get("value")
        if not val:
            continue
        if name in {"received", "submitted"} or "received" in label or "submitted" in label:
            parsed = parse_date_safe(val)
            if parsed and received_dt is None:
                received_dt = parsed
        elif name == "accepted" or "accepted" in label:
            parsed = parse_date_safe(val)
            if parsed and accepted_dt is None:
                accepted_dt = parsed

    # 2. Check top-level Crossref accepted/received fields if present
    if received_dt is None and cr_data.get("received"):
        received_dt = parse_date_safe(cr_data.get("received"))
    if accepted_dt is None and cr_data.get("accepted"):
        accepted_dt = parse_date_safe(cr_data.get("accepted"))

    if received_dt is None or accepted_dt is None:
        return {
            "review_turnaround_days": None,
            "received_date": received_dt.isoformat() if received_dt else None,
            "accepted_date": accepted_dt.isoformat() if accepted_dt else None,
            "status": "unavailable",
            "reason": "Crossref record does not contain both genuine received and accepted dates",
        }

    delta = (accepted_dt - received_dt).days
    if delta < 0 or delta > 1825:
        return {
            "review_turnaround_days": None,
            "received_date": received_dt.isoformat(),
            "accepted_date": accepted_dt.isoformat(),
            "status": "unavailable",
            "reason": f"Out-of-range turnaround interval ({delta} days)",
        }

    return {
        "review_turnaround_days": int(delta),
        "received_date": received_dt.isoformat(),
        "accepted_date": accepted_dt.isoformat(),
        "status": "retrieved",
        "reason": None,
    }


def classify_citation_activity_trend(
    recent_12m: Optional[int],
    prior_12m: Optional[int],
) -> str:
    """
    Classify 12-month vs preceding 12-month observed citing activity as
    'increasing', 'stable', 'decreasing', or 'unavailable'.
    """
    if recent_12m is None or prior_12m is None:
        return "unavailable"
    if recent_12m == 0 and prior_12m == 0:
        return "stable"
    diff = recent_12m - prior_12m
    if prior_12m == 0:
        return "increasing" if recent_12m >= 2 else "stable"
    pct_change = diff / float(prior_12m)
    if pct_change >= 0.20 and diff >= 2:
        return "increasing"
    if pct_change <= -0.20 and diff <= -2:
        return "decreasing"
    return "stable"


def _fetch_citing_records_window(
    short_work_id: str,
    win_start: date,
    win_end: date,
    max_pages: int = MAX_CITING_RECORDS_PAGES,
) -> Tuple[Optional[List[Dict[str, Any]]], Optional[int], bool, Optional[str]]:
    """Fetch citing works from OpenAlex in [win_start, win_end] using page-based pagination."""
    records: List[Dict[str, Any]] = []
    reported_total: Optional[int] = None
    truncated = False
    api_key = os.environ.get("OPENALEX_API_KEY", "").strip()

    for page in range(1, max_pages + 1):
        params: Dict[str, Any] = {
            "filter": f"cites:{short_work_id},from_publication_date:{win_start.isoformat()},to_publication_date:{win_end.isoformat()}",
            "select": "id,doi,publication_date,publication_year",
            "per-page": 200,
            "page": page,
        }
        if api_key:
            params["api_key"] = api_key

        cache_key = f"{short_work_id}_{win_start.isoformat()}_{win_end.isoformat()}_pg{page}"
        data, _, err = _request_json(
            f"{OPENALEX_BASE_URL}/works",
            api_name="openalex",
            params=params,
            cache_ns="oa_cites",
            cache_key=cache_key,
            cache_max_age_hours=24 * 7,
        )
        if data is None:
            if page == 1:
                return None, None, False, err or "OpenAlex citing works query failed"
            truncated = True
            break

        meta = data.get("meta") or {}
        if reported_total is None and meta.get("count") is not None:
            reported_total = int(meta["count"])

        batch = data.get("results") or []
        if not batch:
            break
        records.extend(batch)

        if reported_total is not None and len(records) >= reported_total:
            break
        if len(batch) < 200:
            break

    if reported_total is not None and len(records) < reported_total:
        truncated = True

    return records, reported_total, truncated, None


def fetch_citing_activity_windows(
    oa_work: Optional[Dict[str, Any]],
    reference_date: Optional[date] = None,
) -> Dict[str, Any]:
    """
    Observation-based citation activity using actual OpenAlex citing publication records.
    Compares two equal-length 365-day windows:
      - Latest 12 months:    [obs_end - 364 days, obs_end]
      - Preceding 12 months: [obs_end - 729 days, obs_end - 365 days]
    Distinguishes zero observed citations from unavailable citation history.
    """
    obs_end = reference_date or date.today()
    win1_end = obs_end
    win1_start = win1_end - timedelta(days=OBSERVATION_WINDOW_DAYS - 1)
    win2_end = win1_start - timedelta(days=1)
    win2_start = win2_end - timedelta(days=OBSERVATION_WINDOW_DAYS - 1)

    base_meta = {
        "retrieval_date": obs_end.isoformat(),
        "latest_window": {"start": win1_start.isoformat(), "end": win1_end.isoformat()},
        "preceding_window": {"start": win2_start.isoformat(), "end": win2_end.isoformat()},
    }

    if not oa_work or not oa_work.get("id"):
        return {
            **base_meta,
            "recent_citations_12m": None,
            "prior_citations_12m": None,
            "citation_activity_delta": None,
            "citation_activity_trend": "unavailable",
            "status": "unavailable",
            "deduplicated_records_checked": 0,
            "truncated_at_limit": False,
            "reason": "OpenAlex work record unavailable",
        }

    short_id = _short_oa_id(oa_work["id"])

    if oa_work.get("cited_by_count") == 0:
        return {
            **base_meta,
            "recent_citations_12m": 0,
            "prior_citations_12m": 0,
            "citation_activity_delta": 0,
            "citation_activity_trend": "stable",
            "status": "retrieved",
            "deduplicated_records_checked": 0,
            "invalid_date_records_skipped": 0,
            "api_reported_24m_total": 0,
            "truncated_at_limit": False,
            "reason": "Zero cumulative citations reported in OpenAlex",
        }

    # Fetch combined 24-month range first; if > 2000 records, split by window
    combined_records, reported_total, truncated, err = _fetch_citing_records_window(
        short_id, win2_start, win1_end, max_pages=MAX_CITING_RECORDS_PAGES
    )
    source_used = "OpenAlex Citing Works API"
    if combined_records is None:
        # Free fallback: OpenCitations Index v2 -> resolve citing work dates via free OpenAlex /works/{id}
        norm_target_doi = normalize_doi(oa_work.get("doi"))
        if norm_target_doi:
            oc_data, oc_status, _ = _request_json(
                f"https://api.opencitations.net/index/v2/citations/doi:{norm_target_doi}",
                api_name="crossref",
                cache_ns="opencitations_v2",
                cache_key=norm_target_doi,
                cache_max_age_hours=24 * 7,
            )
            if isinstance(oc_data, list):
                source_used = "OpenCitations v2 + OpenAlex Work Dates"
                candidate_items = []
                min_yr = win2_start.year
                max_yr = win1_end.year
                for row in oc_data:
                    creation = str(row.get("creation") or "").strip()
                    yr_m = re.match(r"^(\d{4})", creation)
                    if yr_m:
                        cy = int(yr_m.group(1))
                        if cy < min_yr - 1 or cy > max_yr + 1:
                            continue
                    citing_str = str(row.get("citing") or "")
                    oa_m = re.search(r"openalex:(W\d+)", citing_str, re.IGNORECASE)
                    doi_m = re.search(r"doi:([^\s]+)", citing_str, re.IGNORECASE)
                    candidate_items.append((oa_m.group(1) if oa_m else None, normalize_doi(doi_m.group(1)) if doi_m else None, creation))

                # Resolve exact publication dates for recent-year citing works via free single-entity GET
                if len(candidate_items) <= 80:
                    resolved_recs = []
                    for wid, cdoi, creation in candidate_items:
                        pub_dt_str = None
                        if wid:
                            w_obj, _, _ = _request_json(
                                f"{OPENALEX_BASE_URL}/works/{wid}",
                                api_name="openalex",
                                cache_ns="oa_work_id",
                                cache_key=wid,
                                cache_max_age_hours=24 * 30,
                            )
                            if w_obj:
                                pub_dt_str = w_obj.get("publication_date")
                        elif cdoi:
                            w_obj, _ = fetch_openalex_work(cdoi)
                            if w_obj:
                                pub_dt_str = w_obj.get("publication_date")
                        if pub_dt_str:
                            resolved_recs.append({"id": wid or cdoi, "doi": cdoi, "publication_date": pub_dt_str})
                    combined_records = resolved_recs
                    reported_total = len(resolved_recs)
                    truncated = False

    if combined_records is None:
        return {
            **base_meta,
            "recent_citations_12m": None,
            "prior_citations_12m": None,
            "citation_activity_delta": None,
            "citation_activity_trend": "unavailable",
            "status": "unavailable",
            "source_used": source_used,
            "deduplicated_records_checked": 0,
            "truncated_at_limit": False,
            "reason": err,
        }

    if truncated and reported_total and reported_total > len(combined_records):
        # Fetch separate windows to maximize exactness on high-citation works
        r1, t1, tr1, e1 = _fetch_citing_records_window(short_id, win1_start, win1_end, max_pages=MAX_CITING_RECORDS_PAGES)
        r2, t2, tr2, e2 = _fetch_citing_records_window(short_id, win2_start, win2_end, max_pages=MAX_CITING_RECORDS_PAGES)
        if r1 is not None and r2 is not None:
            combined_records = r1 + r2
            truncated = tr1 or tr2

    seen_keys: Set[str] = set()
    recent_count = 0
    prior_count = 0
    invalid_dates = 0

    for rec in combined_records:
        oa_rec_id = _short_oa_id(rec.get("id"))
        doi_norm = normalize_doi(rec.get("doi"))
        dedup_key = oa_rec_id or doi_norm
        if not dedup_key or dedup_key in seen_keys:
            continue
        seen_keys.add(dedup_key)

        pub_dt = parse_date_safe(rec.get("publication_date"))
        if pub_dt is None:
            invalid_dates += 1
            continue

        if win1_start <= pub_dt <= win1_end:
            recent_count += 1
        elif win2_start <= pub_dt <= win2_end:
            prior_count += 1

    delta = recent_count - prior_count
    trend = classify_citation_activity_trend(recent_count, prior_count)

    return {
        **base_meta,
        "recent_citations_12m": recent_count,
        "prior_citations_12m": prior_count,
        "citation_activity_delta": delta,
        "citation_activity_trend": trend,
        "status": "retrieved",
        "deduplicated_records_checked": len(seen_keys),
        "invalid_date_records_skipped": invalid_dates,
        "api_reported_24m_total": reported_total,
        "truncated_at_limit": truncated,
        "reason": "Zero citing works observed in the 24-month window" if (recent_count == 0 and prior_count == 0) else None,
    }


def fetch_author_histories_and_network(
    oa_work: Optional[Dict[str, Any]],
    target_pub_date: Optional[date],
    rw_index: Optional[RetractionWatchIndex] = None,
    max_authors_to_query: int = 10,
) -> Dict[str, Any]:
    """
    Retrieve real historical publications strictly prior to target_pub_date for resolved
    OpenAlex authors, verify prior retractions via DOI matching in Retraction Watch, and
    construct a real historical co-authorship graph (no artificial edges).
    """
    if not oa_work:
        return {
            "author_count": None,
            "max_author_works": None,
            "mean_author_works": None,
            "prior_author_retractions": None,
            "coauthor_degree_centrality": None,
            "coauthor_clustering_coeff": None,
            "status": "unavailable",
            "resolved_author_ids": [],
            "reason": "OpenAlex work unavailable",
        }

    authorships = oa_work.get("authorships") or []
    author_count = len(authorships)
    if author_count == 0:
        return {
            "author_count": None,
            "max_author_works": None,
            "mean_author_works": None,
            "prior_author_retractions": None,
            "coauthor_degree_centrality": None,
            "coauthor_clustering_coeff": None,
            "status": "unavailable",
            "resolved_author_ids": [],
            "reason": "No authorship records in OpenAlex",
        }

    if rw_index is None:
        rw_index = get_retraction_watch_index()

    ref_date = target_pub_date or parse_date_safe(oa_work.get("publication_date"))
    if ref_date is None and oa_work.get("publication_year"):
        try:
            ref_date = date(int(oa_work["publication_year"]), 1, 1)
        except Exception:
            ref_date = date.today()
    if ref_date is None:
        ref_date = date.today()

    cutoff_date = ref_date - timedelta(days=1)
    cutoff_str = cutoff_date.isoformat()

    author_ids: List[str] = []
    for a in authorships:
        aid = _short_oa_id((a.get("author") or {}).get("id"))
        if aid and aid not in author_ids:
            author_ids.append(aid)

    if not author_ids:
        return {
            "author_count": author_count,
            "max_author_works": None,
            "mean_author_works": None,
            "prior_author_retractions": None,
            "coauthor_degree_centrality": None,
            "coauthor_clustering_coeff": None,
            "status": "partial",
            "resolved_author_ids": [],
            "reason": "Author OpenAlex identifiers unavailable",
        }

    queried_ids = author_ids[:max_authors_to_query]
    prior_counts: List[int] = []
    prior_retracted_dois: Set[str] = set()
    coauthor_graph = nx.Graph()
    for aid in author_ids:
        coauthor_graph.add_node(aid)

    # 1. Batch-fetch author historical publication counts strictly prior to target year (1 API call)
    target_yr = ref_date.year
    author_filter = "openalex:" + "|".join(queried_ids)
    auth_cache_key = hashlib.md5(f"{author_filter}_{target_yr}".encode("utf-8")).hexdigest()
    auth_data, auth_status, _ = _request_json(
        f"{OPENALEX_BASE_URL}/authors",
        api_name="openalex",
        params={"filter": author_filter, "select": "id,works_count,counts_by_year", "per-page": 50},
        cache_ns="oa_authors_batch",
        cache_key=auth_cache_key,
        cache_max_age_hours=24 * 14,
    )
    author_entities = (auth_data or {}).get("results") or []
    if not author_entities and auth_status == 429:
        # Free single-entity /authors/{id} fallback
        for aid in queried_ids:
            au_single, _, _ = _request_json(
                f"{OPENALEX_BASE_URL}/authors/{aid}",
                api_name="openalex",
                cache_ns="oa_author_entity",
                cache_key=aid,
                cache_max_age_hours=24 * 14,
            )
            if au_single:
                author_entities.append(au_single)

    for au in author_entities:
        total_w = int(au.get("works_count") or 0)
        since_target = sum(
            int(c.get("works_count") or 0)
            for c in (au.get("counts_by_year") or [])
            if (c.get("year") or 9999) >= target_yr
        )
        prior_counts.append(max(0, total_w - since_target))

    # 2. Single batch query for prior works across queried authors strictly before cutoff_str
    works_filter = f"author.id:{'|'.join(queried_ids)},to_publication_date:{cutoff_str}"
    works_cache_key = hashlib.md5(works_filter.encode("utf-8")).hexdigest()
    works_data, works_status, _ = _request_json(
        f"{OPENALEX_BASE_URL}/works",
        api_name="openalex",
        params={
            "filter": works_filter,
            "select": "id,doi,publication_date,authorships",
            "sort": "publication_date:desc",
            "per-page": 200,
        },
        cache_ns="oa_authors_prior_works",
        cache_key=works_cache_key,
        cache_max_age_hours=24 * 14,
    )
    failed_queries = 1 if (not author_entities and works_data is None) else 0
    works_available = works_data is not None

    for w in (works_data or {}).get("results") or []:
        wd = normalize_doi(w.get("doi"))
        if wd:
            rec = rw_index.retracted_dois.get(wd)
            if rec:
                ret_dt = parse_date_safe(rec.get("retraction_date"))
                if ret_dt is not None and ret_dt < ref_date:
                    prior_retracted_dois.add(wd)

        # Add genuine historical co-authorship edges from prior works
        w_authors = [
            _short_oa_id((au.get("author") or {}).get("id"))
            for au in (w.get("authorships") or [])
        ]
        w_authors = [x for x in w_authors if x]
        if len(w_authors) <= 25:
            target_in_work = [x for x in w_authors if x in author_ids]
            for t_aid in target_in_work:
                for other in w_authors:
                    if other != t_aid:
                        coauthor_graph.add_edge(t_aid, other)
            for idx_i in range(len(target_in_work)):
                for idx_j in range(idx_i + 1, len(target_in_work)):
                    coauthor_graph.add_edge(target_in_work[idx_i], target_in_work[idx_j])

    if not prior_counts and failed_queries > 0:
        return {
            "author_count": author_count,
            "max_author_works": None,
            "mean_author_works": None,
            "prior_author_retractions": None,
            "coauthor_degree_centrality": None,
            "coauthor_clustering_coeff": None,
            "status": "unavailable",
            "resolved_author_ids": author_ids,
            "reason": "OpenAlex author history API queries failed",
        }

    max_works = int(max(prior_counts)) if prior_counts else None
    mean_works = round(float(np.mean(prior_counts)), 2) if prior_counts else None
    prior_retractions = len(prior_retracted_dois) if works_available else None

    # Real historical graph metrics across target authors
    n_nodes = coauthor_graph.number_of_nodes()
    if not works_available:
        centrality = None
        clustering = None
    elif n_nodes <= 1 or coauthor_graph.number_of_edges() == 0:
        centrality = 0.0
        clustering = 0.0
    else:
        deg_cent = nx.degree_centrality(coauthor_graph)
        clust = nx.clustering(coauthor_graph, nodes=author_ids)
        centrality = round(float(np.mean([deg_cent.get(a, 0.0) for a in author_ids])), 4)
        clustering = round(float(np.mean([clust.get(a, 0.0) for a in author_ids])), 4)

    return {
        "author_count": author_count,
        "max_author_works": max_works,
        "mean_author_works": mean_works,
        "prior_author_retractions": prior_retractions,
        "coauthor_degree_centrality": centrality,
        "coauthor_clustering_coeff": clustering,
        "graph_nodes": n_nodes,
        "graph_edges": coauthor_graph.number_of_edges(),
        "authors_queried": len(queried_ids),
        "authors_truncated": len(author_ids) > max_authors_to_query,
        "status": "retrieved",
        "resolved_author_ids": author_ids,
        "reason": None,
    }


def fetch_self_citation_ratio(oa_work: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """
    Compute self-citation ratio over OpenAlex referenced_works by resolving authors of
    referenced works via OpenAlex Author IDs. Returns None when references or author IDs
    are insufficient or unavailable.
    """
    if not oa_work:
        return {"self_citation_ratio": None, "status": "unavailable", "refs_checked": 0, "reason": "OpenAlex work unavailable"}

    target_author_ids = {
        _short_oa_id((a.get("author") or {}).get("id"))
        for a in (oa_work.get("authorships") or [])
    }
    target_author_ids.discard(None)

    ref_ids = [_short_oa_id(r) for r in (oa_work.get("referenced_works") or [])]
    ref_ids = [r for r in ref_ids if r]

    if not target_author_ids or not ref_ids:
        return {
            "self_citation_ratio": None,
            "status": "unavailable",
            "refs_checked": 0,
            "reason": "Target author IDs or referenced works unavailable in OpenAlex",
        }

    # Check up to 100 referenced works in 2 batch calls
    refs_to_check = ref_ids[:100]
    self_cited = 0
    valid_checked = 0

    for i in range(0, len(refs_to_check), 50):
        chunk = refs_to_check[i:i + 50]
        filter_expr = "openalex:" + "|".join(chunk)
        cache_key = hashlib.md5(filter_expr.encode("utf-8")).hexdigest()
        data, ref_status, _ = _request_json(
            f"{OPENALEX_BASE_URL}/works",
            api_name="openalex",
            params={"filter": filter_expr, "select": "id,authorships", "per-page": 50},
            cache_ns="oa_ref_batch",
            cache_key=cache_key,
            cache_max_age_hours=24 * 30,
        )
        ref_works = (data or {}).get("results") or []
        if not ref_works and ref_status == 429 and i == 0:
            # Free single-entity fallback for up to 25 referenced works
            for wid in chunk[:25]:
                rw_single, _, _ = _request_json(
                    f"{OPENALEX_BASE_URL}/works/{wid}",
                    api_name="openalex",
                    cache_ns="oa_work_id",
                    cache_key=wid,
                    cache_max_age_hours=24 * 30,
                )
                if rw_single:
                    ref_works.append(rw_single)

        for rw in ref_works:
            ref_auths = {
                _short_oa_id((a.get("author") or {}).get("id"))
                for a in (rw.get("authorships") or [])
            }
            ref_auths.discard(None)
            if not ref_auths:
                continue
            valid_checked += 1
            if target_author_ids.intersection(ref_auths):
                self_cited += 1

    if valid_checked == 0:
        return {
            "self_citation_ratio": None,
            "status": "unavailable",
            "refs_checked": 0,
            "reason": "Referenced works lacked resolvable author identifiers",
        }

    ratio = round(float(self_cited) / float(valid_checked), 4)
    return {
        "self_citation_ratio": ratio,
        "self_citations_count": self_cited,
        "refs_checked": valid_checked,
        "total_references_listed": len(ref_ids),
        "status": "calculated",
        "reason": None,
    }


def compute_journal_retraction_rate(
    oa_work: Optional[Dict[str, Any]],
    target_pub_date: Optional[date],
    rw_index: Optional[RetractionWatchIndex] = None,
    fallback_journal_name: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Compute historical journal retraction frequency strictly prior to target_pub_date
    using Retraction Watch historical retractions and OpenAlex prior source volume.
    """
    if rw_index is None:
        rw_index = get_retraction_watch_index()

    loc = (oa_work or {}).get("primary_location") or {}
    source = loc.get("source") or {}
    source_id = _short_oa_id(source.get("id"))
    journal_name = source.get("display_name") or fallback_journal_name

    if not source_id or not journal_name:
        return {
            "journal_retraction_rate": None,
            "prior_journal_retractions": None,
            "prior_journal_works": None,
            "status": "unavailable",
            "reason": "Journal source identifier unavailable in OpenAlex",
        }

    ref_date = target_pub_date or parse_date_safe((oa_work or {}).get("publication_date"))
    if ref_date is None and (oa_work or {}).get("publication_year"):
        try:
            ref_date = date(int(oa_work["publication_year"]), 1, 1)
        except Exception:
            ref_date = date.today()
    if ref_date is None:
        ref_date = date.today()

    # Use single-entity /sources/{id} (free tier) to compute prior journal works before ref_date.year
    src_data, _, _ = _request_json(
        f"{OPENALEX_BASE_URL}/sources/{source_id}",
        api_name="openalex",
        cache_ns="oa_source_entity",
        cache_key=source_id,
        cache_max_age_hours=24 * 14,
    )
    prior_works: Optional[int] = None
    if src_data and src_data.get("works_count") is not None:
        total_src_works = int(src_data["works_count"])
        since_target = sum(
            int(c.get("works_count") or 0)
            for c in (src_data.get("counts_by_year") or [])
            if (c.get("year") or 9999) >= ref_date.year
        )
        prior_works = max(0, total_src_works - since_target)
    else:
        cutoff_str = (ref_date - timedelta(days=1)).isoformat()
        cache_key = f"{source_id}_before_{cutoff_str}"
        data, _, _ = _request_json(
            f"{OPENALEX_BASE_URL}/works",
            api_name="openalex",
            params={"filter": f"primary_location.source.id:{source_id},to_publication_date:{cutoff_str}", "per-page": 1},
            cache_ns="oa_source_hist",
            cache_key=cache_key,
            cache_max_age_hours=24 * 14,
        )
        if data and isinstance(data.get("meta"), dict):
            prior_works = int(data["meta"].get("count", 0))

    if prior_works is None:
        return {
            "journal_retraction_rate": None,
            "prior_journal_retractions": None,
            "prior_journal_works": None,
            "status": "unavailable",
            "reason": "OpenAlex journal historical works query failed",
        }
    if prior_works < 10:
        return {
            "journal_retraction_rate": None,
            "prior_journal_retractions": None,
            "prior_journal_works": prior_works,
            "status": "unavailable",
            "reason": "Insufficient historical journal publication volume (<10 works)",
        }

    prior_retractions = rw_index.count_journal_retractions_before(journal_name, ref_date)
    rate = round(min(1.0, float(prior_retractions) / float(prior_works)), 6)
    return {
        "journal_retraction_rate": rate,
        "prior_journal_retractions": prior_retractions,
        "prior_journal_works": prior_works,
        "status": "calculated",
        "reason": None,
    }


def retrieve_and_assemble_paper(
    doi: str,
    reference_date: Optional[date] = None,
    rw_index: Optional[RetractionWatchIndex] = None,
    oa_work_override: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Full live retrieval & genuine feature assembly for a single DOI.
    Returns structured paper metadata, genuine feature values, source attribution,
    and availability status for every signal.
    """
    norm_doi = normalize_doi(doi)
    if not norm_doi:
        raise ValueError("Invalid DOI format. Expected e.g. '10.1038/s41586-021-03819-2'.")

    if rw_index is None:
        rw_index = get_retraction_watch_index()

    oa_work = oa_work_override
    oa_err = None
    if oa_work is None:
        oa_work, oa_err = fetch_openalex_work(norm_doi)
    cr_work, cr_err = fetch_crossref_work(norm_doi)

    if oa_work is None and cr_work is None:
        raise LookupError(f"Could not retrieve metadata for DOI '{norm_doi}' from OpenAlex or Crossref.")

    # Extract verified publication metadata (never invent values; use None when missing)
    title = (oa_work or {}).get("title")
    if not title and cr_work:
        t_list = cr_work.get("title") or []
        title = t_list[0] if t_list else None

    pub_date = parse_date_safe((oa_work or {}).get("publication_date"))
    pub_year = (oa_work or {}).get("publication_year")
    if pub_year is None and cr_work:
        for k in ("published", "published-print", "published-online", "created"):
            parts = (cr_work.get(k) or {}).get("date-parts") or []
            if parts and parts[0]:
                pub_year = parts[0][0]
                if pub_date is None and len(parts[0]) >= 3:
                    pub_date = parse_date_safe(cr_work.get(k))
                break

    loc = (oa_work or {}).get("primary_location") or {}
    source = loc.get("source") or {}
    journal = source.get("display_name")
    if not journal and cr_work:
        ct = cr_work.get("container-title") or []
        journal = ct[0] if ct else None

    publisher = source.get("host_organization_name") or (cr_work or {}).get("publisher")

    author_names: List[str] = []
    if oa_work and oa_work.get("authorships"):
        author_names = [
            a.get("author", {}).get("display_name", "").strip()
            for a in oa_work["authorships"]
            if (a.get("author") or {}).get("display_name")
        ]
    elif cr_work and cr_work.get("author"):
        author_names = [
            " ".join(p for p in [a.get("given", ""), a.get("family", "")] if p).strip()
            for a in cr_work["author"]
        ]
        author_names = [x for x in author_names if x]

    is_oa: Optional[int] = None
    if oa_work and isinstance(oa_work.get("open_access"), dict) and "is_oa" in oa_work["open_access"]:
        is_oa = 1 if oa_work["open_access"]["is_oa"] else 0

    cited_by_count: Optional[int] = None
    if oa_work and oa_work.get("cited_by_count") is not None:
        cited_by_count = int(oa_work["cited_by_count"])

    # Compute genuine signals in parallel where independent
    with ThreadPoolExecutor(max_workers=4) as pool:
        fut_cites = pool.submit(fetch_citing_activity_windows, oa_work, reference_date)
        fut_authors = pool.submit(fetch_author_histories_and_network, oa_work, pub_date, rw_index)
        fut_self = pool.submit(fetch_self_citation_ratio, oa_work)
        fut_journal = pool.submit(compute_journal_retraction_rate, oa_work, pub_date, rw_index, journal)

        cite_info = fut_cites.result()
        author_info = fut_authors.result()
        self_info = fut_self.result()
        journal_info = fut_journal.result()

    turnaround_info = extract_peer_review_turnaround(cr_work)

    # Fallback author_count from Crossref if OpenAlex lacked authorships
    author_count = author_info.get("author_count")
    author_count_source = "OpenAlex Authors API"
    if author_count is None and author_names:
        author_count = len(author_names)
        author_count_source = "Crossref Authors Metadata"

    rw_record = rw_index.lookup_doi(norm_doi)
    sources_used = []
    if oa_work is not None:
        sources_used.append("OpenAlex")
    if cr_work is not None:
        sources_used.append("Crossref")
    if rw_record is not None:
        sources_used.append("Retraction Watch")

    metadata = {
        "doi": norm_doi,
        "title": title,
        "authors": author_names,
        "authors_display": (
            ", ".join(author_names[:5]) + (f", et al. ({len(author_names)} total)" if len(author_names) > 5 else "")
            if author_names else None
        ),
        "journal": journal,
        "publisher": publisher,
        "publication_year": int(pub_year) if pub_year is not None else None,
        "publication_date": pub_date.isoformat() if pub_date else None,
        "is_open_access": bool(is_oa) if is_oa is not None else None,
        "open_access_status": ("Open Access" if is_oa == 1 else "Closed / Subscription") if is_oa is not None else None,
        "metadata_sources": sources_used,
        "retrieval_status": "complete" if (oa_work and cr_work) else "partial",
        "openalex_id": _short_oa_id((oa_work or {}).get("id")),
        "openalex_error": oa_err,
        "crossref_error": cr_err,
        "known_retraction_notice": rw_record,
        "openalex_is_retracted_flag": bool((oa_work or {}).get("is_retracted")) if oa_work else None,
    }

    raw_features = {
        "author_count": author_count,
        "max_author_works": author_info.get("max_author_works"),
        "mean_author_works": author_info.get("mean_author_works"),
        "prior_author_retractions": author_info.get("prior_author_retractions"),
        "cited_by_count": cited_by_count,
        "recent_citations_12m": cite_info.get("recent_citations_12m"),
        "prior_citations_12m": cite_info.get("prior_citations_12m"),
        "citation_activity_delta": cite_info.get("citation_activity_delta"),
        "self_citation_ratio": self_info.get("self_citation_ratio"),
        "coauthor_degree_centrality": author_info.get("coauthor_degree_centrality"),
        "coauthor_clustering_coeff": author_info.get("coauthor_clustering_coeff"),
        "journal_retraction_rate": journal_info.get("journal_retraction_rate"),
        "review_turnaround_days": turnaround_info.get("review_turnaround_days"),
        "is_open_access": is_oa,
    }

    provenance = {
        "author_count": {
            "status": "retrieved" if author_count is not None else "unavailable",
            "source": author_count_source if author_count is not None else "Unavailable",
        },
        "max_author_works": {
            "status": "retrieved" if author_info.get("max_author_works") is not None else "unavailable",
            "source": "OpenAlex Prior Works API",
            "note": author_info.get("reason"),
        },
        "mean_author_works": {
            "status": "calculated" if author_info.get("mean_author_works") is not None else "unavailable",
            "source": "OpenAlex Prior Works API",
            "note": author_info.get("reason"),
        },
        "prior_author_retractions": {
            "status": "calculated" if author_info.get("prior_author_retractions") is not None else "unavailable",
            "source": "OpenAlex Author IDs + Retraction Watch DOI Index",
            "note": author_info.get("reason"),
        },
        "cited_by_count": {
            "status": "retrieved" if cited_by_count is not None else "unavailable",
            "source": "OpenAlex Works API",
        },
        "recent_citations_12m": {
            "status": cite_info.get("status"),
            "source": "OpenAlex Citing Works API",
            "note": cite_info.get("reason"),
        },
        "prior_citations_12m": {
            "status": cite_info.get("status"),
            "source": "OpenAlex Citing Works API",
            "note": cite_info.get("reason"),
        },
        "citation_activity_delta": {
            "status": "calculated" if cite_info.get("citation_activity_delta") is not None else "unavailable",
            "source": "OpenAlex Citing Works API (Equal 12-Month Windows)",
            "note": cite_info.get("reason"),
        },
        "self_citation_ratio": {
            "status": self_info.get("status"),
            "source": "OpenAlex Referenced Works API",
            "note": self_info.get("reason"),
        },
        "coauthor_degree_centrality": {
            "status": "calculated" if author_info.get("coauthor_degree_centrality") is not None else "unavailable",
            "source": "OpenAlex Historical Co-Authorship Graph",
            "note": author_info.get("reason"),
        },
        "coauthor_clustering_coeff": {
            "status": "calculated" if author_info.get("coauthor_clustering_coeff") is not None else "unavailable",
            "source": "OpenAlex Historical Co-Authorship Graph",
            "note": author_info.get("reason"),
        },
        "journal_retraction_rate": {
            "status": journal_info.get("status"),
            "source": "Retraction Watch + OpenAlex Sources API",
            "note": journal_info.get("reason"),
        },
        "review_turnaround_days": {
            "status": turnaround_info.get("status"),
            "source": "Crossref REST API",
            "note": turnaround_info.get("reason"),
        },
        "is_open_access": {
            "status": "retrieved" if is_oa is not None else "unavailable",
            "source": "OpenAlex Works API",
        },
    }

    return {
        "metadata": metadata,
        "raw_features": raw_features,
        "provenance": provenance,
        "details": {
            "citation_activity": cite_info,
            "author_history": author_info,
            "self_citations": self_info,
            "journal_baseline": journal_info,
            "peer_review": turnaround_info,
        },
    }


# ---------------------------------------------------------------------------
# Real Training Corpus Curation (Retraction Watch + Matched OpenAlex Controls)
# ---------------------------------------------------------------------------

def _fetch_matched_controls_for_paper(
    pos_item: Dict[str, Any],
    n_needed: int,
    excluded_dois: Set[str],
) -> List[Dict[str, Any]]:
    """
    Sample genuine non-retracted control papers matched by:
      1) Same journal ISSN + same publication year via Crossref (gold-standard journal/year match),
      2) Same research field + same publication year via EuropePMC (fallback when journal has few works/no ISSN).
    All selected DOIs are verified absent from Retraction Watch and resolved via free OpenAlex single-entity GET.
    """
    collected: List[Dict[str, Any]] = []
    oa_w = pos_item.get("oa_work") or {}
    pub_year = int(pos_item["pub_year"])
    loc = oa_w.get("primary_location") or {}
    src = loc.get("source") or {}
    issn = src.get("issn_l") or ((src.get("issn") or [None])[0])
    field_name = ((oa_w.get("primary_topic") or {}).get("field") or {}).get("display_name")

    candidate_dois: List[str] = []

    # 1. Crossref journal-ISSN + publication-year match (free, unbiased order)
    if issn:
        cr_list, _, _ = _request_json(
            f"{CROSSREF_BASE_URL}/works",
            api_name="crossref",
            params={
                "filter": f"issn:{issn},from-pub-date:{pub_year}-01-01,until-pub-date:{pub_year}-12-31,type:journal-article",
                "rows": max(15, n_needed * 5),
                "select": "DOI",
            },
            cache_ns="cr_issn_match",
            cache_key=f"{issn}_{pub_year}",
            cache_max_age_hours=24 * 30,
        )
        for it in (cr_list or {}).get("message", {}).get("items", []):
            nd = normalize_doi(it.get("DOI"))
            if nd and nd not in excluded_dois and nd not in candidate_dois:
                candidate_dois.append(nd)

    # 2. EuropePMC field + publication-year fallback if needed
    if len(candidate_dois) < n_needed * 2:
        topic_kw = re.sub(r"[^A-Za-z0-9 ]+", " ", field_name or "science").strip().split()[0]
        epmc_query = f"PUB_YEAR:{pub_year} AND HAS_DOI:y AND {topic_kw}"
        epmc_data, _, _ = _request_json(
            "https://www.ebi.ac.uk/europepmc/webservices/rest/search",
            api_name="crossref",
            params={"query": epmc_query, "format": "json", "pageSize": 25, "resultType": "lite"},
            cache_ns="epmc_match",
            cache_key=f"{pub_year}_{topic_kw}",
            cache_max_age_hours=24 * 30,
        )
        for it in (epmc_data or {}).get("resultList", {}).get("result", []):
            nd = normalize_doi(it.get("doi"))
            if nd and nd not in excluded_dois and nd not in candidate_dois:
                candidate_dois.append(nd)

    # Shuffle deterministically using target DOI hash so we don't pick strictly sequential items
    rng = random.Random(pos_item["doi"])
    rng.shuffle(candidate_dois)

    for nd in candidate_dois:
        if len(collected) >= n_needed:
            break
        w_obj, _ = fetch_openalex_work(nd)
        if not w_obj or w_obj.get("is_retracted") or not w_obj.get("authorships"):
            continue
        excluded_dois.add(nd)
        collected.append(w_obj)

    return collected


def build_real_dataset(
    n_retracted_target: int = 200,
    control_ratio: int = 3,
    min_pub_year: int = 2016,
    max_pub_year: int = 2022,
    random_seed: int = 42,
) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """
    Build a genuine, leakage-free training/evaluation dataset strictly from:
      - Positive class (is_retracted=1): verified Retraction Watch records
      - Negative class (is_retracted=0): genuine non-retracted publications matched by
        journal ISSN + publication year (Crossref) and field + publication year (EuropePMC),
        verified non-retracted and absent from Retraction Watch.
    Never creates synthetic publication records.
    """
    rw_index = get_retraction_watch_index()
    if not rw_index.loaded or rw_index.df is None:
        raise FileNotFoundError(f"Real Retraction Watch dataset not found at {RETRACTION_WATCH_RAW_PATH}")

    df = rw_index.df.copy()
    mask = (
        (df["RetractionNature"] == "Retraction")
        & df["norm_doi"].notna()
        & df["orig_date_parsed"].notna()
        & df["ret_date_parsed"].notna()
    )
    cand = df[mask].drop_duplicates(subset=["norm_doi"]).copy()
    cand["pub_year"] = cand["orig_date_parsed"].apply(lambda d: d.year)
    cand["ret_gap_days"] = cand.apply(lambda r: (r["ret_date_parsed"] - r["orig_date_parsed"]).days, axis=1)
    cand = cand[
        (cand["pub_year"] >= min_pub_year)
        & (cand["pub_year"] <= max_pub_year)
        & (cand["ret_gap_days"] >= 30)
    ].copy()

    logger.info(f"Eligible Retraction Watch pool ({min_pub_year}-{max_pub_year}): {len(cand):,} papers")

    pool_size = min(len(cand), int(n_retracted_target * 1.8))
    sampled_pool = cand.sample(n=pool_size, random_state=random_seed)

    logger.info(f"Resolving {len(sampled_pool)} candidate retracted DOIs in OpenAlex...")
    oa_batch = fetch_openalex_works_batch(sampled_pool["norm_doi"].tolist())

    positive_items: List[Dict[str, Any]] = []
    for _, row in sampled_pool.iterrows():
        nd = row["norm_doi"]
        oa_w = oa_batch.get(nd)
        if not oa_w or not oa_w.get("authorships"):
            continue
        pub_dt = parse_date_safe(oa_w.get("publication_date")) or row["orig_date_parsed"]
        ret_dt = row["ret_date_parsed"]
        if not pub_dt or not ret_dt or ret_dt <= pub_dt + timedelta(days=30):
            continue
        field_id = _short_oa_id(((oa_w.get("primary_topic") or {}).get("field") or {}).get("id"))
        obs_end = min(date.today(), ret_dt - timedelta(days=1))
        positive_items.append({
            "doi": nd,
            "oa_work": oa_w,
            "is_retracted": 1,
            "pub_year": int(oa_w.get("publication_year") or pub_dt.year),
            "field_id": field_id,
            "obs_end": obs_end,
            "retraction_date": ret_dt.isoformat(),
            "retraction_reason": row.get("Reason"),
        })
        if len(positive_items) >= n_retracted_target:
            break

    logger.info(f"Resolved {len(positive_items)} genuine retracted works in OpenAlex.")

    # Excluded DOIs: all DOIs present anywhere in Retraction Watch + selected positives
    excluded_dois: Set[str] = set(rw_index.all_notice_dois.keys()) | {x["doi"] for x in positive_items}

    negative_items: List[Dict[str, Any]] = []
    for pos in positive_items:
        ctrl_works = _fetch_matched_controls_for_paper(pos, control_ratio, excluded_dois)
        for cw in ctrl_works:
            nd = normalize_doi(cw.get("doi"))
            if not nd:
                continue
            negative_items.append({
                "doi": nd,
                "oa_work": cw,
                "is_retracted": 0,
                "pub_year": int(cw.get("publication_year") or pos["pub_year"]),
                "field_id": _short_oa_id(((cw.get("primary_topic") or {}).get("field") or {}).get("id")) or pos["field_id"],
                "obs_end": pos["obs_end"],
                "retraction_date": None,
                "retraction_reason": None,
            })

    all_items = positive_items + negative_items
    logger.info(
        f"Assembling features for {len(all_items)} real papers "
        f"({len(positive_items)} retracted, {len(negative_items)} matched controls)..."
    )

    corpus_rows: List[Dict[str, Any]] = []
    feature_rows: List[Dict[str, Any]] = []

    def _process_one(item: Dict[str, Any]) -> Optional[Tuple[Dict[str, Any], Dict[str, Any]]]:
        try:
            assembled = retrieve_and_assemble_paper(
                item["doi"],
                reference_date=item["obs_end"],
                rw_index=rw_index,
                oa_work_override=item["oa_work"],
            )
            meta = assembled["metadata"]
            feats = assembled["raw_features"]
            cite_info = assembled["details"]["citation_activity"]

            # Count non-null features out of 14
            non_null_count = sum(1 for v in feats.values() if v is not None)
            completeness = round(100.0 * non_null_count / float(len(feats)), 1)

            c_row = {
                "OriginalPaperDOI": meta["doi"],
                "OriginalPaperTitle": meta["title"],
                "Journal": meta["journal"],
                "Publisher": meta["publisher"],
                "PublicationYear": meta["publication_year"] or item["pub_year"],
                "PublicationDate": meta["publication_date"],
                "ObservationDate": item["obs_end"].isoformat(),
                "FieldID": item["field_id"],
                "RetractionDate": item["retraction_date"],
                "Reason": item["retraction_reason"],
                "is_retracted": item["is_retracted"],
            }

            f_row = {
                "OriginalPaperDOI": meta["doi"],
                "OriginalPaperTitle": meta["title"],
                "Journal": meta["journal"],
                "PublicationYear": meta["publication_year"] or item["pub_year"],
                "ObservationDate": item["obs_end"].isoformat(),
                "citation_activity_trend": cite_info.get("citation_activity_trend", "unavailable"),
                "data_completeness_pct": completeness,
                **feats,
                "is_retracted": item["is_retracted"],
            }
            return c_row, f_row
        except Exception as exc:
            logger.warning(f"Skipping {item['doi']} due to assembly error: {exc}")
            return None

    with ThreadPoolExecutor(max_workers=6) as pool:
        futures = [pool.submit(_process_one, it) for it in all_items]
        completed = 0
        for fut in as_completed(futures):
            completed += 1
            res = fut.result()
            if res is not None:
                c_row, f_row = res
                corpus_rows.append(c_row)
                feature_rows.append(f_row)
            if completed % 100 == 0:
                logger.info(f"Processed {completed}/{len(all_items)} real papers...")

    corpus_df = pd.DataFrame(corpus_rows).drop_duplicates(subset=["OriginalPaperDOI"]).reset_index(drop=True)
    features_df = pd.DataFrame(feature_rows).drop_duplicates(subset=["OriginalPaperDOI"]).reset_index(drop=True)

    corpus_df.to_csv(CORPUS_RAW_PATH, index=False)
    features_df.to_csv(PROCESSED_FEATURES_PATH, index=False)
    logger.info(
        f"Saved real corpus ({len(corpus_df)} rows) to {CORPUS_RAW_PATH} "
        f"and processed features ({features_df.shape}) to {PROCESSED_FEATURES_PATH}."
    )
    return corpus_df, features_df


if __name__ == "__main__":
    # Quick diagnostic check on one real DOI
    sample = retrieve_and_assemble_paper("10.7759/cureus.28875")
    print(json.dumps({"metadata": sample["metadata"], "raw_features": sample["raw_features"]}, indent=2))
