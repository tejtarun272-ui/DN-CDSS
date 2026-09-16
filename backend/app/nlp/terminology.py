"""In-memory terminology index used for concept grounding.

Why an in-memory index
----------------------
Grounding compares every candidate span against every matchable terminology
variant. With a few hundred variants that is a single ``(spans x dim) @ (dim x
variants)`` matrix product - microseconds - whereas issuing one similarity query
per span to PostgreSQL would dominate request latency.

The index is built once from the database (which is itself populated from the YAML
terminology by the loader), cached process-wide, and invalidated by a version
fingerprint so a re-ingested terminology is picked up on the next build.

Two similarity channels
-----------------------
``embeddings``
    L2-normalised transformer vectors, one per variant. Captures semantics, so an
    unseen paraphrase can still match.
``trigrams``
    Character trigram sets over the *phonetically folded* surface form. Captures
    orthography, so an unseen Hinglish spelling ("soonapaan") still matches a
    known variant ("sunnapan") even when the encoder is unsure.

Fusing the two with configurable weights is what makes grounding robust to the
two failure modes each channel has on its own.
"""

from __future__ import annotations

import re
import threading
from dataclasses import dataclass, field
from typing import Any

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.config import Settings, get_settings
from app.core.logging import get_logger
from app.db.models import TerminologyConcept, TerminologyVariant
from app.nlp.encoder import ModelRole, get_model_registry
from app.nlp.normalizer import content_tokens, fold_roman
from app.nlp.resources import get_linguistic_resources

logger = get_logger(__name__)

#: Character n-gram size for the orthographic channel. Trigrams are the standard
#: choice for short-string similarity: bigrams are too permissive, 4-grams too
#: brittle for 4-8 character Hindi words.
TRIGRAM_N = 3

#: Vowels removed to build a consonant skeleton. Latin-script only - see
#: :func:`skeleton_form`.
_VOWEL_RE = re.compile(r"[aeiou]")


def skeleton_form(folded: str, min_length: int = 3) -> str:
    """Consonant skeleton of an already-folded Latin-script string.

    Why a third representation exists
    ---------------------------------
    Romanised Indic spelling varies almost entirely in its *vowels*, because
    Devanagari's inherent vowel has no fixed romanisation and speakers delete or
    double it freely::

        जलन      -> "jalan", "jaln", "jlan", "jalna"
        सुन्नपन   -> "sunnapan", "sunnpan", "sunnpn", "sunpan"

    Consonants, by contrast, are stable. The existing folding rules collapse
    *doubled* vowels ("aa" -> "a") and aspirates ("bh" -> "b"), but they cannot
    repair a *dropped* vowel: "jalan" folds to "jalan" while "jaln" folds to
    "jaln", and their trigram overlap is only 0.62 - not enough to ground a
    concept. Comparing consonant skeletons instead makes all four spellings above
    identical, which is what lets an unseen misspelling reach the right concept
    without listing spellings anywhere.

    Guards, because this representation is deliberately lossy
    --------------------------------------------------------
    A skeleton discards information, so two unrelated short words can collapse
    together ("dard"/pain and "durd" would both give "drd"). Two guards contain
    that:

    * Per-word skeletons shorter than ``min_length`` are dropped, since a
      one- or two-consonant skeleton discriminates almost nothing.
    * The caller weights the skeleton channel *below* true orthographic
      agreement (see ``EXTRACTION_SKELETON_WEIGHT``), so a skeleton match lifts a
      genuine misspelling over the threshold but never counts as an exact match.

    Returns an empty string when nothing survives the guards, which the caller
    reads as "this channel has no opinion".
    """
    if not folded:
        return ""
    kept = []
    for word in folded.split():
        stripped = _VOWEL_RE.sub("", word)
        if len(stripped) >= min_length:
            kept.append(stripped)
    return " ".join(kept)


