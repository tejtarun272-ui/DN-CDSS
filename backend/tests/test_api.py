"""API contract, error handling and the end-to-end acceptance test.

These tests run the *real* pipeline: real transformer inference, real retrieval over
the ingested knowledge base, real database writes. Nothing is mocked, because the
purpose of the suite is to prove the system works rather than that its mocks agree
with each other.

Marked ``slow`` where a model load is involved so ``pytest -m "not slow"`` stays
fast during development.
"""

from __future__ import annotations

import pytest

# The full-pipeline tests need the seeded knowledge base and a loaded encoder.
pytestmark = pytest.mark.usefixtures("seeded_database")

ACCEPTANCE_TEXT = (
    "मेरे पैरों में पिछले तीन महीने से जलन और सुन्नपन है। "
    "रात में ज्यादा होता है और मुझे कई सालों से डायबिटीज है।"
)


class TestHealthAndMeta:
    def test_liveness_touches_no_dependency(self, client, api) -> None:
        response = client.get(f"{api}/health/live")
        assert response.status_code == 200
        assert response.json() == {"status": "ok"}

    def test_health_reports_every_component(self, client, api) -> None:
        response = client.get(f"{api}/health")
        assert response.status_code == 200
        payload = response.json()
        names = {component["name"] for component in payload["components"]}
        assert {"database", "knowledge_base", "models"} <= names
        assert payload["status"] in {"ok", "degraded"}

    def test_readiness_is_satisfied_after_seeding(self, client, api) -> None:
        response = client.get(f"{api}/health/ready")
        assert response.status_code == 200
        assert response.json()["status"] == "ready"

    def test_meta_supplies_identity_and_disclaimer(self, client, api) -> None:
        response = client.get(f"{api}/meta")
        assert response.status_code == 200
        payload = response.json()
        assert payload["app_name"]
        assert payload["disclaimer_en"]
        assert payload["input_min_chars"] < payload["input_max_chars"]
        assert payload["example_inputs"]
        assert payload["supported_languages"]

    def test_request_id_header_is_returned(self, client, api) -> None:
        response = client.get(f"{api}/health/live")
        assert response.headers.get("X-Request-ID")

    def test_supplied_request_id_is_echoed(self, client, api) -> None:
        response = client.get(f"{api}/health/live", headers={"X-Request-ID": "trace-abc"})
        assert response.headers["X-Request-ID"] == "trace-abc"


class TestInputValidation:
    @pytest.mark.parametrize(
        "payload",
        [
            {"text": ""},
            {"text": "   "},
            {},
            {"nottext": "hello"},
            {"text": "ab"},
            {"text": "x" * 50_000},
            {"text": "valid text here", "unexpected_field": 1},
        ],
    )
    def test_bad_input_is_rejected_with_a_safe_message(self, client, api, payload) -> None:
        response = client.post(f"{api}/assessment", json=payload)
        assert response.status_code == 422
        body = response.json()
        assert "error" in body
        assert body["error"]["code"] in {"invalid_request", "invalid_input"}
        assert body["error"]["message"]
        # A user must never see a traceback.
        assert "Traceback" not in response.text

    def test_missing_assessment_is_404(self, client, api) -> None:
        response = client.get(f"{api}/assessment/00000000-0000-0000-0000-000000000000")
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "not_found"

    def test_malformed_uuid_is_422(self, client, api) -> None:
        response = client.get(f"{api}/assessment/not-a-uuid")
        assert response.status_code == 422

    def test_unknown_route_returns_the_error_envelope(self, client, api) -> None:
        response = client.get(f"{api}/does-not-exist")
        assert response.status_code == 404
        assert "error" in response.json()


