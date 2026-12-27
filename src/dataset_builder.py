"""
Reproducible construction of the RetractGuard study dataset.

    python -m src.dataset_builder                     # build or resume
    python -m src.dataset_builder --wait-for-budget   # also sleep through OpenAlex budget resets

Every API response is cached, so an interrupted build continues where it stopped. The run
writes raw records, processed features, and a manifest with counts, exclusions and
retrieval times. See DATASET.md for the inclusion criteria.
"""

import argparse
import hashlib
import json
import logging
import os
import re
import time
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

import pandas as pd

from src import historical_features as hf
from src.api_client import (
    normalize_doi, openalex_list_blocked_seconds, parse_date_safe, read_cache, request_json,
    short_openalex_id, write_cache,
)
from src.config import (
    CORPUS_RAW_PATH, CROSSREF_BASE_URL, DATASET_MANIFEST_PATH, EXTERNAL_FEATURES_PATH, FEATURE_COLUMNS,
    LABEL_COMPLETE_THROUGH, MAX_PUBLICATION_YEAR, MIN_PUBLICATION_YEAR, OBSERVATION_LAG_DAYS,
    OPENALEX_BASE_URL, PREDICTION_HORIZON_DAYS, PROCESSED_DATA_DIR, PROCESSED_FEATURES_PATH, RAW_DATA_DIR,
    RETRACTION_WATCH_RAW_PATH, SCHEMA_VERSION,
)
from src.retraction_watch import RetractionWatchIndex, get_retraction_watch_index

logger = logging.getLogger("retractguard.dataset")

SEED = 42
MIN_REFERENCES = 5
MAX_POSITIVES_PER_JOURNAL = 12
WORK_FIELDS = (
    "id,doi,title,type,publication_date,publication_year,authorships,referenced_works,"
    "primary_location,primary_topic,open_access,ids,is_retracted"
)
NOTICE_TITLE = re.compile(
    r"^\W*(correction|corrigend|errat|retraction|withdraw|expression of concern|editorial|"
    r"letter to|reply to|response to|comment on|book review|in memoriam|obituary)", re.IGNORECASE,
)


# ---------------------------------------------------------------------------
# Work records
# ---------------------------------------------------------------------------

def reduce_work(work: Dict[str, Any]) -> Dict[str, Any]:
    """Keep only the fields the pipeline uses."""
    source = (work.get("primary_location") or {}).get("source") or {}
    topic = work.get("primary_topic") or {}
    return {
        "id": work.get("id"),
        "doi": work.get("doi"),
        "title": work.get("title"),
        "type": work.get("type"),
        "publication_date": work.get("publication_date"),
        "is_retracted": work.get("is_retracted"),
        "authorships": [
            {"author": {"id": (a.get("author") or {}).get("id")}} for a in work.get("authorships") or []
        ],
        "referenced_works": work.get("referenced_works") or [],
        "primary_location": {"source": {k: source.get(k) for k in ("id", "display_name", "issn_l", "type")}},
        "field": (topic.get("field") or {}).get("display_name"),
        "field_id": short_openalex_id((topic.get("field") or {}).get("id")),
        "open_access": {"oa_status": (work.get("open_access") or {}).get("oa_status")},
        "ids": {"pmid": (work.get("ids") or {}).get("pmid")},
    }


def _fetch_works(filter_expr: str, extra: Optional[Dict[str, Any]] = None) -> Optional[List[Dict[str, Any]]]:
    params = {"filter": filter_expr, "select": WORK_FIELDS, "per-page": 200, **(extra or {})}
    payload, _, error = request_json(
        f"{OPENALEX_BASE_URL}/works", api_name="openalex", params=params,
        cache_ns="v4_works", cache_key=json.dumps(params, sort_keys=True), timeout=hf.BATCH_TIMEOUT,
        reduce=lambda d: [reduce_work(w) for w in d.get("results") or []],
    )
    if payload is None:
        logger.warning("Work query failed: %s", error)
    return payload


