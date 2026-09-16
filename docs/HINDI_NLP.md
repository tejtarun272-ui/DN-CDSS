# Hindi and Hinglish language processing

This is the part of the project with the most language-specific engineering, and the
part where standard English-oriented clinical NLP components fail outright.

---

## 1. The three input styles

| Style | Example | Script |
|---|---|---|
| Hindi | `मेरे पैरों में जलन और सुन्नपन है` | Devanagari |
| Hinglish (romanised Hindi) | `mere pairon mein jalan aur sunnpan hai` | Latin |
| Code-mixed | `मेरे pair mein burning हो रही है` | both, in one sentence |

Code-mixing is not an edge case in Indian clinical communication; it is normal.
English medical vocabulary is borrowed freely into Hindi sentences (`sugar`,
`burning`, `tingling`), and romanised Hindi is how most people type on a phone.

The system handles all three, and reports which it detected together with the
evidence for that decision.

---

## 2. Devanagari-specific normalisation

### The nukta problem

The nukta (U+093C) is a combining dot below that distinguishes Perso-Arabic loan
consonants: `क` → `क़`, `ज` → `ज़`, `फ` → `फ़`.

Two facts make this awkward:

1. **Hindi writers omit it freely.** `ज़्यादा` and `ज्यादा` are the same word.
   A system that treats them as different will miss half its matches.
2. **Unicode refuses to compose these sequences.** They are on the composition
   exclusion list, so even after NFC they remain *two* codepoints.

Fact 2 caused a real bug here: the normalisation map was keyed on single characters,
so all eight nukta entries were silently skipped and never applied.

The fix is a `drop_nukta_after` list applied inside the offset-preserving loop:

```yaml
drop_nukta_after: ["क", "ख", "ग", "ज", "फ", "य"]
```

**`ड़` and `ढ़` are deliberately absent.** In Hindi these are not optional
diacritics — they are distinct phonemes (retroflex flaps), and `बड़ा` (big) is not
`बडा`. Folding them would merge different words. Guarded by
`test_retroflex_flap_nukta_is_preserved`.

### Other Devanagari handling

| Issue | Treatment |
|---|---|
| Devanagari digits `०-९` | mapped to ASCII so one numeric parser handles `३ महीने` and `3 महीने` |
| Danda `।` / double danda `॥` | mapped to `.` for sentence splitting and negation scope termination |
| ZWJ / ZWNJ (U+200C, U+200D) | removed; they survive copy-paste and silently split tokens |
| Emphasis repetition | runs longer than 2 collapsed (`जलननननन` → `जलनन`) |

### Rendering, not just processing

Devanagari needs a taller line box than Latin: matras sit above the headline and
below the baseline, and the CSS default `line-height: 1.5` clips them at small sizes.
The frontend loads Noto Sans Devanagari, applies `line-height: 1.85` to
`:lang(hi)`, and tags Hindi content with `lang="hi"` so screen readers select the
right voice.

---

## 3. Hinglish: phonetic folding

Romanised Hindi has no standard orthography. The same word appears as `sunnpan`,
`sunnapan`, `soonapaan`, `sunnpann`. Storing every spelling is hopeless.

`knowledge/linguistics/normalization.yaml` defines an ordered list of regex
substitutions applied to Latin-script text only:

| Rule | Rationale |
|---|---|
| `aa+ → a`, `ee+ → i`, `oo+ → u` | vowel length is inconsistently doubled |
| `ph → f`, `kh → k`, `gh → g`, `th → t`, `dh → d`, `bh → b`, `ch → c`, `sh → s` | aspiration is inconsistently marked |
| `z → j`, `v → w` | common substitutions in Indian English |
| collapse doubled consonants | `sunnpan` / `sunpan` |
| strip non-alphanumerics | comparison key only |

So `soonapaan` and `sunnapan` both fold to `sunapan`.

**This folding is lossy and is used for exactly one purpose:** computing the
orthographic-similarity channel of concept grounding. It is never displayed, never
stored as the user's text, and never fed to the transformer.

