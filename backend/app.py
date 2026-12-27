"""
RetractGuard Flask REST API Backend
Central inference, PDF extraction, metadata verification, analytics, and report
generation service. Contains zero hardcoded fallback metrics or fabricated predictions.
"""

import os
import sys
import json
import time
import logging
import threading
from functools import wraps
from collections import defaultdict, deque

from flask import Flask, request, jsonify, send_from_directory, send_file
from flask_cors import CORS
from werkzeug.utils import secure_filename
import io

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from src.config import (
    APP_VERSION,
    SCHEMA_VERSION,
    MAX_UPLOAD_MB,
    MAX_UPLOAD_BYTES,
    METRICS_JSON_PATH,
    FIGURES_DIR,
    UPLOADS_DIR,
)
from src.data_pipeline import (
    normalize_doi,
    fetch_openalex_work,
    fetch_crossref_work,
    get_retraction_watch_index,
)
from src.document_processor import (
    DocumentProcessingError,
    sanitize_and_save_upload,
    cleanup_temp_file,
    extract_and_verify_pdf,
)
from src.inference import RetractionPredictor, ModelUnavailableError
from src.report_generator import generate_analysis_pdf_report

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("RetractGuardBackend")

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD_BYTES + (256 * 1024)  # Small overhead for multipart boundaries
CORS(app, resources={r"/api/*": {"origins": "*"}})

os.makedirs(UPLOADS_DIR, exist_ok=True)

predictor = RetractionPredictor()


# ---------------------------------------------------------------------------
# Lightweight Thread-Safe Sliding-Window Rate Limiter
# ---------------------------------------------------------------------------
_RATE_LOCK = threading.Lock()
_RATE_BUCKETS: dict = defaultdict(deque)


def rate_limit(max_requests: int = 60, window_seconds: int = 60):
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            client_ip = request.headers.get("X-Forwarded-For", request.remote_addr or "local").split(",")[0].strip()
            key = f"{client_ip}:{request.endpoint}"
            now = time.monotonic()
            with _RATE_LOCK:
                q = _RATE_BUCKETS[key]
                while q and (now - q[0]) > window_seconds:
                    q.popleft()
                if len(q) >= max_requests:
                    return jsonify({
                        "error": "Rate limit exceeded. Please wait before submitting additional requests.",
                        "retry_after_seconds": window_seconds,
                    }), 429
                q.append(now)
            return fn(*args, **kwargs)
        return wrapper
    return decorator


@app.errorhandler(413)
def handle_payload_too_large(_err):
    return jsonify({
        "error": f"Uploaded file exceeds the configured {MAX_UPLOAD_MB} MB upload limit.",
        "code": "file_too_large",
    }), 413


# ---------------------------------------------------------------------------
# Health & Status
# ---------------------------------------------------------------------------
@app.route("/api/health", methods=["GET"])
def health_check():
    model_info = predictor.get_model_info()
    metrics_exists = os.path.exists(METRICS_JSON_PATH)
    healthy = bool(model_info.get("model_loaded"))
    return jsonify({
        "status": "healthy" if healthy else "degraded",
        "service": "RetractGuard Risk Inference & Analytics Engine",
        "version": APP_VERSION,
        "schema_version": SCHEMA_VERSION,
        "metrics_available": metrics_exists,
        "max_upload_mb": MAX_UPLOAD_MB,
        **model_info,
    }), 200


# ---------------------------------------------------------------------------
# Publication Metadata Lookup
# ---------------------------------------------------------------------------
@app.route("/api/paper/<path:doi>", methods=["GET"])
@rate_limit(max_requests=90, window_seconds=60)
def get_paper_metadata(doi: str):
    norm_doi = normalize_doi(doi)
    if not norm_doi:
        return jsonify({"error": "Invalid DOI format.", "code": "invalid_doi"}), 400

    oa_work, oa_err = fetch_openalex_work(norm_doi)
    cr_work, cr_err = fetch_crossref_work(norm_doi)
    if oa_work is None and cr_work is None:
        return jsonify({
            "error": f"No publication metadata found for DOI '{norm_doi}' in OpenAlex or Crossref.",
            "code": "doi_not_found",
            "openalex_error": oa_err,
            "crossref_error": cr_err,
        }), 404

    loc = (oa_work or {}).get("primary_location") or {}
    src = loc.get("source") or {}
    authors = [
        a.get("author", {}).get("display_name", "").strip()
        for a in ((oa_work or {}).get("authorships") or [])
        if (a.get("author") or {}).get("display_name")
    ]
    if not authors and cr_work:
        authors = [
            " ".join(p for p in [a.get("given", ""), a.get("family", "")] if p).strip()
            for a in (cr_work.get("author") or [])
        ]
        authors = [a for a in authors if a]

    title = (oa_work or {}).get("title") or (((cr_work or {}).get("title") or [None])[0])
    journal = src.get("display_name") or (((cr_work or {}).get("container-title") or [None])[0])
    publisher = src.get("host_organization_name") or (cr_work or {}).get("publisher")
    is_oa = (oa_work or {}).get("open_access", {}).get("is_oa") if oa_work else None
    rw_notice = get_retraction_watch_index().lookup_doi(norm_doi)

    return jsonify({
        "doi": norm_doi,
        "title": title,
        "authors": authors,
        "journal": journal,
        "publisher": publisher,
        "publication_year": (oa_work or {}).get("publication_year"),
        "publication_date": (oa_work or {}).get("publication_date"),
        "open_access_status": ("Open Access" if is_oa else "Closed / Subscription") if is_oa is not None else None,
        "metadata_sources": [s for s, obj in (("OpenAlex", oa_work), ("Crossref", cr_work), ("Retraction Watch", rw_notice)) if obj is not None],
        "retrieval_status": "complete" if (oa_work and cr_work) else "partial",
        "known_retraction_notice": rw_notice,
    }), 200


