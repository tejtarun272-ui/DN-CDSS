# Terminology Normalisation

How surface forms in six languages become one canonical clinical concept, and how
the project avoids asserting regional-language medical terminology it cannot cite.

## The canonical concept

Every clinical concept has a stable, language-independent key:

```
symptom.burning
├── en        burning, burning sensation, burning feet ...
├── hi        जलन, जलन होना, जलना, आग लगना, तपन ...
├── hinglish  jalan, jalna, jalte hain, jalann ...
├── te        మంట, ఉరి
├── kn        ಉರಿ
├── ml        കത്തുന്ന പോലെ, കത്തുന്ന പോലെ വേദന, എരിച്ചിൽ
└── ta        எரிச்சல், எரிச்சலும்
```

The key is what the decision ruleset, the knowledge base links and the stored
assessment rows all reference. Language exists only on the *variants*.

Consequence: adding a dialect word, a spelling variant or a whole new language is a
**data edit** followed by re-running the loader. It is never a code change. There
is no mapping table in any `.py` file.

## Variant schema

```yaml
- concept_key: symptom.burning
  entity_type: SYMPTOM
  label_en: "Burning sensation"
  variants:
    - form: "మంట"
      language: te
      script: telugu
      type: canonical            # canonical | synonym | transliteration
                                 # | colloquial | spelling_variant
      weight: 1.0                # multiplies the grounding score
      verification: supervisor_validated
      verification_source: "Project supervisor validated clinical sentence set, 2026-09"
```

`weight` lets loose colloquialisms match while requiring a stronger signal to win,
so `जल रहे` (0.9) does not outrank the canonical `जलन` (1.0) on equal evidence.

## Provenance: the integrity mechanism

This is the part that matters for research honesty. Regional-language clinical
terminology is easy to generate and hard to verify, and a fabricated Telugu symptom
term would be indistinguishable from a real one in the output.

Every variant therefore carries a `verification` level:

| Level | Meaning | Source required |
|---|---|---|
| `supervisor_validated` | Confirmed by a native speaker on the project team, citing the validated sentence it appears in | **yes** |
| `published_instrument` | Taken from a published, validated questionnaire | **yes** |
| `project_authored` | Written during development, exercised by the labelled evaluation set, not independently validated | no |
| `unverified` | Accuracy not established | no |

The loader **rejects** a variant claiming an attributed level without a
`verification_source` (`app/knowledge/loader.py`). The guarantee is enforced, not
documented-and-hoped-for. Asserted by `test_regional_variants_cite_a_source`.

### Current state, from the live database

`GET /api/languages` computes this; do not trust a number copied into prose.

| Language | Variants | Concepts covered | Attributed | Level |
|---|---|---|---|---|
| English | 116 | 54 / 54 | 0 | `project_authored` |
| Hindi | 207 | 54 / 54 | 0 | `project_authored` |
| Hinglish | 163 | 52 / 54 | 0 | `project_authored` |
| Telugu | 9 | **5 / 54** | 9 | `supervisor_validated` |
| Kannada | 9 | **5 / 54** | 9 | `supervisor_validated` |
| Malayalam | 12 | **5 / 54** | 12 | `supervisor_validated` |
| Tamil | 11 | **5 / 54** | 11 | `supervisor_validated` |

Read that honestly: **Dravidian terminology covers 5 of 54 matchable concepts.**
Every one of those terms is attributable. The remaining 49 concepts have no
validated Dravidian term and therefore no native label.

This is a deliberate outcome, not an oversight. Validated Dravidian clinical
terminology does exist in the literature — a Malayalam S-LANSS validation from the
Regional Cancer Centre, Thiruvananthapuram, and DN4 translations across many
languages — but the instrument item wording is not freely reproducible. The choice
was between citing 5 concepts and inventing 49.

### What happens at a coverage gap

The localisation builder falls back to the English label and sets
`label_language: "en"`, `is_fallback: true`. The UI renders that with an `en`
marker and a note that some names are shown in English. Nothing is invented, and
the user is not misled about what was translated. See
`test_unvalidated_concept_falls_back_and_says_so`.

### Filling a gap

1. Obtain a validated term — native-speaker clinician review, or a published
   validated instrument.
2. Add the variant with `verification` and `verification_source`.
3. `python scripts/init_knowledge.py` (embeds the new form).
4. `python ml/scripts/evaluate_cross_language.py` to confirm it grounds.

## Script validation

The loader cross-checks the declared `script` against the characters actually
present and refuses a mismatch. This failure is otherwise silent and expensive: per
script gating means a Tamil form mislabelled `script: telugu` would never match any
input, and nothing would report an error. Asserted by
`test_variant_script_matches_its_characters`.

## How a span reaches a concept

Two similarity channels, fused:

1. **Embedding channel** (weight 0.75) — cosine between the span embedding and the
   variant embedding, both from LaBSE.
2. **Orthographic channel** (weight 0.25) — Dice overlap of character trigrams over
   *folded* forms. Catches unseen romanised spellings that the encoder has not seen.

Then a sequence of precision guards, each added in response to an observed false
positive:

| Guard | Setting | Problem it fixes |
|---|---|---|
| Same-script gating | `EXTRACTION_ALLOW_CROSS_SCRIPT_MATCH=false` | A Tamil span matching a Telugu variant on cosine alone |
| Orthographic floor | `0.15` within script | `nange` → `jalna` at 0.94 cosine with zero character overlap |
| Length penalty | `alpha=0.5` on content-token ratio | short `pair` matching long `nange pair chalna` |
| Winner-take-all | `span_margin=0.05` | one span grounding to many concepts |
| Token alignment | same-script only | folded/unfolded token mismatch destroying recall |
| Temporal masking | parser runs first | `saal` in a duration re-matching as `smoking` |

### Script gating is load-bearing for six scripts

The Hindi-era implementation compared `is_devanagari == is_devanagari`, a boolean.
With six scripts that is wrong in a specific and dangerous way: a Tamil span and a
Telugu variant are *both* non-Devanagari, so the boolean test calls them same-script
and permits `எரிச்சல்` to match `మంట` on cosine alone.

The fix compares actual script identity per span and per variant
(`app/nlp/extraction.py`, `_script_id`). An unrecognised script name maps to a
distinct negative id, so a typo in a terminology file surfaces as "this variant
never matches" rather than "this variant matches everything".

Asserted by `test_scripts_do_not_bleed_into_each_other`.

## Where localisation gets clinical labels

From the terminology, not from the locale bundles. `concept_label()` in
`app/localization/output.py` prefers the canonical variant for the target language,
then any variant for it, then `label_hi` for Hindi, then `label_en`.

Duplicating symptom names into the locale bundles would create a second copy of the
medical vocabulary free to drift from the one the extractor matches against, with
the provenance record left behind. The bundles carry headings and connectives only.

## Files

| Path | Contents |
|---|---|
| `knowledge/terminology/symptoms.yaml` | 16 symptom concepts |
| `knowledge/terminology/anatomy_attributes.yaml` | body locations, severity, frequency, temporal patterns, aggravating/relieving factors |
| `knowledge/terminology/risk_history.yaml` | risk factors, history, red flags, reference-only clinical concepts |
| `backend/app/nlp/terminology.py` | index construction, both similarity channels |
| `backend/app/knowledge/loader.py` | ingest, provenance and script validation |
