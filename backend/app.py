"""
RetractGuard REST API.

Every error response has the same shape: ``{"error": message, "code": code, "request_id": id}``.
Exception details go to the log, never to the client.
"""

import io
import json
import logging
import os
import sys
import threading
import time
from collections import deque
from functools import wraps
from typing import Any, Deque, Dict, Optional

from flask import Flask, g, jsonify, request, send_file, send_from_directory
from flask_cors import CORS
from werkzeug.exceptions import HTTPException
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.utils import secure_filename

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from backend.observability import STATS, configure_logging, install  # noqa: E402
from backend.signing import is_authentic, sign  # noqa: E402
from src.config import (  # noqa: E402
    APP_VERSION, FIGURES_DIR, MAX_UPLOAD_BYTES, MAX_UPLOAD_MB, METRICS_JSON_PATH, SCHEMA_VERSION, UPLOADS_DIR,
)
from src.data_pipeline import (  # noqa: E402
    UpstreamUnavailableError, build_publication_metadata, fetch_publication_records, get_retraction_watch_index,
    normalize_doi,
)
from src.document_processor import (  # noqa: E402
    DocumentProcessingError, cleanup_temp_file, extract_and_verify_pdf, remove_stale_uploads, sanitize_and_save_upload,
)
from src.inference import ModelUnavailableError, RetractionPredictor  # noqa: E402
from src.report_generator import generate_analysis_pdf_report  # noqa: E402

