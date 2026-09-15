"""Model information and evaluation-report services.

Two honesty rules are implemented here:

*Backend availability is reported, not implied.* The supervised
token-classification backend is only "available" when a fine-tuned artefact
exists on disk. Otherwise the response says so and gives the command that would
produce it.

*Evaluation metrics come from files on disk or not at all.* Reports are written
by ``ml/scripts/evaluate_*.py``. If a report is absent, the endpoint returns
``available=False`` with the command to generate it. It never returns a number
that was not measured.
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any

from app.core.config import ExtractionBackend, Settings, get_settings
from app.core.logging import get_logger
from app.nlp.encoder import get_model_registry
from app.nlp.resources import get_linguistic_resources
from app.nlp.token_classifier import token_classifier_status
from app.schemas.knowledge import (
    EvaluationIndexResponse,
    EvaluationReportOut,
    ExtractionBackendStatus,
    LoadedModelOut,
    ModelInfoResponse,
)

logger = get_logger(__name__)

#: Reports the API knows how to surface, with the command that produces each.
#: Keys are file stems inside ``EVALUATION_REPORT_DIR``.
KNOWN_REPORTS: dict[str, str] = {
    "ner_evaluation": "python ml/scripts/evaluate_ner.py",
    "retrieval_evaluation": "python ml/scripts/evaluate_retrieval.py",
    "decision_evaluation": "python ml/scripts/evaluate_decision.py",
    "robustness_evaluation": "python ml/scripts/evaluate_robustness.py",
    "encoder_comparison": "python ml/scripts/compare_encoders.py",
    "ner_training": "python ml/scripts/train_ner.py",
}

#: Recorded rationale for the model choice, shown on the Model Information page.
#: These are findings from the model-selection experiment, not marketing copy;
#: the numbers are reproducible with ``python ml/scripts/compare_encoders.py``.
MODEL_SELECTION_NOTES: list[str] = [
    "Zero-shot concept grounding uses a contrastively trained multilingual "
    "sentence encoder because raw masked-language-model embeddings are too "
    "anisotropic for similarity: during selection, unrelated Hindi terms "
    "(जलन vs सिरदर्द) scored ~0.998 cosine under MuRIL mean pooling, versus "
    "~0.35 under the sentence encoder, which kept true synonyms high "
    "(सुन्नपन vs numbness ~0.82).",
    "MuRIL is retained as the base checkpoint for the supervised "
    "token-classification backend: it is pretrained on both Devanagari and "
    "romanised Indic text and tokenises Hindi and Hinglish as whole words "
    "(जलन, raat, pair), which suits BIO tagging.",
    "Both encoder roles are configurable (RETRIEVAL_MODEL_NAME, "
    "CLINICAL_MODEL_NAME, CONCEPT_MODEL_NAME) and are recorded per assessment, "
    "so a model change is a configuration change with full provenance.",
    "Grounding fuses transformer cosine similarity with a character-trigram "
    "orthographic score. The semantic channel generalises to unseen paraphrases; "
    "the orthographic channel absorbs Hinglish spelling variation. Weights are "
    "set by EXTRACTION_WEIGHT_EMBEDDING and EXTRACTION_WEIGHT_ORTHOGRAPHIC.",
]


def build_model_info(settings: Settings | None = None) -> ModelInfoResponse:
    """Describe the configured and currently loaded models."""
    settings = settings or get_settings()
    registry = get_model_registry()
    resources = get_linguistic_resources()

    loaded = [LoadedModelOut(**payload) for payload in registry.loaded_models()]

    supervised = token_classifier_status(settings)
    backends = [
        ExtractionBackendStatus(
            backend=str(ExtractionBackend.EMBEDDING_SIMILARITY),
            active=settings.extraction_backend
            in (ExtractionBackend.EMBEDDING_SIMILARITY, ExtractionBackend.HYBRID),
            available=True,
            configured=True,
            base_model=settings.effective_concept_model_name,
            note=(
                "Zero-shot: candidate spans are embedded and compared against "
                "terminology variants. Requires no training data, which is why it "
                "is the default."
            ),
        ),
        ExtractionBackendStatus(
            backend=str(ExtractionBackend.TOKEN_CLASSIFICATION),
            active=settings.extraction_backend
            in (ExtractionBackend.TOKEN_CLASSIFICATION, ExtractionBackend.HYBRID),
            available=bool(supervised.get("available")),
            configured=bool(supervised.get("configured")),
            artifact_present=bool(supervised.get("artifact_present")),
            checkpoint_path=supervised.get("checkpoint_path"),
            base_model=supervised.get("base_model"),
            note=supervised.get("note")
            or "Supervised BIO tagger fine-tuned from the clinical base model.",
            train_command=supervised.get("train_command"),
        ),
    ]

    return ModelInfoResponse(
        app_name=settings.app_name,
        app_version=settings.app_version,
        app_env=str(settings.app_env),
        device_requested=settings.model_device,
        loaded_models=loaded,
        load_errors=registry.load_errors(),
        extraction_backends=backends,
        configuration=settings.public_config(),
        resource_versions={
            "linguistic_resources": resources.fingerprint,
            "normalization": resources.normalization.version,
            "negation": resources.negation.version,
            "temporal": resources.temporal.version,
        },
        selection_notes=MODEL_SELECTION_NOTES,
    )


def _read_report(path: Path) -> dict[str, Any] | None:
    try:
        with path.open("r", encoding="utf-8") as handle:
            payload = json.load(handle)
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning(
            "evaluation report could not be read",
            extra={"path": str(path), "cause": type(exc).__name__},
        )
        return None
    return payload if isinstance(payload, dict) else None


def list_evaluation_reports(settings: Settings | None = None) -> EvaluationIndexResponse:
    """Return every known report, present or not."""
    settings = settings or get_settings()
    directory = settings.evaluation_report_dir

    reports: list[EvaluationReportOut] = []
    for name, command in KNOWN_REPORTS.items():
        path = directory / f"{name}.json"
        if not path.exists():
            reports.append(
                EvaluationReportOut(
                    name=name,
                    available=False,
                    message="Not evaluated yet.",
                    command=command,
                )
            )
            continue
        payload = _read_report(path)
        if payload is None:
            reports.append(
                EvaluationReportOut(
                    name=name,
                    available=False,
                    message="Report file exists but could not be parsed.",
                    command=command,
                )
            )
            continue
        generated_at = payload.get("generated_at")
        if not generated_at:
            generated_at = dt.datetime.fromtimestamp(
                path.stat().st_mtime, tz=dt.timezone.utc
            ).isoformat()
        reports.append(
            EvaluationReportOut(
                name=name,
                available=True,
                generated_at=str(generated_at),
                command=command,
                payload=payload,
            )
        )

    return EvaluationIndexResponse(report_directory=str(directory), reports=reports)


__all__ = [
    "KNOWN_REPORTS",
    "MODEL_SELECTION_NOTES",
    "build_model_info",
    "list_evaluation_reports",
]
