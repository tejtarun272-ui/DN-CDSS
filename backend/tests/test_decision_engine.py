"""Decision engine.

The engine is a pure function over (entities, ruleset), so it is tested directly
with synthetic entities and no database, no model and no HTTP. That is the whole
point of keeping it pure: the clinical logic is exhaustively testable.

Entities constructed here are test fixtures. Production code never builds an
entity by hand - they come from the extractor.
"""

from __future__ import annotations

import pytest

from app.core.errors import ConfigurationError
from app.decision.engine import build_clinical_picture, evaluate
from app.nlp.extraction import ExtractedEntity


def entity(
    entity_type: str,
    concept_key: str,
    *,
    confidence: float = 1.0,
    negated: bool = False,
    mention: str = "x",
    normalized_value: dict | None = None,
) -> ExtractedEntity:
    return ExtractedEntity(
        entity_type=entity_type,
        mention_text=mention,
        char_start=0,
        char_end=len(mention),
        confidence=confidence,
        extraction_method="test",
        concept_key=concept_key,
        concept_label_en=concept_key,
        is_negated=negated,
        normalized_value=normalized_value,
    )


FOOT = entity("BODY_LOCATION", "body_location.foot")


class TestIndicatorFiring:
    def test_burning_with_location_fires_its_item(self, ruleset_definition) -> None:
        outcome = evaluate(
            [FOOT, entity("SYMPTOM", "symptom.burning")], ruleset_definition
        )
        fired = {indicator.key for indicator in outcome.fired_indicators}
        assert "burning_pain_legs_feet" in fired
        assert outcome.indicator_score == 1

    def test_location_required_blocks_when_no_location(self, ruleset_definition) -> None:
        """"जलन है" with no body part must not score a limb-specific item."""
        outcome = evaluate([entity("SYMPTOM", "symptom.burning")], ruleset_definition)
        assert outcome.indicator_score == 0
        blocked = next(
            indicator
            for indicator in outcome.indicators
            if indicator.key == "burning_pain_legs_feet"
        )
        assert blocked.status == "blocked"
        assert blocked.blocked_reason

    def test_negated_symptom_does_not_score_but_counts_as_assessed(
        self, ruleset_definition
    ) -> None:
        """Silence and denial are different, and both differ from presence."""
        outcome = evaluate(
            [FOOT, entity("SYMPTOM", "symptom.burning", negated=True)], ruleset_definition
        )
        assert outcome.indicator_score == 0
        assert outcome.assessed_item_count == 1
        item = next(
            indicator
            for indicator in outcome.indicators
            if indicator.key == "burning_pain_legs_feet"
        )
        assert item.status == "explicitly_denied"

    def test_low_confidence_entity_is_ignored(self, ruleset_definition) -> None:
        floor = float(ruleset_definition["scoring"]["min_entity_confidence"])
        outcome = evaluate(
            [FOOT, entity("SYMPTOM", "symptom.burning", confidence=floor - 0.1)],
            ruleset_definition,
        )
        assert outcome.indicator_score == 0

    def test_unscored_items_fire_but_add_no_points(self, ruleset_definition) -> None:
        """MNSI items 4 and 10 are recorded and score zero - faithfully reproduced."""
        outcome = evaluate([FOOT, entity("SYMPTOM", "symptom.cramps")], ruleset_definition)
        cramps = next(
            indicator for indicator in outcome.indicators if indicator.key == "muscle_cramps"
        )
        assert cramps.fired is True
        assert cramps.points == 0
        assert outcome.indicator_score == 0
        assert outcome.evidence_strength == "insufficient_information"

    def test_two_concepts_mapping_to_one_item_do_not_double_count(
        self, ruleset_definition
    ) -> None:
        """Tingling and prickling are distinct concepts but one questionnaire item."""
        outcome = evaluate(
            [
                FOOT,
                entity("SYMPTOM", "symptom.tingling"),
                entity("SYMPTOM", "symptom.pins_and_needles"),
            ],
            ruleset_definition,
        )
        assert outcome.indicator_score == 1

    def test_nocturnal_qualifier_requires_a_symptom(self, ruleset_definition) -> None:
        """"worse at night" alone is a qualifier with nothing to qualify."""
        only_pattern = evaluate(
            [entity("TEMPORAL_PATTERN", "temporal_pattern.nocturnal")], ruleset_definition
        )
        assert only_pattern.indicator_score == 0

        with_symptom = evaluate(
            [
                FOOT,
                entity("SYMPTOM", "symptom.burning"),
                entity("TEMPORAL_PATTERN", "temporal_pattern.nocturnal"),
            ],
            ruleset_definition,
        )
        assert with_symptom.indicator_score == 2

    def test_reverse_scored_item_fires_on_loss(self, ruleset_definition) -> None:
        outcome = evaluate(
            [FOOT, entity("SYMPTOM", "symptom.temperature_insensitivity")],
            ruleset_definition,
        )
        item = next(
            indicator
            for indicator in outcome.indicators
            if indicator.key == "cannot_distinguish_temperature"
        )
        assert item.polarity == "reverse"
        assert item.fired is True


