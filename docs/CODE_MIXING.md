# Code-Mixing

Handling input that contains more than one language, which in Indian clinical
settings is the normal register rather than an edge case.

## The two kinds

They need different mechanisms, and conflating them is a mistake:

**1. Mixed-script.** An Indic-script sentence with English medical terms embedded.

```
நா feet ல burning மற்றும் numbness இருக்கு
నా feet లో burning మరియు numbness ఉంది
मेरे feet में burning और numbness है
```

Script counting separates the languages directly — the Latin runs *are* the English
portion.

**2. Romanised (Hinglish).** Hindi written in Latin script, usually with English
clinical vocabulary alongside.

```
Mere pairon mein 3 months se jalan aur sunnpan hai.
Mere feet mein burning aur numbness hai, raat ko zyada hota hai.
```

Script counting is useless here: both halves are Latin. A marker lexicon of
romanised Hindi function words does the separation instead.

## Detection

For mixed-script input the detector reports `MIXED` as the *headline* label, but
`MIXED` is a **composition status, not a language**. Alongside it,
`LanguageIdentification.components` carries what is actually present with shares:

```json
{
  "language": "mixed",
  "display_name": "Tamil + English",
  "primary_language": "tamil",
  "confidence": 0.74,
  "is_mixed": true,
  "components": [
    { "language": "tamil",   "display_name": "Tamil",   "share": 0.62 },
    { "language": "english", "display_name": "English", "share": 0.38 }
  ]
}
```

Two design decisions here are worth stating:

**The UI never renders `language` directly.** It renders `display_name`, so a user
sees "Tamil + English" rather than the internal token "mixed". Asserted by
`test_localized_output_never_exposes_a_raw_code`.

**Output goes to the dominant non-English component.** A Tamil+English speaker is
better served by a Tamil result than an English one, so `primary_language` selects
the Tamil bundle. Asserted by
`test_code_mixed_input_reports_both_languages`.

Romanised code-mixing is reported as `HINGLISH` rather than `MIXED`, because both
halves are Latin script and there is no reliable way to attribute a share. That is
a stated limitation rather than a silent approximation.

## Why English medical terms ground correctly

Because they were always in the terminology. Every concept carries English variants
alongside its Indic ones:

```yaml
- concept_key: symptom.burning
  variants:
    - { form: "மంட",     language: te, script: telugu }
    - { form: "burning", language: en, script: latin }
```

So in `நா feet ல burning மற்றும் numbness இருக்கு`:

| Span | Script | Matches | Concept |
|---|---|---|---|
| `burning` | latin | `burning` (en) | `symptom.burning` |
| `numbness` | latin | `numbness` (en) | `symptom.numbness` |
| `feet` | latin | `feet` (en) | `body_location.foot` |
| `கால்களில்` | tamil | `கால்கள்` (ta) | `body_location.leg` |

Each span matches a variant **in its own script**. No translation step, no
cross-script matching, no language-conditional code path. The concepts converge
because concept keys are language-independent, which is the entire point of the
canonical layer.

## Script gating makes this safe

Cross-script matching is disabled by default
(`EXTRACTION_ALLOW_CROSS_SCRIPT_MATCH=false`) because in the Hindi-era evaluation it
was the source of *every* remaining false positive. Across scripts the orthographic
channel is structurally zero — genuine synonyms share no characters — so a match
rests entirely on cosine, and for short spans cosine is not discriminative.

With six scripts this matters more, not less. The Hindi-era implementation compared
a boolean `is_devanagari`, which would treat a Tamil span and a Telugu variant as
same-script because both are non-Devanagari, allowing `எரிச்சல்` to match `మంట` on
cosine alone. Script identity is now compared per script.

Disabling cross-script matching costs no coverage in code-mixed text precisely
because the English variants are present in every concept.

## Confidence on mixed input

Lower than on monolingual input, and legitimately so — measured values from
`ml/reports/cross_language_evaluation.json`:

| Input | Detected | Confidence |
|---|---|---|
| Monolingual Tamil | tamil | 1.00 |
| `என் கால்களில் burning மற்றும் numbness` | mixed | 0.63 |
| `நா feet ல burning மற்றும் numbness இருக்கு` | mixed | 0.74 |
| `Mere feet mein burning aur numbness hai` | hinglish | 0.86 |

The reduction reflects real ambiguity about which language dominates. It does not
affect the clinical result — code-mixed cases reach 1.00 concept agreement with
their monolingual equivalents in the cross-language evaluation.

## Tokenisation

Word tokenisation uses a character class built from all six script blocks, so a
run of Tamil and a run of Latin are separate tokens without any language-specific
splitting rule. The transformer's subword tokenisation happens separately inside the
encoder; LaBSE tokenises mixed input at 1.29 subwords per word with zero `<unk>`.

Keeping the two tokenisations separate means candidate spans are linguistically
meaningful words rather than subword fragments.

## Measured behaviour

The `code_mixed_english_terms` case in `ml/data/multilingual/parallel_cases.yaml`
covers Hindi, Telugu, Kannada, Malayalam, Tamil and Hinglish variants of the same
clinical meaning:

```
mean pairwise agreement across languages: 1.0000
```

All six reach the same canonical concepts.

## Limitations

- **Romanised Dravidian is not detected as its language.** `naa kaalulo mantha` is
  Latin script with no Hinglish markers, so it classifies as English. Support would
  need romanised marker lexicons and transliterated variants per language. The
  resource structure accommodates this (`hinglish_markers` is already per-language
  extensible); the data does not exist.
- **Share attribution for romanised mixing is unavailable**, as described above.
- **Three or more languages in one input** are handled — script counting is
  general — but only the dominant non-English component drives output language.
