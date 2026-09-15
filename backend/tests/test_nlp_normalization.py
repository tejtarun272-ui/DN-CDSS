"""Normalisation, tokenisation, language identification and temporal parsing.

These are the layers everything else depends on, and they are pure functions, so
they are tested exhaustively and without a database or a model.
"""

from __future__ import annotations

import pytest

from app.nlp.normalizer import (
    Language,
    content_tokens,
    fold_roman,
    identify_language,
    normalize_text,
    tokenize,
)
from app.nlp.temporal import extract_durations, extract_onsets


class TestNormalization:
    def test_devanagari_digits_become_ascii(self, resources) -> None:
        result = normalize_text("३ महीने से", resources.normalization)
        assert result.text.startswith("3")

    def test_zero_width_characters_are_removed(self, resources) -> None:
        # Zero-width joiners survive copy-paste from messaging apps and silently
        # split tokens.
        result = normalize_text("जल\u200bन", resources.normalization)
        assert result.text == "जलन"

    def test_nukta_is_folded_on_loan_consonants(self, resources) -> None:
        """"ज़्यादा" and "ज्यादा" are the same word and must normalise together.

        Regression guard: these sequences are two codepoints that Unicode refuses to
        compose, so an implementation keyed on single characters silently skips them.
        """
        assert normalize_text("ज़्यादा", resources.normalization).text == normalize_text(
            "ज्यादा", resources.normalization
        ).text
        assert normalize_text("क़रीब", resources.normalization).text == normalize_text(
            "करीब", resources.normalization
        ).text

    def test_retroflex_flap_nukta_is_preserved(self, resources) -> None:
        """ड़ and ढ़ are distinct Hindi phonemes; folding them would merge words."""
        assert "\u093c" in normalize_text("बड़ा", resources.normalization).text

    def test_whitespace_is_collapsed(self, resources) -> None:
        result = normalize_text("पैरों    में     जलन", resources.normalization)
        assert result.text == "पैरों में जलन"

    def test_emphasis_repetition_is_collapsed(self, resources) -> None:
        result = normalize_text("dardddddd", resources.normalization)
        assert result.text == "dardd"

    def test_danda_becomes_full_stop(self, resources) -> None:
        assert "." in normalize_text("जलन है।", resources.normalization).text

    @pytest.mark.parametrize(
        "raw",
        [
            "मेरे पैरों में जलन और सुन्नपन है",
            "पैरों    में  जलन",
            "३ महीने से dard",
            "जल\u200bन नहीं",
            "PAIRON MEIN JALAN",
        ],
    )
    def test_offset_map_recovers_original_text(self, resources, raw: str) -> None:
        """Every normalised span must map back to a valid original span.

        This is the invariant that lets the UI highlight what the user typed. If it
        breaks, highlights silently point at the wrong characters.
        """
        result = normalize_text(raw, resources.normalization)
        assert len(result.offset_map) == len(result.text)
        for start in range(len(result.text)):
            for end in range(start + 1, min(start + 6, len(result.text)) + 1):
                original_start, original_end = result.to_original_span(start, end)
                assert 0 <= original_start < original_end <= len(result.original)

    def test_offset_map_points_at_the_right_substring(self, resources) -> None:
        raw = "मेरे  पैरों में जलन"
        result = normalize_text(raw, resources.normalization)
        position = result.text.index("जलन")
        assert result.original_slice(position, position + 3) == "जलन"


class TestFoldRoman:
    def test_vowel_length_variants_converge(self, resources) -> None:
        """The folding rules target vowel length and aspiration, not epenthesis.

        "soonapaan" and "sunnapan" differ only in vowel length and doubled
        consonants, which the rules normalise away. "sunnpan" additionally omits a
        vowel, which no rule inserts - so it is deliberately NOT expected to
        converge here. That case is covered by the embedding channel instead.
        """
        assert fold_roman("soonapaan", resources.normalization) == fold_roman(
            "sunnapan", resources.normalization
        )
        assert fold_roman("jalaan", resources.normalization) == fold_roman(
            "jalan", resources.normalization
        )
        assert fold_roman("jhanjhanahat", resources.normalization) == fold_roman(
            "jhanjhanahaat", resources.normalization
        )

    def test_devanagari_is_not_destroyed(self, resources) -> None:
        """Regression: the folding rule set ends with a strip-non-ASCII rule.

        Applying it to Devanagari erased the text entirely and silently disabled
        the orthographic similarity channel for all Hindi input.
        """
        assert fold_roman("जलन", resources.normalization) == "जलन"
        assert fold_roman("सुन्नपन", resources.normalization) != ""

    def test_case_is_folded_for_latin(self, resources) -> None:
        assert fold_roman("JALAN", resources.normalization) == fold_roman(
            "jalan", resources.normalization
        )


