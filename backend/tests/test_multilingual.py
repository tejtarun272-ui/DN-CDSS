"""Multilingual behaviour: script handling, detection, morphology, localisation.

These tests protect the properties that make the system genuinely multilingual
rather than nominally so, and they are written to fail loudly if the six-script
generalisation regresses back to Devanagari-only assumptions.

They deliberately avoid asserting on model outputs. Anything that depends on the
encoder belongs in the evaluation scripts under ``ml/scripts``, where a change in
score is reported as a measurement rather than as a broken test.
"""

from __future__ import annotations

import pytest

from app.localization.output import (
    concept_label,
    describe_language,
    format_duration,
    resolve_target_language,
)
from app.localization.resources import (
    REFERENCE_LOCALE,
    get_locale_bundle,
    get_localization_catalogue,
)
from app.nlp.languages import (
    ALL_VIRAMAS,
    INDIC_SCRIPTS,
    OUTPUT_LANGUAGES,
    SELECTABLE_LANGUAGES,
    Language,
    Script,
    is_indic,
    script_of,
)
from app.nlp.normalizer import (
    LanguageComponent,
    LanguageIdentification,
    build_script_profile,
    fold_roman,
    identify_language,
    morphological_forms,
    normalize_text,
    tokenize,
)

# Supervisor-validated sentences, one per language. Reused across tests so a
# change to the validated set propagates everywhere.
SENTENCES: dict[Language, str] = {
    Language.ENGLISH: "My feet have been burning and numb for three months.",
    Language.HINDI: "मेरे पैरों में पिछले तीन महीनों से जलन और सुन्नपन है।",
    Language.TELUGU: "గత మూడు నెలలుగా నా కాళ్లలో మంట మరియు తిమ్మిరి ఉంది.",
    Language.KANNADA: "ಕಳೆದ ಮೂರು ತಿಂಗಳಿಂದ ನನ್ನ ಕಾಲುಗಳಲ್ಲಿ ಉರಿ ಮತ್ತು ಮರಗಟ್ಟುವಿಕೆ ಇದೆ.",
    Language.MALAYALAM: (
        "കഴിഞ്ഞ മൂന്ന് മാസമായി എന്റെ കാലുകളിൽ കത്തുന്ന പോലെ വേദനയും മരവിപ്പും അനുഭവപ്പെടുന്നു."
    ),
    Language.TAMIL: "கடந்த மூன்று மாதங்களாக என் கால்களில் எரிச்சலும் உணர்வின்மையும் உள்ளது.",
}

SCRIPT_SAMPLES: dict[Script, str] = {
    Script.DEVANAGARI: "जलन",
    Script.TELUGU: "మంట",
    Script.KANNADA: "ಉರಿ",
    Script.MALAYALAM: "മരവിപ്പ്",
    Script.TAMIL: "எரிச்சல்",
    Script.LATIN: "burning",
}


class TestScriptDetection:
    """Script identification must cover all six writing systems, not just two."""

    @pytest.mark.parametrize(("script", "sample"), list(SCRIPT_SAMPLES.items()))
    def test_each_script_is_identified(self, script: Script, sample: str) -> None:
        assert script_of(sample) is script

    def test_scripts_do_not_bleed_into_each_other(self) -> None:
        # The Dravidian blocks are adjacent in Unicode, so an off-by-one range
        # would silently classify Kannada as Telugu. Every sample must map to
        # exactly one script and no other.
        for script, sample in SCRIPT_SAMPLES.items():
            profile = build_script_profile(sample)
            present = {s for s in Script if profile.count(s)}
            assert present == {script}, f"{sample!r} leaked into {present}"

    def test_indic_scripts_exclude_latin(self) -> None:
        assert Script.LATIN not in INDIC_SCRIPTS
        assert len(INDIC_SCRIPTS) == 5

    def test_is_indic_covers_every_indic_script(self) -> None:
        for script, sample in SCRIPT_SAMPLES.items():
            assert is_indic(sample) is (script is not Script.LATIN)

    def test_profile_reports_per_script_counts_and_dominance(self) -> None:
        profile = build_script_profile("என் கால்களில் burning")
        assert profile.dominant_indic_script is Script.TAMIL
        assert profile.count(Script.LATIN) == len("burning")
        # Legacy keys stay available so stored payloads remain readable.
        assert profile.to_dict()["devanagari_characters"] == 0
        assert "script_counts" in profile.to_dict()


