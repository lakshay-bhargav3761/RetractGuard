"""
Point-in-time feature computation.

Every function takes a list of ``PaperRef`` objects, each carrying its own observation
date, and uses only records dated on or before that date. Dataset construction passes
thousands of papers; live inference passes one. Sharing this code is what keeps training
and serving features identical by construction.
"""

import hashlib
import json
import logging
import re
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Set, Tuple

import networkx as nx
import numpy as np

from src.api_client import normalize_doi, parse_date_safe, request_json, short_openalex_id
from src.config import (
    COLLABORATION_WINDOW_DAYS,
    CROSSREF_BASE_URL,
    MAX_PLAUSIBLE_WORKS_PER_YEAR,
    MAX_TEAM_AUTHORS,
    OBSERVATION_LAG_DAYS,
    OBSERVATION_WINDOW_DAYS,
    OPENALEX_BASE_URL,
)
from src.retraction_watch import RetractionWatchIndex

logger = logging.getLogger("retractguard.features.historical")

BATCH_TIMEOUT = 60.0
PAGE_SIZE = 200
MAX_LIST_RESULTS = 10_000  # page-based paging limit
PUBMED_URL = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi"
# Open licences granted at publication. "bronze" is excluded because publishers often
# open retracted papers afterwards, which would leak the label; "green" is a later deposit.
OPEN_AT_PUBLICATION = {"gold", "diamond", "hybrid"}


@dataclass
class PaperRef:
    """The minimum an OpenAlex work must provide to compute features at ``obs_date``."""

    doi: str
    work_id: str
    pub_date: date
    obs_date: date
    author_ids: List[str] = field(default_factory=list)
    author_count: Optional[int] = None
    source_id: Optional[str] = None
    journal: Optional[str] = None
    reference_ids: List[str] = field(default_factory=list)
    pmid: Optional[str] = None
    oa_status: Optional[str] = None

    @property
    def team(self) -> List[str]:
        """Authors used for author-level queries: the first nine plus the last."""
        ids = self.author_ids
        if len(ids) <= MAX_TEAM_AUTHORS:
            return ids
        return ids[: MAX_TEAM_AUTHORS - 1] + [ids[-1]]


def observation_date_for(pub_date: date, today: Optional[date] = None) -> date:
    """Fixed landmark after publication, or today for papers that have not reached it."""
    return min(pub_date + timedelta(days=OBSERVATION_LAG_DAYS), today or date.today())


def paper_ref_from_openalex(work: Dict[str, Any], obs_date: Optional[date] = None) -> Optional[PaperRef]:
    """Build a PaperRef from a raw OpenAlex work; None when it has no day-precise date or DOI."""
    pub_date = parse_date_safe(work.get("publication_date"))
    doi, work_id = normalize_doi(work.get("doi")), short_openalex_id(work.get("id"))
    if not (pub_date and doi and work_id):
        return None
    authorships = work.get("authorships") or []
    author_ids: List[str] = []
    for item in authorships:
        author_id = short_openalex_id((item.get("author") or {}).get("id"))
        if author_id and author_id not in author_ids:
            author_ids.append(author_id)
    source = (work.get("primary_location") or {}).get("source") or {}
    pmid = re.search(r"(\d+)/?$", str((work.get("ids") or {}).get("pmid") or ""))
    return PaperRef(
        doi=doi,
        work_id=work_id,
        pub_date=pub_date,
        obs_date=obs_date or observation_date_for(pub_date),
        author_ids=author_ids,
        author_count=len(authorships) or None,
        source_id=short_openalex_id(source.get("id")),
        journal=source.get("display_name"),
        reference_ids=[short_openalex_id(r) for r in work.get("referenced_works") or []],
        pmid=pmid.group(1) if pmid else None,
        oa_status=(work.get("open_access") or {}).get("oa_status"),
    )


# ---------------------------------------------------------------------------
# Batched OpenAlex access
# ---------------------------------------------------------------------------

