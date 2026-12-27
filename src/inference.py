"""
RetractGuard Central Model Inference Service
Enforces strict versioned feature-schema compatibility, runs live OpenAlex/Crossref
enrichment, computes calibrated probability scores, and produces genuine SHAP
explanations without fabricated defaults or heuristic fallbacks.
"""

import os
import logging
from datetime import datetime, timezone
from typing import Dict, Any, Optional

import joblib
import pandas as pd

from src.config import (
    SCHEMA_VERSION,
    APP_VERSION,
    FEATURE_COLUMNS,
    MODEL_ARTIFACT_PATH,
    DEFAULT_RISK_THRESHOLDS,
)
from src.data_pipeline import (
    normalize_doi,
    retrieve_and_assemble_paper,
    get_retraction_watch_index,
)
from src.features import (
    build_feature_dataframe,
    compute_data_completeness,
    group_signal_details,
    compute_model_explanations,
    classify_risk_score,
)

logger = logging.getLogger("RetractGuardInference")


class ModelUnavailableError(RuntimeError):
    """Raised when the trained model artifact is missing or schema-incompatible."""


class RetractionPredictor:
    def __init__(self, model_path: Optional[str] = None):
        self.model_path = model_path or MODEL_ARTIFACT_PATH
        self.model_bundle: Optional[Dict[str, Any]] = None
        self.load_error: Optional[str] = None
        self._load_model()

    def _load_model(self) -> None:
        if not os.path.exists(self.model_path):
            self.load_error = (
                f"Trained model artifact not found at {self.model_path}. "
                "Run `python -m src.train` after building the dataset."
            )
            logger.error(self.load_error)
            return

        try:
            loaded = joblib.load(self.model_path)
        except Exception as exc:
            self.load_error = f"Failed to deserialize model artifact: {exc}"
            logger.error(self.load_error)
            return

        if not isinstance(loaded, dict):
            self.load_error = (
                "Incompatible legacy model artifact detected (missing schema metadata). "
                "Please retrain using `python -m src.train`."
            )
            logger.error(self.load_error)
            return

        artifact_schema = loaded.get("schema_version")
        artifact_cols = loaded.get("feature_columns")
        if artifact_schema != SCHEMA_VERSION or artifact_cols != FEATURE_COLUMNS:
            self.load_error = (
                f"Model schema mismatch: artifact has schema={artifact_schema} "
                f"({len(artifact_cols or [])} features), expected schema={SCHEMA_VERSION} "
                f"({len(FEATURE_COLUMNS)} features). Retrain required."
            )
            logger.error(self.load_error)
            return

        if loaded.get("estimator") is None or loaded.get("raw_estimator") is None:
            self.load_error = "Model bundle is incomplete (missing estimator or raw_estimator)."
            logger.error(self.load_error)
            return

        self.model_bundle = loaded
        self.load_error = None
        logger.info(
            f"Loaded RetractGuard model '{loaded.get('model_name')}' "
            f"(schema={artifact_schema}, trained_at={loaded.get('trained_at')})"
        )

    @property
    def is_ready(self) -> bool:
        return self.model_bundle is not None and self.load_error is None

    def get_model_info(self) -> Dict[str, Any]:
        if not self.is_ready:
            return {
                "model_loaded": False,
                "error": self.load_error,
                "expected_schema_version": SCHEMA_VERSION,
            }
        assert self.model_bundle is not None
        return {
            "model_loaded": True,
            "model_name": self.model_bundle.get("model_name"),
            "base_model_name": self.model_bundle.get("base_model_name"),
            "schema_version": self.model_bundle.get("schema_version"),
            "trained_at": self.model_bundle.get("trained_at"),
            "calibration_method": self.model_bundle.get("calibration_method"),
            "operating_thresholds": self.model_bundle.get("operating_thresholds", DEFAULT_RISK_THRESHOLDS),
        }

    def _score_assembled(self, assembled: Dict[str, Any], input_mode: str = "doi") -> Dict[str, Any]:
        if not self.is_ready or self.model_bundle is None:
            raise ModelUnavailableError(self.load_error or "Model artifact is not loaded.")

        raw_features = assembled["raw_features"]
        provenance = assembled["provenance"]
        feature_df = build_feature_dataframe([raw_features])

        estimator = self.model_bundle["estimator"]
        raw_estimator = self.model_bundle["raw_estimator"]
        background_sample = self.model_bundle.get("background_sample")
        thresholds = self.model_bundle.get("operating_thresholds") or DEFAULT_RISK_THRESHOLDS

        proba = float(estimator.predict_proba(feature_df)[0][1])
        proba = max(0.0, min(1.0, proba))
        risk_score = round(proba * 100.0, 1)
        classification = classify_risk_score(risk_score, thresholds=thresholds)

        explanations = compute_model_explanations(
            raw_estimator,
            feature_df,
            raw_features,
            provenance,
            background_df=background_sample,
            top_k=8,
        )
        completeness = compute_data_completeness(raw_features)
        signals = group_signal_details(assembled)
        timestamp = datetime.now(timezone.utc).isoformat()

        return {
            "input_mode": input_mode,
            "paper_metadata": assembled["metadata"],
            "prediction": {
                "risk_score": risk_score,
                "calibrated_probability": round(proba, 4),
                "risk_level": classification["risk_level"],
                "risk_tone": classification["tone"],
                "guidance": classification["guidance"],
                "model_name": self.model_bundle.get("model_name"),
                "base_model_name": self.model_bundle.get("base_model_name"),
                "schema_version": SCHEMA_VERSION,
                "app_version": APP_VERSION,
                "prediction_timestamp": timestamp,
                "calibration_note": self.model_bundle.get("calibration_method"),
                "operating_thresholds": thresholds,
                "thresholds_note": (
                    "Initial operating bands: Low (0–29.9), Moderate (30.0–59.9), High (60.0–100.0), "
                    "validated against out-of-fold calibration curves on the training corpus."
                ),
                "disclaimer": (
                    "This score is a model-estimated statistical risk indicator based on bibliometric, "
                    "citation-window, and editorial metadata signals. It is not proof that a paper will be "
                    "retracted or that any author has committed misconduct."
                ),
            },
            "data_completeness": completeness,
            "explanations": explanations,
            "signals": signals,
        }

    def predict_by_doi(self, doi: str) -> Dict[str, Any]:
        """Retrieve genuine OpenAlex/Crossref signals for a DOI and run calibrated prediction + SHAP."""
        if not self.is_ready:
            raise ModelUnavailableError(self.load_error or "Model artifact is not loaded.")

        norm_doi = normalize_doi(doi)
        if not norm_doi:
            raise ValueError("Invalid DOI format. Example valid DOI: 10.1038/s41586-021-03819-2")

        assembled = retrieve_and_assemble_paper(norm_doi, rw_index=get_retraction_watch_index())
        return self._score_assembled(assembled, input_mode="doi")

    def predict_from_document(
        self,
        doi: Optional[str] = None,
        confirmed_metadata: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Run risk prediction for a verified PDF document.
        - If a valid DOI is confirmed/present, performs full live OpenAlex/Crossref enrichment.
        - If no DOI exists (unindexed PDF), preserves extracted PDF fields honestly and marks
          missing external bibliometric signals as unavailable rather than inventing values.
        """
        if not self.is_ready:
            raise ModelUnavailableError(self.load_error or "Model artifact is not loaded.")

        confirmed = confirmed_metadata or {}
        norm_doi = normalize_doi(doi or confirmed.get("doi"))
        if norm_doi:
            try:
                assembled = retrieve_and_assemble_paper(norm_doi, rw_index=get_retraction_watch_index())
                # Fill any missing descriptive metadata from user-verified PDF fields without overwriting real API values
                meta = assembled["metadata"]
                for k in ("title", "journal", "publisher", "publication_year", "publication_date"):
                    if not meta.get(k) and confirmed.get(k):
                        meta[k] = confirmed[k]
                if not meta.get("authors") and confirmed.get("authors"):
                    meta["authors"] = confirmed["authors"]
                    meta["authors_display"] = ", ".join(confirmed["authors"][:5])
                if "Uploaded PDF" not in meta["metadata_sources"]:
                    meta["metadata_sources"].append("Uploaded PDF")
                return self._score_assembled(assembled, input_mode="pdf")
            except LookupError:
                # Valid DOI syntax not yet indexed in OpenAlex/Crossref: fall through to honest PDF-only record
                pass

        # PDF-only fallback (no external API record resolved): never fabricate citation/author/journal stats
        authors_list = confirmed.get("authors") or []
        if isinstance(authors_list, str):
            authors_list = [a.strip() for a in authors_list.split(",") if a.strip()]
        author_count = len(authors_list) if authors_list else None

        raw_features = {col: None for col in FEATURE_COLUMNS}
        if author_count is not None:
            raw_features["author_count"] = author_count

        provenance = {
            col: {
                "status": "retrieved" if (col == "author_count" and author_count is not None) else "unavailable",
                "source": "Uploaded PDF Extraction" if (col == "author_count" and author_count is not None) else "Unavailable",
                "note": None if (col == "author_count" and author_count is not None) else "No indexed DOI matched in OpenAlex or Crossref",
            }
            for col in FEATURE_COLUMNS
        }

        pub_year = confirmed.get("publication_year")
        try:
            pub_year = int(pub_year) if pub_year else None
        except (TypeError, ValueError):
            pub_year = None

        assembled = {
            "metadata": {
                "doi": norm_doi,
                "title": confirmed.get("title") or None,
                "authors": authors_list,
                "authors_display": ", ".join(authors_list[:5]) if authors_list else None,
                "journal": confirmed.get("journal") or None,
                "publisher": confirmed.get("publisher") or None,
                "publication_year": pub_year,
                "publication_date": confirmed.get("publication_date") or None,
                "is_open_access": None,
                "open_access_status": None,
                "metadata_sources": ["Uploaded PDF (Unindexed / No DOI Match)"],
                "retrieval_status": "pdf_only",
                "openalex_id": None,
                "known_retraction_notice": get_retraction_watch_index().lookup_doi(norm_doi) if norm_doi else None,
            },
            "raw_features": raw_features,
            "provenance": provenance,
            "details": {
                "citation_activity": {"citation_activity_trend": "unavailable"},
                "author_history": {},
                "self_citations": {},
                "journal_baseline": {},
                "peer_review": {},
            },
        }
        return self._score_assembled(assembled, input_mode="pdf")