class TestFoldRoman:
    """The orthographic channel must not be destroyed for any Indic script."""

    @pytest.mark.parametrize(
        "sample", [text for script, text in SCRIPT_SAMPLES.items() if script is not Script.LATIN]
    )
    def test_indic_text_survives_folding(self, sample, linguistic_resources) -> None:
        # The folding rules end with a [^a-z0-9 ] cleanup. Applying them to any
        # Indic script would return an empty string and silently zero the
        # orthographic similarity channel for that language.
        folded = fold_roman(sample, linguistic_resources.normalization)
        assert folded.strip(), f"folding erased {sample!r}"
        assert folded == sample.lower().strip()

    def test_latin_text_is_still_folded(self, linguistic_resources) -> None:
        folded = fold_roman("Jalann", linguistic_resources.normalization)
        assert folded != "jalann"  # phonetic rules did apply
        assert folded.isascii()


class TestLanguageIdentification:
    @pytest.mark.parametrize(("language", "sentence"), list(SENTENCES.items()))
    def test_each_language_is_detected(
        self, language: Language, sentence: str, linguistic_resources
    ) -> None:
        resource = linguistic_resources.normalization
        normalized = normalize_text(sentence, resource)
        result = identify_language(normalized.text, tokenize(normalized.text), resource)
        assert result.language is language
        assert result.primary_language is language
        assert not result.is_uncertain

    def test_hinglish_is_separated_from_english(self, linguistic_resources) -> None:
        resource = linguistic_resources.normalization
        for text, expected in [
            ("Mere pairon mein 3 months se jalan aur sunnpan hai.", Language.HINGLISH),
            ("My feet have been burning and numb for three months.", Language.ENGLISH),
        ]:
            normalized = normalize_text(text, resource)
            result = identify_language(normalized.text, tokenize(normalized.text), resource)
            assert result.language is expected

    def test_code_mixed_input_reports_both_languages(self, linguistic_resources) -> None:
        resource = linguistic_resources.normalization
        normalized = normalize_text("என் கால்களில் burning மற்றும் numbness", resource)
        result = identify_language(normalized.text, tokenize(normalized.text), resource)
        assert result.language is Language.MIXED
        assert result.is_mixed
        languages = [component.language for component in result.components]
        assert Language.TAMIL in languages
        assert Language.ENGLISH in languages
        # Presentation follows the dominant non-English component, so a
        # Tamil+English speaker gets Tamil rather than English.
        assert result.primary_language is Language.TAMIL

    def test_short_latin_input_is_uncertain(self, linguistic_resources) -> None:
        # One romanised word carries almost no evidence: script says nothing
        # about language and the marker lexicon has one token to work with.
        resource = linguistic_resources.normalization
        for text in ("jalan", "pain", "numbness"):
            normalized = normalize_text(text, resource)
            result = identify_language(normalized.text, tokenize(normalized.text), resource)
            assert result.is_uncertain, f"{text!r} should be uncertain"
            assert result.confidence < resource.language_uncertain_below

    def test_short_indic_input_is_confident(self, linguistic_resources) -> None:
        # Deliberately asymmetric with the Latin case above. Telugu script is
        # written by exactly one supported language, so one word is sufficient
        # evidence and claiming uncertainty would be false modesty.
        resource = linguistic_resources.normalization
        for text in ("మంట", "எரிச்சல்", "ಮರಗಟ್ಟುವಿಕೆ"):
            normalized = normalize_text(text, resource)
            result = identify_language(normalized.text, tokenize(normalized.text), resource)
            assert not result.is_uncertain, f"{text!r} should be confident"

    def test_confidence_is_never_a_constant(self, linguistic_resources) -> None:
        resource = linguistic_resources.normalization
        scores = set()
        for text in [*SENTENCES.values(), "jalan", "pain", "Mere pair mein jalan hai"]:
            normalized = normalize_text(text, resource)
            scores.add(
                identify_language(normalized.text, tokenize(normalized.text), resource).confidence
            )
        # A fixed value such as 0.99 for every input is the failure this guards.
        assert len(scores) > 1

    def test_no_alphabetic_input_is_unknown(self, linguistic_resources) -> None:
        resource = linguistic_resources.normalization
        result = identify_language("123 !!!", tokenize("123 !!!"), resource)
        assert result.language is Language.UNKNOWN
        assert result.confidence == 0.0
        assert result.is_uncertain