@pytest.mark.slow
class TestAcceptance:
    """The core end-to-end requirement, exercised through HTTP."""

    def test_hindi_input_produces_a_complete_grounded_assessment(self, client, api) -> None:
        response = client.post(f"{api}/assessment", json={"text": ACCEPTANCE_TEXT})
        assert response.status_code == 201
        payload = response.json()

        # 1-3: accepted, validated, language identified
        assert payload["status"] == "completed"
        assert payload["language"]["language"] == "hindi"
        assert payload["language"]["reason"]

        # 4: real transformer tokenisation
        telemetry = payload["telemetry"]
        assert telemetry["subword_tokens"], "no subword tokens recorded"
        assert telemetry["candidate_span_count"] > 0
        assert telemetry["embedded_span_count"] > 0
        assert telemetry["inference_latency_ms"] > 0

        # 5-7: extraction and normalisation to concepts
        concepts = {entity["concept_key"] for entity in payload["entities"]}
        assert "symptom.burning" in concepts
        assert "symptom.numbness" in concepts
        assert "body_location.foot" in concepts
        assert "risk_factor.diabetes" in concepts
        assert "temporal_pattern.nocturnal" in concepts

        # duration parsed compositionally to a value
        durations = {round(item["duration_days"]) for item in payload["durations"]}
        assert 91 in durations, f"expected a ~3 month duration, got {durations}"

        # offsets must index the submitted text
        for entity in payload["entities"]:
            start, end = entity["char_start"], entity["char_end"]
            assert payload["input_text"][start:end] == entity["mention_text"]

        # 8: retrieval with real citations
        assert payload["evidence"]
        for evidence in payload["evidence"]:
            assert evidence["source"]["organization"]
            assert evidence["source"]["url"].startswith("http")

        # 9: transparent decision support
        decision = payload["decision"]
        assert decision["indicator_score"] >= 2
        assert decision["max_assessable_score"] > decision["indicator_score"]
        assert decision["unassessed_item_count"] > 0
        assert decision["evidence_strength"]
        assert decision["recommendation_text"]
        assert decision["limitations"]
        fired = {item["key"] for item in decision["indicators"] if item["fired"]}
        assert "burning_pain_legs_feet" in fired
        assert "numbness_legs_feet" in fired

        # 10: explanation trace over observable stages
        stages = [step["stage"] for step in payload["explanation"]]
        for stage in ("language_identification", "inference", "extraction", "retrieval", "decision"):
            assert stage in stages

        # 11: provenance for reproducibility
        provenance = payload["provenance"]
        assert provenance["config_fingerprint"]
        assert provenance["ruleset_version"]
        assert provenance["terminology_version"]

        # 12: disclaimer present, no diagnostic language anywhere
        assert payload["disclaimer"]["en"]
        lowered = response.text.lower()
        for forbidden in (
            "you have diabetic neuropathy",
            "you definitely have",
            "confirmed neuropathy",
        ):
            assert forbidden not in lowered

    def test_stored_assessment_round_trips_identically(self, client, api) -> None:
        """A GET must return exactly what the POST returned."""
        created = client.post(f"{api}/assessment", json={"text": ACCEPTANCE_TEXT})
        assert created.status_code == 201
        assessment_id = created.json()["id"]

        fetched = client.get(f"{api}/assessment/{assessment_id}")
        assert fetched.status_code == 200
        assert fetched.json() == created.json()

    def test_hinglish_input_is_handled(self, client, api) -> None:
        response = client.post(
            f"{api}/assessment",
            json={"text": "mere pair mein burning aur sunnpan hai, raat ko bahut jalte hain"},
        )
        assert response.status_code == 201
        payload = response.json()
        assert payload["language"]["language"] == "hinglish"
        concepts = {entity["concept_key"] for entity in payload["entities"]}
        assert "symptom.burning" in concepts
        assert "symptom.numbness" in concepts

    def test_negation_is_respected_end_to_end(self, client, api) -> None:
        response = client.post(
            f"{api}/assessment", json={"text": "मेरे पैरों में जलन नहीं है लेकिन सुन्नपन है"}
        )
        assert response.status_code == 201
        payload = response.json()

        by_concept = {entity["concept_key"]: entity for entity in payload["entities"]}
        assert by_concept["symptom.burning"]["is_negated"] is True
        assert by_concept["symptom.numbness"]["is_negated"] is False

        fired = {item["key"] for item in payload["decision"]["indicators"] if item["fired"]}
        assert "burning_pain_legs_feet" not in fired
        assert "numbness_legs_feet" in fired

    def test_red_flag_triggers_urgent_recommendation(self, client, api) -> None:
        response = client.post(
            f"{api}/assessment", json={"text": "पैर में घाव है जो भर नहीं रहा और मवाद निकल रहा है"}
        )
        assert response.status_code == 201
        decision = response.json()["decision"]
        assert decision["red_flags"]
        assert decision["recommendation_key"] == "urgent_foot_assessment"

    def test_unrelated_symptom_yields_no_indicator(self, client, api) -> None:
        """A headache must not produce a neuropathy indicator."""
        response = client.post(f"{api}/assessment", json={"text": "सिर में दर्द है"})
        assert response.status_code == 201
        decision = response.json()["decision"]
        assert decision["indicator_score"] == 0
        assert decision["evidence_strength"] == "insufficient_information"
        # and the wording must not be read as ruling anything out
        assert "not evidence that neuropathy is absent" in decision["recommendation_text"]

    def test_repeated_identical_input_is_reproducible(self, client, api) -> None:
        """Same text, same configuration -> same clinical conclusion."""
        text = "पैरों में जलन और सुन्नपन है"
        first = client.post(f"{api}/assessment", json={"text": text}).json()
        second = client.post(f"{api}/assessment", json={"text": text}).json()

        assert first["id"] != second["id"]
        assert first["decision"]["indicator_score"] == second["decision"]["indicator_score"]
        assert first["decision"]["evidence_strength"] == second["decision"]["evidence_strength"]
        assert first["provenance"]["config_fingerprint"] == second["provenance"]["config_fingerprint"]
        assert [entity["concept_key"] for entity in first["entities"]] == [
            entity["concept_key"] for entity in second["entities"]
        ]


