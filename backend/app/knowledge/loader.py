"""Ingestion of YAML resources into the database.

What gets ingested
------------------
=======================  ===========================================
source                   destination tables
=======================  ===========================================
``knowledge/corpus``     ``knowledge_documents``, ``knowledge_chunks``
``knowledge/terminology``  ``terminology_concepts``, ``terminology_variants``
``knowledge/rules``      ``decision_rulesets``
=======================  ===========================================

Design properties that matter
-----------------------------
**Idempotent upserts.** Every row is keyed by a stable human-readable key
(``doc_key``, ``concept_key``, ``ruleset_key`` + ``version``). Re-running the
loader after editing YAML updates in place; it does not duplicate. That makes
"edit the knowledge, re-run one command" a safe workflow.

**Provenance is enforced, not encouraged.** A document whose ``source`` key is not
present in ``_sources.yaml`` is rejected with an error naming the document. This
is the mechanism behind the project rule that no medical claim may be
untraceable - it is impossible to add knowledge without a citation.

**Content-addressed skipping.** Each row stores a SHA-256 of its content. When the
content is unchanged, expensive work (re-chunking, re-embedding) is skipped, so a
reload after a typo fix takes a second rather than a minute.

**Embeddings are written with the model that produced them.** A chunk records
``embedding_model``; the retriever refuses to mix vector spaces.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.errors import ConfigurationError
from app.core.logging import get_logger
from app.db.models import (
    DecisionRuleset,
    KnowledgeChunk,
    KnowledgeDocument,
    TerminologyConcept,
    TerminologyVariant,
)
from app.nlp.encoder import ModelRole, get_model_registry
from app.nlp.resources import content_sha, get_linguistic_resources, load_yaml
from app.nlp.languages import script_of
from app.nlp.normalizer import normalize_text

logger = get_logger(__name__)

#: Accepted provenance levels for a terminology variant, strongest first.
#:
#: ``supervisor_validated``  confirmed by a native speaker on the project team,
#:                           citing the validated sentence it is attested in
#: ``published_instrument``  taken from a published, validated questionnaire
#: ``project_authored``      authored during development and exercised by the
#:                           labelled evaluation set, but not independently
#:                           validated by a native-speaker clinician
#: ``unverified``            accuracy NOT established by any of the above
#:
#: The distinction is load-bearing for research integrity: regional-language
#: clinical terms are only claimed as correct when something can be cited, and
#: ``/api/languages`` reports the mix per language so coverage is never
#: overstated.
_VERIFICATION_LEVELS: tuple[str, ...] = (
    "supervisor_validated",
    "published_instrument",
    "project_authored",
    "unverified",
)

#: Levels that count as "the surface form has been checked by a human against a
#: citable source". Used for the coverage figures reported by the API.
_ATTRIBUTED_LEVELS: frozenset[str] = frozenset(
    {"supervisor_validated", "published_instrument"}
)


def _infer_script(surface: str) -> str | None:
    """The script actually used by a surface form, or ``None`` if undetectable.

    Used to cross-check the ``script`` declared in the terminology file. Getting
    this wrong is silent and expensive: per-script gating means a Tamil form
    mislabelled ``telugu`` would simply never match any Tamil input.
    """
    script = script_of(surface)
    return str(script) if script is not None else None


#: Categories a knowledge document may declare. Keeps the corpus disciplined and
#: gives the UI a fixed set of filter values.
ALLOWED_CATEGORIES = frozenset(
    {
        "symptom",
        "risk_factor",
        "clinical_concept",
        "evaluation",
        "red_flag",
        "patient_education",
    }
)

ALLOWED_ENTITY_TYPES = frozenset(
    {
        "SYMPTOM",
        "BODY_LOCATION",
        "SEVERITY",
        "FREQUENCY",
        "TEMPORAL_PATTERN",
        "DURATION",
        "ONSET",
        "RISK_FACTOR",
        "MEDICAL_HISTORY",
        "AGGRAVATING_FACTOR",
        "RELIEVING_FACTOR",
        "RED_FLAG",
        "CLINICAL_CONCEPT",
    }
)


@dataclass(slots=True)
class IngestionReport:
    """Counts returned to the CLI and to ``/api/knowledge/status``."""

    documents_created: int = 0
    documents_updated: int = 0
    documents_unchanged: int = 0
    chunks_written: int = 0
    chunks_embedded: int = 0
    concepts_created: int = 0
    concepts_updated: int = 0
    variants_written: int = 0
    variants_embedded: int = 0
    rulesets_created: int = 0
    rulesets_updated: int = 0
    corpus_version: str = ""
    terminology_version: str = ""
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "documents_created": self.documents_created,
            "documents_updated": self.documents_updated,
            "documents_unchanged": self.documents_unchanged,
            "chunks_written": self.chunks_written,
            "chunks_embedded": self.chunks_embedded,
            "concepts_created": self.concepts_created,
            "concepts_updated": self.concepts_updated,
            "variants_written": self.variants_written,
            "variants_embedded": self.variants_embedded,
            "rulesets_created": self.rulesets_created,
            "rulesets_updated": self.rulesets_updated,
            "corpus_version": self.corpus_version,
            "terminology_version": self.terminology_version,
            "warnings": self.warnings,
        }


# ===========================================================================
# Chunking
# ===========================================================================
def chunk_text(text: str, max_chars: int, overlap_chars: int) -> list[tuple[int, int, str]]:
    """Split text into overlapping chunks that respect paragraph boundaries.

    Strategy: accumulate paragraphs until adding the next would exceed
    ``max_chars``, then emit. A paragraph longer than the limit on its own is
    hard-split with ``overlap_chars`` of carry-over so a sentence spanning the
    boundary is still retrievable from one of the two chunks.

    Returns ``(char_start, char_end, chunk_text)`` triples with offsets into the
    original document, so a retrieved chunk can be located in its source.
    """
    stripped = text.strip()
    if not stripped:
        return []
    if len(stripped) <= max_chars:
        start = text.find(stripped)
        return [(start, start + len(stripped), stripped)]

    chunks: list[tuple[int, int, str]] = []
    paragraphs: list[tuple[int, str]] = []
    cursor = 0
    for block in text.split("\n\n"):
        position = text.find(block, cursor)
        if position == -1:
            position = cursor
        paragraphs.append((position, block))
        cursor = position + len(block)

    buffer: list[tuple[int, str]] = []
    buffer_len = 0

    def flush() -> None:
        nonlocal buffer, buffer_len
        if not buffer:
            return
        start = buffer[0][0]
        body = "\n\n".join(part for _, part in buffer).strip()
        if body:
            chunks.append((start, start + len(body), body))
        buffer = []
        buffer_len = 0

    for position, paragraph in paragraphs:
        block = paragraph.strip()
        if not block:
            continue
        if len(block) > max_chars:
            flush()
            step = max_chars - overlap_chars
            for offset in range(0, len(block), step):
                piece = block[offset : offset + max_chars].strip()
                if piece:
                    chunks.append((position + offset, position + offset + len(piece), piece))
                if offset + max_chars >= len(block):
                    break
            continue
        if buffer_len + len(block) > max_chars:
            flush()
        buffer.append((position, block))
        buffer_len += len(block) + 2

    flush()
    return chunks


# ===========================================================================
# Corpus ingestion
# ===========================================================================
def _load_sources(corpus_dir: Path) -> tuple[dict[str, dict[str, Any]], str]:
    """Read ``_sources.yaml``: the registry every document must cite."""
    path = corpus_dir / "_sources.yaml"
    data = load_yaml(path)
    sources = data.get("sources") or {}
    if not sources:
        raise ConfigurationError(
            f"No sources declared in {path}; knowledge documents cannot be traced.",
            detail={"path": str(path)},
        )
    return sources, str(data.get("corpus_version", "unknown"))


def _as_date(value: Any) -> dt.date | None:
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    if isinstance(value, str):
        try:
            return dt.date.fromisoformat(value)
        except ValueError:
            return None
    return None


def ingest_corpus(
    session: Session, settings: Settings | None = None, report: IngestionReport | None = None
) -> IngestionReport:
    """Load knowledge documents, chunk them and embed the chunks."""
    settings = settings or get_settings()
    report = report or IngestionReport()
    corpus_dir = settings.knowledge_corpus_dir
    if not corpus_dir.exists():
        raise ConfigurationError(
            f"Knowledge corpus directory not found: {corpus_dir}",
            detail={"path": str(corpus_dir)},
        )

    sources, corpus_version = _load_sources(corpus_dir)
    report.corpus_version = corpus_version

    document_files = sorted(
        path for path in corpus_dir.glob("*.yaml") if not path.name.startswith("_")
    )
    if not document_files:
        raise ConfigurationError(
            f"No knowledge document files found in {corpus_dir}", detail={"path": str(corpus_dir)}
        )

    seen_keys: set[str] = set()
    pending_embedding: list[KnowledgeChunk] = []

    for path in document_files:
        data = load_yaml(path)
        for entry in data.get("documents") or []:
            doc_key = str(entry.get("doc_key", "")).strip()
            if not doc_key:
                raise ConfigurationError(
                    f"Knowledge document without doc_key in {path}", detail={"path": str(path)}
                )
            if doc_key in seen_keys:
                raise ConfigurationError(
                    f"Duplicate doc_key {doc_key!r} in {path}", detail={"doc_key": doc_key}
                )
            seen_keys.add(doc_key)

            category = str(entry.get("category", "")).strip()
            if category not in ALLOWED_CATEGORIES:
                raise ConfigurationError(
                    f"Document {doc_key!r} has unknown category {category!r}",
                    detail={"allowed": sorted(ALLOWED_CATEGORIES)},
                )

            source_key = str(entry.get("source", "")).strip()
            source = sources.get(source_key)
            if source is None:
                # This is the enforcement point for the traceability rule.
                raise ConfigurationError(
                    f"Document {doc_key!r} cites unknown source {source_key!r}. "
                    "Every knowledge item must reference a source declared in _sources.yaml.",
                    detail={"doc_key": doc_key, "known_sources": sorted(sources)},
                )

            content = str(entry.get("content", "")).strip()
            if not content:
                raise ConfigurationError(
                    f"Document {doc_key!r} has empty content", detail={"doc_key": doc_key}
                )

            sha = content_sha(content)
            document = session.execute(
                select(KnowledgeDocument).where(KnowledgeDocument.doc_key == doc_key)
            ).scalar_one_or_none()

            metadata = {
                "related_concepts": entry.get("related_concepts") or [],
                "source_key": source_key,
                "source_file": path.name,
                "license_note": source.get("license_note"),
            }

            fields = {
                "title": str(entry.get("title", doc_key)),
                "category": category,
                "content": content,
                "summary": (str(entry["summary"]).strip() if entry.get("summary") else None),
                "language": str(entry.get("language", "en")),
                "source_organization": str(source.get("organization", "")),
                "source_title": str(source.get("title", "")),
                "source_url": str(source.get("url", "")),
                "source_type": str(source.get("type", "unknown")),
                "source_citation": source.get("citation"),
                "source_identifier": source.get("identifier"),
                "publication_year": source.get("publication_year"),
                "retrieved_at": _as_date(source.get("retrieved_at")),
                "corpus_version": corpus_version,
                "content_sha": sha,
                "is_active": True,
                "extra_metadata": metadata,
            }

            if document is None:
                document = KnowledgeDocument(doc_key=doc_key, **fields)
                session.add(document)
                session.flush()
                report.documents_created += 1
                needs_rechunk = True
            else:
                needs_rechunk = document.content_sha != sha
                for key, value in fields.items():
                    setattr(document, key, value)
                session.flush()
                if needs_rechunk:
                    report.documents_updated += 1
                else:
                    report.documents_unchanged += 1

            expected_model = settings.retrieval_model_name
            stale_embeddings = session.execute(
                select(KnowledgeChunk)
                .where(KnowledgeChunk.document_id == document.id)
                .where(KnowledgeChunk.embedding_model.is_distinct_from(expected_model))
            ).scalars().first()
            # A document with no chunks at all must always be re-chunked. Testing
            # only for *stale* chunks misses the empty case: after a --reembed
            # clears the table, the staleness query returns nothing and an
            # unchanged content hash would skip the document forever, leaving
            # retrieval silently empty.
            chunk_count = session.scalar(
                select(func.count())
                .select_from(KnowledgeChunk)
                .where(KnowledgeChunk.document_id == document.id)
            )

            if not needs_rechunk and stale_embeddings is None and chunk_count:
                continue

            session.execute(
                delete(KnowledgeChunk).where(KnowledgeChunk.document_id == document.id)
            )
            for position, (start, end, body) in enumerate(
                chunk_text(
                    content,
                    settings.knowledge_chunk_max_chars,
                    settings.knowledge_chunk_overlap_chars,
                )
            ):
                chunk = KnowledgeChunk(
                    document_id=document.id,
                    chunk_index=position,
                    content=body,
                    char_start=start,
                    char_end=end,
                    content_sha=content_sha(body),
                )
                session.add(chunk)
                pending_embedding.append(chunk)
                report.chunks_written += 1

    session.flush()

    if pending_embedding:
        encoder = get_model_registry().get_encoder(ModelRole.RETRIEVAL, settings)
        # Chunks are embedded together with their document title: the title
        # carries topical signal that a mid-document passage may lack.
        payloads = [
            f"{chunk.document.title}\n{chunk.content}" if chunk.document else chunk.content
            for chunk in pending_embedding
        ]
        result = encoder.encode(payloads)
        for position, chunk in enumerate(pending_embedding):
            vector = result.embeddings[position]
            chunk.embedding = vector.astype("float32").tobytes()
            chunk.embedding_model = settings.retrieval_model_name
            chunk.embedding_revision = settings.retrieval_model_revision
            chunk.embedding_dim = int(vector.shape[0])
            report.chunks_embedded += 1
        session.flush()

    logger.info("corpus ingested", extra=report.to_dict())
    return report


# ===========================================================================
# Terminology ingestion
# ===========================================================================
def ingest_terminology(
    session: Session, settings: Settings | None = None, report: IngestionReport | None = None
) -> IngestionReport:
    """Load concepts and variants, embedding each variant surface form."""
    settings = settings or get_settings()
    report = report or IngestionReport()
    directory = settings.terminology_dir
    if not directory.exists():
        raise ConfigurationError(
            f"Terminology directory not found: {directory}", detail={"path": str(directory)}
        )

    resources = get_linguistic_resources()
    files = sorted(path for path in directory.glob("*.yaml") if not path.name.startswith("_"))
    if not files:
        raise ConfigurationError(f"No terminology files found in {directory}")

    seen: set[str] = set()
    pending: list[TerminologyVariant] = []
    terminology_version = "unknown"

    for path in files:
        data = load_yaml(path)
        terminology_version = str(data.get("terminology_version", terminology_version))
        # Provenance can be declared once per file for the bulk of its variants
        # and overridden per variant. This keeps the honesty guarantee explicit
        # without repeating the same level on several hundred entries.
        default_verification = str(data.get("default_verification", "unverified"))
        if default_verification not in _VERIFICATION_LEVELS:
            raise ConfigurationError(
                f"Unknown default_verification {default_verification!r} in {path}.",
                detail={"path": str(path), "allowed": list(_VERIFICATION_LEVELS)},
            )
        for entry in data.get("concepts") or []:
            concept_key = str(entry.get("concept_key", "")).strip()
            if not concept_key:
                raise ConfigurationError(f"Concept without concept_key in {path}")
            if concept_key in seen:
                raise ConfigurationError(
                    f"Duplicate concept_key {concept_key!r} in {path}",
                    detail={"concept_key": concept_key},
                )
            seen.add(concept_key)

            entity_type = str(entry.get("entity_type", "")).strip().upper()
            if entity_type not in ALLOWED_ENTITY_TYPES:
                raise ConfigurationError(
                    f"Concept {concept_key!r} has unknown entity_type {entity_type!r}",
                    detail={"allowed": sorted(ALLOWED_ENTITY_TYPES)},
                )

            is_matchable = bool(entry.get("matchable", True))
            variant_entries = entry.get("variants") or []
            if is_matchable and not variant_entries:
                report.warnings.append(
                    f"Concept {concept_key!r} is matchable but declares no variants; "
                    "it can never be grounded."
                )

            concept = session.execute(
                select(TerminologyConcept).where(TerminologyConcept.concept_key == concept_key)
            ).scalar_one_or_none()

            fields = {
                "entity_type": entity_type,
                "label_en": str(entry.get("label_en", concept_key)),
                "label_hi": entry.get("label_hi"),
                "semantic_group": entry.get("semantic_group"),
                "description": entry.get("description"),
                "external_code_system": entry.get("external_code_system"),
                "external_code": entry.get("external_code"),
                "terminology_version": terminology_version,
                "is_active": True,
                "is_matchable": is_matchable,
                "extra_metadata": entry.get("extra") or None,
            }
            if concept is None:
                concept = TerminologyConcept(concept_key=concept_key, **fields)
                session.add(concept)
                session.flush()
                report.concepts_created += 1
            else:
                for key, value in fields.items():
                    setattr(concept, key, value)
                session.flush()
                report.concepts_updated += 1

            expected_model = settings.effective_concept_model_name
            existing_variants = {
                variant.surface_form: variant
                for variant in session.execute(
                    select(TerminologyVariant).where(
                        TerminologyVariant.concept_id == concept.id
                    )
                ).scalars()
            }
            declared: set[str] = set()

            for variant_entry in variant_entries:
                surface = str(variant_entry.get("form", "")).strip()
                if not surface:
                    continue
                declared.add(surface)
                normalized = normalize_text(surface, resources.normalization).text
                declared_script = str(
                    variant_entry.get("script") or _infer_script(surface) or "latin"
                )
                verification = str(
                    variant_entry.get("verification", default_verification)
                )
                if verification not in _VERIFICATION_LEVELS:
                    raise ConfigurationError(
                        f"Unknown verification level {verification!r} for terminology "
                        f"variant {surface!r}.",
                        detail={
                            "variant": surface,
                            "allowed": list(_VERIFICATION_LEVELS),
                        },
                    )
                # A variant claiming validation must say by what. Without this the
                # honesty guarantee is unenforceable: anyone could mark a guessed
                # Telugu term as validated and nothing would object.
                source = variant_entry.get("verification_source")
                if verification in _ATTRIBUTED_LEVELS and not source:
                    raise ConfigurationError(
                        f"Terminology variant {surface!r} is marked {verification!r} but "
                        "has no verification_source. Validated terminology must cite "
                        "its source.",
                        detail={"variant": surface, "verification": verification},
                    )
                # The declared script must match the characters actually present,
                # so a copy-paste error cannot land a Tamil form under script:
                # telugu, where per-script gating would then never match it.
                actual_script = _infer_script(surface)
                if actual_script and actual_script != declared_script:
                    raise ConfigurationError(
                        f"Terminology variant {surface!r} declares script "
                        f"{declared_script!r} but its characters are {actual_script!r}.",
                        detail={
                            "variant": surface,
                            "declared": declared_script,
                            "detected": actual_script,
                        },
                    )
                variant_fields = {
                    "normalized_form": normalized,
                    "language": str(variant_entry.get("language", "hi")),
                    "script": declared_script,
                    "variant_type": str(variant_entry.get("type", "synonym")),
                    "weight": float(variant_entry.get("weight", 1.0)),
                    "verification": verification,
                    "verification_source": str(source) if source else None,
                }
                variant = existing_variants.get(surface)
                if variant is None:
                    variant = TerminologyVariant(
                        concept_id=concept.id, surface_form=surface, **variant_fields
                    )
                    session.add(variant)
                    pending.append(variant)
                else:
                    changed = variant.normalized_form != normalized
                    for key, value in variant_fields.items():
                        setattr(variant, key, value)
                    if changed or variant.embedding is None or variant.embedding_model != expected_model:
                        pending.append(variant)
                report.variants_written += 1

            # Remove variants that were deleted from the YAML.
            for surface, variant in existing_variants.items():
                if surface not in declared:
                    session.delete(variant)

    session.flush()
    report.terminology_version = terminology_version

    if pending:
        encoder = get_model_registry().get_encoder(ModelRole.CONCEPT, settings)
        result = encoder.encode([variant.normalized_form for variant in pending])
        for position, variant in enumerate(pending):
            vector = result.embeddings[position]
            variant.embedding = vector.astype("float32").tobytes()
            variant.embedding_model = settings.effective_concept_model_name
            variant.embedding_dim = int(vector.shape[0])
            report.variants_embedded += 1
        session.flush()

    logger.info(
        "terminology ingested",
        extra={
            "concepts_created": report.concepts_created,
            "concepts_updated": report.concepts_updated,
            "variants": report.variants_written,
            "variants_embedded": report.variants_embedded,
            "version": terminology_version,
        },
    )
    return report


# ===========================================================================
# Decision ruleset ingestion
# ===========================================================================
def ingest_decision_rules(
    session: Session, settings: Settings | None = None, report: IngestionReport | None = None
) -> IngestionReport:
    """Load the decision ruleset and mark exactly one version active."""
    settings = settings or get_settings()
    report = report or IngestionReport()
    path = settings.decision_rules_path
    data = load_yaml(path)

    ruleset_key = str(data.get("ruleset_key", "")).strip()
    version = str(data.get("version", "")).strip()
    if not ruleset_key or not version:
        raise ConfigurationError(
            f"Decision ruleset in {path} must declare ruleset_key and version",
            detail={"path": str(path)},
        )
    if not data.get("indicators"):
        raise ConfigurationError(f"Decision ruleset {ruleset_key!r} declares no indicators")
    if not data.get("recommendation_rules"):
        raise ConfigurationError(
            f"Decision ruleset {ruleset_key!r} declares no recommendation_rules"
        )

    sha = content_sha(path.read_text(encoding="utf-8"))
    should_activate = bool(data.get("is_active", True))

    existing = session.execute(
        select(DecisionRuleset)
        .where(DecisionRuleset.ruleset_key == ruleset_key)
        .where(DecisionRuleset.version == version)
    ).scalar_one_or_none()

    fields = {
        "name": str(data.get("name", ruleset_key)),
        "description": data.get("description"),
        "methodology": data.get("methodology"),
        "source_citations": data.get("source_citations") or [],
        "definition": data,
        "content_sha": sha,
    }

    if existing is None:
        existing = DecisionRuleset(ruleset_key=ruleset_key, version=version, **fields)
        session.add(existing)
        report.rulesets_created += 1
    else:
        for key, value in fields.items():
            setattr(existing, key, value)
        report.rulesets_updated += 1
    session.flush()

    if should_activate:
        # Exactly one active ruleset per key, so the engine never has to choose.
        for other in session.execute(
            select(DecisionRuleset).where(DecisionRuleset.ruleset_key == ruleset_key)
        ).scalars():
            other.is_active = other.id == existing.id
        session.flush()

    logger.info(
        "decision ruleset ingested",
        extra={"ruleset_key": ruleset_key, "version": version, "active": should_activate},
    )
    return report


def ingest_all(session: Session, settings: Settings | None = None) -> IngestionReport:
    """Ingest terminology, corpus and rules in dependency order.

    Terminology first: corpus documents reference concept keys, and warning about
    a dangling reference requires the concepts to exist.
    """
    settings = settings or get_settings()
    report = IngestionReport()
    ingest_terminology(session, settings, report)
    ingest_corpus(session, settings, report)
    ingest_decision_rules(session, settings, report)

    known = {
        key
        for (key,) in session.execute(select(TerminologyConcept.concept_key)).all()
    }
    for document in session.execute(select(KnowledgeDocument)).scalars():
        for concept_key in (document.extra_metadata or {}).get("related_concepts", []):
            if concept_key not in known:
                report.warnings.append(
                    f"Document {document.doc_key!r} references unknown concept "
                    f"{concept_key!r}; retrieval linking for it will be skipped."
                )
    return report


__all__ = [
    "ALLOWED_CATEGORIES",
    "ALLOWED_ENTITY_TYPES",
    "IngestionReport",
    "chunk_text",
    "ingest_all",
    "ingest_corpus",
    "ingest_decision_rules",
    "ingest_terminology",
]