class TestMorphology:
    """Agglutinative suffix handling for the four Dravidian languages."""

    @pytest.mark.parametrize(
        ("language", "inflected", "expected_base"),
        [
            ("te", "కాళ్లలో", "కాళ్ల"),
            ("kn", "ಕಾಲುಗಳಲ್ಲಿ", "ಕಾಲು"),
            ("ml", "കാലുകളിൽ", "കാലു"),
            ("ta", "கால்களில்", "கால்"),
        ],
    )
    def test_locative_forms_reach_their_base(
        self, language, inflected, expected_base, linguistic_resources
    ) -> None:
        forms = morphological_forms(inflected, linguistic_resources.normalization, language)
        assert expected_base in forms

    def test_surface_form_is_always_retained(self, linguistic_resources) -> None:
        # The safety property: stripping only ADDS candidate forms. An incorrect
        # strip can fail to help but can never lose a match the surface form
        # would have made.
        resource = linguistic_resources.normalization
        for language, text in [("te", "కాళ్లలో"), ("ta", "மாதங்களாக"), ("hi", "पैरों")]:
            assert morphological_forms(text, resource, language)[0] == text

    def test_no_dangling_virama_except_where_valid(self, linguistic_resources) -> None:
        resource = linguistic_resources.normalization
        # Telugu, Kannada and Malayalam are vowel-final in practice, so a stem
        # ending in a virama means the suffix match cut a consonant cluster.
        for language, text in [("te", "కాళ్లలో"), ("kn", "ಕಾಲುಗಳಲ್ಲಿ"), ("ml", "കാലുകളിൽ")]:
            for form in morphological_forms(text, resource, language):
                assert form[-1] not in ALL_VIRAMAS, f"{language}: {form!r} ends mid-cluster"

    def test_tamil_may_end_in_pulli(self, linguistic_resources) -> None:
        # கால் is a complete Tamil word, so the virama rule must be per language
        # rather than global.
        forms = morphological_forms("கால்களில்", linguistic_resources.normalization, "ta")
        assert "கால்" in forms

    def test_languages_without_suffixes_are_unchanged(self, linguistic_resources) -> None:
        # Hindi and English mark case with separate words, so there is nothing to
        # strip and the function must not invent a stem.
        resource = linguistic_resources.normalization
        for language, text in [("hi", "पैरों"), ("en", "feet"), ("hinglish", "pairon")]:
            assert morphological_forms(text, resource, language) == (text,)


class TestLocalizationBundles:
    def test_every_output_language_has_a_bundle(self) -> None:
        catalogue = get_localization_catalogue()
        for language in OUTPUT_LANGUAGES:
            assert str(language) in catalogue.bundles, f"missing bundle for {language}"

    def test_bundles_agree_with_the_reference_key_set(self) -> None:
        catalogue = get_localization_catalogue()
        reference = set(catalogue.reference.strings)
        for name, bundle in catalogue.bundles.items():
            assert set(bundle.strings) == reference, f"{name} key set differs"

    def test_every_language_carries_a_disclaimer(self) -> None:
        # The application must never present a result without stating that it is
        # not a diagnosis, in whatever language it is rendering.
        for language in OUTPUT_LANGUAGES:
            bundle = get_locale_bundle(language)
            assert bundle.disclaimer.strip()

    def test_unreviewed_translations_carry_the_english_disclaimer(self) -> None:
        # Safety-critical text: an unreviewed translation must ship the reviewed
        # English wording alongside it.
        for language in OUTPUT_LANGUAGES:
            bundle = get_locale_bundle(language)
            if bundle.locale == REFERENCE_LOCALE or bundle.is_reviewed:
                continue
            assert bundle.disclaimer_en, f"{bundle.locale} lacks disclaimer_en"

    def test_unknown_language_falls_back_to_english(self) -> None:
        # MIXED and UNKNOWN are legitimate detector outcomes with no bundle, and
        # must degrade to English rather than raising.
        for value in (Language.MIXED, Language.UNKNOWN, "klingon", None):
            assert get_locale_bundle(value).locale == REFERENCE_LOCALE

    def test_missing_key_raises_rather_than_rendering_a_path(self) -> None:
        from app.core.errors import ConfigurationError

        with pytest.raises(ConfigurationError):
            get_locale_bundle(Language.TAMIL).get("no.such.key")


