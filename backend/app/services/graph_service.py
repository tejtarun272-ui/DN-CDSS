"""Concept graph assembled from data the project already holds.

Why a graph endpoint rather than a diagram
------------------------------------------
A hand-drawn "diabetes -> neuropathy -> burning" diagram would be a picture of what
someone believes, redrawn by hand whenever the terminology changes. This builds the
graph from three sources that already exist and are already reviewed, so the picture
cannot drift from the system's actual vocabulary:

``terminology`` (knowledge/terminology/*.yaml)
    Supplies the nodes - every matchable concept - plus its entity type, semantic
    group and how many surface forms it has.

``knowledge corpus`` (knowledge/corpus/*.yaml, ``related_concepts``)
    Supplies the strongest edges. When one sourced document lists two concepts as
    related, that co-mention is a relationship somebody wrote down in a citable
    document, and the edge carries the document key so a reader can check it.

``decision ruleset`` (knowledge/rules/decision_rules.yaml)
    Supplies which concepts feed which screening item, which is what connects the
    vocabulary to the instrument.

Every edge therefore has a ``kind`` and an ``evidence`` list. Nothing here asserts a
clinical relationship on its own authority: if an edge exists, some reviewed
resource in this repository put those two concepts together, and the payload says
which one.

What this deliberately does NOT do
----------------------------------
* No inferred edges. There is no "these embeddings are close, so draw a line" -
  cosine proximity between two concept vectors is a property of the encoder, not a
  clinical fact, and drawing it would manufacture relationships.
* No severity, causality or direction. A co-mention is symmetric and says only
  "documented together". Rendering it as "causes" would be fabrication.
* No layout. Coordinates are the frontend's problem; this returns topology.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.logging import get_logger
from app.db.models import (
    DecisionRuleset,
    KnowledgeDocument,
    TerminologyConcept,
)

logger = get_logger(__name__)

#: Cap on returned edges. A fully connected semantic group of 8 concepts is 28
#: edges; several groups plus co-mentions stays well under this, but the bound stops
#: a future terminology expansion from shipping a payload no browser can lay out.
MAX_EDGES = 600


def _concept_nodes(session: Session) -> dict[str, dict[str, Any]]:
    """Every active concept, keyed by concept_key."""
    rows = session.execute(
        select(TerminologyConcept)
        .where(TerminologyConcept.is_active.is_(True))
        .options(selectinload(TerminologyConcept.variants))
        .order_by(TerminologyConcept.concept_key)
    ).scalars()

    nodes: dict[str, dict[str, Any]] = {}
    for concept in rows:
        nodes[concept.concept_key] = {
            "concept_key": concept.concept_key,
            "label_en": concept.label_en,
            "label_hi": concept.label_hi,
            "entity_type": concept.entity_type,
            "semantic_group": concept.semantic_group,
            "description": concept.description,
            "is_matchable": concept.is_matchable,
            # Node weight in the UI: a concept with 30 recognised surface forms is
            # more central to the vocabulary than one with 2.
            "variant_count": len(concept.variants),
            "languages": sorted({variant.language for variant in concept.variants}),
        }
    return nodes


def _document_edges(
    session: Session, known: set[str]
) -> tuple[list[dict[str, Any]], dict[str, list[dict[str, str]]]]:
    """Co-mention edges from the knowledge corpus, plus concept -> documents.

    Two concepts listed together in one document's ``related_concepts`` get an edge
    carrying that document's key and title. Concepts a document names but the
    terminology does not define are skipped rather than invented as nodes.
    """
    documents = session.execute(
        select(KnowledgeDocument).where(KnowledgeDocument.is_active.is_(True))
    ).scalars()

    pair_evidence: dict[tuple[str, str], list[dict[str, str]]] = defaultdict(list)
    by_concept: dict[str, list[dict[str, str]]] = defaultdict(list)

    for document in documents:
        related = [
            key
            for key in ((document.extra_metadata or {}).get("related_concepts") or [])
            if key in known
        ]
        reference = {
            "doc_key": document.doc_key,
            "title": document.title,
            "organization": document.source_organization,
        }
        for key in related:
            by_concept[key].append(reference)

        # Unordered pairs, so an edge is recorded once regardless of list order.
        for index, left in enumerate(related):
            for right in related[index + 1 :]:
                pair = (left, right) if left < right else (right, left)
                pair_evidence[pair].append(reference)

    edges = [
        {
            "source": left,
            "target": right,
            "kind": "co_documented",
            "weight": len(evidence),
            "evidence": [item["doc_key"] for item in evidence],
            "label": f"Documented together in {len(evidence)} source"
            f"{'' if len(evidence) == 1 else 's'}",
        }
        for (left, right), evidence in pair_evidence.items()
    ]
    return edges, dict(by_concept)


def _semantic_group_edges(nodes: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Edges between concepts the terminology places in the same semantic group.

    Weaker than a co-mention and labelled as such: sharing a group means the
    terminology classifies them together (both "sensory_positive", say), not that a
    document relates them.
    """
    grouped: dict[str, list[str]] = defaultdict(list)
    for key, node in nodes.items():
        group = node.get("semantic_group")
        # Only matchable concepts, and only real groups - `None` is not a group and
        # linking every ungrouped concept to every other would be noise.
        if group and node.get("is_matchable"):
            grouped[group].append(key)

    edges: list[dict[str, Any]] = []
    for group, members in grouped.items():
        for index, left in enumerate(sorted(members)):
            for right in sorted(members)[index + 1 :]:
                edges.append(
                    {
                        "source": left,
                        "target": right,
                        "kind": "same_semantic_group",
                        "weight": 1,
                        "evidence": [group],
                        "label": f"Both classified as {group.replace('_', ' ')}",
                    }
                )
    return edges


