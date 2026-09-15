"""Read-side services for the knowledge base and terminology."""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.core.config import Settings, get_settings
from app.core.errors import ResourceNotFoundError
from app.db.models import (
    DecisionRuleset,
    KnowledgeChunk,
    KnowledgeDocument,
    TerminologyConcept,
    TerminologyVariant,
)
from app.schemas.common import SourceRef
from app.schemas.knowledge import (
    KnowledgeChunkOut,
    KnowledgeDocumentDetail,
    KnowledgeDocumentSummary,
    KnowledgeStatus,
    TerminologyConceptOut,
)


def _source_ref(document: KnowledgeDocument) -> SourceRef:
    metadata = document.extra_metadata or {}
    return SourceRef(
        organization=document.source_organization,
        title=document.source_title,
        url=document.source_url,
        type=document.source_type,
        citation=document.source_citation,
        identifier=document.source_identifier,
        publication_year=document.publication_year,
        retrieved_at=(document.retrieved_at.isoformat() if document.retrieved_at else None),
        license_note=metadata.get("license_note"),
    )


def list_documents(
    session: Session,
    *,
    limit: int = 50,
    offset: int = 0,
    category: str | None = None,
    search: str | None = None,
    concept_key: str | None = None,
) -> tuple[list[KnowledgeDocumentSummary], int]:
    """Browse the knowledge base with optional filters.

    ``search`` is a case-insensitive substring match over title, summary and
    content. ``ILIKE`` is used rather than a full-text index because the corpus is
    small; ``docs/KNOWLEDGE_BASE.md`` records ``pg_trgm`` as the scale-out path.
    """
    statement = select(KnowledgeDocument).where(KnowledgeDocument.is_active.is_(True))
    if category:
        statement = statement.where(KnowledgeDocument.category == category)
    if search:
        pattern = f"%{search.strip()}%"
        statement = statement.where(
            or_(
                KnowledgeDocument.title.ilike(pattern),
                KnowledgeDocument.summary.ilike(pattern),
                KnowledgeDocument.content.ilike(pattern),
            )
        )

    documents = list(
        session.execute(
            statement.options(selectinload(KnowledgeDocument.chunks)).order_by(
                KnowledgeDocument.category, KnowledgeDocument.doc_key
            )
        ).scalars()
    )

    # Concept filtering happens in Python because related_concepts lives in a
    # portable JSON column rather than a dialect-specific array type.
    if concept_key:
        documents = [
            document
            for document in documents
            if concept_key in (document.extra_metadata or {}).get("related_concepts", [])
        ]

    total = len(documents)
    window = documents[offset : offset + limit]
    return (
        [
            KnowledgeDocumentSummary(
                id=document.id,
                doc_key=document.doc_key,
                title=document.title,
                category=document.category,
                summary=document.summary,
                language=document.language,
                source=_source_ref(document),
                corpus_version=document.corpus_version,
                chunk_count=len(document.chunks),
                related_concepts=list(
                    (document.extra_metadata or {}).get("related_concepts", [])
                ),
            )
            for document in window
        ],
        total,
    )


def get_document(session: Session, identifier: str) -> KnowledgeDocumentDetail:
    """Fetch one document by numeric id or by ``doc_key``.

    Accepting both means the UI can link by the stable, human-readable key while
    internal references by id still work.
    """
    statement = select(KnowledgeDocument).options(selectinload(KnowledgeDocument.chunks))
    if identifier.isdigit():
        statement = statement.where(KnowledgeDocument.id == int(identifier))
    else:
        statement = statement.where(KnowledgeDocument.doc_key == identifier)

    document = session.execute(statement).scalar_one_or_none()
    if document is None:
        raise ResourceNotFoundError(
            f"Knowledge document {identifier!r} not found",
            detail={"identifier": identifier},
        )

    return KnowledgeDocumentDetail(
        id=document.id,
        doc_key=document.doc_key,
        title=document.title,
        category=document.category,
        summary=document.summary,
        language=document.language,
        source=_source_ref(document),
        corpus_version=document.corpus_version,
        chunk_count=len(document.chunks),
        related_concepts=list((document.extra_metadata or {}).get("related_concepts", [])),
        content=document.content,
        content_sha=document.content_sha,
        chunks=[
            KnowledgeChunkOut(
                id=chunk.id,
                chunk_index=chunk.chunk_index,
                content=chunk.content,
                char_start=chunk.char_start,
                char_end=chunk.char_end,
                embedding_model=chunk.embedding_model,
                embedding_dim=chunk.embedding_dim,
            )
            for chunk in sorted(document.chunks, key=lambda item: item.chunk_index)
        ],
        created_at=document.created_at,
        updated_at=document.updated_at,
    )