def character_ngrams(text: str, n: int = TRIGRAM_N) -> frozenset[str]:
    """Padded character n-grams of a string.

    Padding with sentinels makes prefixes and suffixes contribute, so "jalan"
    and "ajala" do not look identical.
    """
    if not text:
        return frozenset()
    padded = f"{'^' * (n - 1)}{text}{'$' * (n - 1)}"
    if len(padded) < n:
        return frozenset({padded})
    return frozenset(padded[index : index + n] for index in range(len(padded) - n + 1))


def dice_similarity(left: frozenset[str], right: frozenset[str]) -> float:
    """Sorensen-Dice coefficient over two n-gram sets, in ``[0, 1]``.

    Preferred over raw edit distance because it is length-normalised and cheap
    to compute for many pairs.
    """
    if not left or not right:
        return 0.0
    overlap = len(left & right)
    if overlap == 0:
        return 0.0
    return (2.0 * overlap) / (len(left) + len(right))


def orthographic_similarity(
    left_grams: frozenset[str],
    right_grams: frozenset[str],
    left_skeleton_grams: frozenset[str],
    right_skeleton_grams: frozenset[str],
    skeleton_weight: float,
) -> float:
    """Fused character similarity: literal agreement, or vowel-blind agreement.

    Takes the better of two views of the same pair:

    * trigram Dice on the folded forms - literal orthographic agreement;
    * trigram Dice on the consonant skeletons, scaled by ``skeleton_weight`` -
      agreement once unreliable vowels are discounted.

    ``max`` rather than a sum, because the two views are alternative *routes* to
    the same conclusion, not independent evidence to be added up. Scaling the
    skeleton route keeps a vowel-blind match ranked below a literal one, so exact
    spellings still win when both are available.

    This single function is the only place the skeleton channel is applied, so
    whole-string scoring and per-token alignment cannot drift apart.
    """
    literal = dice_similarity(left_grams, right_grams)
    if skeleton_weight <= 0.0 or not left_skeleton_grams or not right_skeleton_grams:
        return literal
    vowel_blind = skeleton_weight * dice_similarity(left_skeleton_grams, right_skeleton_grams)
    return max(literal, vowel_blind)


@dataclass(frozen=True, slots=True)
class ConceptRecord:
    """A groundable or reference-only clinical concept."""

    id: int
    concept_key: str
    entity_type: str
    label_en: str
    label_hi: str | None
    semantic_group: str | None
    description: str | None
    is_matchable: bool
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "concept_key": self.concept_key,
            "entity_type": self.entity_type,
            "label_en": self.label_en,
            "label_hi": self.label_hi,
            "semantic_group": self.semantic_group,
            "description": self.description,
        }


@dataclass(frozen=True, slots=True)
class VariantRecord:
    """One surface form of a concept, positioned in the embedding matrix."""

    row: int
    concept_key: str
    surface_form: str
    normalized_form: str
    folded_form: str
    language: str
    script: str
    variant_type: str
    weight: float
    trigrams: frozenset[str]
    #: Trigrams of the consonant skeleton (see :func:`skeleton_form`). Empty for
    #: Indic-script variants, whose vowels are written unambiguously and so need
    #: no vowel-blind channel, and for forms too short to skeletonise safely.
    skeleton_trigrams: frozenset[str]
    #: Number of content (non-stopword) tokens. Used for length compatibility:
    #: "pair" (1) must not match "nange pair chalna" (3) at full strength.
    content_length: int
    #: How this surface form was established. Grounding may exclude unverified
    #: forms, so the project never presents unattributed regional-language
    #: medical terminology as validated.
    verification: str = "unverified"
    verification_source: str | None = None


