# NLP pipeline

This document walks through each stage, and — more usefully — records the false
positives that were measured and what was changed to remove them. Every fix here
came from running `ml/scripts/evaluate_*.py` and reading the output, not from
guessing.

Files: `backend/app/nlp/`.

---

## Stage 1 — Normalisation, with offset preservation

`normalizer.normalize_text` → `NormalizedText(original, text, offset_map)`

Applied in one left-to-right pass:

1. Unicode NFC.
2. Drop invisible characters (ZWJ, ZWNJ, BOM, soft hyphen) — these survive
   copy-paste from messaging apps and silently split tokens.
3. Drop the combining nukta after configured base consonants.
4. Devanagari digits → ASCII (`३` → `3`), so one numeric parser handles both.
5. Collapse character runs longer than 2 (`dardddddd` → `dardd`).
6. Collapse whitespace.

### Why the offset map exists

Normalisation rewrites the text. If an entity's offsets referred to the *normalised*
string, the UI would highlight the wrong characters. `offset_map[i]` records which
character of the original produced `text[i]`, and every span is translated back
before being stored.

`test_offset_map_recovers_original_text` brute-forces every span up to length 6 over
five inputs and asserts the mapping is always valid.

### Bug found: the nukta map silently did nothing

The character map was keyed on single characters. But base+nukta sequences
(`क़` = `क` + U+093C) are on the Unicode **composition exclusion list**, so NFC does
*not* combine them — they are always two codepoints. The `len(source) == 1` guard
skipped all eight entries without complaint, so `ज़्यादा` and `ज्यादा` normalised
differently and never matched each other.

Fix: an explicit `drop_nukta_after` list handled inside the main loop (deleting one
character keeps offsets consistent). `ड़` and `ढ़` are deliberately **excluded** —
in Hindi they are distinct phonemes (retroflex flaps) and folding them would merge
different words. Guarded by `test_retroflex_flap_nukta_is_preserved`.

---

## Stage 2 — Language identification

`normalizer.identify_language` → class, confidence, script profile, **stated reason**

A transparent script-ratio plus function-word classifier, not a neural language ID
model. Decision order:

1. No alphabetic characters → `UNKNOWN`.
2. Devanagari share ≥ 0.5 → `HINDI` (or `MIXED` if Latin is also substantial).
3. Otherwise Latin script: share of tokens in the romanised-Hindi marker lexicon
   decides `HINGLISH` vs `ENGLISH`.

Chosen over a neural classifier because the three classes are separated almost
perfectly by script ratio plus a small lexicon, and because the result is
*explainable in the UI* — "100% of letters are Devanagari" is a sentence a user can
check. A model's softmax score is not.

Confidence is the margin by which the deciding ratio cleared its threshold, mapped
onto `[0.5, 1.0]`. It is a real quantity, not a fabricated probability.

---

## Stage 3 — Temporal parsing (before candidate generation)

`temporal.extract_durations` → value, unit, **days**, approximate flag

Deterministic, because duration is compositional: `तीन महीने से` = 3 × 30.4375 days.
An embedding can tell you a span looks like a duration; it cannot recover the value,
and the value is what the decision layer needs.

The parser owns no vocabulary. Numerals, unit names, prefixes and connectors all
come from `knowledge/linguistics/temporal.yaml`, and the regex is **composed from
those lists** at load time. Adding a dialect word for "month" is a data edit.

Handled: `पिछले तीन महीने से`, `3 mahine se`, `for 6 months`, `डेढ़ साल से` (fraction
word → 547.9 days), `साढ़े तीन साल` (additive half), `कई सालों से` (vague → lower
bound, flagged approximate with derated confidence).

### Bug found: duration tokens were re-matched as concepts

`5 saal se` was parsed correctly as a duration **and** the leftover token `saal` was
offered to the grounder, where it matched `risk_factor.smoking`.

Fix: the temporal parser runs **first** and its character ranges are masked out of
candidate generation. Anything already explained must not be offered again.