class TestOutputLanguageResolution:
    def _identification(
        self, language: Language, components: tuple[LanguageComponent, ...], primary: Language
    ) -> LanguageIdentification:
        return LanguageIdentification(
            language=language,
            confidence=1.0,
            script_profile=build_script_profile("x"),
            hinglish_marker_count=0,
            hinglish_marker_ratio=0.0,
            reason="test",
            components=components,
            primary_language=primary,
        )

    def test_explicit_request_wins(self) -> None:
        identification = self._identification(
            Language.HINDI, (LanguageComponent(Language.HINDI, 1.0),), Language.HINDI
        )
        assert resolve_target_language(identification, Language.TAMIL) is Language.TAMIL
        assert resolve_target_language(identification, "telugu") is Language.TELUGU

    def test_mixed_input_renders_in_the_non_english_component(self) -> None:
        identification = self._identification(
            Language.MIXED,
            (LanguageComponent(Language.TAMIL, 0.6), LanguageComponent(Language.ENGLISH, 0.4)),
            Language.TAMIL,
        )
        assert resolve_target_language(identification) is Language.TAMIL

    def test_unknown_falls_back_to_english(self) -> None:
        identification = self._identification(Language.UNKNOWN, (), Language.UNKNOWN)
        assert resolve_target_language(identification) is Language.ENGLISH

    def test_invalid_request_is_ignored_not_fatal(self) -> None:
        identification = self._identification(
            Language.HINDI, (LanguageComponent(Language.HINDI, 1.0),), Language.HINDI
        )
        assert resolve_target_language(identification, "not-a-language") is Language.HINDI

    def test_language_display_never_shows_a_bare_code(self) -> None:
        identification = self._identification(
            Language.MIXED,
            (LanguageComponent(Language.HINDI, 0.7), LanguageComponent(Language.ENGLISH, 0.3)),
            Language.HINDI,
        )
        display = describe_language(identification, get_locale_bundle(Language.ENGLISH))
        assert display == "Hindi + English"
        assert "mixed" not in display


class TestDurationRendering:
    def test_duration_renders_in_each_language(self) -> None:
        rendered = {
            str(language): format_duration(
                get_locale_bundle(language), value=3, unit="month", days=91.31
            )
            for language in SELECTABLE_LANGUAGES
        }
        # Every language must produce something, and they must not all be the
        # same string, which would mean localisation silently did nothing.
        assert all(value for value in rendered.values())
        assert len(set(rendered.values())) > 1
        assert "3" in (rendered["english"] or "")

    def test_missing_duration_is_not_invented(self) -> None:
        bundle = get_locale_bundle(Language.ENGLISH)
        assert format_duration(bundle, value=None, unit=None, days=None) is None
        assert format_duration(bundle, days=0) is None

    def test_parser_value_is_preferred_over_recomputation(self) -> None:
        # The user said "three months"; the result must read 3 months rather than
        # a value re-derived from 91.31 days.
        bundle = get_locale_bundle(Language.ENGLISH)
        assert format_duration(bundle, value=3, unit="month", days=91.31) == "3 months"


class TestConceptLabels:
    def test_validated_language_gets_a_native_label(self, terminology_index) -> None:
        label = concept_label("symptom.burning", Language.TELUGU, terminology_index)
        assert label.label_language == str(Language.TELUGU)
        assert not label.is_fallback
        assert label.text == "మంట"

    def test_unvalidated_concept_falls_back_and_says_so(self, terminology_index) -> None:
        # No validated Telugu term exists for this concept. The honest behaviour
        # is an English label flagged as a fallback, never an invented Telugu one.
        label = concept_label("symptom.cramps", Language.TELUGU, terminology_index)
        assert label.is_fallback
        assert label.label_language == str(Language.ENGLISH)


class TestTerminologyProvenance:
    def test_regional_variants_cite_a_source(self, terminology_index) -> None:
        # The core integrity guarantee: no unattributed regional-language
        # clinical term may claim to be validated.
        regional = {"te", "kn", "ml", "ta"}
        checked = 0
        for variant in terminology_index.variants:
            if variant.language not in regional:
                continue
            checked += 1
            if variant.verification in {"supervisor_validated", "published_instrument"}:
                assert variant.verification_source, (
                    f"{variant.surface_form!r} claims {variant.verification} "
                    "without a source"
                )
        assert checked > 0, "no regional-language variants were loaded"

    def test_variant_script_matches_its_characters(self, terminology_index) -> None:
        # A Tamil form mislabelled `telugu` would never match Tamil input, and the
        # failure would be silent because per-script gating simply excludes it.
        for variant in terminology_index.variants:
            detected = script_of(variant.surface_form)
            if detected is None:
                continue
            assert str(detected) == variant.script, (
                f"{variant.surface_form!r} declares {variant.script} "
                f"but is written in {detected}"
            )