def _query_all(
    entity: str, filter_expr: str, select: str, reduce_row: Callable[[Dict[str, Any]], Any]
) -> Optional[List[Any]]:
    """
    Fetch every page of a list query. Returns None when any page fails or the result set
    is larger than OpenAlex serves, so partial counts never look like real ones.
    """
    rows: List[Any] = []
    digest = hashlib.sha256(f"{entity}|{filter_expr}|{select}".encode()).hexdigest()

    def reduce_page(data: Dict[str, Any]) -> Dict[str, Any]:
        return {"rows": [reduce_row(r) for r in data["results"]], "count": int(data["meta"]["count"])}

    page = 1
    while True:
        payload, _, error = request_json(
            f"{OPENALEX_BASE_URL}/{entity}",
            api_name="openalex",
            params={"filter": filter_expr, "select": select, "per-page": PAGE_SIZE, "page": page},
            cache_ns="v4_batch",
            cache_key=f"{digest}:p{page}",
            cache_max_age_hours=24 * 60,
            timeout=BATCH_TIMEOUT,
            reduce=reduce_page,
        )
        if payload is None:
            logger.warning("OpenAlex %s batch failed: %s", entity, error)
            return None
        if payload["count"] > MAX_LIST_RESULTS:
            logger.warning("OpenAlex %s batch has %s results, above the limit", entity, payload["count"])
            return None
        rows.extend(payload["rows"])
        if page * PAGE_SIZE >= payload["count"] or not payload["rows"]:
            return rows
        page += 1


def _chunks(items: Sequence[Any], size: int) -> Iterable[Sequence[Any]]:
    for i in range(0, len(items), size):
        yield items[i : i + size]


def _team_batches(papers: Sequence[PaperRef], teams: Dict[str, List[str]], max_authors: int = 100) -> List[List[PaperRef]]:
    """Group papers so each batch stays within OpenAlex's 100-value OR limit."""
    batches: List[List[PaperRef]] = []
    current: List[PaperRef] = []
    authors: Set[str] = set()
    for paper in papers:
        team = set(teams.get(paper.doi, []))
        if not team:
            continue
        if current and len(authors | team) > max_authors:
            batches.append(current)
            current, authors = [], set()
        current.append(paper)
        authors |= team
    if current:
        batches.append(current)
    return batches


def _run(pool_size: int, fn: Callable[[Any], None], batches: Sequence[Any]) -> None:
    if len(batches) <= 1:
        for batch in batches:
            fn(batch)
        return
    with ThreadPoolExecutor(max_workers=pool_size) as pool:
        list(pool.map(fn, batches))


# ---------------------------------------------------------------------------
# Citations
# ---------------------------------------------------------------------------

def count_citation_windows(citing: Iterable[Tuple[str, Optional[date]]], obs_date: date) -> Dict[str, int]:
    """Count unique citing works by publication date relative to the observation date."""
    recent_start = obs_date - timedelta(days=OBSERVATION_WINDOW_DAYS - 1)
    prior_start = recent_start - timedelta(days=OBSERVATION_WINDOW_DAYS)
    seen: Set[str] = set()
    total = recent = prior = undated = 0
    for key, cited_on in citing:
        if not key or key in seen:
            continue
        seen.add(key)
        if cited_on is None:
            undated += 1
        elif cited_on <= obs_date:
            total += 1
            recent += cited_on >= recent_start
            prior += prior_start <= cited_on < recent_start
    return {
        "cited_by_count": total,
        "recent_citations_12m": recent,
        "prior_citations_12m": prior,
        "citation_activity_delta": recent - prior,
        "undated_records": undated,
        "unique_records": len(seen),
    }


def citation_features(papers: Sequence[PaperRef], batch_size: int = 40, workers: int = 6) -> Dict[str, Dict[str, int]]:
    """Citations received by each paper up to its own observation date."""
    out: Dict[str, Dict[str, int]] = {}
    ordered = sorted(papers, key=lambda p: (p.obs_date, p.doi))

    def process(batch: Sequence[PaperRef]) -> None:
        targets = {p.work_id for p in batch}
        filter_expr = (
            f"cites:{'|'.join(p.work_id for p in batch)},"
            f"to_publication_date:{max(p.obs_date for p in batch).isoformat()}"
        )
        rows = _query_all(
            "works", filter_expr, "id,publication_date,referenced_works",
            lambda r: [
                short_openalex_id(r["id"]), r.get("publication_date"),
                [w for w in (short_openalex_id(x) for x in r.get("referenced_works") or []) if w in targets],
            ],
        )
        if rows is None:
            return
        for paper in batch:
            citing = [(wid, parse_date_safe(d)) for wid, d, cited in rows if paper.work_id in cited]
            out[paper.doi] = count_citation_windows(citing, paper.obs_date)

    _run(workers, process, list(_chunks(ordered, batch_size)))
    return out