---

## Stage 4 — Candidate generation

`extraction.generate_candidates` → filtered word n-grams, 1..`EXTRACTION_MAX_NGRAM`

Filters, in order of how much they remove:

- punctuation never starts or ends a candidate;
- a candidate that is entirely stopwords is dropped;
- a candidate that *starts or ends* with a stopword is dropped (keeps `जलन`, drops
  `में जलन` and `जलन है`) — the informative core is generated separately as a
  shorter n-gram;
- single tokens shorter than `min_single_token_chars` (3) are dropped;
- ranges already claimed by the temporal parser are masked.

Interior stopwords are kept, because several terminology variants are multi-word
phrases containing function words (`गरम ठंडा पता नहीं चलता`).

`EXTRACTION_MAX_NGRAM` was raised 4 → 6 by measurement: several clinical phrases are
long, and the change improved train-split indicator F1 0.879 → 0.899 and band
accuracy 0.800 → 0.822 at negligible latency cost.

### Bug found: negation particles formed candidate spans

`नहीं है लेकिन` became a candidate and grounded to `symptom.loss_of_sensation`,
because several legitimate variants contain `नहीं` (`पता नहीं चलता`).

Fix: negation particles and clause conjunctions were added to the stopword list, so
they can never start or end a candidate. This does **not** affect negation
detection, which reads the raw token stream.

---

## Stage 5 — Transformer inference

`encoder.TextEncoder.encode` → L2-normalised `float32` matrix

Unique candidate surfaces are de-duplicated, then embedded in batches under
`torch.inference_mode()`. Because vectors are L2-normalised, cosine similarity is a
plain dot product, so all span×variant similarities are one matrix product.

This is real inference on arbitrary text. The same code path runs for the built-in
example prompts as for anything else — there is no lookup table.

See [`TRANSFORMER.md`](TRANSFORMER.md) for the model choice and its justification.

---

## Stage 6 — Concept grounding

`extraction.ground_candidates`

```
base      = w_emb · cosine + w_orth · trigram_dice        (weights sum to 1)
score     = base × variant_weight × length_factor × alignment
```

then a cross-script policy, a threshold, and winner-take-all per span.

Each factor exists because of a specific measured failure:

### `length_factor` — short span vs long variant

`"pair"` scored 0.783 against `barefoot_walking` (variant `"nange pair"`) and 0.811
against `temporal_pattern.bilateral` (variant `"dono pair"`). Sentence embeddings of
short phrases are dominated by any shared token.

Fix: multiply by `(min(len)/max(len)) ** alpha` over **content-token** counts
(stopwords removed), `alpha = 0.5`. `"pair"` (1 token) vs `"nange pair chalna"`
(3) → factor 0.577 → below threshold.

### `alignment` — same-script token alignment

`"pair chalta"` ("I walk") scored 0.97 cosine and 0.44 whole-string Dice against
`"pair kat gaya"` ("the foot was cut off"), inventing an amputation history. The
length factor did not help: `gaya` is a stopword, so both sides had 2 content tokens.

Fix: symmetric best-match token alignment. For each content token on one side, find
its best trigram match on the other, average, take the worse direction. `chalta` has
no counterpart for `kat`, so alignment collapses to ~0.55 and the match dies.

Applied only to same-script pairs and only to pairs that would otherwise pass, so
the cost is negligible.

**Subtlety worth knowing:** the first version of this fix compared *folded* variant
tokens against *unfolded* span tokens. `raat` vs the folded `rat` misaligned, and
recall dropped from 0.926 to 0.778. Both sides must be tokenised from the same
representation.

### Cross-script policy — the single largest source of false positives

After the fixes above, **every remaining false positive was a cross-script match
passing on cosine alone**, because the orthographic channel is structurally zero
across scripts:

| span | matched variant | cosine | Dice |
|---|---|---|---|
| `रहती` (Devanagari) | `raat mein` (Latin) | 0.842 | 0.0 |
| `ठंडे` | `soojan` | 0.874 | 0.0 |
| `इतनी` | `raat ko` | 0.862 | 0.0 |
| `walk` (Latin) | `चलने से` (Devanagari) | 0.935 | 0.0 |