def fetch_works_by_doi(dois: Sequence[str]) -> Dict[str, Dict[str, Any]]:
    found: Dict[str, Dict[str, Any]] = {}
    # "|" and "," are filter syntax and cannot appear inside a value.
    usable = sorted({d for d in dois if "|" not in d and "," not in d})

    def process(chunk: Sequence[str]) -> None:
        for work in _fetch_works("doi:" + "|".join(chunk)) or []:
            doi = normalize_doi(work.get("doi"))
            if doi:
                found[doi] = work

    hf._run(5, process, list(hf._chunks(usable, 80)))
    return found


def exclusion_reason(work: Optional[Dict[str, Any]]) -> Optional[str]:
    """Inclusion criteria applied identically to retracted papers and controls."""
    if not work:
        return "not_in_openalex"
    source = work["primary_location"]["source"]
    if work.get("type") not in {"article", "review"} or source.get("type") != "journal":
        return "not_a_journal_article"
    pub_date = parse_date_safe(work.get("publication_date"))
    if not pub_date or not MIN_PUBLICATION_YEAR <= pub_date.year <= MAX_PUBLICATION_YEAR:
        return "outside_publication_years"
    if pub_date.month == 1 and pub_date.day == 1 and not work["ids"].get("pmid"):
        return "imprecise_publication_date"
    if not work["authorships"]:
        return "no_authors"
    if len(work["referenced_works"]) < MIN_REFERENCES:
        return "too_few_references"
    if NOTICE_TITLE.match(work.get("title") or "") and not (work.get("title") or "").upper().startswith("RETRACTED"):
        return "notice_or_commentary"
    return None


def label_window(pub_date: date) -> Tuple[date, date]:
    observed = pub_date + timedelta(days=OBSERVATION_LAG_DAYS)
    return observed, observed + timedelta(days=PREDICTION_HORIZON_DAYS)


def assign_label(work: Dict[str, Any], rw_index: RetractionWatchIndex) -> Tuple[Optional[int], str]:
    """1/0 under the fixed-horizon target, or None with the reason the outcome is unusable."""
    observed, horizon_end = label_window(parse_date_safe(work["publication_date"]))
    if horizon_end > LABEL_COMPLETE_THROUGH:
        return None, "insufficient_follow_up"
    doi = normalize_doi(work["doi"])
    if doi in rw_index.retracted_dois:
        retracted_on = rw_index.retraction_date(doi)
        if retracted_on is None:
            return None, "retraction_date_unknown"
        if retracted_on <= observed:
            return None, "retracted_before_observation"
        return (1, "retracted_in_horizon") if retracted_on <= horizon_end else (0, "retracted_after_horizon")
    if work.get("is_retracted"):
        return None, "retraction_date_unknown"
    return 0, "not_retracted_by_horizon"


# ---------------------------------------------------------------------------
# Cohort selection
# ---------------------------------------------------------------------------

def select_positives(rw_index: RetractionWatchIndex, target: int, external_target: int, flow: Counter):
    """Random, journal-capped sample of retracted papers split into study and external sets."""
    df = rw_index.df
    nature = (df["RetractionNature"] == "Retraction") & df["norm_doi"].notna()
    journal_item = ~df["ArticleType"].astype(str).str.contains("Conference", case=False)
    pool = df[nature & journal_item].drop_duplicates("norm_doi")
    pool = pool[[isinstance(o, date) and isinstance(r, date) for o, r in zip(pool["orig_date_parsed"], pool["ret_date_parsed"])]]
    gap = pd.Series([(r - o).days for o, r in zip(pool["orig_date_parsed"], pool["ret_date_parsed"])], index=pool.index)
    years = pd.Series([o.year for o in pool["orig_date_parsed"]], index=pool.index)
    # Slightly wider than the target window: OpenAlex dates decide the final label.
    eligible = pool[gap.between(OBSERVATION_LAG_DAYS - 90, OBSERVATION_LAG_DAYS + PREDICTION_HORIZON_DAYS + 90)
                    & years.between(MIN_PUBLICATION_YEAR, MAX_PUBLICATION_YEAR)]
    flow["retraction_watch_rows"] = len(df)
    flow["dated_journal_retractions"] = len(pool)
    flow["candidate_positives_in_window"] = len(eligible)
    flow["positives_in_exact_window"] = int((
        gap.between(OBSERVATION_LAG_DAYS + 1, OBSERVATION_LAG_DAYS + PREDICTION_HORIZON_DAYS)
        & years.between(MIN_PUBLICATION_YEAR, MAX_PUBLICATION_YEAR)).sum())

    # Order by DOI before sampling so row order in the CSV cannot change the result.
    shuffled = eligible.sort_values("norm_doi").sample(frac=1.0, random_state=SEED)
    candidates = shuffled["norm_doi"].tolist()[: int((target + external_target) * 2.0)]
    works = fetch_works_by_doi(candidates)

    chosen: List[Dict[str, Any]] = []
    per_journal: Counter = Counter()
    for doi in candidates:
        if len(chosen) >= target + external_target:
            break
        work = works.get(doi)
        reason = exclusion_reason(work)
        if reason is None:
            label, reason = assign_label(work, rw_index)
            if label == 1:
                source_id = work["primary_location"]["source"]["id"]
                if per_journal[source_id] >= MAX_POSITIVES_PER_JOURNAL:
                    reason = "journal_cap_reached"
                else:
                    per_journal[source_id] += 1
                    chosen.append(work)
                    continue
        flow[f"positive_excluded.{reason}"] += 1
    return chosen[:target], chosen[target:]