def _screening_edges(
    session: Session, known: set[str]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Concept -> screening item edges, and the item nodes they point at.

    The ruleset is the only place that connects this vocabulary to the published
    instrument, so these edges are what make the graph explain the assessment rather
    than just describe a word list.
    """
    ruleset = session.execute(
        select(DecisionRuleset)
        .where(DecisionRuleset.is_active.is_(True))
        .order_by(DecisionRuleset.id.desc())
    ).scalars().first()
    if ruleset is None:
        return [], []

    definition = ruleset.definition or {}
    item_nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []

    for indicator in definition.get("indicators") or []:
        key = indicator.get("key")
        concepts = [value for value in (indicator.get("concepts") or []) if value in known]
        if not key or not concepts:
            continue
        node_id = f"screening_item.{key}"
        item_nodes.append(
            {
                "concept_key": node_id,
                "label_en": indicator.get("label_en") or key,
                "label_hi": indicator.get("label_hi"),
                "entity_type": "SCREENING_ITEM",
                "semantic_group": "screening_instrument",
                "description": indicator.get("rationale"),
                "is_matchable": False,
                "variant_count": 0,
                "languages": [],
                "instrument_item": indicator.get("instrument_item"),
            }
        )
        for concept_key in concepts:
            edges.append(
                {
                    "source": concept_key,
                    "target": node_id,
                    "kind": "scores_screening_item",
                    "weight": 2,
                    "evidence": [f"{ruleset.ruleset_key} v{ruleset.version}"],
                    "label": "Contributes to this screening item",
                }
            )
    return edges, item_nodes


def build_concept_graph(
    session: Session, *, entity_type: str | None = None
) -> dict[str, Any]:
    """Assemble the concept graph.

    ``entity_type`` narrows the concept nodes (e.g. only ``SYMPTOM``); edges are
    then restricted to surviving nodes, so the result is always internally
    consistent rather than containing edges to nodes that were filtered out.
    """
    nodes = _concept_nodes(session)
    known = set(nodes)

    document_edges, documents_by_concept = _document_edges(session, known)
    screening_edges, item_nodes = _screening_edges(session, known)
    group_edges = _semantic_group_edges(nodes)

    for node in item_nodes:
        nodes[node["concept_key"]] = node
    for key, references in documents_by_concept.items():
        nodes[key]["documents"] = references

    if entity_type:
        wanted = entity_type.upper()
        nodes = {
            key: node
            for key, node in nodes.items()
            # Screening items are kept when filtering symptoms, because the point of
            # the filter is usually "show me symptoms and what they score".
            if node["entity_type"] in (wanted, "SCREENING_ITEM")
        }

    surviving = set(nodes)
    # Co-mentions first: they are the best-evidenced edges, so if the cap bites, the
    # weakest (group) edges are what get dropped.
    ordered = [
        edge
        for edge in [*document_edges, *screening_edges, *group_edges]
        if edge["source"] in surviving and edge["target"] in surviving
    ]
    truncated = len(ordered) > MAX_EDGES
    edges = ordered[:MAX_EDGES]

    # Drop nodes nothing connects to, so the canvas is not full of lone dots.
    connected = {edge["source"] for edge in edges} | {edge["target"] for edge in edges}

    notes: list[str] = []
    if truncated:
        notes.append(
            f"Showing the {MAX_EDGES} best-evidenced relationships of {len(ordered)}."
        )
    if not document_edges:
        notes.append(
            "No knowledge document lists two defined concepts together, so there are "
            "no source-documented relationships to draw."
        )

    graph = {
        "nodes": [
            node for key, node in sorted(nodes.items()) if key in connected
        ],
        "edges": edges,
        "edge_kinds": [
            {
                "kind": "co_documented",
                "label": "Documented together",
                "description": "One sourced knowledge document lists both concepts as related.",
                "strength": "sourced",
            },
            {
                "kind": "scores_screening_item",
                "label": "Scores a screening item",
                "description": "The active decision ruleset maps this concept onto that instrument item.",
                "strength": "sourced",
            },
            {
                "kind": "same_semantic_group",
                "label": "Same semantic group",
                "description": "The terminology classifies both concepts in the same group. A classification, not a documented relationship.",
                "strength": "classification",
            },
        ],
        "notes": notes,
        "provenance": (
            "Nodes come from the terminology resource; edges come from knowledge-base "
            "documents, the active decision ruleset and terminology grouping. No edge "
            "is inferred from model embeddings."
        ),
    }
    logger.info(
        "concept graph built",
        extra={"nodes": len(graph["nodes"]), "edges": len(edges), "entity_type": entity_type},
    )
    return graph


__all__ = ["MAX_EDGES", "build_concept_graph"]
