"""
RetractGuard Central Configuration & Versioned Feature Schema
"""

import os

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(ROOT_DIR, "data")
CACHE_DIR = os.path.join(DATA_DIR, "cache")
UPLOADS_DIR = os.path.join(ROOT_DIR, "uploads")
MODELS_DIR = os.path.join(ROOT_DIR, "models")
FIGURES_DIR = os.path.join(ROOT_DIR, "reports", "figures")
NOTEBOOKS_DIR = os.path.join(ROOT_DIR, "notebooks")

RETRACTION_WATCH_RAW_PATH = os.path.join(DATA_DIR, "retractions.csv")
CORPUS_RAW_PATH = os.path.join(DATA_DIR, "retraction_watch_corpus.csv")
PROCESSED_FEATURES_PATH = os.path.join(DATA_DIR, "processed_features.csv")

MODEL_ARTIFACT_PATH = os.path.join(MODELS_DIR, "best_retraction_model.joblib")
METRICS_JSON_PATH = os.path.join(MODELS_DIR, "model_metrics.json")

# Versioned Feature Schema & Model Metadata
SCHEMA_VERSION = "3.0.0"
APP_VERSION = "3.0.0"

# Document Upload Limits (Configurable via environment variable)
MAX_UPLOAD_MB = int(os.environ.get("RETRACTGUARD_MAX_UPLOAD_MB", "20"))
MAX_UPLOAD_BYTES = MAX_UPLOAD_MB * 1024 * 1024
ALLOWED_UPLOAD_EXTENSIONS = {".pdf"}

# External API Configuration
OPENALEX_BASE_URL = "https://api.openalex.org"
CROSSREF_BASE_URL = "https://api.crossref.org"
API_TIMEOUT_SECONDS = float(os.environ.get("RETRACTGUARD_API_TIMEOUT", "10"))
API_MAX_RETRIES = int(os.environ.get("RETRACTGUARD_API_RETRIES", "3"))
CONTACT_EMAIL = os.environ.get("RETRACTGUARD_CONTACT_EMAIL", "retractguard@academic-integrity.org")
API_HEADERS = {
    "User-Agent": f"RetractGuard/{APP_VERSION} (mailto:{CONTACT_EMAIL}; Academic Research Integrity Analytics)"
}

# Observation Windows for Citation Activity (Equal 12-month windows)
OBSERVATION_WINDOW_DAYS = 365
MAX_CITING_RECORDS_PAGES = 10  # 10 pages * 200 per-page = 2,000 records cap per query

# Initial Configurable Risk Operating Thresholds (0-100 scale)
# Validated & documented against validation-set calibration and precision-recall trade-offs
DEFAULT_RISK_THRESHOLDS = {
    "low_max": 29.9,       # 0 - 29.9: Low Risk
    "moderate_max": 59.9,  # 30.0 - 59.9: Moderate Risk
    "high_min": 60.0       # 60.0 - 100.0: High Risk
}

# Strict Ordered Feature Schema (v3.0.0)
# Notice: age-normalized citation_velocity is completely removed and replaced with
# observation-based 12-month window citation activity measurements.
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

FEATURE_METADATA = {
    "author_count": {
        "label": "Author Count",
        "group": "Author Signals",
        "unit": "authors",
        "calculation": "Count of listed authors in publication authorship metadata.",
        "source_name": "OpenAlex / Document Metadata"
    },
    "max_author_works": {
        "label": "Max Prior Author Publications",
        "group": "Author Signals",
        "unit": "works",
        "calculation": "Maximum historical publication count across resolved authors strictly before target publication date.",
        "source_name": "OpenAlex Authors/Works API"
    },
    "mean_author_works": {
        "label": "Mean Prior Author Publications",
        "group": "Author Signals",
        "unit": "works",
        "calculation": "Average historical publication count across resolved authors strictly before target publication date.",
        "source_name": "OpenAlex Authors/Works API"
    },
    "prior_author_retractions": {
        "label": "Verified Prior Author Retractions",
        "group": "Author Signals",
        "unit": "retractions",
        "calculation": "Count of prior works by resolved author IDs whose DOIs match Retraction Watch records retracted before target publication date.",
        "source_name": "OpenAlex + Retraction Watch DOI Index"
    },
    "cited_by_count": {
        "label": "Cumulative Total Citations",
        "group": "Citation Network",
        "unit": "citations",
        "calculation": "Cumulative citation count reported for the work in OpenAlex.",
        "source_name": "OpenAlex Works API"
    },
    "recent_citations_12m": {
        "label": "Observed Citations (Latest 12 Months)",
        "group": "Citation Network",
        "unit": "citing works",
        "calculation": "Deduplicated count of actual citing works published in the latest 365-day observation window ending on the documented retrieval/reference date.",
        "source_name": "OpenAlex Citing Works API"
    },
    "prior_citations_12m": {
        "label": "Observed Citations (Preceding 12 Months)",
        "group": "Citation Network",
        "unit": "citing works",
        "calculation": "Deduplicated count of actual citing works published in the preceding 365-day observation window immediately before the latest 12-month window.",
        "source_name": "OpenAlex Citing Works API"
    },
    "citation_activity_delta": {
        "label": "12-Month Citation Activity Change",
        "group": "Citation Network",
        "unit": "citing works",
        "calculation": "Difference between latest 12-month and preceding 12-month observed citing-work counts (recent_citations_12m - prior_citations_12m).",
        "source_name": "OpenAlex Citing Works API"
    },
    "self_citation_ratio": {
        "label": "Self-Citation Ratio",
        "group": "Citation Network",
        "unit": "ratio",
        "calculation": "Proportion of fetched referenced works sharing at least one resolved OpenAlex Author ID with the target paper.",
        "source_name": "OpenAlex Referenced Works API"
    },
    "coauthor_degree_centrality": {
        "label": "Co-Author Network Centrality",
        "group": "Citation Network",
        "unit": "score",
        "calculation": "Mean normalized degree centrality in the historical co-authorship graph built strictly from prior publications before target publication date.",
        "source_name": "OpenAlex Historical Authorship Graph"
    },
    "coauthor_clustering_coeff": {
        "label": "Co-Author Clustering Coefficient",
        "group": "Citation Network",
        "unit": "score",
        "calculation": "Average clustering coefficient across target authors in the historical prior co-authorship graph.",
        "source_name": "OpenAlex Historical Authorship Graph"
    },
    "journal_retraction_rate": {
        "label": "Historical Journal Retraction Frequency",
        "group": "Journal & Publication Metadata",
        "unit": "rate",
        "calculation": "Historical retractions in the journal before target publication date divided by prior works indexed for that journal in OpenAlex.",
        "source_name": "Retraction Watch + OpenAlex Sources"
    },
    "review_turnaround_days": {
        "label": "Verified Peer-Review Turnaround",
        "group": "Journal & Publication Metadata",
        "unit": "days",
        "calculation": "Days elapsed between Crossref submission/received date and acceptance date when both genuine editorial timestamps are present.",
        "source_name": "Crossref REST API"
    },
    "is_open_access": {
        "label": "Open Access Status",
        "group": "Journal & Publication Metadata",
        "unit": "indicator",
        "calculation": "Binary open-access availability indicator from OpenAlex open_access.is_oa.",
        "source_name": "OpenAlex Works API"
    }
}