class TestMultilingualApi:
    """API-level guarantees for the multilingual contract."""

    def test_languages_endpoint_reports_coverage_not_claims(self, client, api: str) -> None:
        response = client.get(f"{api}/languages")
        assert response.status_code == 200
        payload = response.json()

        names = {entry["language"] for entry in payload["languages"]}
        for language in SELECTABLE_LANGUAGES:
            assert str(language) in names

        for entry in payload["languages"]:
            terminology = entry["terminology"]
            # Coverage must be a real fraction of the real concept count, so an
            # honest reader can see where support is thin.
            assert terminology["matchable_concepts_total"] > 0
            assert (
                terminology["concepts_covered"] <= terminology["matchable_concepts_total"]
            )
            # A language may legitimately have zero attributed variants; what it
            # must never do is claim attribution it cannot cite.
            assert terminology["attributed_variant_count"] <= terminology["variant_count"]
            assert "is_reviewed" in entry["interface"]

        # The caveat must be present: this endpoint's purpose is to prevent the
        # coverage numbers from being read as full parity.
        assert payload["coverage_caveat"]
        assert payload["encoder"]["model"]

    def test_assessment_rejects_an_unsupported_output_language(
        self, client, api: str
    ) -> None:
        response = client.post(
            f"{api}/assessment",
            json={"text": "My feet burn and feel numb.", "language": "klingon"},
        )
        # An unknown language must not fabricate a bundle; falling back to English
        # is acceptable, silently mislabelling the output is not.
        assert response.status_code in {201, 422}
        if response.status_code == 201:
            payload = response.json()
            assert payload["localized_output"]["language"] in {
                str(language) for language in OUTPUT_LANGUAGES
            }

    def test_language_choice_changes_presentation_not_findings(
        self, client, api: str
    ) -> None:
        text = "My feet have been burning and numb for three months."

        def concepts(payload: dict) -> set[str]:
            return {
                entity["concept_key"]
                for entity in payload["entities"]
                if entity.get("concept_key") and entity["entity_type"] == "SYMPTOM"
            }

        baseline = client.post(f"{api}/assessment", json={"text": text})
        assert baseline.status_code == 201
        baseline_payload = baseline.json()

        forced = client.post(f"{api}/assessment", json={"text": text, "language": "tamil"})
        assert forced.status_code == 201
        forced_payload = forced.json()

        # The whole point of the canonical representation: presentation language
        # is independent of clinical content.
        assert concepts(forced_payload) == concepts(baseline_payload)
        assert forced_payload["localized_output"]["language"] == "tamil"
        # Detection still reports what was actually written, not what was asked for.
        assert forced_payload["language"]["language"] == "english"
        assert forced_payload["language"]["requested_language"] == "tamil"

    def test_localized_output_never_exposes_a_raw_code(self, client, api: str) -> None:
        response = client.post(
            f"{api}/assessment",
            json={"text": "என் கால்களில் burning மற்றும் numbness"},
        )
        assert response.status_code == 201
        payload = response.json()
        display = payload["language"]["display_name"]
        # "mixed" is an internal status; a user must see the composition instead.
        assert display not in {"mixed", "unknown"}
        assert "+" in display or display in {"Tamil", "English"}

    def test_ambiguous_input_produces_no_symptoms(self, client, api: str) -> None:
        response = client.post(
            f"{api}/assessment", json={"text": "pair mein ajeeb feeling hai"}
        )
        assert response.status_code == 201
        payload = response.json()
        symptoms = [
            entity
            for entity in payload["entities"]
            if entity["entity_type"] == "SYMPTOM" and not entity["is_negated"]
        ]
        # Fabricating a symptom from a vague description is the failure mode here.
        assert symptoms == []

    def test_every_response_carries_a_localised_disclaimer(
        self, client, api: str
    ) -> None:
        for language in ("english", "hindi", "telugu", "kannada", "malayalam", "tamil"):
            response = client.post(
                f"{api}/assessment",
                json={"text": "My feet burn and feel numb.", "language": language},
            )
            assert response.status_code == 201
            localized = response.json()["localized_output"]
            assert localized["disclaimer"].strip(), f"{language} has no disclaimer"
            if not localized["is_reviewed_translation"] and localized["locale"] != "en":
                assert localized["disclaimer_en"], f"{language} lacks the English fallback"