class TestTokenization:
    def test_tokens_carry_correct_offsets(self) -> None:
        text = "पैरों में जलन"
        for token in tokenize(text):
            assert text[token.start : token.end] == token.text

    def test_punctuation_is_a_separate_token(self) -> None:
        tokens = [token.text for token in tokenize("जलन, सुन्नपन")]
        assert "," in tokens

    def test_content_tokens_drop_function_words(self, resources) -> None:
        tokens = content_tokens("पैरों में जलन है", resources.normalization.stopwords)
        assert "में" not in tokens
        assert "है" not in tokens
        assert "जलन" in tokens


class TestLanguageIdentification:
    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            ("मेरे पैरों में जलन और सुन्नपन है", Language.HINDI),
            ("mere pairon mein jalan hai aur sunnpan bhi hai", Language.HINGLISH),
            ("I have burning and numbness in both feet", Language.ENGLISH),
            ("मेरे pair mein burning हो रही है", Language.MIXED),
        ],
    )
    def test_classifies_the_four_input_styles(self, resources, text: str, expected) -> None:
        result = identify_language(text, tokenize(text), resources.normalization)
        assert result.language is expected

    def test_reports_evidence_not_just_a_label(self, resources) -> None:
        text = "मेरे पैरों में जलन है"
        result = identify_language(text, tokenize(text), resources.normalization)
        assert result.reason
        assert 0.0 <= result.confidence <= 1.0
        assert result.script_profile.devanagari_characters > 0

    def test_non_alphabetic_input_is_unknown(self, resources) -> None:
        text = "12345 !!! ???"
        result = identify_language(text, tokenize(text), resources.normalization)
        assert result.language is Language.UNKNOWN
        assert result.confidence == 0.0


class TestDurationParsing:
    @pytest.mark.parametrize(
        ("text", "expected_days"),
        [
            ("पिछले तीन महीने से", 91.31),
            ("3 mahine se", 91.31),
            ("for 6 months", 182.62),
            ("5 saal se", 1826.25),
            ("बीस साल से", 7305.0),
            ("2 hafte se", 14.0),
            ("10 din se", 10.0),
        ],
    )
    def test_numeric_durations(self, resources, text: str, expected_days: float) -> None:
        mentions = extract_durations(text, resources.temporal)
        assert mentions, f"no duration parsed from {text!r}"
        assert mentions[0].days == pytest.approx(expected_days, abs=0.05)

    def test_fraction_word(self, resources) -> None:
        mentions = extract_durations("डेढ़ साल से", resources.temporal)
        assert mentions
        assert mentions[0].days == pytest.approx(547.88, abs=0.05)

    def test_devanagari_digits_after_normalisation(self, resources) -> None:
        normalized = normalize_text("३ महीने से", resources.normalization)
        mentions = extract_durations(normalized.text, resources.temporal)
        assert mentions
        assert mentions[0].days == pytest.approx(91.31, abs=0.05)

    def test_vague_duration_is_flagged_approximate(self, resources) -> None:
        mentions = extract_durations("कई सालों से", resources.temporal)
        assert mentions
        assert mentions[0].approximate is True
        # A vague expression yields a lower bound, so its confidence is derated.
        assert mentions[0].confidence < 1.0

    def test_no_duration_in_plain_text(self, resources) -> None:
        assert extract_durations("पैरों में जलन है", resources.temporal) == []

    def test_onset_detection(self, resources) -> None:
        sudden = extract_onsets("अचानक शुरू हुआ", resources.temporal)
        gradual = extract_onsets("धीरे-धीरे बढ़ रहा है", resources.temporal)
        assert sudden and sudden[0].onset == "sudden"
        assert gradual and gradual[0].onset == "gradual"