# ---------------------------------------------------------------------------
# Author history
# ---------------------------------------------------------------------------

def fetch_author_yearly_counts(author_ids: Iterable[str], workers: int = 6) -> Dict[str, Dict[str, Any]]:
    """{author_id: {"total": n, "by_year": {year: n}}} for each resolvable author."""
    ids = sorted(set(author_ids))
    out: Dict[str, Dict[str, Any]] = {}

    def reduce_row(row: Dict[str, Any]) -> List[Any]:
        return [
            short_openalex_id(row["id"]), int(row.get("works_count") or 0),
            {str(c["year"]): int(c.get("works_count") or 0) for c in row.get("counts_by_year") or []},
        ]

    def process(chunk: Sequence[str]) -> None:
        rows = _query_all("authors", f"openalex:{'|'.join(chunk)}", "id,works_count,counts_by_year", reduce_row)
        if rows is None and len(ids) <= MAX_TEAM_AUTHORS:
            # Single-record lookups are free, so a live request survives an exhausted list budget.
            rows = []
            for author_id in chunk:
                row, _, _ = request_json(
                    f"{OPENALEX_BASE_URL}/authors/{author_id}", api_name="openalex",
                    params={"select": "id,works_count,counts_by_year"},
                    cache_ns="v4_author", cache_key=author_id, cache_max_age_hours=24 * 14,
                )
                if row:
                    rows.append(reduce_row(row))
        for author_id, total, by_year in rows or []:
            out[author_id] = {"total": total, "by_year": {int(y): n for y, n in by_year.items()}}

    _run(workers, process, list(_chunks(ids, 100)))
    return out


def prior_works(author: Dict[str, Any], pub_year: int) -> int:
    """Works published in calendar years strictly before ``pub_year``."""
    return max(0, author["total"] - sum(n for y, n in author["by_year"].items() if y >= pub_year))


def is_merged_profile(author: Dict[str, Any], pub_year: int) -> bool:
    """True when recent yearly output is implausible for one person."""
    return max((author["by_year"].get(pub_year - k, 0) for k in (1, 2, 3)), default=0) > MAX_PLAUSIBLE_WORKS_PER_YEAR


def author_output_features(papers: Sequence[PaperRef], authors: Dict[str, Dict[str, Any]]) -> Dict[str, Dict[str, float]]:
    out = {}
    for paper in papers:
        counts = [prior_works(authors[a], paper.pub_date.year) for a in paper.team if a in authors]
        if counts:
            out[paper.doi] = {
                "max_author_works": int(max(counts)),
                "mean_author_works": round(float(np.mean(counts)), 2),
            }
    return out


def author_retraction_features(
    papers: Sequence[PaperRef], rw_index: RetractionWatchIndex, workers: int = 6
) -> Dict[str, int]:
    """Papers by the team that were retracted before the observation date (excluding the paper itself)."""
    if not rw_index.loaded:
        return {}
    ids = sorted({a for p in papers for a in p.team})
    retracted: Dict[str, Set[str]] = {}
    resolved: Set[str] = set()

    def process(chunk: Sequence[str]) -> None:
        wanted = set(chunk)
        rows = _query_all(
            "works", f"authorships.author.id:{'|'.join(chunk)},is_retracted:true", "id,doi,authorships",
            lambda r: [
                normalize_doi(r.get("doi")),
                [a for a in (short_openalex_id((x.get("author") or {}).get("id")) for x in r.get("authorships") or []) if a in wanted],
            ],
        )
        if rows is None:
            return
        resolved.update(chunk)
        for doi, author_list in rows:
            for author_id in author_list:
                if doi:
                    retracted.setdefault(author_id, set()).add(doi)

    _run(workers, process, list(_chunks(ids, 100)))

    out: Dict[str, int] = {}
    for paper in papers:
        team = paper.team
        if not team or not all(a in resolved for a in team):
            continue
        dois = set().union(*(retracted.get(a, set()) for a in team)) - {paper.doi}
        dates = (rw_index.retraction_date(d) for d in dois)
        out[paper.doi] = sum(1 for d in dates if d is not None and d < paper.obs_date)
    return out