### Bug found: the folder deleted all Devanagari

The rule list ends with `[^a-z0-9 ] → ""`. Applied to Devanagari, that erases the
entire string — so the orthographic channel silently returned 0.0 for *all* Hindi
input, and exact matches like `जलन` → `जलन` scored 0.75 instead of 1.00.

Fix: `fold_roman` is script-aware. If the text contains Devanagari it returns the
lower-cased string unchanged (it is already canonicalised by the surface normaliser).
Guarded by `test_devanagari_is_not_destroyed`.

### What folding does not do

`sunnpan` and `sunnapan` fold to `sunpan` and `sunapan` — still different, because no
rule inserts a missing vowel. That gap is covered by the embedding channel, which is
precisely why two channels are fused rather than one. The test asserts what the rules
actually promise (vowel length and aspiration), not more.

---

## 4. Negation: why English NegEx fails on Hindi

This is the most important language-specific finding in the project, because getting
negation wrong **inverts a clinical finding**.

The classic NegEx algorithm (Chapman et al., 2001) scans *forward* from a negation
cue. That works for English, where the cue precedes the target:

```
no    burning   in my feet
^cue  ^target
```

Hindi is SOV and the negation particle sits immediately before the **verb**, which
places it *after* the object it negates:

```
पैरों   में   जलन      नहीं   है
feet    in   burning   not    is
             ^target          ^cue is to the RIGHT of the target
```