def knowledge_status(session: Session, settings: Settings | None = None) -> KnowledgeStatus:
    """Report whether retrieval can run, and describe the loaded knowledge.

    Used by the health endpoint and by the frontend to show a clear
    "knowledge base not initialised" state instead of an empty evidence list.
    """
    settings = settings or get_settings()

    document_count = session.execute(
        select(func.count()).select_from(KnowledgeDocument)
    ).scalar_one()
    active_count = session.execute(
        select(func.count())
        .select_from(KnowledgeDocument)
        .where(KnowledgeDocument.is_active.is_(True))
    ).scalar_one()
    chunk_count = session.execute(select(func.count()).select_from(KnowledgeChunk)).scalar_one()
    embedded_count = session.execute(
        select(func.count())
        .select_from(KnowledgeChunk)
        .where(KnowledgeChunk.embedding.is_not(None))
    ).scalar_one()

    categories = {
        str(key): int(value)
        for key, value in session.execute(
            select(KnowledgeDocument.category, func.count())
            .where(KnowledgeDocument.is_active.is_(True))
            .group_by(KnowledgeDocument.category)
            .order_by(KnowledgeDocument.category)
        ).all()
    }
    organizations = {
        str(key): int(value)
        for key, value in session.execute(
            select(KnowledgeDocument.source_organization, func.count())
            .where(KnowledgeDocument.is_active.is_(True))
            .group_by(KnowledgeDocument.source_organization)
            .order_by(func.count().desc())
        ).all()
    }
    embedding_models = {
        str(key or "none"): int(value)
        for key, value in session.execute(
            select(KnowledgeChunk.embedding_model, func.count()).group_by(
                KnowledgeChunk.embedding_model
            )
        ).all()
    }
    corpus_versions = [
        str(value)
        for (value,) in session.execute(
            select(KnowledgeDocument.corpus_version).distinct()
        ).all()
    ]

    concept_total = session.execute(
        select(func.count()).select_from(TerminologyConcept)
    ).scalar_one()
    matchable_total = session.execute(
        select(func.count())
        .select_from(TerminologyConcept)
        .where(TerminologyConcept.is_matchable.is_(True))
    ).scalar_one()
    variant_total = session.execute(
        select(func.count()).select_from(TerminologyVariant)
    ).scalar_one()
    variants_by_language = {
        str(key): int(value)
        for key, value in session.execute(
            select(TerminologyVariant.language, func.count()).group_by(
                TerminologyVariant.language
            )
        ).all()
    }
    concepts_by_type = {
        str(key): int(value)
        for key, value in session.execute(
            select(TerminologyConcept.entity_type, func.count())
            .where(TerminologyConcept.is_matchable.is_(True))
            .group_by(TerminologyConcept.entity_type)
        ).all()
    }
    terminology_versions = [
        str(value)
        for (value,) in session.execute(
            select(TerminologyConcept.terminology_version).distinct()
        ).all()
    ]

    ruleset = session.execute(
        select(DecisionRuleset).where(DecisionRuleset.is_active.is_(True))
    ).scalars().first()
    ruleset_payload: dict[str, Any] | None = None
    if ruleset is not None:
        ruleset_payload = {
            "ruleset_key": ruleset.ruleset_key,
            "version": ruleset.version,
            "name": ruleset.name,
            "indicator_count": len(ruleset.definition.get("indicators", [])),
            "scored_indicator_count": sum(
                1
                for item in ruleset.definition.get("indicators", [])
                if float(item.get("points", 0)) > 0
            ),
            "max_score": sum(
                float(item.get("points", 0))
                for item in ruleset.definition.get("indicators", [])
            ),
            "source_citations": ruleset.source_citations or [],
        }

    ready = embedded_count > 0 and ruleset is not None and matchable_total > 0
    message: str | None = None
    if not ready:
        missing: list[str] = []
        if embedded_count == 0:
            missing.append("no embedded knowledge chunks")
        if matchable_total == 0:
            missing.append("no matchable terminology concepts")
        if ruleset is None:
            missing.append("no active decision ruleset")
        message = (
            "Knowledge base is not initialised ("
            + ", ".join(missing)
            + "). Run: python scripts/init_knowledge.py"
        )

    return KnowledgeStatus(
        ready=ready,
        document_count=int(document_count),
        active_document_count=int(active_count),
        chunk_count=int(chunk_count),
        embedded_chunk_count=int(embedded_count),
        corpus_versions=corpus_versions,
        categories=categories,
        source_organizations=organizations,
        embedding_models=embedding_models,
        terminology={
            "versions": terminology_versions,
            "total_concepts": int(concept_total),
            "matchable_concepts": int(matchable_total),
            "variants": int(variant_total),
            "variants_by_language": variants_by_language,
            "matchable_concepts_by_entity_type": concepts_by_type,
        },
        active_ruleset=ruleset_payload,
        message=message,
    )