class TestDenominatorAndHonesty:
    def test_denominator_is_the_full_instrument_maximum(self, ruleset_definition) -> None:
        outcome = evaluate([FOOT, entity("SYMPTOM", "symptom.burning")], ruleset_definition)
        expected_max = sum(
            float(item.get("points", 0)) for item in ruleset_definition["indicators"]
        )
        assert outcome.max_assessable_score == expected_max

    def test_unaddressed_items_are_counted_separately(self, ruleset_definition) -> None:
        outcome = evaluate([FOOT, entity("SYMPTOM", "symptom.burning")], ruleset_definition)
        scored_items = sum(
            1 for item in ruleset_definition["indicators"] if float(item.get("points", 0)) > 0
        )
        assert outcome.assessed_item_count == 1
        assert outcome.unassessed_item_count == scored_items - 1

    def test_empty_input_reports_insufficient_information(self, ruleset_definition) -> None:
        outcome = evaluate([], ruleset_definition)
        assert outcome.indicator_score == 0
        assert outcome.evidence_strength == "insufficient_information"
        assert outcome.recommendation_key == "no_indicators_identified"
        # The wording must not imply absence of disease.
        assert "not evidence that neuropathy is absent" in outcome.recommendation_text

    def test_limitations_are_always_attached(self, ruleset_definition) -> None:
        outcome = evaluate([FOOT, entity("SYMPTOM", "symptom.burning")], ruleset_definition)
        assert outcome.limitations
        assert any("does not diagnose" in item for item in outcome.limitations)

    def test_disclaimer_is_present(self, ruleset_definition) -> None:
        outcome = evaluate([], ruleset_definition)
        assert outcome.disclaimer_en
        assert outcome.disclaimer_hi


class TestBands:
    @pytest.mark.parametrize(
        ("symptom_concepts", "expected_band"),
        [
            ([], "insufficient_information"),
            (["symptom.burning"], "limited"),
            (["symptom.burning", "symptom.numbness"], "moderate"),
            (
                [
                    "symptom.burning",
                    "symptom.numbness",
                    "symptom.tingling",
                    "symptom.dry_cracked_skin",
                ],
                "substantial",
            ),
        ],
    )
    def test_band_follows_score(
        self, ruleset_definition, symptom_concepts: list[str], expected_band: str
    ) -> None:
        entities = [FOOT] + [
            entity("SYMPTOM", concept) for concept in symptom_concepts
        ]
        outcome = evaluate(entities, ruleset_definition)
        assert outcome.evidence_strength == expected_band

    def test_category_is_linked_to_the_band(self, ruleset_definition) -> None:
        outcome = evaluate([FOOT, entity("SYMPTOM", "symptom.burning")], ruleset_definition)
        assert outcome.category_key
        assert outcome.category_label


class TestRedFlags:
    def test_red_flag_overrides_the_score_based_recommendation(
        self, ruleset_definition
    ) -> None:
        outcome = evaluate(
            [FOOT, entity("RED_FLAG", "red_flag.foot_wound")], ruleset_definition
        )
        assert outcome.red_flags
        assert outcome.recommendation_key == "urgent_foot_assessment"

    def test_red_flag_carries_a_source_url(self, ruleset_definition) -> None:
        outcome = evaluate(
            [FOOT, entity("RED_FLAG", "red_flag.infection_signs")], ruleset_definition
        )
        assert outcome.red_flags[0].source_url

    def test_negated_red_flag_does_not_fire(self, ruleset_definition) -> None:
        outcome = evaluate(
            [FOOT, entity("RED_FLAG", "red_flag.foot_wound", negated=True)],
            ruleset_definition,
        )
        assert outcome.red_flags == []