configure_logging(os.environ.get("LOG_LEVEL", "INFO"), os.environ.get("LOG_FORMAT", "json") == "json")
logger = logging.getLogger("retractguard.backend")

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD_BYTES + 256 * 1024  # room for multipart boundaries
if os.environ.get("RETRACTGUARD_TRUST_PROXY") == "1":
    # Only behind a proxy that sets X-Forwarded-For; otherwise clients could spoof their address.
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1)
CORS(app, resources={r"/api/*": {"origins": [
    o.strip() for o in os.environ.get("RETRACTGUARD_ALLOWED_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(",") if o.strip()
]}}, expose_headers=["X-Request-ID"])
install(app)

os.makedirs(UPLOADS_DIR, exist_ok=True)
remove_stale_uploads()
predictor = RetractionPredictor()
if not predictor.is_ready:
    STATS.count("model_load_failure")


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------

def fail(message: str, code: str, status: int, **extra: Any):
    return jsonify({"error": message, "code": code, "request_id": g.get("request_id"), **extra}), status


@app.errorhandler(DocumentProcessingError)
def _document_error(exc: DocumentProcessingError):
    return fail(exc.message, exc.code, exc.status_code)


@app.errorhandler(ModelUnavailableError)
def _model_error(_exc: ModelUnavailableError):
    STATS.count("model_unavailable")
    logger.error("Prediction requested while the model is unavailable: %s", predictor.load_error)
    return fail("The prediction model is not available on this server.", "model_unavailable", 503)


@app.errorhandler(UpstreamUnavailableError)
def _upstream_error(exc: UpstreamUnavailableError):
    STATS.count("upstream_unavailable")
    return fail(str(exc), "upstream_unavailable", 503)


@app.errorhandler(LookupError)
def _not_found(exc: LookupError):
    if type(exc) is not LookupError:  # KeyError and IndexError are bugs, not missing papers
        return _unexpected(exc)
    return fail(str(exc), "doi_not_found", 404)


@app.errorhandler(HTTPException)
def _http_error(exc: HTTPException):
    if exc.code == 413:
        return fail(f"The file is larger than the {MAX_UPLOAD_MB} MB limit.", "file_too_large", 413)
    return fail(exc.description or exc.name, exc.name.lower().replace(" ", "_"), exc.code or 500)


@app.errorhandler(Exception)
def _unexpected(exc: Exception):
    STATS.count("unhandled_error")
    logger.error("Unhandled error in %s", request.endpoint, exc_info=exc, extra={"fields": {"request_id": g.get("request_id")}})
    return fail("Something went wrong on the server. Quote the request ID if you report this.", "internal_error", 500)


# ---------------------------------------------------------------------------
# Rate limiting and input helpers
# ---------------------------------------------------------------------------

_RATE_LOCK = threading.Lock()
_RATE_BUCKETS: Dict[str, Deque[float]] = {}


def rate_limit(max_requests: int, window_seconds: int = 60):
    """Per-client sliding window, held in memory for this worker."""
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            now = time.monotonic()
            key = f"{request.remote_addr}:{request.endpoint}"
            with _RATE_LOCK:
                if len(_RATE_BUCKETS) > 5000:
                    for stale in [k for k, q in _RATE_BUCKETS.items() if not q or now - q[-1] > window_seconds]:
                        del _RATE_BUCKETS[stale]
                bucket = _RATE_BUCKETS.setdefault(key, deque())
                while bucket and now - bucket[0] > window_seconds:
                    bucket.popleft()
                if len(bucket) >= max_requests:
                    wait = int(window_seconds - (now - bucket[0])) + 1
                    response, status = fail("Too many requests. Please wait a moment and try again.", "rate_limited", 429,
                                            retry_after_seconds=wait)
                    response.headers["Retry-After"] = str(wait)
                    return response, status
                bucket.append(now)
            return fn(*args, **kwargs)
        return wrapper
    return decorator


def json_body() -> Optional[Dict[str, Any]]:
    data = request.get_json(force=True, silent=True)
    return data if isinstance(data, dict) else None


def clean_confirmed_metadata(raw: Any) -> Dict[str, Any]:
    """Keep only expected fields, with sane types and lengths."""
    raw = raw if isinstance(raw, dict) else {}
    out: Dict[str, Any] = {
        k: str(raw[k]).strip()[:500] for k in ("doi", "title", "journal", "publisher", "publication_date") if raw.get(k)
    }
    authors = raw.get("authors") or []
    authors = authors.split(",") if isinstance(authors, str) else authors
    if isinstance(authors, list):
        out["authors"] = [str(a).strip()[:200] for a in authors if str(a).strip()][:200]
    try:
        year = int(raw.get("publication_year") or 0)
        if 1600 <= year <= 2100:
            out["publication_year"] = year
    except (TypeError, ValueError):
        pass
    return out


def respond_with_analysis(result: Dict[str, Any]):
    STATS.count("prediction" if result["prediction"]["risk_score"] is not None else "score_withheld")
    return jsonify(sign(result)), 200


INVALID_DOI = ("That is not a valid DOI. A DOI looks like 10.1038/s41586-021-03819-2.", "invalid_doi", 400)
INVALID_JSON = ("The request body must be a JSON object.", "invalid_json", 400)


# ---------------------------------------------------------------------------
# Health and monitoring
# ---------------------------------------------------------------------------

@app.get("/api/health")
def health_check():
    info = predictor.get_model_info()
    info.pop("error", None)  # contains server paths
    index = get_retraction_watch_index()
    ready = bool(info.get("model_loaded"))
    return jsonify({
        "status": "healthy" if ready and index.loaded else "degraded",
        "service": "RetractGuard API",
        "version": APP_VERSION,
        "schema_version": SCHEMA_VERSION,
        "metrics_available": os.path.exists(METRICS_JSON_PATH),
        "retraction_watch": {
            "loaded": index.loaded,
            "latest_retraction": index.latest_retraction_date.isoformat() if index.latest_retraction_date else None,
        },
        "max_upload_mb": MAX_UPLOAD_MB,
        **info,
    }), 200


@app.get("/api/monitoring")
def monitoring():
    return jsonify(STATS.snapshot()), 200


# ---------------------------------------------------------------------------
# Papers and predictions
# ---------------------------------------------------------------------------

@app.get("/api/paper/<path:doi>")
@rate_limit(90)
def get_paper_metadata(doi: str):
    norm_doi = normalize_doi(doi)
    if not norm_doi:
        return fail(*INVALID_DOI)
    oa_work, cr_work, _ = fetch_publication_records(norm_doi)
    return jsonify(build_publication_metadata(norm_doi, oa_work, cr_work, get_retraction_watch_index())), 200


@app.post("/api/predict")
@rate_limit(40)
def predict():
    data = json_body()
    if data is None:
        return fail(*INVALID_JSON)
    if not str(data.get("doi") or "").strip():
        return fail("Enter a DOI to analyse.", "missing_doi", 400)
    doi = normalize_doi(data["doi"])
    if not doi:
        return fail(*INVALID_DOI)
    return respond_with_analysis(predictor.predict_by_doi(doi))


def _process_upload() -> Dict[str, Any]:
    if "file" not in request.files:
        raise DocumentProcessingError("No file was uploaded.", code="missing_file", status_code=400)
    temp_path = None
    try:
        temp_path, safe_name, size_bytes = sanitize_and_save_upload(request.files["file"])
        return extract_and_verify_pdf(temp_path, safe_name, size_bytes)
    finally:
        cleanup_temp_file(temp_path)


def _extraction_summary(extraction: Any) -> Dict[str, Any]:
    extraction = extraction if isinstance(extraction, dict) else {}
    extracted = extraction.get("extracted") if isinstance(extraction.get("extracted"), dict) else extraction
    info = extraction.get("file_info") if isinstance(extraction.get("file_info"), dict) else {}
    return {
        "file_info": {k: info.get(k) for k in ("filename", "size_mb", "page_count")},
        "match_status": str(extraction.get("match_status") or "")[:40],
        "references_count": extracted.get("references_count"),
        "ocr_used": bool(extracted.get("ocr_used")),
    }


@app.post("/api/upload")
@rate_limit(30)
def upload_pdf():
    return jsonify(_process_upload()), 200


@app.post("/api/analyze-document")
@rate_limit(30)
def analyze_document():
    if (request.content_type or "").lower().startswith("multipart/form-data"):
        extraction = _process_upload()
        override = (request.form.get("doi") or "").strip()
        if override and not normalize_doi(override):
            return fail(*INVALID_DOI)
        if not override and extraction["match_status"] in ("ambiguous_matches", "doi_title_mismatch"):
            return fail("Confirm which publication this PDF is before running the analysis.", "confirmation_required", 409, extraction=extraction)
        metadata = clean_confirmed_metadata(extraction.get("verified_metadata") or extraction.get("extracted"))
        doi = override or metadata.get("doi")
        if not doi and extraction["match_status"] == "lookup_failed":
            raise UpstreamUnavailableError("The scholarly metadata services could not be reached. Please try again in a few minutes.")
    else:
        data = json_body()
        if data is None:
            return fail(*INVALID_JSON)
        doi = str(data.get("doi") or "").strip() or None
        if doi and not normalize_doi(doi):
            return fail(*INVALID_DOI)
        extraction, metadata = data.get("document_extraction"), clean_confirmed_metadata(data.get("confirmed_metadata"))
        if not doi and not any(metadata.get(k) for k in ("doi", "title")):
            return fail("Provide a DOI or at least a title for this document.", "missing_metadata", 400)
    result = predictor.predict_from_document(doi=doi, confirmed_metadata=metadata)
    if extraction:
        result["document_extraction"] = _extraction_summary(extraction)
    return respond_with_analysis(result)


@app.post("/api/report")
@rate_limit(30)
def export_pdf_report():
    data = json_body()
    if data is None:
        return fail(*INVALID_JSON)
    analysis = data.get("analysis")
    if analysis is None and data.get("doi"):
        doi = normalize_doi(data["doi"])
        if not doi:
            return fail(*INVALID_DOI)
        analysis = predictor.predict_by_doi(doi)
    elif not isinstance(analysis, dict) or "prediction" not in analysis:
        return fail("Run an analysis before requesting its report.", "invalid_payload", 400)
    elif not is_authentic(analysis):
        return fail("This analysis was changed or has expired. Run it again to get a report.", "analysis_not_verified", 400)

    name = str((analysis.get("paper_metadata") or {}).get("doi") or "document").replace("/", "_")
    return send_file(
        io.BytesIO(generate_analysis_pdf_report(analysis)), mimetype="application/pdf", as_attachment=True,
        download_name=secure_filename(f"retractguard_report_{name}.pdf"),
    )


# ---------------------------------------------------------------------------
# Evaluation results
# ---------------------------------------------------------------------------

@app.get("/api/metrics")
def get_metrics():
    if not os.path.exists(METRICS_JSON_PATH):
        return fail("Evaluation results are not available. Run `python -m src.train` first.", "metrics_unavailable", 503)
    try:
        with open(METRICS_JSON_PATH, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        logger.exception("Could not read the metrics file")
        return fail("The saved evaluation results could not be read.", "metrics_corrupted", 500)
    if data.get("schema_version") != SCHEMA_VERSION:
        return fail("The saved evaluation results belong to a different model version.", "metrics_schema_mismatch", 503)
    return jsonify(data), 200


@app.get("/api/figures/<path:filename>")
def get_figure(filename: str):
    if os.path.basename(filename) != filename or "\\" in filename or not filename.lower().endswith((".png", ".svg")):
        return fail("Invalid figure name.", "invalid_filename", 400)
    if not os.path.isfile(os.path.join(FIGURES_DIR, filename)):
        return fail("That figure does not exist.", "figure_not_found", 404)
    return send_from_directory(FIGURES_DIR, filename, max_age=3600)


if __name__ == "__main__":
    # Development server. Production uses `python -m backend.serve` (see DEPLOYMENT.md).
    app.run(host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", 5000)), debug=False)