def list_concepts(
    session: Session,
    *,
    entity_type: str | None = None,
    matchable_only: bool = True,
) -> list[TerminologyConceptOut]:
    """List terminology concepts with variant counts.

    Surfaced in the UI so a reviewer can see exactly which Hindi, Hinglish and
    English forms the system is able to recognise - the vocabulary is auditable
    rather than hidden inside the model.
    """
    statement = select(TerminologyConcept).options(
        selectinload(TerminologyConcept.variants)
    )
    if entity_type:
        statement = statement.where(TerminologyConcept.entity_type == entity_type.upper())
    if matchable_only:
        statement = statement.where(TerminologyConcept.is_matchable.is_(True))

    concepts = session.execute(
        statement.order_by(TerminologyConcept.entity_type, TerminologyConcept.concept_key)
    ).scalars()

    output: list[TerminologyConceptOut] = []
    for concept in concepts:
        by_language: dict[str, int] = {}
        for variant in concept.variants:
            by_language[variant.language] = by_language.get(variant.language, 0) + 1
        output.append(
            TerminologyConceptOut(
                concept_key=concept.concept_key,
                entity_type=concept.entity_type,
                label_en=concept.label_en,
                label_hi=concept.label_hi,
                semantic_group=concept.semantic_group,
                description=concept.description,
                is_matchable=concept.is_matchable,
                variant_count=len(concept.variants),
                variants_by_language=dict(sorted(by_language.items())),
            )
        )
    return output


def active_ruleset_detail(session: Session) -> dict[str, Any]:
    """Full active ruleset, so the methodology can be inspected in the UI."""
    ruleset = session.execute(
        select(DecisionRuleset).where(DecisionRuleset.is_active.is_(True))
    ).scalars().first()
    if ruleset is None:
        raise ResourceNotFoundError(
            "No active decision ruleset is loaded",
            detail={"hint": "Run python scripts/init_knowledge.py"},
        )
    definition = ruleset.definition or {}
    return {
        "ruleset_key": ruleset.ruleset_key,
        "version": ruleset.version,
        "name": ruleset.name,
        "description": ruleset.description,
        "methodology": ruleset.methodology,
        "source_citations": ruleset.source_citations or [],
        "content_sha": ruleset.content_sha,
        "indicators": definition.get("indicators", []),
        "evidence_strength_bands": definition.get("evidence_strength_bands", []),
        "categories": definition.get("categories", []),
        "recommendation_rules": definition.get("recommendation_rules", []),
        "modifiers": definition.get("modifiers", []),
        "red_flags": definition.get("red_flags", []),
        "scoring": definition.get("scoring", {}),
        "standing_limitations": definition.get("standing_limitations", []),
        "safety": definition.get("safety", {}),
        "created_at": ruleset.created_at.isoformat(),
    }


__all__ = [
    "active_ruleset_detail",
    "get_document",
    "knowledge_status",
    "list_concepts",
    "list_documents",
]