def self_citation_features(papers: Sequence[PaperRef], workers: int = 6) -> Dict[str, Dict[str, float]]:
    """Share of all references that were written by a member of the author team."""
    out: Dict[str, Dict[str, float]] = {}
    usable = sorted((p for p in papers if p.reference_ids and p.team), key=lambda p: p.doi)
    teams = {p.doi: p.team for p in usable}

    def process(batch: Sequence[PaperRef]) -> None:
        authors = sorted({a for p in batch for a in p.team})
        wanted = set(authors)
        rows = _query_all(
            "works",
            f"cited_by:{'|'.join(p.work_id for p in batch)},authorships.author.id:{'|'.join(authors)}",
            "id,authorships",
            lambda r: [
                short_openalex_id(r["id"]),
                [a for a in (short_openalex_id((x.get("author") or {}).get("id")) for x in r.get("authorships") or []) if a in wanted],
            ],
        )
        if rows is None:
            return
        for paper in batch:
            references, team = set(paper.reference_ids), set(paper.team)
            own = sum(1 for wid, who in rows if wid in references and team.intersection(who))
            out[paper.doi] = {
                "self_citation_ratio": round(own / len(references), 4),
                "self_citations": own,
                "references": len(references),
            }

    _run(workers, process, _team_batches(usable, teams))
    return out


def collaboration_features(
    papers: Sequence[PaperRef], authors: Dict[str, Dict[str, Any]], workers: int = 6
) -> Dict[str, Dict[str, float]]:
    """
    Centrality and clustering in the co-authorship graph of the team's earlier papers.

    Uses works from the three years before publication with at most 25 authors. Profiles
    with implausible output are skipped, because they join unrelated people.
    """
    out: Dict[str, Dict[str, float]] = {}
    teams = {
        p.doi: [a for a in p.team if a in authors and not is_merged_profile(authors[a], p.pub_date.year)]
        for p in papers
    }
    ordered = sorted((p for p in papers if teams[p.doi]), key=lambda p: (p.pub_date, p.doi))

    def process(batch: Sequence[PaperRef]) -> None:
        wanted = sorted({a for p in batch for a in teams[p.doi]})
        start = min(p.pub_date for p in batch) - timedelta(days=COLLABORATION_WINDOW_DAYS)
        end = max(p.pub_date for p in batch) - timedelta(days=1)
        rows = _query_all(
            "works",
            f"authorships.author.id:{'|'.join(wanted)},from_publication_date:{start.isoformat()},"
            f"to_publication_date:{end.isoformat()},authors_count:<26",
            "id,publication_date,authorships",
            lambda r: [
                r.get("publication_date"),
                [a for a in (short_openalex_id((x.get("author") or {}).get("id")) for x in r.get("authorships") or []) if a],
            ],
        )
        if rows is None:
            return
        works = [(parse_date_safe(d), who) for d, who in rows]
        for paper in batch:
            out[paper.doi] = _collaboration_metrics(teams[paper.doi], works, paper.pub_date)

    _run(workers, process, _team_batches(ordered, teams))
    return out


