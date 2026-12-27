"""
Shared HTTP client for the scholarly APIs.

Provides DOI/date parsing, a disk cache, per-service rate limiting, retries with
exponential backoff, and a circuit breaker for OpenAlex list queries (which draw on a
finite daily budget, unlike single-record lookups, which are free).
"""

import hashlib
import json
import logging
import os
import random
import re
import threading
import time
from collections import Counter
from datetime import date, datetime
from typing import Any, Callable, Dict, Optional, Tuple

import requests

from src.config import API_HEADERS, API_MAX_RETRIES, API_TIMEOUT_SECONDS, CACHE_DIR, OPENALEX_BASE_URL

logger = logging.getLogger("retractguard.api")

os.makedirs(CACHE_DIR, exist_ok=True)

DOI_PATTERN = re.compile(r"^10\.\d{4,9}/[-._;()/:A-Za-z0-9<>\[\]+#&]+$")
DOI_EXTRACT_PATTERN = re.compile(r"(10\.\d{4,9}/[^\s\"'<>\]\)]+)", re.IGNORECASE)
_DOI_PREFIX = re.compile(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", re.IGNORECASE)
_NULL_STRINGS = {"", "unavailable", "nan", "none", "n/a", "null", "nat"}

_RATE_LOCK = threading.Lock()
_NEXT_SLOT: Dict[str, float] = {}
_MIN_INTERVALS: Dict[str, float] = {
    "openalex": 0.11,
    "crossref": 0.16,
    "crossref-list": 1.1,  # Crossref allows about one list query per second
    "pubmed": 0.36,
    "opencitations": 0.35,
    "europepmc": 0.16,
}
_SESSION_LOCAL = threading.local()

# Epoch second until which OpenAlex list queries are paused after a budget-exhausted 429.
_LIST_BLOCKED_UNTIL = 0.0

# Per-service outcome counters, exposed by the /api/metrics/runtime endpoint.
API_COUNTERS: Counter = Counter()


# ---------------------------------------------------------------------------
# Parsing helpers
# ---------------------------------------------------------------------------

def is_missing(value: Any) -> bool:
    """True for None and float NaN."""
    return value is None or (isinstance(value, float) and value != value)


def normalize_doi(raw_doi: Any) -> Optional[str]:
    """Return a lowercase bare DOI, or None when the input is not a valid DOI."""
    if is_missing(raw_doi):
        return None
    text = str(raw_doi).strip()
    if text.lower() in _NULL_STRINGS:
        return None
    text = _DOI_PREFIX.sub("", text).strip().rstrip(".,;)]}>\"'")
    # A trailing ")" is legitimate when the DOI contains an unmatched "(".
    if text.count("(") > text.count(")"):
        text += ")"
    if DOI_PATTERN.match(text):
        return text.lower()
    match = DOI_EXTRACT_PATTERN.search(text)
    if match:
        candidate = match.group(1).rstrip(".,;)]}>\"'")
        if DOI_PATTERN.match(candidate):
            return candidate.lower()
    return None


def is_valid_doi(raw_doi: Any) -> bool:
    return normalize_doi(raw_doi) is not None


_DATE_FORMATS = (
    "%m/%d/%Y %H:%M", "%m/%d/%Y", "%d %B %Y", "%d %b %Y", "%B %d, %Y", "%b %d, %Y", "%Y/%m/%d",
)


def parse_date_safe(value: Any) -> Optional[date]:
    """Parse a day-precise date. Partial dates (year or month only) return None."""
    if is_missing(value):
        return None
    if isinstance(value, datetime):
        return value.date() if value == value else None
    if isinstance(value, date):
        return value
    if isinstance(value, dict):
        parts = (value.get("date-parts") or [[]])[0] or []
        if len(parts) < 3:
            return None
        try:
            return date(int(parts[0]), int(parts[1]), int(parts[2]))
        except (TypeError, ValueError):
            return None

    text = str(value).strip()
    if text.lower() in _NULL_STRINGS:
        return None
    iso = re.match(r"^(\d{4})-(\d{2})-(\d{2})", text)
    if iso:
        try:
            return date(*(int(g) for g in iso.groups()))
        except ValueError:
            return None
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def short_openalex_id(openalex_id: Optional[str]) -> Optional[str]:
    return openalex_id.rstrip("/").split("/")[-1] if openalex_id else None


# ---------------------------------------------------------------------------
# Disk cache
# ---------------------------------------------------------------------------

def _cache_path(namespace: str, key: str) -> str:
    digest = hashlib.sha256(f"{namespace}:{key}".encode("utf-8")).hexdigest()[:32]
    return os.path.join(CACHE_DIR, f"{namespace}_{digest}.json")


def read_cache(namespace: str, key: str, max_age_hours: Optional[float] = None) -> Optional[Any]:
    path = _cache_path(namespace, key)
    try:
        if max_age_hours is not None and (time.time() - os.path.getmtime(path)) / 3600.0 > max_age_hours:
            return None
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return None


def write_cache(namespace: str, key: str, payload: Any) -> None:
    path = _cache_path(namespace, key)
    tmp_path = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"
    try:
        with open(tmp_path, "w", encoding="utf-8") as handle:
            json.dump(payload, handle)
        os.replace(tmp_path, path)
    except OSError as exc:
        logger.warning("Cache write failed for namespace %s: %s", namespace, exc)
        try:
            os.remove(tmp_path)
        except OSError:
            pass


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------

def _session() -> requests.Session:
    if not hasattr(_SESSION_LOCAL, "session"):
        session = requests.Session()
        session.headers.update(API_HEADERS)
        _SESSION_LOCAL.session = session
    return _SESSION_LOCAL.session


def _wait_for_slot(api_name: str) -> None:
    """Reserve the next request slot, sleeping outside the lock so services don't block each other."""
    interval = _MIN_INTERVALS.get(api_name, 0.2)
    with _RATE_LOCK:
        now = time.monotonic()
        slot = max(now, _NEXT_SLOT.get(api_name, 0.0))
        _NEXT_SLOT[api_name] = slot + interval
    if slot > now:
        time.sleep(slot - now)


def _is_openalex_list(url: str) -> bool:
    return url.rstrip("/") in (f"{OPENALEX_BASE_URL}/works", f"{OPENALEX_BASE_URL}/authors")


def openalex_list_blocked_seconds() -> float:
    """Seconds until OpenAlex list queries may be retried (0 when available)."""
    return max(0.0, _LIST_BLOCKED_UNTIL - time.time())


def request_json(
    url: str,
    api_name: str,
    params: Optional[Dict[str, Any]] = None,
    cache_ns: Optional[str] = None,
    cache_key: Optional[str] = None,
    cache_max_age_hours: Optional[float] = None,
    timeout: float = API_TIMEOUT_SECONDS,
    max_retries: int = API_MAX_RETRIES,
    reduce: Optional[Callable[[Any], Any]] = None,
    as_text: bool = False,
) -> Tuple[Optional[Any], int, Optional[str]]:
    """
    GET with caching, rate limiting and backoff.

    Returns ``(payload, status_code, error_message)`` and never raises for network
    problems. ``reduce`` shrinks a payload before it is cached and returned.
    """
    global _LIST_BLOCKED_UNTIL

    if cache_ns and cache_key:
        cached = read_cache(cache_ns, cache_key, max_age_hours=cache_max_age_hours)
        if cached is not None:
            API_COUNTERS[f"{api_name}.cache_hit"] += 1
            if isinstance(cached, dict) and cached.get("_not_found"):
                return None, 404, "Not found (cached)"
            return cached, 200, None

    is_list = _is_openalex_list(url)
    if is_list and openalex_list_blocked_seconds() > 0:
        return None, 429, "OpenAlex daily query budget is exhausted; it resets at 00:00 UTC"
    if api_name == "openalex" and os.environ.get("OPENALEX_API_KEY", "").strip():
        params = {**(params or {}), "api_key": os.environ["OPENALEX_API_KEY"].strip()}

    last_error, last_status = "Request failed", 0
    for attempt in range(max_retries + 1):
        _wait_for_slot(api_name)
        API_COUNTERS[f"{api_name}.request"] += 1
        try:
            resp = _session().get(url, params=params, timeout=timeout)
            last_status = resp.status_code
            if last_status == 200:
                data = resp.text if as_text else resp.json()
                if reduce is not None:
                    data = reduce(data)
                if cache_ns and cache_key:
                    write_cache(cache_ns, cache_key, data)
                return data, 200, None
            if last_status == 404:
                if cache_ns and cache_key:
                    write_cache(cache_ns, cache_key, {"_not_found": True})
                return None, 404, "Resource not found"
            if last_status == 429:
                raw_wait = resp.headers.get("Retry-After", "")
                retry_after = int(raw_wait) if raw_wait.isdigit() else None
                if retry_after and retry_after > 60:
                    API_COUNTERS[f"{api_name}.budget_exhausted"] += 1
                    if is_list:
                        _LIST_BLOCKED_UNTIL = time.time() + retry_after
                    logger.warning("%s budget exhausted; retry after %ss", api_name, retry_after)
                    return None, 429, f"{api_name} daily query budget is exhausted"
                wait = min(15.0, float(retry_after or 2 ** attempt))
                with _RATE_LOCK:  # every thread using this service backs off, not only this one
                    _NEXT_SLOT[api_name] = max(_NEXT_SLOT.get(api_name, 0.0), time.monotonic() + wait)
                last_error = f"{api_name} rate limit reached"
            elif last_status >= 500:
                wait = min(10.0, 0.5 * 2 ** attempt)
                last_error = f"{api_name} returned HTTP {last_status}"
            else:
                API_COUNTERS[f"{api_name}.failure"] += 1
                logger.warning("%s returned HTTP %s: %s", api_name, last_status, resp.text[:200])
                return None, last_status, f"{api_name} returned HTTP {last_status}"
        except requests.Timeout:
            wait = min(8.0, 0.4 * 2 ** attempt)
            last_status, last_error = 0, f"{api_name} timed out after {timeout:g}s"
        except requests.RequestException as exc:
            wait = min(8.0, 0.4 * 2 ** attempt)
            last_status, last_error = 0, f"{api_name} is unreachable ({type(exc).__name__})"
        except ValueError:
            last_error = f"{api_name} returned an unreadable response"
            break
        if attempt < max_retries:
            time.sleep(wait + random.uniform(0.05, 0.3))

    API_COUNTERS[f"{api_name}.failure"] += 1
    return None, last_status, last_error