class TestInputMethodProvenance:
    """Typed and dictated input must converge on one pipeline.

    The architectural claim is that voice is an *input method*, not a second
    analysis path. These tests assert that directly: identical text submitted both
    ways must produce identical clinical output, differing only in the provenance
    fields that record how it arrived.
    """

    TEXT = "मेरे पैरों में पिछले तीन महीनों से जलन और सुन्नपन है।"

    @staticmethod
    def _clinical_view(payload: dict) -> dict[str, object]:
        """The parts of a response that must NOT depend on input method."""
        return {
            "concepts": sorted(
                {
                    entity["concept_key"]
                    for entity in payload["entities"]
                    if entity.get("concept_key")
                }
            ),
            "negated": sorted(
                {
                    entity["concept_key"]
                    for entity in payload["entities"]
                    if entity.get("concept_key") and entity["is_negated"]
                }
            ),
            "evidence_count": len(payload["evidence"]),
            "indicator_score": (payload.get("decision") or {}).get("indicator_score"),
            "category_key": (payload.get("decision") or {}).get("category_key"),
            "detected_language": payload["language"]["language"],
        }

    def test_typed_and_dictated_text_produce_identical_clinical_output(
        self, client, api: str
    ) -> None:
        typed = client.post(
            f"{api}/assessment", json={"text": self.TEXT, "input_method": "text"}
        )
        dictated = client.post(
            f"{api}/assessment",
            json={
                "text": self.TEXT,
                "input_method": "voice",
                "speech_language": "hi-IN",
            },
        )
        assert typed.status_code == 201
        assert dictated.status_code == 201

        # The central assertion of the voice work: same text, same clinical result.
        assert self._clinical_view(dictated.json()) == self._clinical_view(typed.json())

    def test_provenance_is_recorded_and_read_back(self, client, api: str) -> None:
        response = client.post(
            f"{api}/assessment",
            json={
                "text": self.TEXT,
                "input_method": "voice",
                "speech_language": "te-IN",
            },
        )
        assert response.status_code == 201
        payload = response.json()
        assert payload["input_method"] == "voice"
        assert payload["speech_language"] == "te-IN"

        # Must survive the round trip, since the dashboard reads stored rows.
        fetched = client.get(f"{api}/assessment/{payload['id']}")
        assert fetched.json()["input_method"] == "voice"
        assert fetched.json()["speech_language"] == "te-IN"

    def test_typed_input_never_stores_a_speech_language(self, client, api: str) -> None:
        # Storing a dictation tag for typed input would imply a recognition step
        # that never happened, and would corrupt the cross-method statistics.
        response = client.post(
            f"{api}/assessment",
            json={"text": self.TEXT, "input_method": "text", "speech_language": "te-IN"},
        )
        assert response.status_code == 201
        assert response.json()["speech_language"] is None

    def test_input_method_defaults_to_text(self, client, api: str) -> None:
        # An older client that does not send the field must keep working.
        response = client.post(f"{api}/assessment", json={"text": self.TEXT})
        assert response.status_code == 201
        assert response.json()["input_method"] == "text"

    def test_unknown_input_method_is_rejected(self, client, api: str) -> None:
        response = client.post(
            f"{api}/assessment", json={"text": self.TEXT, "input_method": "telepathy"}
        )
        assert response.status_code == 422

    @pytest.mark.parametrize(
        ("tag", "accepted"),
        [
            ("hi-IN", True),
            ("te-IN", True),
            ("en", True),
            ("cmn-Hans-CN", True),
            ("not a tag!", False),
            ("<script>alert(1)</script>", False),
            ("../../etc/passwd", False),
        ],
    )
    def test_speech_language_shape_is_validated(
        self, client, api: str, tag: str, accepted: bool
    ) -> None:
        # Permissive about which tags are allowed, because engines accept a wide
        # and undocumented set and rejecting a valid one would block a working
        # language. Strict about shape, so the field cannot carry arbitrary text.
        response = client.post(
            f"{api}/assessment",
            json={"text": self.TEXT, "input_method": "voice", "speech_language": tag},
        )
        assert response.status_code == (201 if accepted else 422), tag

    def test_speech_language_is_not_the_detected_language(self, client, api: str) -> None:
        """A wrong dictation tag must not override text-based detection.

        This is the separation the requirement calls out: the recognition language
        is what the engine was *asked* to transcribe, while detection reports what
        the text actually is. Conflating them would let a mis-set selector
        mislabel the assessment.
        """
        response = client.post(
            f"{api}/assessment",
            json={
                "text": "My feet have been burning and numb for three months.",
                "input_method": "voice",
                # Deliberately mismatched: Telugu recognition, English text.
                "speech_language": "te-IN",
            },
        )
        assert response.status_code == 201
        payload = response.json()
        assert payload["speech_language"] == "te-IN"
        # Detection runs on the transcript and wins.
        assert payload["language"]["language"] == "english"

    def test_statistics_report_input_method_and_the_cross_tab(
        self, client, api: str
    ) -> None:
        client.post(
            f"{api}/assessment",
            json={"text": self.TEXT, "input_method": "voice", "speech_language": "hi-IN"},
        )
        client.post(f"{api}/assessment", json={"text": self.TEXT, "input_method": "text"})

        payload = client.get(f"{api}/statistics").json()
        methods = {item["key"] for item in payload["assessments_by_input_method"]}
        assert {"text", "voice"} <= methods

        # The cross-tab is what supports "does spoken Telugu behave like typed
        # Telugu?"; neither marginal alone can answer it.
        combined = {item["key"] for item in payload["assessments_by_language_and_method"]}
        assert any(key.endswith("/ voice") for key in combined)
        assert any(key.endswith("/ text") for key in combined)


