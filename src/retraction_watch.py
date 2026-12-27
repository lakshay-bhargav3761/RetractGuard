"""In-memory index over the Retraction Watch CSV (labels and retraction dates)."""

import logging
import os
import re
import threading
from bisect import bisect_left
from datetime import date
from typing import Any, Dict, List, Optional

import pandas as pd

from src.api_client import is_missing, normalize_doi, parse_date_safe
from src.config import RETRACTION_WATCH_RAW_PATH

logger = logging.getLogger("retractguard.retraction_watch")


def normalize_journal_name(name: Any) -> str:
    """Casefold and strip punctuation so OpenAlex and Retraction Watch journal names align."""
    if is_missing(name):
        return ""
    text = str(name).lower().replace("&", " and ")
    text = re.sub(r"\([^)]*\)", " ", text)
    text = re.sub(r"[^\w\s]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[4:] if text.startswith("the ") else text


def _parse_date_column(series: pd.Series) -> List[Optional[date]]:
    """Parse the CSV's M/D/YYYY H:MM dates in bulk, with a slow path for odd rows."""
    text = series.astype("string").str.strip()
    parsed = pd.to_datetime(text.str.split(" ").str[0], format="%m/%d/%Y", errors="coerce")
    out: List[Optional[date]] = [None if pd.isna(v) else v.date() for v in parsed]
    for i, (value, raw) in enumerate(zip(out, series)):
        if value is None and not is_missing(raw):
            out[i] = parse_date_safe(raw)
    return out


class RetractionWatchIndex:
    """DOI, notice and journal lookups over the Retraction Watch dataset."""

    def __init__(self, csv_path: str = RETRACTION_WATCH_RAW_PATH):
        self.csv_path = csv_path
        self.loaded = False
        self.total_rows = 0
        self.latest_retraction_date: Optional[date] = None
        self.retracted_dois: Dict[str, Dict[str, Any]] = {}
        self.all_notice_dois: Dict[str, Dict[str, Any]] = {}
        self.journal_retraction_dates: Dict[str, List[date]] = {}
        self.df: Optional[pd.DataFrame] = None
        self._load()

    def _load(self) -> None:
        if not os.path.exists(self.csv_path):
            logger.warning("Retraction Watch CSV not found at %s", self.csv_path)
            return
        df = None
        for encoding in ("utf-8", "cp1252", "latin1"):
            try:
                df = pd.read_csv(self.csv_path, encoding=encoding, low_memory=False)
                break
            except UnicodeDecodeError:
                continue
        if df is None:
            logger.error("Could not decode %s", self.csv_path)
            return

        df["norm_doi"] = [normalize_doi(v) for v in df["OriginalPaperDOI"]]
        df["norm_ret_doi"] = [normalize_doi(v) for v in df["RetractionDOI"]]
        df["orig_date_parsed"] = _parse_date_column(df["OriginalPaperDate"])
        df["ret_date_parsed"] = _parse_date_column(df["RetractionDate"])
        df["norm_journal"] = [normalize_journal_name(v) for v in df["Journal"]]
        self.df, self.total_rows = df, len(df)

        def clean(value: Any) -> Any:
            return None if is_missing(value) or value is pd.NA else value

        columns = zip(
            df["Record ID"], df["Title"], df["Journal"], df["Publisher"], df["RetractionNature"], df["Reason"],
            df["norm_doi"], df["norm_ret_doi"], df["orig_date_parsed"], df["ret_date_parsed"], df["norm_journal"],
        )
        for rec_id, title, journal, publisher, nature, reason, doi, notice_doi, orig, ret, norm_journal in columns:
            nature = "" if is_missing(nature) else str(nature).strip()
            ret = ret if isinstance(ret, date) else None
            orig = orig if isinstance(orig, date) else None
            doi, notice_doi = clean(doi), clean(notice_doi)
            record = {
                "record_id": clean(rec_id),
                "title": clean(title),
                "journal": clean(journal),
                "publisher": clean(publisher),
                "retraction_nature": nature,
                "reason": clean(reason),
                "retraction_date": ret.isoformat() if ret else None,
                "original_paper_date": orig.isoformat() if orig else None,
            }
            for key in (doi, notice_doi):
                if key:
                    self.all_notice_dois.setdefault(key, record)
            if nature != "Retraction":
                continue
            if doi:
                previous = self.retracted_dois.get(doi)
                # Keep the earliest dated retraction when a DOI has several rows.
                if previous is None or (ret and (previous["retraction_date"] or "9999") > ret.isoformat()):
                    self.retracted_dois[doi] = record
            if norm_journal and ret:
                self.journal_retraction_dates.setdefault(norm_journal, []).append(ret)
                if self.latest_retraction_date is None or ret > self.latest_retraction_date:
                    self.latest_retraction_date = ret

        for dates in self.journal_retraction_dates.values():
            dates.sort()
        self.loaded = True
        logger.info("Retraction Watch index: %s rows, %s retracted DOIs", self.total_rows, len(self.retracted_dois))

    def lookup_doi(self, doi: Any) -> Optional[Dict[str, Any]]:
        norm = normalize_doi(doi)
        return (self.retracted_dois.get(norm) or self.all_notice_dois.get(norm)) if norm else None

    def retraction_date(self, doi: Any) -> Optional[date]:
        """Date the paper itself was retracted (None when not listed as retracted)."""
        record = self.retracted_dois.get(normalize_doi(doi) or "")
        return parse_date_safe(record["retraction_date"]) if record else None

    def count_journal_retractions_before(self, journal_name: Any, cutoff_date: date) -> int:
        return bisect_left(self.journal_retraction_dates.get(normalize_journal_name(journal_name), []), cutoff_date)


_INDEX: Optional[RetractionWatchIndex] = None
_INDEX_LOCK = threading.Lock()


def get_retraction_watch_index() -> RetractionWatchIndex:
    """Load the index once per process."""
    global _INDEX
    with _INDEX_LOCK:
        if _INDEX is None:
            _INDEX = RetractionWatchIndex()
        return _INDEX
