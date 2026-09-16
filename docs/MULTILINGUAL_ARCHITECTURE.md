# Multilingual Architecture

How one pipeline serves eight input varieties — English, Hindi, Telugu, Kannada,
Malayalam, Tamil, Hinglish and code-mixed — without any per-language branch in the
clinical logic.

## The load-bearing idea

Language is a property of the *surface text*. Clinical meaning is not. The
architecture separates the two at one specific point, the **canonical concept
key**, and everything downstream of that point is language-blind.

```
     user text (any supported language)
              │
    ┌─────────▼──────────┐
    │ 1 normalisation    │  Unicode NFC, invisible chars, nukta folding,
    │   offset-preserving│  digit mapping.  Offsets tracked so the UI can
    └─────────┬──────────┘  highlight the exact substring the user typed.
              │
    ┌─────────▼──────────┐
    │ 2 language ID      │  Unicode script ratio + romanised-Hindi marker
    │   script + lexicon │  lexicon.  Reports composition, not just a label.
    └─────────┬──────────┘
              │            ◄── answers "what language is this?" ONLY.
              │                Never consulted about clinical meaning.
    ┌─────────▼──────────┐
    │ 3 candidate spans  │  Word n-grams, temporal spans masked out first.
    └─────────┬──────────┘
              │
    ┌─────────▼──────────┐
    │ 4 multilingual     │  LaBSE.  One model, all six scripts.
    │   transformer      │  Subword tokenisation + mean-pooled embeddings.
    └─────────┬──────────┘
              │
    ┌─────────▼──────────┐
    │ 5 grounding        │  Span embeddings vs terminology variant embeddings,
    │   → CONCEPT KEYS   │  gated by script identity, fused with an
    └─────────┬──────────┘  orthographic channel, winner-take-all per span.
              │
   ═══════════▼═══════════  ◄── THE LANGUAGE BOUNDARY
              │                 Below this line nothing knows what language
              │                 the input was in.
    ┌─────────▼──────────┐
    │ 6 negation +       │  Per-cue scope direction, per language, but the
    │   temporal         │  OUTPUT is a boolean and a number.
    └─────────┬──────────┘
              │
    ┌─────────▼──────────┐
    │ 7 knowledge        │  Concept keys → canonical English labels → vector
    │   retrieval        │  search over one shared knowledge base.
    └─────────┬──────────┘
              │
    ┌─────────▼──────────┐
    │ 8 decision support │  Declarative ruleset over concept keys.  Zero
    │                    │  language awareness.  Identical for all inputs.
    └─────────┬──────────┘
              │
   ═══════════▼═══════════  ◄── localisation happens ONLY here
              │
    ┌─────────▼──────────┐
    │ 9 localised output │  Structured result + locale bundle → rendered text.
    └────────────────────┘
```

## Why the boundary is where it is

Placing the boundary at the concept key rather than later has a consequence worth
stating plainly: **a language-detection error cannot change a clinical finding.**
It can only change which language the answer is written in. Verified by
`test_language_choice_changes_presentation_not_findings`, which forces the output
language to Tamil on English input and asserts the extracted concept set is
byte-identical.

The inverse arrangement — translate to English, then analyse — was rejected. It
would make every clinical result depend on translation quality for five languages,
and translation errors would be indistinguishable from extraction errors.

## What is per-language, and what is not

Per-language configuration exists, but only in the *surface* layers, and always as
data rather than code:

| Layer | Per-language? | Where it lives |
|---|---|---|
| Unicode script blocks | yes, factual | `app/nlp/languages.py` (`SCRIPT_BLOCKS`) |
| Script → language | yes, policy | `normalization.yaml` `script_languages` |
| Stopwords | yes | `normalization.yaml` `stopwords.<code>` |
| Morphological suffixes | yes | `normalization.yaml` `morphology.suffixes` |
| Negation cues + scope direction | yes | `negation.yaml` `negation_cues[].language` |
| Numerals and time units | yes | `temporal.yaml` |
| Terminology variants | yes | `knowledge/terminology/*.yaml` |
| Presentation strings | yes | `knowledge/localization/*.yaml` |
| **Transformer** | **no** | one model for all |
| **Knowledge base** | **no** | one corpus, English content |
| **Decision ruleset** | **no** | `decision_rules.yaml`, concept keys only |
| **Scoring / thresholds** | **no** | one configured value for all languages |

Adding a seventh language touches only the first group. There is no
`if language == ...` anywhere in `app/decision/`, `app/knowledge/` or
`app/explain/` — verified by the hardcoding audit in `docs/TESTING.md`.

## Two facts about language, not one

`detected_language` and `output_language` are stored separately because they
answer different questions and can legitimately differ:

- Code-mixed Tamil+English detects as `mixed` but renders in `tamil`.
- A user may override the output language; detection still records what was
  actually written.

`LanguageIdentification` therefore carries `components` (what languages are
present, with shares) alongside the headline label. That is what lets the UI say
**"Hindi + English"** instead of the unhelpful "mixed", and it is why `mixed` is
described in the code as a *composition status* rather than a language.

## Confidence is computed, not asserted

Two independent factors, multiplied:

- **margin** — how far the deciding ratio cleared its configured threshold.
- **evidence** — how much text the decision rests on.

The second matters more than it looks. One word matching the marker lexicon gives
a marker ratio of 1.0, which without damping becomes confidence 1.0 for the input
`"jalan"`. Scaling by token count yields 0.25 instead and sets `is_uncertain`,
which is what triggers the manual language selector in the UI.

There is a deliberate asymmetry here. A single *Latin-script* word is genuinely
ambiguous, because the script identifies nothing. A single *Telugu* word is not:
Telugu script is written by exactly one supported language, so confidence stays
high. Reporting uncertainty there would be false modesty. See
`test_short_latin_input_is_uncertain` and `test_short_indic_input_is_confident`.

## Where localisation gets its clinical vocabulary

Not from the locale bundles. Symptom and body-part names are derived at render
time from the **canonical terminology variant** for the target language, which
already exists in `knowledge/terminology/*.yaml` with a provenance record.

Duplicating them into the bundles would create a second copy of the medical
vocabulary, free to drift from the one the extractor actually matches against, and
stripped of its provenance. The consequence is that a concept with no validated
variant in a language has no native label — so the builder falls back to English
and marks the field `label_language: "en"`, which the UI surfaces. See
`docs/TERMINOLOGY_NORMALIZATION.md`.

## Related documents

- `docs/MODEL_STRATEGY.md` — why LaBSE, with the measurements
- `docs/REGIONAL_LANGUAGE_NLP.md` — script and morphology handling per language
- `docs/CODE_MIXING.md` — mixed-script input
- `docs/TERMINOLOGY_NORMALIZATION.md` — the canonical concept layer and provenance
- `docs/MULTILINGUAL_EVALUATION.md` — cross-language consistency measurement
- `docs/LANGUAGE_SUPPORT.md` — what is actually supported, per language