def _collaboration_metrics(
    team: Sequence[str], works: Iterable[Tuple[Optional[date], List[str]]], pub_date: date
) -> Dict[str, float]:
    start, members = pub_date - timedelta(days=COLLABORATION_WINDOW_DAYS), set(team)
    graph = nx.Graph()
    graph.add_nodes_from(team)
    used = 0
    for published, who in works:
        if published is None or not start <= published < pub_date:
            continue
        inside = members.intersection(who)
        if not inside:
            continue
        used += 1
        graph.add_edges_from((a, b) for a in inside for b in who if a != b)
    size = graph.number_of_nodes()
    if size <= 1 or graph.number_of_edges() == 0:
        centrality = clustering = 0.0
    else:
        centrality = float(np.mean([graph.degree(a) / (size - 1) for a in team]))
        clustering = float(np.mean(list(nx.clustering(graph, nodes=list(team)).values())))
    return {
        "coauthor_degree_centrality": round(centrality, 4),
        "coauthor_clustering_coeff": round(clustering, 4),
        "graph_nodes": size,
        "graph_edges": graph.number_of_edges(),
        "prior_works_used": used,
    }


# ---------------------------------------------------------------------------
# Journal and publication
# ---------------------------------------------------------------------------

def journal_retraction_features(
    papers: Sequence[PaperRef], rw_index: RetractionWatchIndex, workers: int = 6
) -> Dict[str, Dict[str, Any]]:
    """Journal retractions before the observation date divided by works in earlier calendar years."""
    if not rw_index.loaded:
        return {}
    volumes: Dict[str, Dict[str, Any]] = {}

    def process(source_id: str) -> None:
        row, _, _ = request_json(
            f"{OPENALEX_BASE_URL}/sources/{source_id}", api_name="openalex",
            cache_ns="oa_source_entity", cache_key=source_id, cache_max_age_hours=24 * 60,
        )
        if row and row.get("works_count") is not None:
            volumes[source_id] = {
                "total": int(row["works_count"]),
                "by_year": {int(c["year"]): int(c.get("works_count") or 0) for c in row.get("counts_by_year") or []},
            }

    _run(workers, process, sorted({p.source_id for p in papers if p.source_id}))
    out: Dict[str, Dict[str, Any]] = {}
    for paper in papers:
        volume = volumes.get(paper.source_id or "")
        if not volume or not paper.journal:
            continue
        works = prior_works(volume, paper.obs_date.year)
        if works < 10:
            continue
        retractions = rw_index.count_journal_retractions_before(paper.journal, paper.obs_date)
        out[paper.doi] = {
            "journal_retraction_rate": round(min(1.0, retractions / works), 6),
            "prior_journal_retractions": retractions,
            "prior_journal_works": works,
        }
    return out


def turnaround_from_dates(received: Optional[date], accepted: Optional[date], source: str) -> Dict[str, Any]:
    """Days between genuine received and accepted dates; implausible intervals are rejected."""
    result: Dict[str, Any] = {
        "review_turnaround_days": None,
        "received_date": received.isoformat() if received else None,
        "accepted_date": accepted.isoformat() if accepted else None,
        "source": source,
    }
    if received and accepted and 0 <= (accepted - received).days <= 1825:
        result["review_turnaround_days"] = (accepted - received).days
    return result


def parse_crossref_dates(record: Dict[str, Any]) -> Tuple[Optional[date], Optional[date]]:
    """Received and accepted dates from Crossref assertions. Other dates are never substituted."""
    received = accepted = None
    for item in record.get("assertion") or []:
        name = str(item.get("name", "")).strip().lower()
        label = str(item.get("label", "")).strip().lower()
        parsed = parse_date_safe(item.get("value"))
        if not parsed:
            continue
        if received is None and (name in {"received", "submitted"} or label in {"received", "submitted"}):
            received = parsed
        elif accepted is None and (name == "accepted" or label == "accepted"):
            accepted = parsed
    return (
        received or parse_date_safe(record.get("received")),
        accepted or parse_date_safe(record.get("accepted")),
    )


def _parse_pubmed_history(xml_text: str) -> Dict[str, List[Optional[str]]]:
    """{pmid: [received_iso, accepted_iso]} from an efetch response."""
    out: Dict[str, List[Optional[str]]] = {}
    for article in ET.fromstring(xml_text).iter("PubmedArticle"):
        pmid = article.findtext("./MedlineCitation/PMID")
        found: Dict[str, Optional[str]] = {}
        for node in article.iterfind("./PubmedData/History/PubMedPubDate"):
            try:
                found[node.get("PubStatus", "")] = date(
                    int(node.findtext("Year")), int(node.findtext("Month")), int(node.findtext("Day"))
                ).isoformat()
            except (TypeError, ValueError):
                continue
        if pmid:
            out[pmid] = [found.get("received"), found.get("accepted")]
    return out


