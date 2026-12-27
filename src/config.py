"""
Central configuration and versioned feature schema.
"""

import os
from datetime import date

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(ROOT_DIR, "data")
CACHE_DIR = os.path.join(DATA_DIR, "cache")
UPLOADS_DIR = os.path.join(ROOT_DIR, "uploads")
MODELS_DIR = os.path.join(ROOT_DIR, "models")
FIGURES_DIR = os.path.join(ROOT_DIR, "reports", "figures")
NOTEBOOKS_DIR = os.path.join(ROOT_DIR, "notebooks")

RAW_DATA_DIR = os.path.join(DATA_DIR, "raw")
PROCESSED_DATA_DIR = os.path.join(DATA_DIR, "processed")
RETRACTION_WATCH_RAW_PATH = os.environ.get(
    "RETRACTGUARD_RETRACTION_WATCH_CSV", os.path.join(DATA_DIR, "retractions.csv")
)
CORPUS_RAW_PATH = os.path.join(RAW_DATA_DIR, "corpus_v4.json")
PROCESSED_FEATURES_PATH = os.path.join(PROCESSED_DATA_DIR, "features_v4.csv")
EXTERNAL_FEATURES_PATH = os.path.join(PROCESSED_DATA_DIR, "external_v4.csv")

MODEL_ARTIFACT_PATH = os.path.join(MODELS_DIR, "best_retraction_model.joblib")
METRICS_JSON_PATH = os.path.join(MODELS_DIR, "model_metrics.json")
DATASET_MANIFEST_PATH = os.path.join(MODELS_DIR, "dataset_manifest.json")

# Versioned Feature Schema & Model Metadata
SCHEMA_VERSION = "4.0.0"
APP_VERSION = "4.0.0"

# Document Upload Limits (Configurable via environment variable)
MAX_UPLOAD_MB = int(os.environ.get("RETRACTGUARD_MAX_UPLOAD_MB", "20"))
MAX_UPLOAD_BYTES = MAX_UPLOAD_MB * 1024 * 1024
ALLOWED_UPLOAD_EXTENSIONS = {".pdf"}

# External API Configuration
OPENALEX_BASE_URL = "https://api.openalex.org"
CROSSREF_BASE_URL = "https://api.crossref.org"
API_TIMEOUT_SECONDS = float(os.environ.get("RETRACTGUARD_API_TIMEOUT", "10"))
API_MAX_RETRIES = int(os.environ.get("RETRACTGUARD_API_RETRIES", "3"))
CONTACT_EMAIL = os.environ.get("RETRACTGUARD_CONTACT_EMAIL", "").strip()
API_HEADERS = {
    "User-Agent": f"RetractGuard/{APP_VERSION}" + (f" (mailto:{CONTACT_EMAIL})" if CONTACT_EMAIL else "")
}

# ---------------------------------------------------------------------------
# Prediction target
# ---------------------------------------------------------------------------
# Features are measured at a fixed observation date, OBSERVATION_LAG_DAYS after
# publication. The label is 1 when the paper is retracted within PREDICTION_HORIZON_DAYS
# after that date, and 0 when it is verified as not retracted by then.
OBSERVATION_LAG_DAYS = 730
PREDICTION_HORIZON_DAYS = 1095
# Retraction Watch monthly counts fall away sharply after this date in the local
# snapshot, so labels are only trusted up to here.
LABEL_COMPLETE_THROUGH = date(2023, 12, 31)
MIN_PUBLICATION_YEAR = 2012
MAX_PUBLICATION_YEAR = 2018

# Author-level queries use the first nine authors plus the last (senior) author.
MAX_TEAM_AUTHORS = 10
COLLABORATION_WINDOW_DAYS = 1095
# Profiles above this yearly output are almost always several people merged into one.
MAX_PLAUSIBLE_WORKS_PER_YEAR = 150

# Observation Windows for Citation Activity (Equal 12-month windows)
OBSERVATION_WINDOW_DAYS = 365
MAX_CITING_RECORDS_PAGES = 10  # 10 pages * 200 per-page = 2,000 records cap per query

# Fallback category boundaries on the 0-100 score. Training replaces these with
# boundaries derived from out-of-fold predictions and stores them in the model bundle.
DEFAULT_RISK_THRESHOLDS = {"moderate_min": 30.0, "high_min": 60.0}

# Ordered feature schema. Changing names, order or definitions requires a new SCHEMA_VERSION.
FEATURE_COLUMNS = [
    "author_count",
    "max_author_works",
    "mean_author_works",
    "prior_author_retractions",
    "cited_by_count",
    "recent_citations_12m",
    "prior_citations_12m",
    "citation_activity_delta",
    "self_citation_ratio",
    "coauthor_degree_centrality",
    "coauthor_clustering_coeff",
    "journal_retraction_rate",
    "review_turnaround_days",
    "is_open_access"
]

A, C, J = "Author Signals", "Citation Network", "Journal & Publication Metadata"