class TerminologyIndex:
    """Loaded terminology with both similarity channels prepared."""

    def __init__(
        self,
        *,
        concepts: dict[str, ConceptRecord],
        variants: list[VariantRecord],
        embeddings: np.ndarray,
        embedding_model: str,
        embedding_dim: int,
        terminology_version: str,
    ) -> None:
        self.concepts = concepts
        self.variants = variants
        self.embeddings = embeddings
        self.embedding_model = embedding_model
        self.embedding_dim = embedding_dim
        self.terminology_version = terminology_version
        self._variant_weights = np.array(
            [variant.weight for variant in variants], dtype="float32"
        )
        self._variant_content_lengths = np.array(
            [variant.content_length for variant in variants], dtype="float32"
        )

    # ------------------------------------------------------------------
    @property
    def variant_count(self) -> int:
        return len(self.variants)

    @property
    def matchable_concept_count(self) -> int:
        return sum(1 for concept in self.concepts.values() if concept.is_matchable)

    @property
    def variant_weights(self) -> np.ndarray:
        return self._variant_weights

    @property
    def variant_content_lengths(self) -> np.ndarray:
        """Content-token count per variant, aligned with the embedding rows."""
        return self._variant_content_lengths

    def concept(self, concept_key: str) -> ConceptRecord | None:
        return self.concepts.get(concept_key)

    def concepts_of_type(self, entity_type: str) -> list[ConceptRecord]:
        return [
            concept
            for concept in self.concepts.values()
            if concept.entity_type == entity_type and concept.is_matchable
        ]

    def stats(self) -> dict[str, Any]:
        by_type: dict[str, int] = {}
        for concept in self.concepts.values():
            if concept.is_matchable:
                by_type[concept.entity_type] = by_type.get(concept.entity_type, 0) + 1
        by_language: dict[str, int] = {}
        for variant in self.variants:
            by_language[variant.language] = by_language.get(variant.language, 0) + 1
        return {
            "terminology_version": self.terminology_version,
            "total_concepts": len(self.concepts),
            "matchable_concepts": self.matchable_concept_count,
            "variants": self.variant_count,
            "embedding_model": self.embedding_model,
            "embedding_dim": self.embedding_dim,
            "matchable_concepts_by_entity_type": dict(sorted(by_type.items())),
            "variants_by_language": dict(sorted(by_language.items())),
        }


def _decode_embedding(blob: bytes | None, dim: int | None) -> np.ndarray | None:
    """Turn stored ``float32`` bytes back into a vector."""
    if not blob or not dim:
        return None
    vector = np.frombuffer(blob, dtype="float32")
    if vector.size != dim:
        return None
    return vector


