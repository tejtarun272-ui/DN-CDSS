"""Knowledge base, terminology and decision-ruleset endpoints.

These exist so the clinical content and the methodology are *inspectable* from
the UI. A reviewer can read every knowledge item with its citation, see the exact
Hindi/Hinglish vocabulary the system recognises, and read the scoring rules -
without access to the repository.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Path, Query

from app.api.deps import PaginationDep, SessionDep, SettingsDep
from app.schemas.common import Page
from app.schemas.knowledge import (
    KnowledgeDocumentDetail,
    KnowledgeDocumentSummary,
    KnowledgeStatus,
    TerminologyConceptOut,
)
from app.services import graph_service, knowledge_service

router = APIRouter(prefix="/knowledge", tags=["knowledge"])


@router.get(
    "",
    response_model=Page[KnowledgeDocumentSummary],
    summary="Browse knowledge documents",
)
def list_documents(
    session: SessionDep,
    pagination: PaginationDep,
    category: Annotated[
        str | None, Query(max_length=64, description="Filter by knowledge category.")
    ] = None,
    search: Annotated[
        str | None,
        Query(min_length=2, max_length=200, description="Substring search over title, summary and content."),
    ] = None,
    concept_key: Annotated[
        str | None,
        Query(max_length=128, description="Only documents linked to this terminology concept."),
    ] = None,
) -> Page[KnowledgeDocumentSummary]:
    """List knowledge documents with their source metadata."""
    items, total = knowledge_service.list_documents(
        session,
        limit=pagination.limit,
        offset=pagination.offset,
        category=category,
        search=search,
        concept_key=concept_key,
    )
    return Page[KnowledgeDocumentSummary](
        items=items, total=total, limit=pagination.limit, offset=pagination.offset
    )


@router.get(
    "/status",
    response_model=KnowledgeStatus,
    summary="Knowledge base readiness and composition",
)
def status(session: SessionDep, settings: SettingsDep) -> KnowledgeStatus:
    """Whether retrieval can run, plus counts by category, source and language."""
    return knowledge_service.knowledge_status(session, settings)


@router.get(
    "/concepts",
    response_model=list[TerminologyConceptOut],
    summary="Terminology concepts and variant counts",
)
def list_concepts(
    session: SessionDep,
    entity_type: Annotated[
        str | None, Query(max_length=32, description="Filter by annotation entity type.")
    ] = None,
    include_reference_only: Annotated[
        bool,
        Query(
            description=(
                "Include concepts that exist only to link knowledge documents and "
                "are never grounded from user text."
            )
        ),
    ] = False,
) -> list[TerminologyConceptOut]:
    """The recognised clinical vocabulary, so it can be audited."""
    return knowledge_service.list_concepts(
        session, entity_type=entity_type, matchable_only=not include_reference_only
    )


@router.get(
    "/graph",
    summary="Concept graph assembled from terminology, corpus and ruleset",
)
def concept_graph(
    session: SessionDep,
    entity_type: Annotated[
        str | None,
        Query(max_length=32, description="Restrict concept nodes to one entity type."),
    ] = None,
) -> dict[str, Any]:
    """The clinical vocabulary as a graph, with provenance on every edge.

    Declared before ``/{identifier}`` so the literal path is not captured by the
    document lookup route.

    Every edge states its ``kind`` and the resource it came from. No edge is
    inferred from embedding similarity - proximity in vector space is a property of
    the encoder, not a clinical fact.
    """
    return graph_service.build_concept_graph(session, entity_type=entity_type)


@router.get(
    "/ruleset",
    summary="Active decision-support ruleset",
    responses={404: {"description": "No active ruleset loaded."}},
)
def active_ruleset(session: SessionDep) -> dict[str, Any]:
    """The full declarative methodology currently in force, with its citations."""
    return knowledge_service.active_ruleset_detail(session)


@router.get(
    "/{identifier}",
    response_model=KnowledgeDocumentDetail,
    summary="Fetch one knowledge document",
    responses={404: {"description": "Document not found."}},
)
def get_document(
    identifier: Annotated[
        str, Path(description="Numeric id or stable doc_key.", max_length=128)
    ],
    session: SessionDep,
) -> KnowledgeDocumentDetail:
    """Full document text, chunk breakdown and citation."""
    return knowledge_service.get_document(session, identifier)


__all__ = ["router"]