@pytest.mark.slow
class TestHistoryAndDeletion:
    def test_assessment_appears_in_history(self, client, api) -> None:
        created = client.post(f"{api}/assessment", json={"text": "पैरों में जलन है"})
        assessment_id = created.json()["id"]

        listing = client.get(f"{api}/assessment", params={"limit": 50})
        assert listing.status_code == 200
        payload = listing.json()
        assert payload["total"] >= 1
        assert any(item["id"] == assessment_id for item in payload["items"])

    def test_history_language_filter(self, client, api) -> None:
        client.post(f"{api}/assessment", json={"text": "पैरों में जलन है"})
        response = client.get(f"{api}/assessment", params={"language": "hindi", "limit": 5})
        assert response.status_code == 200
        assert all(item["detected_language"] == "hindi" for item in response.json()["items"])

    def test_deletion_removes_the_record(self, client, api) -> None:
        created = client.post(f"{api}/assessment", json={"text": "पैरों में सुन्नपन है"})
        assessment_id = created.json()["id"]

        assert client.delete(f"{api}/assessment/{assessment_id}").status_code == 204
        assert client.get(f"{api}/assessment/{assessment_id}").status_code == 404


class TestKnowledgeEndpoints:
    def test_every_document_carries_a_traceable_source(self, client, api) -> None:
        """The core traceability guarantee, asserted over the whole corpus."""
        response = client.get(f"{api}/knowledge", params={"limit": 200})
        assert response.status_code == 200
        items = response.json()["items"]
        assert items
        for document in items:
            source = document["source"]
            assert source["organization"], document["doc_key"]
            assert source["url"].startswith("http"), document["doc_key"]
            assert source["title"], document["doc_key"]

    def test_document_lookup_by_doc_key(self, client, api) -> None:
        response = client.get(f"{api}/knowledge/symptom_burning_pain")
        assert response.status_code == 200
        payload = response.json()
        assert payload["doc_key"] == "symptom_burning_pain"
        assert payload["content"]
        assert payload["chunks"]

    def test_unknown_document_is_404(self, client, api) -> None:
        assert client.get(f"{api}/knowledge/nope").status_code == 404

    def test_status_reports_readiness(self, client, api) -> None:
        payload = client.get(f"{api}/knowledge/status").json()
        assert payload["ready"] is True
        assert payload["embedded_chunk_count"] > 0
        assert payload["active_ruleset"]["version"]

    def test_concepts_expose_the_multilingual_vocabulary(self, client, api) -> None:
        concepts = client.get(f"{api}/knowledge/concepts").json()
        assert concepts
        by_key = {concept["concept_key"]: concept for concept in concepts}
        burning = by_key["symptom.burning"]
        assert burning["variant_count"] > 3
        # Hindi, romanised Hindi and English must all be represented.
        assert {"hi", "hinglish", "en"} <= set(burning["variants_by_language"])

    def test_reference_only_concepts_are_hidden_by_default(self, client, api) -> None:
        default = client.get(f"{api}/knowledge/concepts").json()
        assert all(concept["is_matchable"] for concept in default)

        including = client.get(
            f"{api}/knowledge/concepts", params={"include_reference_only": True}
        ).json()
        assert len(including) > len(default)

    def test_ruleset_exposes_methodology_and_citations(self, client, api) -> None:
        payload = client.get(f"{api}/knowledge/ruleset").json()
        assert payload["methodology"]
        assert payload["source_citations"]
        for citation in payload["source_citations"]:
            assert citation["organization"]
            assert citation["url"].startswith("http")
        assert payload["indicators"]
        assert payload["standing_limitations"]

    def test_search_filters_documents(self, client, api) -> None:
        response = client.get(f"{api}/knowledge", params={"search": "monofilament"})
        assert response.status_code == 200
        assert response.json()["total"] >= 1