def _accept_control(work: Dict[str, Any], used: Set[str], rw_index: RetractionWatchIndex, flow: Counter) -> bool:
    doi = normalize_doi(work.get("doi"))
    if not doi or doi in used:
        return False
    reason = exclusion_reason(work)
    if reason is None:
        label, reason = assign_label(work, rw_index)
        if label == 0:
            return True
    flow[f"control_excluded.{reason}"] += 1
    return False


def _crossref_journal_sample(issn: str, year: int, size: int) -> Optional[List[str]]:
    """
    DOIs drawn at random from one journal and year, or None when Crossref did not answer.
    A failed draw is pinned too, because a later retry would change the cohort: those cases
    use same-field controls instead, and the manifest counts them.
    """
    cache_ns, cache_key = "v4_cr_sample", f"{issn}:{year}:{size}"
    if read_cache("v4_cr_sample_failed", cache_key):
        return None
    payload, _, error = request_json(
        f"{CROSSREF_BASE_URL}/works", api_name="crossref-list", max_retries=6,
        params={
            "filter": f"issn:{issn},from-pub-date:{year}-01-01,until-pub-date:{year}-12-31,type:journal-article",
            "sample": min(100, size), "select": "DOI,title",
        },
        # Crossref samples are random per call; the cache pins the draw for this build.
        cache_ns=cache_ns, cache_key=cache_key, timeout=hf.BATCH_TIMEOUT,
        reduce=lambda d: [
            i.get("DOI") for i in (d.get("message") or {}).get("items") or []
            if not NOTICE_TITLE.match((i.get("title") or [""])[0] or "")
        ],
    )
    if payload is None:
        logger.warning("Journal sample %s %s failed: %s", issn, year, error)
        write_cache("v4_cr_sample_failed", cache_key, {"error": error})
        return None
    return sorted(filter(None, (normalize_doi(d) for d in payload)))


def _field_year_sample(field_id: str, year: int, size: int) -> List[Dict[str, Any]]:
    return _fetch_works(
        f"type:article,publication_year:{year},primary_topic.field.id:{field_id},has_doi:true,"
        f"primary_location.source.type:journal,referenced_works_count:>{MIN_REFERENCES - 1}",
        {"sample": min(200, size), "seed": SEED},
    ) or []


