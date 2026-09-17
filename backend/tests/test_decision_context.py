
"""Diabetes context: the distinction between neuropathic features and a cause.

Why this file exists
--------------------
The instrument this ruleset derives from was developed for people with diabetes.
"Four indicators with a stated diabetes history" and "four indicators with no
diabetes mentioned" are therefore different findings, and conflating them is the
specific way a screening tool like this misleads someone.

The engine already computed that distinction. It was thrown away before anybody
could see it: there was no column for it and the response mapper set the field to an
empty list. These tests cover both the computation and the fact that it now survives
the round trip.

They run against the real ruleset, not a fixture, because the point is the wording a
user actually receives.
"""

from __future__ import annotations

import pytest

from app.decision.engine import evaluate
from app.nlp.extraction import ExtractedEntity


def _entity(
    entity_type: str,
    concept_key: str,
    mention: str = "x",
    *,
    confidence: float = 0.95,
    start: int = 0,
) -> ExtractedEntity:
    return ExtractedEntity(
        entity_type=entity_type,
        mention_text=mention,
        char_start=start,
        char_end=start + len(mention),
        confidence=confidence,
        extraction_method="embedding_similarity",
        concept_key=concept_key,
        concept_label_en=concept_key,
    )


def _symptoms(*, with_diabetes: bool) -> list[ExtractedEntity]:
    """Burning and numbness in the feet, with or without a stated diabetes history."""
    entities = [
        _entity("BODY_LOCATION", "body_location.foot", "feet", start=0),
        _entity("SYMPTOM", "symptom.burning", "burning", start=10),
        _entity("SYMPTOM", "symptom.numbness", "numbness", start=25),
    ]
    if with_diabetes:
        entities.append(_entity("RISK_FACTOR", "risk_factor.diabetes", "diabetes", start=40))
    return entities


def _note(outcome, key: str):
    return next((item for item in outcome.context_notes if item["key"] == key), None)


class TestDiabetesContextIsReported:
    def test_a_stated_history_is_recorded_as_satisfied(self, ruleset_definition):
        outcome = evaluate(_symptoms(with_diabetes=True), ruleset_definition)
        note = _note(outcome, "diabetes_context")
        assert note is not None
        assert note["satisfied"] is True
        assert "risk_factor.diabetes" in note["matched_concepts"]

    def test_an_unstated_history_is_recorded_as_unsatisfied(self, ruleset_definition):
        outcome = evaluate(_symptoms(with_diabetes=False), ruleset_definition)
        note = _note(outcome, "diabetes_context")
        assert note is not None
        assert note["satisfied"] is False
        assert note["matched_concepts"] == []

    def test_the_unstated_note_separates_features_from_a_cause(self, ruleset_definition):
        outcome = evaluate(_symptoms(with_diabetes=False), ruleset_definition)
        text = _note(outcome, "diabetes_context")["note_en"].lower()
        # This is the clinical crux of the whole feature.
        assert "compatible with neuropathic features" in text
        assert "not evidence of" in text and "diabetes-associated neuropathy" in text

    def test_the_unstated_note_names_alternative_causes(self, ruleset_definition):
        outcome = evaluate(_symptoms(with_diabetes=False), ruleset_definition)
        text = _note(outcome, "diabetes_context")["note_en"].lower()
        # Naming them is what stops "neuropathic symptoms" reading as "diabetes".
        assert "b12" in text
        for cause in ("thyroid", "alcohol"):
            assert cause in text

    def test_an_unstated_history_adds_a_limitation(self, ruleset_definition):
        stated = evaluate(_symptoms(with_diabetes=True), ruleset_definition)
        unstated = evaluate(_symptoms(with_diabetes=False), ruleset_definition)
        assert len(unstated.limitations) > len(stated.limitations)
        assert any(
            "diabetes history was not mentioned" in item.lower()
            for item in unstated.limitations
        )

    def test_no_note_claims_the_person_is_or_is_not_diabetic(self, ruleset_definition):
        # "Not stated" must never harden into "does not have". The ruleset speaks
        # about the text, and these are the phrasings that would break that.
        for with_diabetes in (True, False):
            outcome = evaluate(_symptoms(with_diabetes=with_diabetes), ruleset_definition)
            for note in outcome.context_notes:
                text = note["note_en"].lower()
                for forbidden in (
                    "you have diabetes",
                    "you do not have diabetes",
                    "is not diabetic",
                    "non-diabetic patient",
                ):
                    assert forbidden not in text