class TestInsightEndpoints:
    def test_model_info_reports_the_running_configuration(self, client, api) -> None:
        payload = client.get(f"{api}/model/info").json()
        assert payload["app_version"]
        assert payload["configuration"]["resource_fingerprint"]
        backends = {item["backend"]: item for item in payload["extraction_backends"]}
        assert backends["embedding_similarity"]["available"] is True
        # The untrained supervised backend must declare itself unavailable.
        supervised = backends["token_classification"]
        assert supervised["available"] is False
        assert supervised["note"]
        assert supervised["train_command"]

    def test_statistics_never_fabricate(self, client, api) -> None:
        payload = client.get(f"{api}/statistics").json()
        assert isinstance(payload["has_data"], bool)
        if not payload["has_data"]:
            assert payload["total_assessments"] == 0
            assert payload["symptom_frequencies"] == []
            assert payload["confidence_statistics"] is None
        assert payload["knowledge"]["ready"] is True

    def test_evaluation_declares_absent_reports(self, client, api) -> None:
        payload = client.get(f"{api}/evaluation").json()
        assert payload["reports"]
        for report in payload["reports"]:
            if not report["available"]:
                assert report["message"]
                assert report["command"]
            else:
                assert report["payload"]


class TestSecurityPosture:
    def test_no_credentials_leak_in_responses(self, client, api) -> None:
        """Nothing that echoes configuration may include the database password."""
        from app.core.config import get_settings

        settings = get_settings()
        password = settings.database_url.split("://", 1)[-1].split("@")[0]
        for path in ("/health", "/meta", "/model/info", "/statistics"):
            body = client.get(f"{api}{path}").text
            assert "postgresql://" not in body
            if ":" in password:
                secret = password.split(":", 1)[1]
                if secret:
                    assert secret not in body

    def test_cors_allows_only_configured_origins(self, client, api) -> None:
        from app.core.config import get_settings

        allowed = get_settings().cors_origin_list[0]
        good = client.options(
            f"{api}/assessment",
            headers={
                "Origin": allowed,
                "Access-Control-Request-Method": "POST",
            },
        )
        assert good.headers.get("access-control-allow-origin") == allowed

        bad = client.options(
            f"{api}/assessment",
            headers={
                "Origin": "https://evil.example.com",
                "Access-Control-Request-Method": "POST",
            },
        )
        assert bad.headers.get("access-control-allow-origin") != "https://evil.example.com"