A forward-only scan finds nothing to negate here, so `जलन नहीं है` ("there is no
burning") would be recorded as **burning present**. That is the worst possible
failure mode for a clinical extraction system.

### The generalisation

Each cue in `knowledge/linguistics/negation.yaml` declares the direction its scope
extends:

```yaml
- { form: "नहीं",   scope: preceding, window: 3, language: hi }
- { form: "nahi",   scope: preceding, window: 3, language: hinglish }
- { form: "no",     scope: following, window: 4, language: en }
- { form: "बिना",   scope: following, window: 3, language: hi }   # "without" precedes its object
```

The same generic engine then handles both word orders. `test_scope_direction_is_declared`
asserts the resource contains cues in **both** directions — if it ever contained only
`following`, Hindi negation would be undetectable.

### Scope boundaries

**Terminators.** `लेकिन` / `lekin` / `but`, other contrastive conjunctions, and
punctuation stop a scope. So `जलन नहीं है लेकिन सुन्नपन है` negates only the burning.

**`और` / `aur` are deliberately NOT terminators.** In Hindi, coordination inside a
single negated noun phrase is normal: `जलन और सुन्नपन नहीं है` denies *both*.
Treating `और` as a boundary would leave the second finding wrongly positive. Guarded
by `test_coordination_keeps_both_findings_in_scope`.

**Window.** 3 tokens backwards for Hindi cues. Tightened from 4 during development
because 4 reached past the object into unrelated material.

**Pseudo-negations.** `नहीं तो` means "otherwise" and negates nothing. Phrases like
this are matched first and suppress the cue inside them.

### What can be negated

Only entity types that assert a clinical finding: `SYMPTOM`, `RED_FLAG`,
`RISK_FACTOR`, `MEDICAL_HISTORY`. Declared as `negatable_entity_types` in the
resource.

Denying "burning in the feet" denies the burning, **not the feet**. Before this
restriction, `पैरों` was being marked negated in
`मेरे पैरों में जलन नहीं है`, which is meaningless.

### Uncertainty is separate

`शायद` / `shayad` / `maybe` mark a finding as *hedged*, not absent. A hedge is weak
positive evidence. Hedged entities fire their indicator but carry a flag and a
confidence multiplier (0.8). Conflating hedging with negation would discard real
information.

### Measured result

Negation accuracy **1.000** on all three data splits (37/37, 32/32, 96/96 gold
entities that the system also located). Tested across Hindi, Hinglish and English in
`backend/tests/test_negation.py`.

---

## 5. The terminology as the normalisation layer

`knowledge/terminology/*.yaml` holds 78 concepts with 486 surface variants. Each
concept groups Devanagari, romanised and English forms:

```yaml
- concept_key: symptom.burning
  entity_type: SYMPTOM
  label_en: "Burning sensation"
  label_hi: "जलन"
  variants:
    - { form: "जलन",              language: hi,       script: devanagari, type: canonical }
    - { form: "जलते हैं",          language: hi,       script: devanagari, type: colloquial, weight: 0.9 }
    - { form: "jalan",             language: hinglish, script: latin,      type: transliteration }
    - { form: "jalann",            language: hinglish, script: latin,      type: spelling_variant, weight: 0.85 }
    - { form: "burning sensation", language: en,       script: latin,      type: synonym }
```

Two design points:

**`weight` down-weights loose colloquialisms.** A vague colloquial form can still
match, but needs a stronger embedding signal to win against a canonical term.

**Holding all three script families in one concept is what makes the cross-script
restriction affordable.** Since a Devanagari span can always find a Devanagari
variant, refusing cross-script matches costs no coverage while removing the dominant
false-positive class.

Adding a dialect word is a data edit plus `python scripts/init_knowledge.py`. No code
changes, no redeploy of logic. The full vocabulary is browsable in the app under
*Knowledge base → Terminology*, so it is auditable by a reviewer.

---

## 6. Numerals and durations

`knowledge/linguistics/temporal.yaml` supplies:

- number words in three scripts (`तीन` / `teen` / `three` → 3);
- fraction words specific to Hindi (`डेढ़` = 1.5, `ढाई` = 2.5, `सवा` = 1.25);
- the additive-half marker `साढ़े` (`साढ़े तीन` = 3.5);
- unit names with mean calendar lengths, so `12 महीने` and `1 साल` normalise to
  almost the same number of days;
- vague expressions mapped to conservative lower bounds and flagged approximate
  (`कई सालों से` → ≥ 1095 days).

The regex is **composed from these lists** at load time, so no time vocabulary is
written into Python.

---

## 7. Measured performance by language

Concept-level F1, all splits combined (`ml/reports/robustness_evaluation.json`):

| Input style | Precision | Recall | F1 | Support |
|---|---|---|---|---|
| Hinglish | 0.946 | 0.914 | **0.930** | 58 |
| Code-mixed | 0.800 | 1.000 | 0.889 | 8 |
| English | 1.000 | 0.794 | 0.885 | 34 |
| Hindi (Devanagari) | 0.808 | 0.870 | **0.838** | 92 |

**Hinglish outperforming Devanagari Hindi is counter-intuitive and worth reporting.**
The most plausible explanation: for romanised text both channels contribute — the
phonetic folder normalises spelling variation and the encoder tokenises Latin
subwords reasonably — whereas Devanagari relies more heavily on the embedding channel
and faces richer morphological inflection (`पैर` / `पैरों` / `पाँव` / `तलवे`) that
the lexicon must enumerate.

This suggests a concrete next step: morphological normalisation (stemming or
lemmatisation) for Devanagari, which is not implemented. Recorded in
[`LIMITATIONS.md`](LIMITATIONS.md).

### Perturbation stability

| Perturbation | Mean Jaccard of concept sets |
|---|---|
| Whitespace irregularity | **1.000** |
| Devanagari digits | **1.000** |
| Trailing irrelevant clause | **1.000** |
| Punctuation removed | 0.995 |
| Character repetition | 0.963 |
| Uppercase (Latin only) | 0.865 |

Uppercase is the weakest slice — a genuine finding, and the natural next fix would be
case folding before embedding rather than only in the orthographic channel.

---

## 8. Files to read

| File | Contents |
|---|---|
| `knowledge/linguistics/normalization.yaml` | Unicode rules, folding rules, stopwords, language-ID thresholds |
| `knowledge/linguistics/negation.yaml` | cues with scope direction, terminators, pseudo-negations |
| `knowledge/linguistics/temporal.yaml` | numerals, fractions, units, vague durations, onset |
| `knowledge/terminology/*.yaml` | 78 concepts, 486 variants |
| `backend/app/nlp/normalizer.py` | offset-preserving normalisation, folding, language ID |
| `backend/app/nlp/negation.py` | the direction-aware NegEx variant |
| `backend/app/nlp/temporal.py` | compositional duration parser |
| `backend/tests/test_negation.py` | Hindi/Hinglish/English negation cases |

---

# Update: Hindi within a multilingual pipeline

Hindi remains the primary research language of the project title, and everything
above still describes how it is processed. What changed with the multilingual
upgrade is the *generality* of the mechanisms, not the Hindi behaviour.

## Devanagari-specific became script-general

| Was | Now |
|---|---|
| `_DEVANAGARI_RE` in `normalizer.py` | `SCRIPT_BLOCKS` table covering 6 scripts (`app/nlp/languages.py`) |
| `ScriptProfile.devanagari_characters` | `ScriptProfile.counts[Script]`, with the old field kept as a property |
| `fold_roman` skips **Devanagari** | skips **any Indic script** |
| `same_script = is_devanagari == is_devanagari` | per-script identity comparison |
| `devanagari_dominant_ratio` | `indic_dominant_ratio` (old key still accepted) |

The `fold_roman` change is a one-word generalisation with disproportionate effect.
The folding rule list ends with `[^a-z0-9 ] -> ""`; skipping only Devanagari meant
Telugu, Kannada, Malayalam and Tamil text was silently reduced to an empty string,
zeroing the orthographic similarity channel for those languages. The original bug
was Hindi-specific and was fixed once; the fix had to be generalised, not repeated.

The `same_script` change matters more than it looks: with six scripts, a boolean
"is it Devanagari" test treats a Tamil span and a Telugu variant as same-script
because both are non-Devanagari.

## Hindi is not disadvantaged by the encoder change

The grounding encoder changed from `paraphrase-multilingual-MiniLM-L12-v2` to
`LaBSE`, because the former has **negative** separation margins for three of the
four Dravidian languages. Measured on all 73 labelled examples, LaBSE is also better
on Hindi and Hinglish:

| Encoder | best strict F1 | best relaxed F1 | false negatives |
|---|---|---|---|
| MiniLM | 0.8929 | 0.9186 | 21–25 |
| LaBSE | **0.9213** | **0.9368** | **15–17** |

Per-language on the test split: Hindi P=1.0000 R=0.9500 F1=0.9744 (support 20) —
the strongest language in the dataset, as expected given it has the deepest
terminology (207 variants across 54/54 concepts).

Full reasoning and the per-language margin table: `docs/MODEL_STRATEGY.md`.

## What Hindi still has that the Dravidian languages do not

- **Complete terminology**: 54/54 concepts, versus 5/54.
- **A labelled evaluation set**: 35 Hindi examples with gold spans.
- **A romanised variant family**: 163 Hinglish forms, giving script-independent
  coverage that Dravidian languages lack.
- **`label_hi` on every concept**, a dedicated column from the pre-multilingual
  schema, used as a label source before falling back to English.

## Hindi-specific behaviour that did NOT generalise

Worth knowing, because these are genuinely Hindi properties rather than shared ones:

- **Nukta folding** via `drop_nukta_after`. Unicode excludes base+nukta from
  composition, so `ज़्यादा`/`ज्यादा` arrive as different codepoint sequences. `ड़`/`ढ़`
  are deliberately excluded because they are distinct Hindi phonemes.
- **No morphological suffix stripping.** Hindi marks case with separate
  postpositions (`पैरों में`), so there is nothing to strip. The four Dravidian
  languages suffix the marker onto the noun and need it. See
  `docs/REGIONAL_LANGUAGE_NLP.md`.
- **Romanisation folding rules** are tuned for Hindi phonology and apply only to
  Latin-script text.