No threshold can fix this. `ml/scripts/compare_encoders.py` shows why: the genuine
synonym pair `numbness`/`सुन्नपन` scores **0.82**, *below* several of the false ones.
The distributions overlap completely.

Fix: `EXTRACTION_ALLOW_CROSS_SCRIPT_MATCH=false` by default. This costs no coverage
because the terminology carries Devanagari, romanised **and** English variants for
every concept — a Devanagari span matches a Devanagari variant.

Effect, measured on all three splits:

| | test strict F1 | dev strict F1 | train strict F1 |
|---|---|---|---|
| before | 0.919 | 0.892 | 0.805 |
| after | **0.944** | **0.906** | **0.841** |

It improved dev and train, not just the split being inspected, which is the
evidence that it is a real fix rather than overfitting.

**The limitation this creates** is documented in [`LIMITATIONS.md`](LIMITATIONS.md):
a concept lacking a variant in the user's script will be missed, so terminology
completeness now matters more.

### Winner-take-all per span

A span denotes one thing. Concepts scoring below `best − EXTRACTION_SPAN_MARGIN`
(0.05) are dropped, so `"pair"` cannot simultaneously be a foot, a
bilateral-distribution marker and barefoot walking.

---

## Stage 7 — Span resolution

`extraction.resolve_matches` — greedy, highest score first.

- One entity per concept.
- No overlap within an entity type.
- **Bidirectional cross-type containment suppression:** a candidate is dropped if
  it contains, or is contained by, an already-accepted span. Partial overlaps are
  allowed, which preserves legitimate neighbours.
- On an exact score tie, prefer the **longer** span.

### Bug found: tie-breaking hid the specific reading

`"chadar se dard"` → `allodynia` and `"dard"` → generic `pain` both score 1.000.
Preferring the shorter span accepted generic pain, which then blocked the specific
finding by same-type overlap — losing an MNSI item.

Fix: prefer the longer span on ties. Safe against runaway spans because the length
penalty already prevents an over-inclusive n-gram from reaching a tie.

---

## Stage 8 — Negation and uncertainty

See [`HINDI_NLP.md`](HINDI_NLP.md) for the full treatment. The essential point:
Hindi is SOV and the negation particle sits *after* the object it negates, so
classic forward-scanning NegEx misses every Hindi negation. Each cue declares its
scope direction.

Negation is restricted to `SYMPTOM`, `RED_FLAG`, `RISK_FACTOR`, `MEDICAL_HISTORY`.
Denying "burning in the feet" denies the burning, not the feet.

Negated entities are **kept and flagged**, never dropped, so the UI can show that
the system understood the denial — and the decision engine counts them as
*assessed* without scoring them.

Measured negation accuracy: **1.000** on all three splits.

---

## Stage 9 — Aggregation

`pipeline.summarise` folds mentions into symptom-level and risk-factor-level
summaries. Severity and location are attached to the nearest symptom by character
distance.

**This is a deliberately simple heuristic** and it is used only for display
grouping, never for scoring. In a complex sentence it can attach an attribute to the
wrong symptom. Stated in [`LIMITATIONS.md`](LIMITATIONS.md).

---

## Configuration reference

Every knob, with the measured default:

| Setting | Default | Effect |
|---|---|---|
| `EXTRACTION_BACKEND` | `embedding_similarity` | zero-shot / supervised / hybrid |
| `EXTRACTION_MIN_SIMILARITY` | 0.62 | grounding threshold |
| `EXTRACTION_WEIGHT_EMBEDDING` | 0.75 | semantic channel weight |
| `EXTRACTION_WEIGHT_ORTHOGRAPHIC` | 0.25 | orthographic channel weight |
| `EXTRACTION_MAX_NGRAM` | 6 | longest candidate span |
| `EXTRACTION_LENGTH_PENALTY_ALPHA` | 0.5 | span/variant length mismatch penalty |
| `EXTRACTION_SPAN_MARGIN` | 0.05 | winner-take-all margin |
| `EXTRACTION_MIN_SAME_SCRIPT_ORTHOGRAPHIC` | 0.15 | same-script Dice floor |
| `EXTRACTION_ALLOW_CROSS_SCRIPT_MATCH` | `false` | cross-script policy |
| `NEGATION_WINDOW_TOKENS` | 5 | default scope width |