class TestModifiers:
    def test_chronic_duration_modifier(self, ruleset_definition) -> None:
        outcome = evaluate(
            [
                FOOT,
                entity("SYMPTOM", "symptom.burning"),
                entity(
                    "DURATION",
                    "",
                    normalized_value={"duration_days": 120.0, "unit": "month"},
                ),
            ],
            ruleset_definition,
        )
        assert "chronic_duration" in {modifier.key for modifier in outcome.modifiers}

    def test_modifiers_never_change_the_score(self, ruleset_definition) -> None:
        """The number shown must map one-to-one onto instrument items."""
        without = evaluate([FOOT, entity("SYMPTOM", "symptom.burning")], ruleset_definition)
        with_modifiers = evaluate(
            [
                FOOT,
                entity("SYMPTOM", "symptom.burning"),
                entity("TEMPORAL_PATTERN", "temporal_pattern.bilateral"),
                entity("SEVERITY", "severity.severe"),
                entity("RISK_FACTOR", "risk_factor.smoking"),
            ],
            ruleset_definition,
        )
        assert with_modifiers.indicator_score == without.indicator_score
        assert len(with_modifiers.modifiers) > len(without.modifiers)

    def test_missing_diabetes_history_adds_a_limitation(self, ruleset_definition) -> None:
        outcome = evaluate([FOOT, entity("SYMPTOM", "symptom.burning")], ruleset_definition)
        assert any("diabetes history" in item.lower() for item in outcome.limitations)


class TestDeterminism:
    def test_identical_input_gives_identical_output(self, ruleset_definition) -> None:
        def build() -> list[ExtractedEntity]:
            return [
                FOOT,
                entity("SYMPTOM", "symptom.burning"),
                entity("SYMPTOM", "symptom.numbness"),
                entity("TEMPORAL_PATTERN", "temporal_pattern.nocturnal"),
            ]

        first = evaluate(build(), ruleset_definition)
        second = evaluate(build(), ruleset_definition)
        assert first.indicator_score == second.indicator_score
        assert first.evidence_strength == second.evidence_strength
        assert first.recommendation_key == second.recommendation_key
        assert [item.to_dict() for item in first.indicators] == [
            item.to_dict() for item in second.indicators
        ]

    def test_entity_order_does_not_change_the_result(self, ruleset_definition) -> None:
        entities = [
            FOOT,
            entity("SYMPTOM", "symptom.burning"),
            entity("SYMPTOM", "symptom.numbness"),
        ]
        forward = evaluate(entities, ruleset_definition)
        reverse = evaluate(list(reversed(entities)), ruleset_definition)
        assert forward.indicator_score == reverse.indicator_score
        assert forward.evidence_strength == reverse.evidence_strength


class TestRulesetValidation:
    def test_unknown_predicate_raises_rather_than_evaluating_false(
        self, ruleset_definition
    ) -> None:
        """A typo in the ruleset must not silently change clinical behaviour."""
        broken = {
            **ruleset_definition,
            "recommendation_rules": [
                {"key": "typo", "priority": 100, "when": {"min_indicator_scor": 1}}
            ],
        }
        with pytest.raises(ConfigurationError, match="Unknown predicate"):
            evaluate([FOOT, entity("SYMPTOM", "symptom.burning")], broken)

    def test_missing_fallback_rule_raises(self, ruleset_definition) -> None:
        broken = {
            **ruleset_definition,
            "recommendation_rules": [
                {"key": "high_only", "priority": 100, "when": {"min_indicator_score": 99}}
            ],
        }
        with pytest.raises(ConfigurationError, match="No recommendation rule matched"):
            evaluate([], broken)

    def test_ruleset_without_indicators_raises(self, ruleset_definition) -> None:
        with pytest.raises(ConfigurationError, match="no indicators"):
            evaluate([], {**ruleset_definition, "indicators": []})


class TestClinicalPicture:
    def test_buckets_separate_present_negated_and_weak(self, ruleset_definition) -> None:
        picture = build_clinical_picture(
            [
                entity("SYMPTOM", "symptom.burning"),
                entity("SYMPTOM", "symptom.numbness", negated=True),
                entity("SYMPTOM", "symptom.tingling", confidence=0.3),
            ],
            min_confidence=0.6,
        )
        assert "symptom.burning" in picture.present
        assert "symptom.numbness" in picture.negated
        assert "symptom.tingling" in picture.below_threshold

    def test_duration_is_aggregated_to_the_maximum(self) -> None:
        picture = build_clinical_picture(
            [
                entity("DURATION", "", normalized_value={"duration_days": 30.0}),
                entity("DURATION", "", normalized_value={"duration_days": 400.0}),
            ],
            min_confidence=0.6,
        )
        assert picture.max_duration_days == 400.0