def match_controls(positives, used: Set[str], rw_index, flow: Counter, journal_controls: int = 2, field_controls: int = 1):
    """
    Per retracted paper: controls from the same journal and year (same field preferred),
    plus controls from the same field and year in any journal. The second kind keeps the
    journal signal learnable, which pure journal matching would remove.
    """
    def journal_key(work):
        return work["primary_location"]["source"].get("issn_l"), int(work["publication_date"][:4])

    need = Counter(journal_key(w) for w in positives)
    sampled: Dict[Tuple[str, int], List[str]] = {}

    def draw(item) -> None:
        (issn, year), count = item
        if issn:
            sample = _crossref_journal_sample(issn, year, 12 * count)
            sampled[(issn, year)] = sample or []
            flow["journal_samples_unavailable"] += sample is None

    hf._run(4, draw, sorted(need.items(), key=str))
    works = fetch_works_by_doi([d for dois in sampled.values() for d in dois])
    field_need = Counter((w["field_id"], int(w["publication_date"][:4])) for w in positives if w["field_id"])
    field_pool: Dict[Tuple[str, int], List[Dict[str, Any]]] = {}

    def draw_field(item) -> None:
        (field_id, year), count = item
        field_pool[(field_id, year)] = _field_year_sample(field_id, year, 6 * count + 6)

    hf._run(5, draw_field, sorted(field_need.items(), key=str))

    controls: List[Dict[str, Any]] = []
    for set_id, positive in enumerate(positives):
        pub = parse_date_safe(positive["publication_date"])
        # Same calendar year as the case, so a matched set never straddles the temporal split.
        pool = [works[d] for d in sampled.get(journal_key(positive), [])
                if d in works and (works[d]["publication_date"] or "")[:4] == str(pub.year)]
        pool.sort(key=lambda w: (
            w["field_id"] != positive["field_id"],
            abs(((parse_date_safe(w["publication_date"]) or pub) - pub).days), w["doi"],
        ))
        picked = 0
        for work in pool:
            if picked >= journal_controls:
                break
            if _accept_control(work, used, rw_index, flow):
                used.add(normalize_doi(work["doi"]))
                controls.append({**work, "match_set": set_id, "match_type": "journal_year"})
                picked += 1
        flow["journal_controls_short"] += journal_controls - picked

        wanted = field_controls + (journal_controls - picked)
        for work in sorted(
            field_pool.get((positive["field_id"], pub.year), []),
            key=lambda w: hashlib.sha256(f"{SEED}{w['doi']}".encode()).hexdigest(),
        ):
            if wanted <= 0:
                break
            if _accept_control(work, used, rw_index, flow):
                used.add(normalize_doi(work["doi"]))
                controls.append({**work, "match_set": set_id, "match_type": "field_year"})
                wanted -= 1
    return controls


def external_controls(positives, used: Set[str], rw_index, flow: Counter, ratio: int = 3):
    """Unmatched controls: random journal articles from the same publication years."""
    controls = []
    for year, count in sorted(Counter(int(w["publication_date"][:4]) for w in positives).items()):
        pool = _fetch_works(
            f"type:article,publication_year:{year},has_doi:true,primary_location.source.type:journal,"
            f"referenced_works_count:>{MIN_REFERENCES - 1}",
            {"sample": min(200, count * ratio * 2 + 10), "seed": SEED + 1},
        ) or []
        needed = count * ratio
        for work in pool:
            if needed and _accept_control(work, used, rw_index, flow):
                used.add(normalize_doi(work["doi"]))
                controls.append({**work, "match_set": None, "match_type": "random_year"})
                needed -= 1
    return controls


# ---------------------------------------------------------------------------
# Features
# ---------------------------------------------------------------------------

