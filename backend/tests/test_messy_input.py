"""Real-world patient input: misspellings, fragments, colloquialisms, ambiguity.

Why this file exists separately from ``test_multilingual.py``
------------------------------------------------------------
``test_multilingual.py`` asserts that *well-formed* input in each language is
understood. This file asserts the opposite property: that input which is **not**
well formed is still understood, because a patient describing burning feet does
not proofread first. The two are different requirements and fail for different
reasons, so they are kept apart.

Every case here was drawn from real failure modes measured against the running
pipeline, not invented to pass. Each class documents the mechanism it protects,
so a future change that breaks one of them fails with a reason rather than a
number.

What is deliberately NOT asserted
---------------------------------
No test here asserts a score, a decision tier or an accuracy figure. Those are
measured by ``ml/scripts/`` against held-out splits and would be fabricated
numbers if pinned in a unit test. These tests assert only that the clinical
*meaning* survives messy input, and - just as important - that nothing is
invented when the meaning is absent.
"""

from __future__ import annotations

import pytest

from app.nlp.terminology import (
    character_ngrams,
    dice_similarity,
    orthographic_similarity,
    skeleton_form,
)


# ---------------------------------------------------------------------------
# Unit level: the reusable folding primitives
# ---------------------------------------------------------------------------
class TestConsonantSkeleton:
    """The vowel-blind channel that absorbs romanisation variance.

    Romanised Indic spelling varies almost entirely in its vowels, because the
    inherent vowel has no fixed romanisation. These tests fix that property in
    place, since the whole misspelling story rests on it.
    """

    @pytest.mark.parametrize(
        ("spellings", "reason"),
        [
            (("jalan", "jaln", "jlan", "jalna"), "schwa deletion and transposition"),
            (("sunpan", "sunpn"), "dropped final vowel"),
        ],
    )
    def test_spelling_variants_share_a_skeleton(self, spellings, reason) -> None:
        skeletons = {skeleton_form(spelling) for spelling in spellings}
        assert len(skeletons) == 1, f"{reason}: expected one skeleton, got {skeletons}"

    def test_dropped_consonant_does_not_share_a_skeleton(self) -> None:
        """The channel absorbs vowel noise only, and must not overreach.

        "tinglin" for "tingling" drops a *consonant*, so the skeletons genuinely
        differ - and should. That pair is recovered by the literal trigram channel
        instead (0.78 overlap), which is why both routes are kept: each covers a
        different kind of error, and neither is asked to cover both.
        """
        assert skeleton_form("tingling") != skeleton_form("tinglin")

    def test_short_skeletons_are_discarded_as_non_discriminative(self) -> None:
        # "pr" would collapse "pair"/"per" but also unrelated short words, so a
        # two-consonant skeleton must not be offered as evidence at all.
        assert skeleton_form("per") == ""
        assert skeleton_form("pair") == ""

    def test_skeleton_is_a_no_op_for_indic_script(self) -> None:
        # Devanagari writes its vowels explicitly, so there is no ambiguity to
        # absorb and the channel must not fabricate one.
        assert skeleton_form("जलन") == "जलन"

    def test_all_vowel_word_yields_no_skeleton(self) -> None:
        assert skeleton_form("aaa") == ""


class TestOrthographicSimilarity:
    """The fused literal-or-vowel-blind comparison."""

    def test_vowel_blind_route_rescues_a_dropped_vowel(self) -> None:
        left, right = "jaln", "jalan"
        literal = dice_similarity(character_ngrams(left), character_ngrams(right))
        fused = orthographic_similarity(
            character_ngrams(left),
            character_ngrams(right),
            character_ngrams(skeleton_form(left)),
            character_ngrams(skeleton_form(right)),
            skeleton_weight=0.9,
        )
        # The literal channel alone cannot carry this pair past the grounding
        # threshold; the skeleton route is what makes it reachable.
        assert literal < 0.7
        assert fused > literal

    def test_literal_agreement_still_wins_when_spelling_matches(self) -> None:
        grams = character_ngrams("jalan")
        skeleton = character_ngrams(skeleton_form("jalan"))
        assert (
            orthographic_similarity(grams, grams, skeleton, skeleton, skeleton_weight=0.9)
            == 1.0
        )

    def test_skeleton_weight_zero_disables_the_route(self) -> None:
        left, right = "jaln", "jalan"
        assert orthographic_similarity(
            character_ngrams(left),
            character_ngrams(right),
            character_ngrams(skeleton_form(left)),
            character_ngrams(skeleton_form(right)),
            skeleton_weight=0.0,
        ) == dice_similarity(character_ngrams(left), character_ngrams(right))

    def test_unrelated_words_are_not_fused_into_agreement(self) -> None:
        assert (
            orthographic_similarity(
                character_ngrams("chalna"),
                character_ngrams("jalan"),
                character_ngrams(skeleton_form("chalna")),
                character_ngrams(skeleton_form("jalan")),
                skeleton_weight=0.9,
            )
            < 0.6
        )


