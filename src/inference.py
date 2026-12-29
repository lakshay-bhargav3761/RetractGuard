"""
Inference service: loads the versioned model bundle, checks schema compatibility, and
turns an assembled paper into a score, category, explanation and completeness summary.
"""

import os
import logging
from datetime import datetime, timezone
from typing import Dict, Any, Optional

import joblib

from src.api_client import parse_date_safe
from src.config import (
    SCHEMA_VERSION,
    APP_VERSION,
    FEATURE_COLUMNS,
    MODEL_ARTIFACT_PATH,
    DEFAULT_RISK_THRESHOLDS,
)
from src.data_pipeline import (
    normalize_doi,
    observation_context,
    retrieve_and_assemble_paper,
    get_retraction_watch_index,
)
from src.eligibility import assess_eligibility
from src.features import (
    build_feature_dataframe,
    compute_data_completeness,
    group_signal_details,
    compute_model_explanations,
    classify_risk_score,
)

logger = logging.getLogger("retractguard.inference")


DISCLAIMER = (
    "An estimated statistical indicator based on the available scholarly metadata and historical patterns. "
    "This is not proof of misconduct or a prediction guarantee."
)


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
            "library_versions": self.model_bundle.get("library_versions"),
            "operating_thresholds": self.model_bundle.get("operating_thresholds", DEFAULT_RISK_THRESHOLDS),
        }

    def _score_assembled(self, assembled: Dict[str, Any], input_mode: str = "doi") -> Dict[str, Any]:
        if not self.is_ready or self.model_bundle is None:
            raise ModelUnavailableError(self.load_error or "Model artifact is not loaded.")

        raw_features, provenance, metadata = assembled["raw_features"], assembled["provenance"], assembled["metadata"]
        bundle = self.model_bundle
        thresholds = bundle.get("operating_thresholds") or DEFAULT_RISK_THRESHOLDS
        completeness = compute_data_completeness(raw_features)
        eligibility = assess_eligibility(
            metadata.get("publication_date"), metadata.get("publication_year"), completeness["available_count"],
            exclusion=assembled.get("study_exclusion"), doi=metadata.get("doi"), retraction_notice=metadata.get("known_retraction_notice"),
        )
        mode = eligibility["score_mode"]

        # Fields that depend on the score stay None unless the paper qualifies for them.
        outcome: Dict[str, Any] = {
            "risk_score": None, "calibrated_probability": None, "risk_level": None, "risk_tone": None,
            "guidance": eligibility["summary"], "category_evidence": None, "evaluation_context": None,
        }
        explanations = None
        if mode != "withheld":
            feature_df = build_feature_dataframe([raw_features])
            proba = float(bundle["estimator"].predict_proba(feature_df)[0][1])
            outcome["risk_score"] = round(min(1.0, max(0.0, proba)) * 100.0, 1)
            outcome["calibrated_probability"] = round(proba, 4)
            explanations = compute_model_explanations(
                bundle["raw_estimator"], feature_df, raw_features, provenance, background_df=bundle.get("background_sample"))
        if mode == "full":
            category = classify_risk_score(outcome["risk_score"], thresholds)
            evidence = next((b for b in bundle.get("category_evidence", []) if b["category"] == category["risk_level"]), None)
            outcome.update(
                risk_level=category["risk_level"], risk_tone=category["tone"], guidance=category["guidance"],
                evaluation_context=bundle.get("evaluation_context"),
                # A real-world rate cannot be justified from a matched sample, so it is not reported.
                category_evidence={k: v for k, v in evidence.items() if k != "estimated_rate"} if evidence else None,
            )

        return {
            "input_mode": input_mode,
            "paper_metadata": metadata,
            "eligibility": eligibility,
            "observation": assembled.get("observation") or observation_context(None),
            "prediction": {
                **outcome,
                "model_name": bundle.get("model_name"),
                "base_model_name": bundle.get("base_model_name"),
                "model_trained_at": bundle.get("trained_at"),
                "schema_version": SCHEMA_VERSION,
                "app_version": APP_VERSION,
                "prediction_timestamp": datetime.now(timezone.utc).isoformat(),
                "calibration_note": bundle.get("calibration_method"),
                "operating_thresholds": thresholds,
                "disclaimer": DISCLAIMER,
            },
            "data_completeness": completeness,
            "explanations": explanations,
            "signals": group_signal_details(assembled),
        }

    def predict_by_doi(self, doi: str) -> Dict[str, Any]:
        """Retrieve genuine OpenAlex/Crossref signals for a DOI and run calibrated prediction + SHAP."""
        if not self.is_ready:
            raise ModelUnavailableError(self.load_error or "Model artifact is not loaded.")

        norm_doi = normalize_doi(doi)
        if not norm_doi:
            raise ValueError("That is not a valid DOI. A DOI looks like 10.1038/s41586-021-03819-2.")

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
                "note": None if (col == "author_count" and author_count is not None) else "The paper has no DOI record in OpenAlex or Crossref",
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
                "metadata_sources": ["Uploaded PDF"],
                "retrieval_status": "pdf_only",
                "openalex_id": None,
                "known_retraction_notice": get_retraction_watch_index().lookup_doi(norm_doi) if norm_doi else None,
            },
            "raw_features": raw_features,
            "provenance": provenance,
            "details": {
                "citation_activity": {"citation_activity_trend": "unavailable"},
            },
            "observation": observation_context(parse_date_safe(confirmed.get("publication_date"))),
        }
        return self._score_assembled(assembled, input_mode="pdf")