class TestUnicodePreservation:
    """The typed-input path must not alter the user's characters.

    Audited and found clean - there is no ASCII filtering anywhere in the stack -
    so these tests exist to keep it that way. A regression here would be silent
    and would corrupt clinical text.
    """

    @pytest.mark.parametrize(("language", "text"), list(SENTENCES.items()))
    def test_input_text_is_returned_unchanged(
        self, client, api: str, language: Language, text: str
    ) -> None:
        response = client.post(f"{api}/assessment", json={"text": text})
        assert response.status_code == 201
        payload = response.json()
        # Byte-exact, not merely equivalent: no normalisation is applied to the
        # stored original, so the UI can highlight exact character offsets.
        assert payload["input_text"] == text
        assert len(payload["input_text"]) == len(text)

    @pytest.mark.parametrize(("language", "text"), list(SENTENCES.items()))
    def test_no_replacement_or_question_characters_appear(
        self, client, api: str, language: Language, text: str
    ) -> None:
        payload = client.post(f"{api}/assessment", json={"text": text}).json()
        for marker in ("\ufffd", "?"):
            if marker not in text:
                assert marker not in payload["input_text"], f"{marker!r} introduced"

    def test_code_mixed_scripts_both_survive(self, client, api: str) -> None:
        text = "Mere pairon mein जलन aur numbness hai."
        payload = client.post(f"{api}/assessment", json={"text": text}).json()
        assert payload["input_text"] == text
        # Both scripts must still be present after the round trip.
        assert "जलन" in payload["input_text"]
        assert "numbness" in payload["input_text"]

    def test_offsets_index_the_original_text(self, client, api: str) -> None:
        text = SENTENCES[Language.TAMIL]
        payload = client.post(f"{api}/assessment", json={"text": text}).json()
        for entity in payload["entities"]:
            start, end = entity["char_start"], entity["char_end"]
            # Offsets must address the ORIGINAL string, or the UI highlights the
            # wrong substring - which is why normalisation tracks an offset map.
            assert 0 <= start < end <= len(text)
            assert text[start:end] == entity["mention_text"]

    def test_validation_rejects_only_on_length(self, client, api: str) -> None:
        # Short Indic input must fail for being short, never for its script.
        short = client.post(f"{api}/assessment", json={"text": "ಉ"})
        assert short.status_code == 422
        # The same character count in Latin script must fail identically.
        latin = client.post(f"{api}/assessment", json={"text": "a"})
        assert latin.status_code == 422
        assert short.json()["error"]["code"] == latin.json()["error"]["code"]
