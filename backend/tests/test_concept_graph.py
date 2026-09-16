"""Concept graph tests.

The risk this feature carries is fabrication of a different kind from the rest of
the project: a graph *looks* authoritative, and an edge drawn between two concepts
reads as a clinical claim. So the assertions here are mostly about provenance -
every edge must trace to a resource in this repository, and nothing may be inferred.

Run against the seeded database so the graph is built from the real terminology,
corpus and ruleset rather than a fixture that could drift from them.
"""

from __future__ import annotations

import pytest

from app.db.session import session_scope
from app.services.graph_service import MAX_EDGES, build_concept_graph


@pytest.fixture
def graph(seeded_database: None, settings):
    with session_scope(settings) as session:
        return build_concept_graph(session)


@pytest.mark.slow
class TestGraphIntegrity:
    def test_graph_is_not_empty(self, graph) -> None:
        # If this fails the terminology or corpus did not load, and every other
        # assertion below would pass trivially.
        assert graph["nodes"], "no concept nodes were produced"
        assert graph["edges"], "no relationships were produced"

    def test_every_edge_connects_two_returned_nodes(self, graph) -> None:
        keys = {node["concept_key"] for node in graph["nodes"]}
        for edge in graph["edges"]:
            assert edge["source"] in keys, f"edge source {edge['source']} is not a node"
            assert edge["target"] in keys, f"edge target {edge['target']} is not a node"

    def test_no_self_edges(self, graph) -> None:
        for edge in graph["edges"]:
            assert edge["source"] != edge["target"]

    def test_no_duplicate_undirected_pairs_within_a_kind(self, graph) -> None:
        seen = set()
        for edge in graph["edges"]:
            pair = tuple(sorted((edge["source"], edge["target"]))) + (edge["kind"],)
            assert pair not in seen, f"duplicate edge {pair}"
            seen.add(pair)

    def test_edge_count_is_bounded(self, graph) -> None:
        assert len(graph["edges"]) <= MAX_EDGES

    def test_no_isolated_nodes(self, graph) -> None:
        # Unconnected dots are noise; the builder drops them.
        connected = {edge["source"] for edge in graph["edges"]}
        connected |= {edge["target"] for edge in graph["edges"]}
        for node in graph["nodes"]:
            assert node["concept_key"] in connected


@pytest.mark.slow
class TestProvenance:
    """The core guarantee: an edge exists because a resource says so."""

    def test_every_edge_carries_evidence(self, graph) -> None:
        for edge in graph["edges"]:
            assert edge["evidence"], f"edge {edge['source']}->{edge['target']} has no evidence"
            assert all(str(item).strip() for item in edge["evidence"])

    def test_every_edge_kind_is_declared(self, graph) -> None:
        declared = {kind["kind"] for kind in graph["edge_kinds"]}
        for edge in graph["edges"]:
            # An undeclared kind would render with no legend entry and no stated
            # strength, so the reader could not tell sourced from inferred.
            assert edge["kind"] in declared, f"undeclared edge kind {edge['kind']}"

    def test_every_kind_declares_its_strength(self, graph) -> None:
        for kind in graph["edge_kinds"]:
            assert kind["strength"] in {"sourced", "classification"}
            assert kind["description"]

    def test_co_documented_edges_cite_document_keys(self, seeded_database, settings) -> None:
        from sqlalchemy import select

        from app.db.models import KnowledgeDocument

        with session_scope(settings) as session:
            graph = build_concept_graph(session)
            real_keys = set(
                session.execute(select(KnowledgeDocument.doc_key)).scalars().all()
            )

        co_documented = [e for e in graph["edges"] if e["kind"] == "co_documented"]
        assert co_documented, "expected at least one document-sourced relationship"
        for edge in co_documented:
            for doc_key in edge["evidence"]:
                # A citation that does not resolve to a real document would be
                # worse than no citation.
                assert doc_key in real_keys, f"edge cites unknown document {doc_key}"

    def test_screening_edges_cite_the_active_ruleset(self, graph) -> None:
        scoring = [e for e in graph["edges"] if e["kind"] == "scores_screening_item"]
        assert scoring, "expected concepts to be linked to screening items"
        for edge in scoring:
            assert edge["target"].startswith("screening_item.")
            # Versioned, so a reader knows which ruleset drew the line.
            assert any("v" in str(item) for item in edge["evidence"])

    def test_provenance_statement_disclaims_inference(self, graph) -> None:
        # Embedding proximity is a property of the encoder, not a clinical fact.
        assert "embedding" in graph["provenance"].lower()

    def test_no_edge_kind_implies_causation(self, graph) -> None:
        for kind in graph["edge_kinds"]:
            text = f"{kind['label']} {kind['description']}".lower()
            for forbidden in ("causes", "leads to", "results in", "predicts"):
                assert forbidden not in text, (
                    f"edge kind {kind['kind']} implies causation: {text!r}"
                )


@pytest.mark.slow
class TestFiltering:
    def test_entity_type_filter_keeps_the_graph_consistent(
        self, seeded_database, settings
    ) -> None:
        with session_scope(settings) as session:
            filtered = build_concept_graph(session, entity_type="SYMPTOM")

        keys = {node["concept_key"] for node in filtered["nodes"]}
        # Screening items are retained deliberately, because "which symptoms score
        # which item" is the usual reason to filter to symptoms.
        assert all(
            node["entity_type"] in {"SYMPTOM", "SCREENING_ITEM"} for node in filtered["nodes"]
        )
        for edge in filtered["edges"]:
            assert edge["source"] in keys and edge["target"] in keys

    def test_unknown_entity_type_yields_an_empty_graph_not_an_error(
        self, seeded_database, settings
    ) -> None:
        with session_scope(settings) as session:
            empty = build_concept_graph(session, entity_type="NOT_A_REAL_TYPE")
        # Screening items survive the filter but have nothing to connect to, so the
        # isolated-node rule empties the graph. It must not raise.
        assert empty["nodes"] == [] or all(
            node["entity_type"] == "SCREENING_ITEM" for node in empty["nodes"]
        )
