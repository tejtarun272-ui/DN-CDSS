# Regional-Language NLP

Script and morphology handling for Telugu, Kannada, Malayalam and Tamil, and the
specific ways these differ from Hindi.

For Hindi see `docs/HINDI_NLP.md`. For mixed-script input see `docs/CODE_MIXING.md`.

## Scripts

Five Indic scripts in disjoint Unicode blocks, which is what makes script-based
language identification near-deterministic:

| Script | Range | Virama | Word-final virama valid? |
|---|---|---|---|
| Devanagari | U+0900–097F, U+A8E0–A8FF | U+094D | no |
| Tamil | U+0B80–0BFF | U+0BCD (pulli) | **yes** |
| Telugu | U+0C00–0C7F | U+0C4D | no |
| Kannada | U+0C80–0CFF | U+0CCD | no |
| Malayalam | U+0D00–0D7F | U+0D4D | no |

Declared once in `app/nlp/languages.py::SCRIPT_BLOCKS`; every regex, per-script
counter and script-family comparison in the codebase derives from that table.

Note Telugu (U+0C00) and Kannada (U+0C80) are **adjacent**. An off-by-one in a
range would silently classify one as the other, which is why
`test_scripts_do_not_bleed_into_each_other` asserts each sample maps to exactly one
script and no other.

Which language a script implies is *policy*, not a Unicode fact — Devanagari also
writes Marathi and Nepali — so that mapping lives in `normalization.yaml`
`script_languages`, not in code.

## The structural difference from Hindi: agglutination

This is the single most important linguistic point in this document.

Hindi marks case with a **separate postposition**. The four Dravidian languages
**suffix it onto the noun**:

```
Hindi        पैरों  में       →  two whitespace tokens; "पैर" is directly matchable
Telugu       కాళ్లు + లో      →  కాళ్లలో       one token
Kannada      ಕಾಲುಗಳು + ಅಲ್ಲಿ  →  ಕಾಲುಗಳಲ್ಲಿ    one token
Malayalam    കാലുകൾ + ഇൽ     →  കാലുകളിൽ     one token
Tamil        கால்கள் + இல்    →  கால்களில்     one token
```

So whitespace tokenisation plus exact variant matching finds `पैर` in Hindi and
**misses** `కాళ్లు` in Telugu. A Hindi-derived pipeline does not degrade gracefully
here; it simply fails to find the body location.

### Two mechanisms address it

**1. The encoder bridges it semantically.** LaBSE scores inflected-vs-base
similarity above base-vs-different-concept by at least +0.2360 in every language
(see `docs/MODEL_STRATEGY.md`). This is the primary mechanism.

**2. Suffix stripping supplies the orthographic channel.** The string-similarity
channel compares character trigrams and has no way to know `కాళ్లలో` and `కాళ్లు`
are related. Stripping gives it a comparable base form.

### Why stripping is iterative and atomic

Agglutination *stacks* morphemes, so stripping is applied iteratively with atomic
suffixes rather than by matching one long composite:

```
ಕಾಲುಗಳಲ್ಲಿ  −ಲ್ಲಿ (locative) →  ಕಾಲುಗಳ  −ಗಳ (plural) →  ಕಾಲು
```

Listing composite suffixes instead invites false morpheme boundaries. A combined
plural+ablative `ಗಳಿಂದ` occurs *inside* `ತಿಂಗಳಿಂದ` ("for months"), where the true
split is `ತಿಂಗಳು` + `ಇಂದ`; stripping the composite yields the fragment `ತಿಂ`.
Iterative atomic stripping gets both right.

### Why stripping can never corrupt a match

`morphological_forms()` returns **the surface form plus every stem**, and the caller
scores all of them. An over-eager strip can only add a form that fails to match; it
can never lose a match the surface form would have made.

That property is what makes approximate morphology safe in a clinical pipeline, and
it is asserted directly by `test_surface_form_is_always_retained`.

### Two Indic-script details that produce duplicate entries

Some morphemes appear twice in the suffix lists, for reasons that are easy to miss:

**Independent vowel letters vs dependent vowel signs.** Tamil `ஆக` begins with the
independent `ஆ` (U+0B86), but inside `மாதங்களாக` the same vowel is written with the
sign `ா` (U+0BBE). Different codepoints, so both forms are listed.

**Word-final vs medial consonant forms.** The Malayalam plural ends in the chillu
`ൾ` when word-final, but appears as `ള` once a following case suffix is stripped.
Both `കൾ` and `കള` are needed to reach the base across two rounds.

### Virama handling is per language

A virama says "this consonant has no inherent vowel and expects another", so a
string ending in one is normally a broken cluster. Longest-match stripping alone
therefore corrupts Telugu: `కాళ్లలో` ends with the plural-locative `లలో`, and
stripping it leaves `కాళ్` — a dangling consonant cluster. Rejecting that lets the
shorter locative `లో` match and yield the correct `కాళ్ల`.