def compute_features(works: Sequence[Dict[str, Any]], rw_index: RetractionWatchIndex) -> pd.DataFrame:
    """All 14 features for every work, at each work's own observation date."""
    papers = [hf.paper_ref_from_openalex(w, label_window(parse_date_safe(w["publication_date"]))[0]) for w in works]
    steps: Dict[str, Any] = {}

    def timed(name, fn):
        started = time.time()
        steps[name] = fn()
        logger.info("%-16s %5d / %d papers  %.0fs", name, len(steps[name]), len(papers), time.time() - started)
        return steps[name]

    authors = timed("authors", lambda: hf.fetch_author_yearly_counts(a for p in papers for a in p.team))
    output = hf.author_output_features(papers, authors)
    citations = timed("citations", lambda: hf.citation_features(papers))
    retractions = timed("retractions", lambda: hf.author_retraction_features(papers, rw_index))
    self_cites = timed("self_citations", lambda: hf.self_citation_features(papers))
    journals = timed("journals", lambda: hf.journal_retraction_features(papers, rw_index))
    crossref = timed("crossref_dates", lambda: hf.fetch_crossref_editorial([p.doi for p in papers]))
    editorial = hf.editorial_features(papers, crossref)
    network = timed("collaboration", lambda: hf.collaboration_features(papers, authors))

    rows = []
    for paper, work in zip(papers, works):
        doi = paper.doi
        values = {
            "author_count": paper.author_count,
            **output.get(doi, {}),
            "prior_author_retractions": retractions.get(doi),
            **{k: citations.get(doi, {}).get(k) for k in (
                "cited_by_count", "recent_citations_12m", "prior_citations_12m", "citation_activity_delta")},
            "self_citation_ratio": self_cites.get(doi, {}).get("self_citation_ratio"),
            "coauthor_degree_centrality": network.get(doi, {}).get("coauthor_degree_centrality"),
            "coauthor_clustering_coeff": network.get(doi, {}).get("coauthor_clustering_coeff"),
            "journal_retraction_rate": journals.get(doi, {}).get("journal_retraction_rate"),
            "review_turnaround_days": editorial[doi]["review_turnaround_days"],
            "is_open_access": hf.open_access_flag(paper.oa_status),
        }
        retracted_on = rw_index.retraction_date(doi)
        rows.append({
            "doi": doi, "openalex_id": paper.work_id, "title": work["title"], "journal": paper.journal,
            "source_id": paper.source_id, "field": work["field"], "publication_date": paper.pub_date.isoformat(),
            "publication_year": paper.pub_date.year, "observation_date": paper.obs_date.isoformat(),
            "horizon_end": label_window(paper.pub_date)[1].isoformat(),
            "retraction_date": retracted_on.isoformat() if retracted_on else None,
            "retraction_reason": (rw_index.retracted_dois.get(doi) or {}).get("reason"),
            "match_set": work.get("match_set"), "match_type": work.get("match_type"),
            "author_ids": "|".join(paper.author_ids), "editorial_source": editorial[doi]["source"]
            if editorial[doi]["review_turnaround_days"] is not None else None,
            **{c: values.get(c) for c in FEATURE_COLUMNS},
            "is_retracted": work["label"],
        })
    return pd.DataFrame(rows)


def missingness_by_class(df: pd.DataFrame) -> Dict[str, Dict[str, float]]:
    return {
        c: {
            "missing_pct": round(100 * float(df[c].isna().mean()), 1),
            "retracted_pct": round(100 * float(df.loc[df.is_retracted == 1, c].isna().mean()), 1),
            "control_pct": round(100 * float(df.loc[df.is_retracted == 0, c].isna().mean()), 1),
        }
        for c in FEATURE_COLUMNS
    }


def _summary(df: pd.DataFrame) -> Dict[str, Any]:
    return {
        "papers": len(df), "retracted": int(df.is_retracted.sum()), "controls": int((df.is_retracted == 0).sum()),
        "journals": int(df.source_id.nunique()), "fields": int(df.field.nunique()),
        "publication_years": [int(df.publication_year.min()), int(df.publication_year.max())],
        "by_year": {str(y): {"retracted": int(g.is_retracted.sum()), "controls": int((g.is_retracted == 0).sum())}
                    for y, g in df.groupby("publication_year")},
        "match_types": {str(k): int(v) for k, v in df.match_type.value_counts().items()},
        "missingness": missingness_by_class(df),
    }


def population_estimate(flow: Counter) -> Optional[Dict[str, Any]]:
    """
    Rough base rate of the outcome among comparable journal articles: retractions in the
    target window divided by all OpenAlex articles from the same years.
    """
    payload, _, _ = request_json(
        f"{OPENALEX_BASE_URL}/works", api_name="openalex",
        params={"filter": f"type:article,publication_year:{MIN_PUBLICATION_YEAR}-{MAX_PUBLICATION_YEAR},has_doi:true,"
                          f"primary_location.source.type:journal,referenced_works_count:>{MIN_REFERENCES - 1}",
                "select": "id", "per-page": 1},
        cache_ns="v4_population", cache_key=f"{MIN_PUBLICATION_YEAR}-{MAX_PUBLICATION_YEAR}", reduce=lambda d: d["meta"]["count"],
    )
    if not payload:
        return None
    cases = flow["positives_in_exact_window"]
    return {"retracted_in_window": cases, "comparable_articles": payload, "rate": round(cases / payload, 7)}