# ---------------------------------------------------------------------------
# DOI-Based Prediction
# ---------------------------------------------------------------------------
@app.route("/api/predict", methods=["POST"])
@rate_limit(max_requests=40, window_seconds=60)
def predict():
    if not predictor.is_ready:
        return jsonify({
            "error": "Model is unavailable or incompatible with current feature schema.",
            "details": predictor.load_error,
            "code": "model_unavailable",
        }), 503

    data = request.get_json(force=True, silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Request body must be valid JSON.", "code": "invalid_json"}), 400

    doi = str(data.get("doi") or "").strip()
    if not doi:
        return jsonify({"error": "Missing required field 'doi'.", "code": "missing_doi"}), 400

    try:
        result = predictor.predict_by_doi(doi)
        return jsonify(result), 200
    except ValueError as exc:
        return jsonify({"error": str(exc), "code": "invalid_doi"}), 400
    except LookupError as exc:
        return jsonify({"error": str(exc), "code": "doi_not_found"}), 404
    except ModelUnavailableError as exc:
        return jsonify({"error": str(exc), "code": "model_unavailable"}), 503
    except Exception as exc:
        logger.error(f"Prediction failed for DOI '{doi}': {exc}", exc_info=True)
        return jsonify({"error": "Internal prediction error.", "details": str(exc), "code": "internal_error"}), 500


# ---------------------------------------------------------------------------
# PDF Upload & Metadata Extraction
# ---------------------------------------------------------------------------
@app.route("/api/upload", methods=["POST"])
@rate_limit(max_requests=30, window_seconds=60)
def upload_pdf():
    if "file" not in request.files:
        return jsonify({"error": "Missing multipart form field 'file'.", "code": "missing_file"}), 400

    temp_path = None
    try:
        temp_path, safe_name, size_bytes = sanitize_and_save_upload(request.files["file"])
        extraction = extract_and_verify_pdf(temp_path, safe_name, size_bytes)
        return jsonify(extraction), 200
    except DocumentProcessingError as exc:
        return jsonify({"error": exc.message, "code": exc.code}), exc.status_code
    except Exception as exc:
        logger.error(f"PDF upload extraction error: {exc}", exc_info=True)
        return jsonify({"error": "Unexpected error processing PDF document.", "details": str(exc), "code": "pdf_processing_error"}), 500
    finally:
        cleanup_temp_file(temp_path)


# ---------------------------------------------------------------------------
# PDF-Based Risk Analysis (Accepts Verified Metadata JSON OR Direct Multipart PDF)
# ---------------------------------------------------------------------------
@app.route("/api/analyze-document", methods=["POST"])
@rate_limit(max_requests=30, window_seconds=60)
def analyze_document():
    if not predictor.is_ready:
        return jsonify({
            "error": "Model is unavailable or incompatible with current feature schema.",
            "details": predictor.load_error,
            "code": "model_unavailable",
        }), 503

    # Mode A: Multipart direct PDF upload + optional confirm_doi
    if request.content_type and "multipart/form-data" in request.content_type.lower():
        if "file" not in request.files:
            return jsonify({"error": "Missing multipart form field 'file'.", "code": "missing_file"}), 400
        temp_path = None
        try:
            temp_path, safe_name, size_bytes = sanitize_and_save_upload(request.files["file"])
            extraction = extract_and_verify_pdf(temp_path, safe_name, size_bytes)
            override_doi = (request.form.get("doi") or "").strip() or None

            if not override_doi and extraction["match_status"] == "ambiguous_matches":
                return jsonify({
                    "status": "confirmation_required",
                    "message": "Multiple plausible publication matches were found. Please confirm the correct record or DOI before running risk inference.",
                    "extraction": extraction,
                }), 409

            verified = extraction.get("verified_metadata") or extraction.get("extracted") or {}
            chosen_doi = override_doi or verified.get("doi")
            prediction_result = predictor.predict_from_document(doi=chosen_doi, confirmed_metadata=verified)
            prediction_result["document_extraction"] = {
                "file_info": extraction.get("file_info"),
                "match_status": extraction.get("match_status"),
                "abstract": (extraction.get("extracted") or {}).get("abstract"),
                "references_count": (extraction.get("extracted") or {}).get("references_count"),
                "ocr_used": (extraction.get("extracted") or {}).get("ocr_used"),
            }
            return jsonify(prediction_result), 200
        except DocumentProcessingError as exc:
            return jsonify({"error": exc.message, "code": exc.code}), exc.status_code
        except Exception as exc:
            logger.error(f"Document analysis failed: {exc}", exc_info=True)
            return jsonify({"error": "Document risk analysis failed.", "details": str(exc), "code": "analysis_error"}), 500
        finally:
            cleanup_temp_file(temp_path)

    # Mode B: JSON payload after user verified/edited extracted metadata from /api/upload
    data = request.get_json(force=True, silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Request must be multipart/form-data or JSON.", "code": "invalid_request"}), 400

    doi = (data.get("doi") or "").strip() or None
    if doi and not normalize_doi(doi):
        return jsonify({"error": "Provided DOI format is invalid.", "code": "invalid_doi"}), 400

    confirmed_meta = data.get("confirmed_metadata") or {}
    try:
        prediction_result = predictor.predict_from_document(doi=doi, confirmed_metadata=confirmed_meta)
        if data.get("document_extraction"):
            prediction_result["document_extraction"] = data["document_extraction"]
        return jsonify(prediction_result), 200
    except ModelUnavailableError as exc:
        return jsonify({"error": str(exc), "code": "model_unavailable"}), 503
    except Exception as exc:
        logger.error(f"Verified document prediction failed: {exc}", exc_info=True)
        return jsonify({"error": "Document risk analysis failed.", "details": str(exc), "code": "analysis_error"}), 500


# ---------------------------------------------------------------------------
# Genuine PDF Report Export
# ---------------------------------------------------------------------------
@app.route("/api/report", methods=["POST"])
@rate_limit(max_requests=30, window_seconds=60)
def export_pdf_report():
    data = request.get_json(force=True, silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Request body must be valid JSON.", "code": "invalid_json"}), 400

    # Accept full analysis payload, or compute from DOI if only doi was provided
    analysis_payload = data.get("analysis")
    if not analysis_payload and data.get("doi"):
        if not predictor.is_ready:
            return jsonify({"error": "Model unavailable for report generation.", "code": "model_unavailable"}), 503
        try:
            analysis_payload = predictor.predict_by_doi(str(data["doi"]))
        except Exception as exc:
            return jsonify({"error": str(exc), "code": "report_data_error"}), 400

    if not isinstance(analysis_payload, dict) or "prediction" not in analysis_payload:
        return jsonify({"error": "Missing valid analysis payload for PDF report generation.", "code": "invalid_payload"}), 400

    try:
        pdf_bytes = generate_analysis_pdf_report(analysis_payload)
        doi_str = ((analysis_payload.get("paper_metadata") or {}).get("doi") or "document").replace("/", "_")
        safe_dl = secure_filename(f"retractguard_report_{doi_str}.pdf") or "retractguard_report.pdf"
        return send_file(
            io.BytesIO(pdf_bytes),
            mimetype="application/pdf",
            as_attachment=True,
            download_name=safe_dl,
        )
    except Exception as exc:
        logger.error(f"PDF report generation failed: {exc}", exc_info=True)
        return jsonify({"error": "Failed to generate PDF report.", "details": str(exc), "code": "report_error"}), 500


# ---------------------------------------------------------------------------
# Genuine Model & EDA Metrics + Figures
# ---------------------------------------------------------------------------
@app.route("/api/metrics", methods=["GET"])
def get_metrics():
    if not os.path.exists(METRICS_JSON_PATH):
        return jsonify({
            "error": "Saved model evaluation metrics not found. Run the training pipeline (`python -m src.train`) first.",
            "code": "metrics_unavailable",
        }), 503

    try:
        with open(METRICS_JSON_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception as exc:
        logger.error(f"Error reading metrics JSON: {exc}")
        return jsonify({"error": "Failed to parse saved evaluation metrics.", "code": "metrics_corrupted"}), 500

    if data.get("schema_version") != SCHEMA_VERSION:
        return jsonify({
            "error": (
                f"Saved metrics schema ({data.get('schema_version')}) does not match active "
                f"schema ({SCHEMA_VERSION}). Re-run training pipeline."
            ),
            "code": "metrics_schema_mismatch",
        }), 503

    return jsonify(data), 200


@app.route("/api/figures/<path:filename>", methods=["GET"])
def get_figure(filename: str):
    safe_name = os.path.basename(filename)
    if safe_name != filename or not safe_name.lower().endswith((".png", ".jpg", ".jpeg", ".svg")):
        return jsonify({"error": "Invalid figure filename.", "code": "invalid_filename"}), 400

    figures_root = os.path.realpath(FIGURES_DIR)
    target = os.path.realpath(os.path.join(figures_root, safe_name))
    if not target.startswith(figures_root + os.sep) or not os.path.exists(target):
        return jsonify({"error": f"Figure '{safe_name}' not found.", "code": "figure_not_found"}), 404

    return send_from_directory(figures_root, safe_name)


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    logger.info(f"Starting RetractGuard Flask API server v{APP_VERSION} on port {port}...")
    app.run(host="0.0.0.0", port=port, debug=False)