**Tamil is the exception.** `கால்` ("leg") is a complete word written with a pulli.
Applying the rejection rule globally would break Tamil, so it is configured per
language via `morphology.allow_virama_final: [ta]` — a genuine orthographic
property, declared as data rather than branched on in code.

There is a matching subtlety in the other direction: attaching a vowel sign
*displaces* the pulli (`கள்` + `ாக` → `களாக`), so stripping restores it. That is
how `மாதங்களாக` reaches `மாதங்கள்` rather than the bare `மாதங்கள`.

## Negation: clause-final, scope backwards

All four languages are SOV like Hindi, and the negative particle **follows** the
symptom it negates:

| Language | Negated form | Literal |
|---|---|---|
| Telugu | నాకు తిమ్మిరి **లేదు** | to-me numbness is-not |
| Kannada | ನನಗೆ ಮರಗಟ್ಟುವಿಕೆ **ಇಲ್ಲ** | to-me numbness is-not |
| Malayalam | എനിക്ക് മരവിപ്പ് **ഇല്ല** | to-me numbness is-not |
| Tamil | எனக்கு உணர்வின்மை **இல்லை** | to-me numbness is-not |

A forward-only NegEx window — which is what an English-trained implementation gives
you — scopes over the *next* clause and misses the symptom entirely. Since a missed
negation turns a denied symptom into a reported one, this is the highest-severity
error class in the system.

Scope direction is therefore configured **per cue** in `negation.yaml`
(`scope: preceding` for all Indic cues, `following` for English `no`/`not`), never
assumed globally. Contrastive conjunctions — `కానీ`, `ಆದರೆ`, `പക്ഷെ`, `ஆனால்` —
terminate a scope so "no numbness **but** there is burning" does not negate the
burning.

Measured: 14/14 negation agreement across languages
(`ml/reports/cross_language_evaluation.json`).

## Temporal expressions

Numerals and unit names per language in `temporal.yaml`. The forms that actually
appear in the validated sentences are the *inflected* ones, so both are listed:

| Language | "three months" | Base unit form |
|---|---|---|
| Telugu | మూడు నెలలుగా | నెల, నెలలు |
| Kannada | ಮೂರು ತಿಂಗಳಿಂದ | ತಿಂಗಳು, ತಿಂಗಳ |
| Malayalam | മൂന്ന് മാസമായി | മാസം, മാസങ്ങൾ |
| Tamil | மூன்று மாதங்களாக | மாதம், மாதங்கள் |

All four resolve to 3 months → 91.31 days, and the localised output renders the
parser's own value and unit rather than recomputing from days, so "three months"
reads as "3 months" and not "2.99 months".

The temporal parser runs **before** candidate generation and its character ranges
are masked out, which stops a duration token being re-matched as a symptom.

## Stopwords

Deliberately short lists of grammatical function words only — pronouns,
determiners, conjunctions, copulas. Never clinical vocabulary: an over-broad
stopword list deletes symptoms, whereas a missing stopword only costs a redundant
candidate span. Erring small is the safe direction.

One deliberate omission is documented in the resource file: Malayalam `പോലെ`
("like") is **not** a stopword, because the validated Malayalam expression for
burning is the multi-word `കത്തുന്ന പോലെ` and stopwording its second half would
break that variant.

## Observed error classes

From `ml/reports/cross_language_evaluation.json`. These are actual observations,
not anticipated categories.

**Malayalam — lexical overlap between concepts.** The validated expression for
burning is `കത്തുന്ന പോലെ വേദന`, literally "pain as if burning". It therefore
genuinely asserts *pain* as well, while the English "burning and numb" does not.
The system extracting `symptom.pain` from Malayalam is **correct**, and forcing the
concept sets to match across languages would hide a real property of the language.
The parallel dataset declares it via `per_language_also_expect` instead.

**Telugu/Kannada — over-stripping past the true stem.** `ತಿಂಗಳಿಂದ` yields the
correct `ತಿಂಗಳ` and then also the fragment `ತಿಂ`. Harmless by design, because
stripping only adds candidate keys.

**All Dravidian languages — terminology coverage, not model capability.** The
dominant limitation is 5 of 54 concepts having validated terms. This is a data gap
with a known remedy, not an encoder failure: the encoder margins are healthy in all
five languages.

**Tamil — confidence variation from variant weights.** Tamil symptom confidences
land at 0.90 rather than 1.00 because the attested `எரிச்சலும்` carries the clitic
`-உம்` and is registered as a `colloquial` variant at weight 0.9. This is honest
variation, and the cross-language evaluation deliberately does not compare
confidences across languages for exactly this reason.

## Files

| Path | Purpose |
|---|---|
| `backend/app/nlp/languages.py` | script blocks, viramas, language vocabulary |
| `backend/app/nlp/normalizer.py` | normalisation, detection, `morphological_forms` |
| `knowledge/linguistics/normalization.yaml` | scripts, stopwords, morphology, thresholds |
| `knowledge/linguistics/negation.yaml` | per-language cues with scope direction |
| `knowledge/linguistics/temporal.yaml` | numerals and unit forms |