# ---------------------------------------------------------------------------
# End to end through the real pipeline
# ---------------------------------------------------------------------------
def _concepts(payload: dict, *, negated: bool) -> set[str]:
    """Symptom concepts in a response, split by negation."""
    return {
        entity["concept_key"]
        for entity in payload["entities"]
        if entity["concept_key"]
        and bool(entity["is_negated"]) is negated
        and entity["entity_type"] in {"SYMPTOM", "RED_FLAG"}
    }


@pytest.mark.slow
class TestMisspelledInput:
    """Requirement 9: spelling and phonetic variation must not lose the concept.

    These exact strings returned *nothing* before the vowel-blind channel was
    added, which is what makes them worth asserting.
    """

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            ("mere pair me jaln hai", "symptom.burning"),
            ("mere pair me jlan hai", "symptom.burning"),
            ("pair me sunnpn hai", "symptom.numbness"),
            ("pair me sunpan hai", "symptom.numbness"),
            ("pair me tinglin hai", "symptom.tingling"),
            ("mere per me jalan hai", "symptom.burning"),
        ],
    )
    def test_misspelling_still_grounds(self, client, api, text, expected) -> None:
        response = client.post(f"{api}/assessment", json={"text": text})
        assert response.status_code == 201
        assert expected in _concepts(response.json(), negated=False)

    def test_two_misspellings_in_one_sentence(self, client, api) -> None:
        response = client.post(
            f"{api}/assessment", json={"text": "mere pair me jaln aur sunnpn hai"}
        )
        assert response.status_code == 201
        found = _concepts(response.json(), negated=False)
        assert {"symptom.burning", "symptom.numbness"} <= found


@pytest.mark.slow
class TestColloquialInput:
    """Requirement 11: lay metaphors, not medical vocabulary.

    Patients say "it feels like my foot is on fire", never "burning sensation of
    the lower extremity".
    """

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            ("ऐसा लगता है पैर में आग लगी है", "symptom.burning"),
            ("पैर चींटी जैसा चलता है", "symptom.tingling"),
            ("पैर सुन्न पड़ जाता है", "symptom.numbness"),
            ("feet mein current jaisa lagta", "symptom.burning"),
            ("pair mein pins needles jaisa", "symptom.pins_and_needles"),
        ],
    )
    def test_colloquial_expression_maps_to_a_concept(
        self, client, api, text, expected
    ) -> None:
        response = client.post(f"{api}/assessment", json={"text": text})
        assert response.status_code == 201
        assert expected in _concepts(response.json(), negated=False)


@pytest.mark.slow
class TestUngrammaticalInput:
    """Requirement 8: fragments and bad grammar are valid patient input."""

    @pytest.mark.parametrize(
        "text",
        [
            "pair burning",
            "pair mein jalan",
            "feet burning 3 month",
            "pair mein... burning... three months...",
            "pair burning... raat ko more",
            "mere pair mein... woh... burning hota hai",
            "mere dono pair raat ko jalte",
        ],
    )
    def test_fragment_yields_the_symptom(self, client, api, text) -> None:
        response = client.post(f"{api}/assessment", json={"text": text})
        assert response.status_code == 201
        assert "symptom.burning" in _concepts(response.json(), negated=False)

    def test_repeated_words_are_tolerated(self, client, api) -> None:
        response = client.post(f"{api}/assessment", json={"text": "mere feet numb numb lagta"})
        assert response.status_code == 201
        assert "symptom.numbness" in _concepts(response.json(), negated=False)


