"""Negation scope detection.

Why this file is disproportionately detailed for its size: a negation error
*inverts* a clinical finding, which is the worst failure mode this system has. The
Hindi cases matter most, because Hindi places the negation particle after the object
it negates, and a forward-only NegEx implementation misses every one of them.
"""

from __future__ import annotations

import pytest

from app.nlp.negation import analyse_negation
from app.nlp.normalizer import normalize_text, tokenize


def _negated_tokens(text: str, resources) -> set[str]:
    """Surface forms of every token falling inside a negation scope."""
    normalized = normalize_text(text, resources.normalization)
    tokens = tokenize(normalized.text)
    analysis = analyse_negation(tokens, resources.negation)
    covered: set[str] = set()
    for token in tokens:
        if analysis.negation_for(token.index, token.index + 1) is not None:
            covered.add(token.text)
    return covered


class TestHindiNegation:
    def test_particle_after_the_object_is_detected(self, resources) -> None:
        """``जलन नहीं है`` - the cue follows the finding it negates.

        A forward-scanning NegEx would find nothing here.
        """
        covered = _negated_tokens("पैरों में जलन नहीं है", resources)
        assert "जलन" in covered

    def test_scope_stops_at_a_contrastive_conjunction(self, resources) -> None:
        """``जलन नहीं है लेकिन सुन्नपन है`` - only the burning is denied."""
        covered = _negated_tokens("मेरे पैरों में जलन नहीं है लेकिन सुन्नपन है", resources)
        assert "जलन" in covered
        assert "सुन्नपन" not in covered

    def test_coordination_keeps_both_findings_in_scope(self, resources) -> None:
        """``जलन और सुन्नपन नहीं है`` denies both, so ``और`` must not terminate scope."""
        covered = _negated_tokens("पैरों में जलन और सुन्नपन नहीं है", resources)
        assert "सुन्नपन" in covered

    def test_positive_sentence_has_no_negation(self, resources) -> None:
        assert _negated_tokens("मेरे पैरों में जलन और सुन्नपन है", resources) == set()

    def test_pseudo_negation_is_ignored(self, resources) -> None:
        """``नहीं तो`` means "otherwise" and negates nothing."""
        covered = _negated_tokens("दवा लो नहीं तो जलन बढ़ेगी", resources)
        assert "जलन" not in covered


class TestHinglishNegation:
    def test_romanised_particle_after_object(self, resources) -> None:
        covered = _negated_tokens("pairon mein jalan nahi hai", resources)
        assert "jalan" in covered

    def test_contrast_limits_scope(self, resources) -> None:
        covered = _negated_tokens("pairon mein jalan nahi hai lekin sunnpan hai", resources)
        assert "jalan" in covered
        assert "sunnpan" not in covered


class TestEnglishNegation:
    def test_cue_precedes_the_finding(self, resources) -> None:
        covered = _negated_tokens("There is no burning in my feet", resources)
        assert "burning" in covered

    def test_not_scopes_forwards(self, resources) -> None:
        covered = _negated_tokens("I do not have numbness", resources)
        assert "numbness" in covered

    def test_but_terminates_scope(self, resources) -> None:
        covered = _negated_tokens("no burning but there is numbness", resources)
        assert "burning" in covered
        assert "numbness" not in covered


class TestUncertainty:
    @pytest.mark.parametrize(
        ("text", "target"),
        [
            ("शायद पैरों में जलन है", "जलन"),
            ("shayad pairon mein jalan hai", "jalan"),
            ("maybe I have burning in my feet", "burning"),
        ],
    )
    def test_hedged_findings_are_flagged_not_negated(
        self, resources, text: str, target: str
    ) -> None:
        """A hedge is weak positive evidence, never an absence."""
        normalized = normalize_text(text, resources.normalization)
        tokens = tokenize(normalized.text)
        analysis = analyse_negation(tokens, resources.negation)

        token = next(token for token in tokens if token.text == target)
        assert analysis.uncertainty_for(token.index, token.index + 1) is not None
        assert analysis.negation_for(token.index, token.index + 1) is None


class TestScopeDirectionIsDeclared:
    def test_resource_declares_both_directions(self, resources) -> None:
        """The resource must contain cues in both directions.

        If every cue were ``following``, Hindi negation would be undetectable - so
        this asserts the property the algorithm depends on.
        """
        directions = {cue.scope for cue in resources.negation.negation_cues}
        assert "preceding" in directions
        assert "following" in directions

    def test_negatable_entity_types_are_restricted(self, resources) -> None:
        """A location or duration is not a clinical assertion and cannot be denied."""
        negatable = resources.negation.negatable_entity_types
        assert "SYMPTOM" in negatable
        assert "BODY_LOCATION" not in negatable
        assert "DURATION" not in negatable
