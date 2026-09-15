"""Supervised token-classification (BIO NER) extraction backend.

Why this backend exists alongside the zero-shot one
---------------------------------------------------
The zero-shot grounding backend needs no training data, which is why it is the
default. Its weakness is that it can only find concepts that exist in the
terminology: a genuinely novel phrasing with no lexical or semantic neighbour is
invisible to it.

A fine-tuned token classifier learns span boundaries and types from annotated
examples and can generalise past the lexicon. That makes the pair a real
comparison for the dissertation: same inputs, same decision engine, two
extraction strategies, measurable difference (``ml/scripts/evaluate_ner.py``).

Honest unavailability
---------------------
This backend requires an artefact produced by ``ml/scripts/train_ner.py``. When
``CLINICAL_MODEL_LOCAL_PATH`` is unset or the directory is absent, the functions
here return *no entities plus an explanatory note*. They never fall back to
guessing, and the note is propagated to the API response and the model-info
endpoint so the UI can state plainly that the supervised backend is not trained
yet.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Any

from app.core.config import Settings, get_settings
from app.core.errors import ModelUnavailableError
from app.core.logging import get_logger
from app.nlp.encoder import _resolve_device
from app.nlp.normalizer import NormalizedText, Token
from app.nlp.terminology import TerminologyIndex

logger = get_logger(__name__)


@dataclass(slots=True)
class TokenClassifierInfo:
    """Facts about a loaded fine-tuned NER model."""

    name: str
    path: str
    architecture: str
    num_parameters: int
    label_count: int
    labels: list[str]
    max_sequence_length: int
    device: str
    load_seconds: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "role": "clinical",
            "provider": "local",
            "name": self.name,
            "revision": None,
            "task": "token-classification",
            "architecture": self.architecture,
            "num_parameters": self.num_parameters,
            "label_count": self.label_count,
            "labels": self.labels,
            "max_sequence_length": self.max_sequence_length,
            "device": self.device,
            "is_fine_tuned": True,
            "load_seconds": round(self.load_seconds, 3),
        }


class TokenClassifier:
    """A fine-tuned BIO token-classification model."""

    def __init__(self, model_path: str, settings: Settings) -> None:
        import torch
        from transformers import AutoModelForTokenClassification, AutoTokenizer

        self._torch = torch
        started = time.perf_counter()
        try:
            self.tokenizer = AutoTokenizer.from_pretrained(model_path)
            self.model = AutoModelForTokenClassification.from_pretrained(model_path)
        except Exception as exc:  # noqa: BLE001
            raise ModelUnavailableError(
                f"Could not load fine-tuned token classifier from {model_path!r}",
                detail={"path": model_path, "cause": f"{type(exc).__name__}: {exc}"},
            ) from exc

        self.device = _resolve_device(settings.model_device)
        self.model.eval()
        self.model.to(self.device)
        self.max_length = settings.clinical_model_max_length
        self.id2label: dict[int, str] = {
            int(key): str(value) for key, value in self.model.config.id2label.items()
        }
        self.info = TokenClassifierInfo(
            name=getattr(self.model.config, "_name_or_path", model_path) or model_path,
            path=model_path,
            architecture=type(self.model).__name__,
            num_parameters=sum(param.numel() for param in self.model.parameters()),
            label_count=len(self.id2label),
            labels=sorted(self.id2label.values()),
            max_sequence_length=self.max_length,
            device=self.device,
            load_seconds=time.perf_counter() - started,
        )
        logger.info("token classifier loaded", extra=self.info.to_dict())

    def predict(self, text: str) -> list[tuple[str, int, int, float]]:
        """Return ``(label, char_start, char_end, confidence)`` spans.

        Uses ``return_offsets_mapping`` so predictions map back to character
        positions in the input, and decodes BIO tags into contiguous spans.
        Confidence for a span is the mean softmax probability of its tokens - a
        genuine model quantity, unlike a hand-picked constant.
        """
        torch = self._torch
        encoded = self.tokenizer(
            text,
            return_offsets_mapping=True,
            return_tensors="pt",
            truncation=True,
            max_length=self.max_length,
        )
        offsets = encoded.pop("offset_mapping")[0].tolist()
        encoded = {key: value.to(self.device) for key, value in encoded.items()}

        with torch.inference_mode():
            logits = self.model(**encoded).logits[0]
            probabilities = torch.nn.functional.softmax(logits, dim=-1)
            confidences, predictions = probabilities.max(dim=-1)

        predictions = predictions.tolist()
        confidences = confidences.tolist()

        spans: list[tuple[str, int, int, float]] = []
        current_label: str | None = None
        current_start = 0
        current_end = 0
        current_scores: list[float] = []

        def flush() -> None:
            if current_label is not None and current_scores:
                spans.append(
                    (
                        current_label,
                        current_start,
                        current_end,
                        sum(current_scores) / len(current_scores),
                    )
                )

        for position, (label_id, confidence) in enumerate(zip(predictions, confidences)):
            start, end = offsets[position]
            if start == end:  # special token
                continue
            tag = self.id2label.get(int(label_id), "O")
            if tag == "O":
                flush()
                current_label, current_scores = None, []
                continue
            prefix, _, entity_type = tag.partition("-")
            if not entity_type:
                entity_type = tag
            if prefix == "B" or current_label != entity_type:
                flush()
                current_label = entity_type
                current_start, current_end = start, end
                current_scores = [confidence]
            else:
                current_end = end
                current_scores.append(confidence)
        flush()
        return spans


_classifier: TokenClassifier | None = None
_classifier_lock = threading.Lock()
_classifier_error: str | None = None


def get_token_classifier(settings: Settings | None = None) -> TokenClassifier | None:
    """Load (once) the fine-tuned classifier, or return ``None`` if unavailable."""
    global _classifier, _classifier_error  # noqa: PLW0603 - deliberate singleton
    settings = settings or get_settings()
    path = settings.clinical_model_local_path
    if path is None:
        _classifier_error = (
            "CLINICAL_MODEL_LOCAL_PATH is not configured, so the supervised "
            "token-classification backend has no fine-tuned checkpoint to load. "
            "Train one with ml/scripts/train_ner.py."
        )
        return None
    if not path.exists():
        _classifier_error = (
            f"Configured fine-tuned checkpoint does not exist: {path}. "
            "Run ml/scripts/train_ner.py to produce it."
        )
        return None
    if _classifier is not None:
        return _classifier
    with _classifier_lock:
        if _classifier is None:
            _classifier = TokenClassifier(str(path), settings)
            _classifier_error = None
    return _classifier


def token_classifier_status(settings: Settings | None = None) -> dict[str, Any]:
    """Availability report for ``/api/model/info``.

    The explanatory note is computed here rather than relying on a previous load
    attempt, so the endpoint states *why* the backend is unavailable even when
    nothing has tried to use it yet.
    """
    settings = settings or get_settings()
    configured = settings.clinical_model_local_path is not None
    exists = configured and settings.clinical_model_local_path.exists()  # type: ignore[union-attr]

    note = _classifier_error
    if note is None:
        if not configured:
            note = (
                "Not trained yet. CLINICAL_MODEL_LOCAL_PATH is unset, so no fine-tuned "
                "checkpoint exists for the supervised backend. This backend reports "
                "itself unavailable rather than guessing; train one with "
                "ml/scripts/train_ner.py and set the path to enable it."
            )
        elif not exists:
            note = (
                f"Configured checkpoint does not exist: {settings.clinical_model_local_path}. "
                "Run ml/scripts/train_ner.py to produce it."
            )
        else:
            note = (
                "Supervised BIO tagger fine-tuned from the clinical base model; "
                "checkpoint present and ready to load on first use."
            )
    return {
        "backend": "token_classification",
        "configured": configured,
        "artifact_present": bool(exists),
        "available": _classifier is not None or bool(exists),
        "checkpoint_path": str(settings.clinical_model_local_path) if configured else None,
        "base_model": settings.clinical_model_name,
        "loaded": _classifier is not None,
        "info": _classifier.info.to_dict() if _classifier is not None else None,
        "note": note,
        "train_command": "python ml/scripts/train_ner.py",
    }


def reset_token_classifier() -> None:
    """Drop the loaded classifier. Used by tests."""
    global _classifier, _classifier_error  # noqa: PLW0603
    _classifier = None
    _classifier_error = None


def extract_with_token_classifier(
    normalized: NormalizedText,
    tokens: list[Token],
    index: TerminologyIndex,
    settings: Settings | None = None,
) -> tuple[list[Any], str | None]:
    """Run the supervised backend, or explain why it could not run.

    Imports :class:`~app.nlp.extraction.ExtractedEntity` lazily to avoid a
    circular import (extraction imports this module for the hybrid backend).
    """
    from app.nlp.extraction import ExtractedEntity

    settings = settings or get_settings()
    classifier = get_token_classifier(settings)
    if classifier is None:
        return [], _classifier_error

    entities: list[ExtractedEntity] = []
    minimum = settings.extraction_min_token_confidence

    for label, start, end, confidence in classifier.predict(normalized.text):
        if confidence < minimum:
            continue
        original_start, original_end = normalized.to_original_span(start, end)
        covered = [
            token.index for token in tokens if token.start < end and token.end > start
        ]
        token_start, token_end = (covered[0], covered[-1] + 1) if covered else (0, 0)
        entities.append(
            ExtractedEntity(
                entity_type=label,
                mention_text=normalized.original[original_start:original_end],
                char_start=original_start,
                char_end=original_end,
                confidence=float(confidence),
                extraction_method="token_classification",
                score_components={
                    "mean_token_probability": round(float(confidence), 4),
                    "model": classifier.info.name,
                },
                token_start=token_start,
                token_end=token_end,
            )
        )
    return entities, None


__all__ = [
    "TokenClassifier",
    "TokenClassifierInfo",
    "extract_with_token_classifier",
    "get_token_classifier",
    "reset_token_classifier",
    "token_classifier_status",
]