def build(target: int, external_target: int) -> bool:
    """Run every stage. Returns False when the OpenAlex budget ran out before completion."""
    started = datetime.now(timezone.utc)
    rw_index = get_retraction_watch_index()
    if not rw_index.loaded:
        raise FileNotFoundError(f"Retraction Watch CSV not found at {RETRACTION_WATCH_RAW_PATH}")
    os.makedirs(RAW_DATA_DIR, exist_ok=True)
    os.makedirs(PROCESSED_DATA_DIR, exist_ok=True)

    flow: Counter = Counter()
    positives, ext_positives = select_positives(rw_index, target, external_target, flow)
    used = {normalize_doi(w["doi"]) for w in positives + ext_positives}
    controls = match_controls(positives, used, rw_index, flow)
    ext_controls = external_controls(ext_positives, used, rw_index, flow)
    logger.info("Cohort: %d positives, %d controls; external %d / %d",
                len(positives), len(controls), len(ext_positives), len(ext_controls))
    if openalex_list_blocked_seconds() > 0:
        return False

    study = [{**w, "match_set": i, "match_type": "case", "label": 1} for i, w in enumerate(positives)]
    study += [{**w, "label": 0} for w in controls]
    external = [{**w, "match_set": None, "match_type": "case", "label": 1} for w in ext_positives]
    external += [{**w, "label": 0} for w in ext_controls]

    combined = compute_features(study + external, rw_index)
    if openalex_list_blocked_seconds() > 0:
        return False
    study_df, external_df = combined.iloc[: len(study)], combined.iloc[len(study):]
    if combined.doi.duplicated().any():
        raise RuntimeError("Duplicate DOIs across the study and external sets")

    with open(CORPUS_RAW_PATH, "w", encoding="utf-8") as handle:
        json.dump({"retrieved_at": started.isoformat(), "study": study, "external": external}, handle)
    study_df.to_csv(PROCESSED_FEATURES_PATH, index=False)
    external_df.to_csv(EXTERNAL_FEATURES_PATH, index=False)

    with open(RETRACTION_WATCH_RAW_PATH, "rb") as handle:
        checksum = hashlib.sha256(handle.read()).hexdigest()
    manifest = {
        "schema_version": SCHEMA_VERSION,
        "built_at": datetime.now(timezone.utc).isoformat(),
        "seed": SEED,
        "target_definition": {
            "observation_lag_days": OBSERVATION_LAG_DAYS, "horizon_days": PREDICTION_HORIZON_DAYS,
            "label_complete_through": LABEL_COMPLETE_THROUGH.isoformat(),
            "statement": "Given what was known 24 months after publication, will the paper be retracted within the next 36 months?",
        },
        "retraction_watch": {
            "sha256": checksum, "rows": rw_index.total_rows,
            "latest_retraction": rw_index.latest_retraction_date.isoformat(),
        },
        "sources": ["Retraction Watch", "OpenAlex", "Crossref", "PubMed"],
        "criteria": {"min_references": MIN_REFERENCES, "max_positives_per_journal": MAX_POSITIVES_PER_JOURNAL},
        "selection_flow": dict(sorted(flow.items())),
        "population_estimate": population_estimate(flow),
        "study": _summary(study_df), "external": _summary(external_df),
    }
    with open(DATASET_MANIFEST_PATH, "w", encoding="utf-8") as handle:
        json.dump(manifest, handle, indent=2)
    logger.info("Saved %d study and %d external papers", len(study_df), len(external_df))
    return True


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--positives", type=int, default=500)
    parser.add_argument("--external-positives", type=int, default=120)
    parser.add_argument("--wait-for-budget", action="store_true")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    while not build(args.positives, args.external_positives):
        wait = openalex_list_blocked_seconds() + 30
        if not args.wait_for_budget:
            raise SystemExit(f"OpenAlex daily budget exhausted. Progress is cached; rerun in {wait / 60:.0f} minutes.")
        logger.info("OpenAlex budget exhausted; resuming in %.0f minutes", wait / 60)
        time.sleep(wait)


if __name__ == "__main__":
    main()