def _feature(label, group, unit, kind, source, calculation, plain, measured_at, historical, leakage):
    return {
        "label": label, "group": group, "unit": unit, "kind": kind, "source_name": source,
        "calculation": calculation, "plain_language": plain, "measured_at": measured_at,
        "historical_availability": historical, "leakage_risk": leakage,
        "missing_handling": "Left missing, then filled with the training-fold median. Reported as unavailable.",
    }


# Single source of truth for feature documentation: used by the API, the UI, the PDF
# report, and the audit table in METHODOLOGY.md.
FEATURE_METADATA = {
    "author_count": _feature(
        "Number of authors", A, "authors", "retrieved", "OpenAlex",
        "Count of listed authors.", "How many people are listed as authors.",
        "Publication", "Fixed at publication.", "Low"),
    "max_author_works": _feature(
        "Most published author", A, "works", "calculated", "OpenAlex",
        "Largest number of works by one team member in calendar years before the publication year.",
        "How many papers the most experienced author had already published.",
        "Year before publication", "Rebuilt from yearly counts in today's author profiles.",
        "Low. Profiles can be merged or split later."),
    "mean_author_works": _feature(
        "Average prior publications", A, "works", "calculated", "OpenAlex",
        "Mean number of works per team member in calendar years before the publication year.",
        "How many papers the authors had published on average.",
        "Year before publication", "Rebuilt from yearly counts in today's author profiles.",
        "Low. Profiles can be merged or split later."),
    "prior_author_retractions": _feature(
        "Earlier retractions by the authors", A, "retractions", "calculated", "OpenAlex + Retraction Watch",
        "Other papers by the team whose Retraction Watch retraction date is before the observation date.",
        "How many other papers by these authors had already been retracted.",
        "Observation date", "Retraction dates are recorded, so it can be rebuilt exactly.",
        "Low. The paper itself is excluded."),
    "cited_by_count": _feature(
        "Citations received", C, "citations", "calculated", "OpenAlex",
        "Citing works published on or before the observation date.",
        "How often the paper had been cited by the observation date.",
        "Observation date", "Rebuilt by counting dated citing works, not from today's total.",
        "Low. Schema v3 used today's total, which included post-retraction citations."),
    "recent_citations_12m": _feature(
        "Citations, latest 12 months", C, "citations", "calculated", "OpenAlex",
        "Citing works published in the 365 days ending on the observation date.",
        "Citations received in the most recent year.",
        "Observation date", "Rebuilt from dated citing works.", "Low"),
    "prior_citations_12m": _feature(
        "Citations, previous 12 months", C, "citations", "calculated", "OpenAlex",
        "Citing works published in the 365 days before the latest window.",
        "Citations received in the year before that.",
        "Observation date", "Rebuilt from dated citing works.", "Low"),
    "citation_activity_delta": _feature(
        "Change in yearly citations", C, "citations", "calculated", "OpenAlex",
        "Latest 12-month count minus the previous 12-month count.",
        "Whether citations were speeding up or slowing down.",
        "Observation date", "Derived from the two windows.", "Low"),
    "self_citation_ratio": _feature(
        "Self-citation share", C, "share", "calculated", "OpenAlex",
        "Share of the paper's references that were written by a team member.",
        "How much of the reference list is the authors' own work.",
        "Publication", "The reference list is fixed at publication.", "Low"),
    "coauthor_degree_centrality": _feature(
        "Team connectedness", C, "0 to 1", "calculated", "OpenAlex",
        "Mean degree centrality of the team in the co-authorship graph of their papers from the previous three years.",
        "How connected the authors were to each other and to shared collaborators.",
        "Publication", "Rebuilt from dated earlier papers.", "Low"),
    "coauthor_clustering_coeff": _feature(
        "Team clustering", C, "0 to 1", "calculated", "OpenAlex",
        "Mean clustering coefficient of the team in the same co-authorship graph.",
        "How tightly the authors' earlier collaborations overlap.",
        "Publication", "Rebuilt from dated earlier papers.", "Low"),
    "journal_retraction_rate": _feature(
        "Journal's earlier retraction rate", J, "share", "calculated", "Retraction Watch + OpenAlex",
        "Journal retractions dated before the observation date, divided by its works in earlier calendar years.",
        "How often this journal's papers had been retracted before.",
        "Observation date", "Retraction dates and yearly volumes are recorded.",
        "Low. Journal matching weakens this signal in the study data."),
    "review_turnaround_days": _feature(
        "Review time", J, "days", "retrieved", "Crossref / PubMed",
        "Days between the deposited received and accepted dates.",
        "How long the journal took from submission to acceptance.",
        "Publication", "Genuine editorial dates only. Many publishers do not share them.", "Low"),
    "is_open_access": _feature(
        "Open access at publication", J, "yes or no", "retrieved", "OpenAlex",
        "Yes for gold, diamond or hybrid status. Bronze and green count as no.",
        "Whether the paper was published under an open licence.",
        "Publication (approximate)", "Only today's status exists. Open-licence categories are normally set at publication.",
        "Moderate. Publishers often open retracted papers, which appear as bronze and are therefore not counted."),
}