class TestRecommendationsFollowTheContext:
    """Same symptoms, same score, different advice - because the reader differs."""

    def test_identical_symptoms_score_the_same_either_way(self, ruleset_definition):
        stated = evaluate(_symptoms(with_diabetes=True), ruleset_definition)
        unstated = evaluate(_symptoms(with_diabetes=False), ruleset_definition)
        # The score is a property of the symptom text. Diabetes history is context,
        # not an indicator, and must not inflate the count.
        assert stated.indicator_score == unstated.indicator_score

    def test_a_stated_history_gets_the_diabetes_review_wording(self, ruleset_definition):
        outcome = evaluate(_symptoms(with_diabetes=True), ruleset_definition)
        assert outcome.recommendation_key == "discuss_at_next_review"
        assert "diabetes review" in outcome.recommendation_text.lower()

    def test_an_unstated_history_is_not_sent_to_a_diabetes_review(self, ruleset_definition):
        outcome = evaluate(_symptoms(with_diabetes=False), ruleset_definition)
        assert outcome.recommendation_key == "discuss_with_doctor_cause_unknown"
        # Sending somebody with no diabetes to "your next diabetes review" directs
        # them to care they may not have.
        assert "at the next diabetes review" not in outcome.recommendation_text.lower()
        assert "doctor" in outcome.recommendation_text.lower()

    def test_the_unstated_advice_does_not_assert_a_cause(self, ruleset_definition):
        outcome = evaluate(_symptoms(with_diabetes=False), ruleset_definition)
        text = outcome.recommendation_text.lower()
        assert "several possible causes" in text or "does not identify which" in text

    def test_red_flags_still_outrank_the_context_split(self, ruleset_definition):
        entities = _symptoms(with_diabetes=False)
        entities.append(_entity("RED_FLAG", "red_flag.foot_wound", "wound", start=60))
        outcome = evaluate(entities, ruleset_definition)
        # Safety is not conditional on knowing the cause.
        assert outcome.recommendation_key == "urgent_foot_assessment"
        assert outcome.red_flags

    def test_every_score_band_has_a_rule_for_both_contexts(self, ruleset_definition):
        """No description may fall through to "no indicators" because of context.

        The paired rules are easy to get wrong by leaving a gap, and the symptom of
        that gap would be advice that contradicts the score.
        """
        for with_diabetes in (True, False):
            for extra in range(0, 5):
                entities = _symptoms(with_diabetes=with_diabetes)
                # Pad with further distinct symptom concepts to climb the bands.
                for index, concept in enumerate(
                    [
                        "symptom.tingling",
                        "symptom.pain",
                        "symptom.cramps",
                        "symptom.sensitivity_to_touch",
                    ][:extra]
                ):
                    entities.append(
                        _entity("SYMPTOM", concept, concept, start=100 + index * 20)
                    )
                outcome = evaluate(entities, ruleset_definition)
                if outcome.indicator_score >= 1:
                    assert outcome.recommendation_key != "no_indicators_identified", (
                        f"score {outcome.indicator_score} with diabetes="
                        f"{with_diabetes} fell through to the no-indicator rule"
                    )


class TestContextPredicates:
    """`requires_context` / `excludes_context` are generic over any context key."""

    def test_an_unknown_predicate_is_rejected_loudly(self, ruleset_definition):
        from app.core.errors import ConfigurationError

        broken = {
            **ruleset_definition,
            "recommendation_rules": [
                {"key": "bad", "priority": 1, "when": {"invented_predicate": True}}
            ],
        }
        # A typo in a ruleset must fail visibly rather than silently never matching.
        with pytest.raises(ConfigurationError, match="Unknown predicate"):
            evaluate(_symptoms(with_diabetes=True), broken)

    def test_the_engine_holds_no_opinion_about_diabetes(self):
        """The clinical judgement lives in the ruleset, not in this module.

        Comments and docstrings are stripped before checking, for the same reason
        ``scripts/_audit_language_names.py`` does it: a comment explaining *why* the
        engine must not know what diabetes is would otherwise fail the test that
        enforces it. Operative string literals are kept, because a clinical term
        hard-coded in one would be a genuine violation.
        """
        import ast
        from pathlib import Path

        tree = ast.parse(
            (Path(__file__).resolve().parents[1] / "app" / "decision" / "engine.py").read_text(
                encoding="utf-8"
            )
        )
        for node in ast.walk(tree):
            if isinstance(
                node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
            ) and ast.get_docstring(node):
                node.body = node.body[1:]
        code = ast.unparse(tree).lower()

        # The engine may know the word "context"; it must not know what diabetes is.
        for term in ("diabetes", "diabetic", "b12", "thyroid"):
            assert term not in code, (
                f"engine.py contains {term!r} in executable code. Clinical content "
                "belongs in knowledge/rules/decision_rules.yaml so it can be "
                "versioned and reviewed as data."
            )


class TestContextSurvivesPersistence:
    """It was computed and then dropped. That is what these guard against."""

    @pytest.mark.slow
    def test_context_notes_reach_the_api(self, client, api):
        response = client.post(
            f"{api}/assessment",
            json={"text": "मेरे पैरों में तीन महीने से जलन और सुन्नपन है"},
        )
        assert response.status_code == 201
        notes = response.json()["decision"]["context_notes"]
        # Previously always [] because to_response hardcoded an empty list.
        assert notes, "context_notes is empty; the engine's output is being discarded"
        assert any(note["key"] == "diabetes_context" for note in notes)

    @pytest.mark.slow
    def test_a_reread_assessment_keeps_its_context_notes(self, client, api):
        created = client.post(
            f"{api}/assessment",
            json={"text": "मेरे पैरों में तीन महीने से जलन और सुन्नपन है"},
        )
        assert created.status_code == 201
        identifier = created.json()["id"]

        fetched = client.get(f"{api}/assessment/{identifier}")
        assert fetched.status_code == 200
        # Persisted, not recomputed: a GET must match the POST, and a stored
        # assessment must keep the judgement it was actually given.
        assert (
            fetched.json()["decision"]["context_notes"]
            == created.json()["decision"]["context_notes"]
        )

    @pytest.mark.slow
    def test_the_stored_column_is_populated(self, client, api, db_session):
        import uuid

        from app.db.models import AssessmentDecision

        response = client.post(
            f"{api}/assessment",
            json={"text": "मेरे पैरों में तीन महीने से जलन और सुन्नपन है"},
        )
        assert response.status_code == 201
        row = (
            db_session.query(AssessmentDecision)
            # The column is a Uuid, so the string from JSON has to be converted;
            # SQLAlchemy will not coerce it and raises on `.hex`.
            .filter(AssessmentDecision.assessment_id == uuid.UUID(response.json()["id"]))
            .one()
        )
        assert row.context_notes