def fetch_pubmed_history(pmids: Iterable[str]) -> Dict[str, List[Optional[str]]]:
    out: Dict[str, List[Optional[str]]] = {}
    for chunk in _chunks(sorted(set(pmids)), 150):
        key = hashlib.sha256(",".join(chunk).encode()).hexdigest()
        payload, _, error = request_json(
            PUBMED_URL, api_name="pubmed", params={"db": "pubmed", "id": ",".join(chunk), "retmode": "xml"},
            cache_ns="v4_pubmed", cache_key=key, cache_max_age_hours=24 * 60,
            timeout=BATCH_TIMEOUT, reduce=_safe_pubmed_parse, as_text=True,
        )
        if payload is None:
            logger.warning("PubMed batch failed: %s", error)
            continue
        out.update(payload)
    return out


def _safe_pubmed_parse(text: str) -> Dict[str, List[Optional[str]]]:
    try:
        return _parse_pubmed_history(text)
    except ET.ParseError as exc:
        raise ValueError("unreadable PubMed XML") from exc


def fetch_crossref_editorial(dois: Sequence[str], workers: int = 4) -> Dict[str, Tuple[Optional[date], Optional[date]]]:
    out: Dict[str, Tuple[Optional[date], Optional[date]]] = {}
    # Commas separate Crossref filters, so DOIs that contain one cannot be batched.
    usable = sorted({d for d in dois if "," not in d})

    def reduce_page(data: Dict[str, Any]) -> List[Dict[str, Any]]:
        keep = []
        for item in (data.get("message") or {}).get("items") or []:
            pair = parse_crossref_dates(item)
            keep.append({"doi": item.get("DOI"), "dates": [d.isoformat() if d else None for d in pair]})
        return keep

    def process(chunk: Sequence[str]) -> None:
        payload, _, error = request_json(
            f"{CROSSREF_BASE_URL}/works", api_name="crossref-list", max_retries=6,
            params={"filter": ",".join(f"doi:{d}" for d in chunk), "select": "DOI,assertion,accepted", "rows": len(chunk)},
            cache_ns="v4_cr_dates", cache_key=json.dumps(list(chunk)), cache_max_age_hours=24 * 60,
            timeout=BATCH_TIMEOUT, reduce=reduce_page,
        )
        if payload is None:
            logger.warning("Crossref editorial batch failed: %s", error)
        for item in payload or []:
            doi = normalize_doi(item["doi"])
            if doi:
                out[doi] = (parse_date_safe(item["dates"][0]), parse_date_safe(item["dates"][1]))

    _run(workers, process, list(_chunks(usable, 40)))
    return out


def editorial_features(
    papers: Sequence[PaperRef], crossref_dates: Dict[str, Tuple[Optional[date], Optional[date]]]
) -> Dict[str, Dict[str, Any]]:
    """Crossref dates first, then PubMed history for papers Crossref does not cover."""
    out: Dict[str, Dict[str, Any]] = {}
    missing: List[PaperRef] = []
    for paper in papers:
        out[paper.doi] = turnaround_from_dates(*crossref_dates.get(paper.doi, (None, None)), source="Crossref")
        if out[paper.doi]["review_turnaround_days"] is None and paper.pmid:
            missing.append(paper)
    history = fetch_pubmed_history(p.pmid for p in missing) if missing else {}
    for paper in missing:
        received, accepted = history.get(paper.pmid, [None, None])
        candidate = turnaround_from_dates(parse_date_safe(received), parse_date_safe(accepted), source="PubMed")
        if candidate["review_turnaround_days"] is not None:
            out[paper.doi] = candidate
    return out


def open_access_flag(oa_status: Optional[str]) -> Optional[int]:
    return None if not oa_status else int(oa_status in OPEN_AT_PUBLICATION)