def build_terminology_index(
    session: Session, settings: Settings | None = None
) -> TerminologyIndex:
    """Load matchable concepts and variants and assemble the index.

    Variants whose stored embedding is missing or was produced by a different
    model are re-embedded on the fly, so switching ``RETRIEVAL_MODEL_NAME`` does
    not silently mix vector spaces - the single most dangerous failure mode for a
    similarity-based system.
    """
    settings = settings or get_settings()
    resources = get_linguistic_resources()

    rows = session.execute(
        select(TerminologyConcept)
        .where(TerminologyConcept.is_active.is_(True))
        .options(selectinload(TerminologyConcept.variants))
        .order_by(TerminologyConcept.concept_key)
    ).scalars()

    concepts: dict[str, ConceptRecord] = {}
    variant_rows: list[VariantRecord] = []
    vectors: list[np.ndarray | None] = []
    terminology_version = "unknown"

    expected_model = settings.effective_concept_model_name

    for concept in rows:
        terminology_version = concept.terminology_version or terminology_version
        concepts[concept.concept_key] = ConceptRecord(
            id=concept.id,
            concept_key=concept.concept_key,
            entity_type=concept.entity_type,
            label_en=concept.label_en,
            label_hi=concept.label_hi,
            semantic_group=concept.semantic_group,
            description=concept.description,
            is_matchable=concept.is_matchable,
            extra=dict(concept.extra_metadata or {}),
        )
        if not concept.is_matchable:
            continue
        for variant in concept.variants:
            folded = fold_roman(variant.normalized_form, resources.normalization)
            tokens = content_tokens(
                variant.normalized_form, resources.normalization.stopwords
            )
            variant_rows.append(
                VariantRecord(
                    row=len(variant_rows),
                    concept_key=concept.concept_key,
                    surface_form=variant.surface_form,
                    normalized_form=variant.normalized_form,
                    folded_form=folded,
                    language=variant.language,
                    script=variant.script,
                    variant_type=variant.variant_type,
                    weight=float(variant.weight),
                    trigrams=character_ngrams(folded or variant.normalized_form.lower()),
                    # Only Latin-script forms get a skeleton. The Indic scripts
                    # write every vowel explicitly, so their spelling does not
                    # carry the ambiguity the skeleton channel exists to absorb,
                    # and stripping Latin vowels from them is a no-op that would
                    # merely duplicate the literal channel.
                    skeleton_trigrams=(
                        character_ngrams(
                            skeleton_form(folded, settings.extraction_skeleton_min_chars)
                        )
                        if variant.script == "latin"
                        else frozenset()
                    ),
                    content_length=max(1, len(tokens)),
                    verification=variant.verification,
                    verification_source=variant.verification_source,
                )
            )
            stored = (
                _decode_embedding(variant.embedding, variant.embedding_dim)
                if variant.embedding_model == expected_model
                else None
            )
            vectors.append(stored)

    missing = [index for index, vector in enumerate(vectors) if vector is None]
    embedding_dim = 0
    if variant_rows:
        if missing:
            logger.info(
                "embedding terminology variants at index build time",
                extra={"missing": len(missing), "total": len(variant_rows), "model": expected_model},
            )
            encoder = get_model_registry().get_encoder(ModelRole.CONCEPT, settings)
            result = encoder.encode([variant_rows[index].normalized_form for index in missing])
            for position, index in enumerate(missing):
                vectors[index] = result.embeddings[position]
            embedding_dim = result.embedding_dim
        else:
            embedding_dim = int(vectors[0].shape[0]) if vectors and vectors[0] is not None else 0

    matrix = (
        np.vstack([vector for vector in vectors if vector is not None]).astype("float32", copy=False)
        if variant_rows
        else np.zeros((0, embedding_dim), dtype="float32")
    )

    index = TerminologyIndex(
        concepts=concepts,
        variants=variant_rows,
        embeddings=matrix,
        embedding_model=expected_model,
        embedding_dim=embedding_dim or int(matrix.shape[1]) if matrix.size else 0,
        terminology_version=terminology_version,
    )
    logger.info("terminology index built", extra=index.stats())
    return index


class TerminologyCache:
    """Caches the index per terminology version, rebuilding when it changes."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._index: TerminologyIndex | None = None
        self._key: str | None = None

    def get(self, session: Session, settings: Settings | None = None) -> TerminologyIndex:
        settings = settings or get_settings()
        # Cache key includes the concept model so switching encoders forces a
        # rebuild rather than reusing vectors from another space.
        key_probe = f"{settings.effective_concept_model_name}|{settings.resource_fingerprint()}"
        if self._index is not None and self._key == key_probe:
            return self._index
        with self._lock:
            if self._index is not None and self._key == key_probe:
                return self._index
            self._index = build_terminology_index(session, settings)
            self._key = key_probe
            return self._index

    def invalidate(self) -> None:
        with self._lock:
            self._index = None
            self._key = None


_cache = TerminologyCache()


def get_terminology_index(session: Session, settings: Settings | None = None) -> TerminologyIndex:
    """Cached terminology index."""
    return _cache.get(session, settings)


def invalidate_terminology_cache() -> None:
    """Force a rebuild on next access (used after re-ingesting terminology)."""
    _cache.invalidate()


__all__ = [
    "ConceptRecord",
    "TRIGRAM_N",
    "TerminologyCache",
    "TerminologyIndex",
    "VariantRecord",
    "build_terminology_index",
    "character_ngrams",
    "dice_similarity",
    "get_terminology_index",
    "invalidate_terminology_cache",
    "orthographic_similarity",
    "skeleton_form",
]