All are recorded in `Settings.resource_fingerprint()`, so changing any of them
produces a new fingerprint and a new `model_versions` row.

---

# Update: the pipeline across six scripts

The stage sequence is unchanged. What changed is that each surface-level stage is now
driven by a per-language resource table instead of Devanagari-specific logic.

| Stage | Multilingual change |
|---|---|
| 1 normalisation | script-specific digits mapped via the same translation table; offset map unchanged |
| 2 language ID | dominant *Indic script* rather than Devanagari-vs-Latin; reports composition and computed confidence |
| 3 span candidates | tokeniser character class built from all six script blocks |
| 3b morphology | **new**: iterative atomic suffix stripping for the four Dravidian languages |
| 4 transformer | LaBSE, one model for all scripts |
| 5 grounding | `same_script` compares **script identity**, not a Devanagari boolean |
| 6 negation | per-cue scope direction, now with Telugu/Kannada/Malayalam/Tamil cues |
| 7 temporal | numerals and unit forms per language, including inflected forms |
| 8 retrieval | unchanged — operates on canonical concept keys and English labels |
| 9 decision | unchanged — no language awareness |
| 10 localisation | **new**: renders the structured result in the target language |

## Stage 2: what the detector now returns

`LanguageIdentification` gained three fields, each answering a question the
single-language version could not:

- `components` — which languages are present, with shares. This is what makes
  "Hindi + English" possible instead of the opaque "mixed".
- `primary_language` — which bundle should render the output. For code-mixed input
  this is the dominant *non-English* component.
- `is_uncertain` — whether the detector trusts itself. Drives the manual selector.

`ScriptProfile` holds `counts[Script]` rather than two integer fields, so a new
script needs no new field in the dataclass, the API schema or the stored JSON. The
pre-multilingual keys (`devanagari_characters`, `devanagari_ratio`) remain as
computed properties so stored payloads stay readable.

## Stage 3b: morphology, and why it is placed here

Dravidian languages suffix case markers onto nouns, so the form in the text differs
from the terminology variant by a suffix rather than a separate word. The stage sits
between span generation and grounding because it produces *additional candidate
forms* for the orthographic similarity channel, not a replacement for the span.

That placement is what makes it safe: `morphological_forms()` returns the surface
form plus every stem, and the grounder scores all of them. An over-eager strip can
only add a form that fails to match — it can never lose a match the surface form
would have made. Full detail in `docs/REGIONAL_LANGUAGE_NLP.md`.

## Stage 5: the change that matters most

The Hindi-era grounder computed:

```python
same_script = span_is_devanagari[:, None] == variant_is_devanagari[None, :]
```

With six scripts this is wrong in a specific way. A Tamil span and a Telugu variant
are *both* non-Devanagari, so the boolean test calls them same-script and permits
`எரிச்சல்` to match `మంట` on cosine alone — with cross-script matching nominally
disabled. The fix compares actual per-script identity, with an unrecognised script
name mapping to a distinct negative id so a terminology typo surfaces as "never
matches" rather than "matches everything".

## Stage 10: direction of travel

Localisation reads **only** structured output — concept keys, numbers, the decision
category key — and renders through the locale bundle. It never takes rendered text in
one language and produces rendered text in another.

Clinical labels come from the canonical terminology variant for the target language,
not from the locale bundle, so there is one copy of the medical vocabulary and it
keeps its provenance. A concept with no validated variant in that language falls back
to English and is flagged.