@pytest.mark.slow
class TestNegationSurvivesMessyInput:
    """Requirement 13: a denial must never become a positive finding.

    The most dangerous possible failure in this system, so it is asserted on
    messy input too, not only on clean sentences.
    """

    @pytest.mark.parametrize(
        ("text", "concept"),
        [
            ("मुझे सुन्नपन नहीं है", "symptom.numbness"),
            ("pair numb nahi hai", "symptom.numbness"),
            ("no burning", "symptom.burning"),
            ("there is no tingling", "symptom.tingling"),
        ],
    )
    def test_denied_symptom_is_recorded_as_denied(self, client, api, text, concept) -> None:
        response = client.post(f"{api}/assessment", json={"text": text})
        assert response.status_code == 201
        payload = response.json()
        assert concept in _concepts(payload, negated=True)
        assert concept not in _concepts(payload, negated=False)


@pytest.mark.slow
class TestAmbiguousInputAsksInsteadOfGuessing:
    """Requirement 18: never guess a symptom from a vague complaint."""

    @pytest.mark.parametrize(
        "text",
        ["pair mein problem hai", "पैर में दिक्कत है"],
    )
    def test_vague_complaint_invents_no_symptom(self, client, api, text) -> None:
        response = client.post(f"{api}/assessment", json={"text": text})
        assert response.status_code == 201
        payload = response.json()
        assert not _concepts(payload, negated=False)
        assert not _concepts(payload, negated=True)

    @pytest.mark.parametrize(
        "text",
        ["pair mein problem hai", "पैर में दिक्कत है"],
    )
    def test_vague_complaint_returns_a_question(self, client, api, text) -> None:
        response = client.post(f"{api}/assessment", json={"text": text})
        clarification = response.json()["localized_output"]["clarification"]
        assert clarification is not None, "a vague complaint must be queried, not ignored"
        assert clarification["question"].strip()
        assert clarification["reason"] == "no_symptom_resolved"
        # The options are canonical concepts, so a client can act on them.
        offered = {option["concept_key"] for option in clarification["options"]}
        assert {"symptom.pain", "symptom.burning", "symptom.numbness"} <= offered

    def test_question_is_asked_in_the_detected_language(self, client, api) -> None:
        response = client.post(f"{api}/assessment", json={"text": "पैर में दिक्कत है"})
        payload = response.json()
        assert payload["localized_output"]["language"] == "hindi"
        question = payload["localized_output"]["clarification"]["question"]
        assert any("\u0900" <= char <= "\u097f" for char in question), (
            f"Hindi input must be queried in Hindi, got {question!r}"
        )

    @pytest.mark.parametrize(
        ("text", "why"),
        [
            ("mere pair mein jalan hai", "a symptom was resolved"),
            ("mere pair me jaln hai", "a misspelled symptom was still resolved"),
            ("mere pair mein numbness nahi hai", "a denial is clear information"),
            ("aaj mausam accha hai", "no clinical complaint was made at all"),
        ],
    )
    def test_no_question_when_none_is_needed(self, client, api, text, why) -> None:
        response = client.post(f"{api}/assessment", json={"text": text})
        clarification = response.json()["localized_output"]["clarification"]
        assert clarification is None, f"should not ask a question when {why}: {text!r}"


@pytest.mark.slow
class TestVoiceAndTypingShareOnePipeline:
    """Requirement 21: the input method must not change the clinical result.

    ``input_method`` is provenance only. If these two payloads ever diverge, the
    voice path has grown its own clinical logic, which is exactly what the
    architecture forbids.
    """

    def test_same_text_gives_the_same_concepts_either_way(self, client, api) -> None:
        text = "mere pair mein jalan hai"
        typed = client.post(f"{api}/assessment", json={"text": text, "input_method": "text"})
        spoken = client.post(
            f"{api}/assessment",
            json={"text": text, "input_method": "voice", "speech_language": "hi-IN"},
        )
        assert typed.status_code == spoken.status_code == 201
        typed_payload, spoken_payload = typed.json(), spoken.json()

        assert _concepts(typed_payload, negated=False) == _concepts(
            spoken_payload, negated=False
        )
        assert typed_payload["language"]["language"] == spoken_payload["language"]["language"]
        assert (
            typed_payload["decision"]["indicator_score"]
            == spoken_payload["decision"]["indicator_score"]
        )
        # Provenance differs, and only provenance.
        assert typed_payload["input_method"] == "text"
        assert spoken_payload["input_method"] == "voice"
        assert spoken_payload["speech_language"] == "hi-IN"
