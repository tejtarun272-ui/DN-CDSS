# Dataset and annotation

## 1. Provenance — read first

The dataset is **constructed by the project author**. It is not real clinical records,
not consultation transcripts, and not derived from any patient dataset. No claim about
real-world performance follows from results measured on it.

This is stated in the dataset file header, propagated into every evaluation report as
`dataset_note`, and repeated in [`EVALUATION.md`](EVALUATION.md).

**Why constructed data at all.** There is no publicly available corpus of Hindi/Hinglish
diabetic-neuropathy symptom narratives with clinical entity annotation. Building one from
real patients requires ethics approval and clinical collaboration, which is outside this
project's scope. A transparent constructed set allows measurement of *internal*
correctness — does extraction find what a human annotator marked, does the engine
implement the documented mapping — which is a necessary precondition for, and not a
substitute for, clinical validation.

Phrasings were written to reflect how the language is actually used: verb-final Hindi,
code-mixed sentences, romanised spellings that vary, and colloquial expressions.

## 2. Composition

| | |
|---|---|
| Examples | 73 |
| Gold entities | 206 |
| Splits | train 45 / dev 13 / test 15 |
| Annotator | project author (single; agreement unmeasured) |

By language: Hindi 35, Hinglish 23, English 12, code-mixed 3.

By expected band: `limited` 38, `moderate` 16, `insufficient_information` 16,
`substantial` 2, `extensive` 1.

By entity type: SYMPTOM 89, BODY_LOCATION 59, TEMPORAL_PATTERN 14, RISK_FACTOR 13,
DURATION 9, RED_FLAG 9, MEDICAL_HISTORY 6, SEVERITY 3, FREQUENCY 3, ONSET 1.

Negated mentions: 4. Distinct robustness tags: 69.

**The class balance is skewed.** Only 3 examples reach `substantial` or `extensive`, so
band accuracy on high-evidence cases rests on very few data points. A larger set should
target the upper bands deliberately.

## 3. Annotation schema

Entity types, matching `ALLOWED_ENTITY_TYPES` in the loader:

| Type | Definition | Example |
|---|---|---|
| `SYMPTOM` | a reported sensory, motor, functional or trophic complaint | `जलन`, `sunnpan`, `tingling` |
| `BODY_LOCATION` | anatomical site | `पैरों`, `talve`, `feet` |
| `SEVERITY` | intensity qualifier | `बहुत`, `हल्का`, `severe` |
| `FREQUENCY` | how often | `लगातार`, `कभी-कभी`, `often` |
| `TEMPORAL_PATTERN` | when or how distributed | `रात में`, `दोनों पैरों में` |
| `DURATION` | how long, with a parsed value | `तीन महीने से`, `5 saal se` |
| `ONSET` | how it began | `अचानक`, `धीरे-धीरे` |
| `RISK_FACTOR` | a condition or behaviour raising risk | `डायबिटीज`, `nange pair` |
| `MEDICAL_HISTORY` | past diagnosis or event | `neuropathy`, `उंगली कटवानी` |
| `AGGRAVATING_FACTOR` | makes it worse | `चलने से`, `छूने से` |
| `RELIEVING_FACTOR` | makes it better | `मालिश से आराम` |
| `RED_FLAG` | needs prompt clinical contact | `घाव`, `मवाद निकल` |
| `CLINICAL_CONCEPT` | reference-only, for knowledge linking; **never annotated in text** | — |

## 4. Annotation format

```yaml
- id: hi001
  text: "मेरे पैरों में पिछले तीन महीने से जलन और सुन्नपन है।"
  language: hindi
  tags: [hindi, long, multi_symptom, duration, nocturnal]
  entities:
    - { mention: "पैरों", type: BODY_LOCATION, concept: body_location.foot }
    - { mention: "पिछले तीन महीने से", type: DURATION, duration_days: 91.31 }
    - { mention: "जलन", type: SYMPTOM, concept: symptom.burning }
    - { mention: "सुन्नपन", type: SYMPTOM, concept: symptom.numbness }
  expected_indicators: [burning_pain_legs_feet, numbness_legs_feet]
  expected_band: moderate
```

| Field | Notes |
|---|---|
| `mention` | **exact substring** of `text`; offsets are resolved, never hand-written |
| `concept` | terminology concept key; validated against the database |
| `negated` | `true` when the text denies the finding |
| `optional` | annotated but not required — excluded from the recall denominator and never counted as a false positive |
| `duration_days` | expected parsed value, for DURATION |
| `exclude_from_ner` | the example tests decision behaviour but its surface form is not literally present |
| `expected_indicators` | written from the **published MNSI item specification**, independently of engine output |
| `expected_band` | implied by the expected score |
| `tags` | robustness slices |

## 5. Annotation guidelines

**Annotate what is written, not what is implied.** `सिर में दर्द है` gets
`symptom.pain`. It does **not** get a foot location, because none was stated.

**Choose the most specific concept.** `चादर छूने से दर्द` is `symptom.allodynia`, not
generic `symptom.pain`. Where both readings apply, annotate the specific one and mark the
generic as `optional`.

**Mark negation on the finding, never on the location.** In
`पैरों में जलन नहीं है`, `जलन` is `negated: true`; `पैरों` is not. A location is not a
clinical assertion.

**Do not annotate reference-only concepts.** They exist for knowledge linking and the
system never grounds them.

**`expected_indicators` come from the instrument, not the engine.** Read the MNSI item
list in `decision_rules.yaml` and decide what a human would score. This is what keeps
`evaluate_decision.py --mode gold` a genuine test rather than a tautology.

**Remember unscored and reverse-scored items.** Items 4 (cramps) and 10 (generalised
weakness) fire but score zero — so an example with only cramps has
`expected_band: insufficient_information` *and* `expected_indicators: [muscle_cramps]`.
Items 7 and 13 are reverse scored.

**Remember `location_required`.** `जलन है` with no body part scores nothing, because
`burning_pain_legs_feet` requires a limb location.

**Use `optional` honestly.** Multi-word phrasings whose canonical variant differs from
the text surface are the main use. Do not use it to hide a genuine miss.

## 6. Quality checks

`build_dataset.py` enforces:

- every non-optional mention occurs literally in its text — **fails loudly** otherwise,
  because a typo in a gold mention would otherwise become a silently missing label;
- no duplicate example ids;
- every `expected_indicator` exists in the active ruleset;
- every `expected_band` is a real band key;
- with `--validate-concepts`, every `concept` exists in the terminology.

```bash
python ml/scripts/build_dataset.py --validate-concepts
```

## 7. Splits

Assigned by `sha256(example_id)` mapped onto the ratio intervals (60/20/20).

This is deliberately not random shuffling: the assignment is **stable as the dataset
grows**, reproducible on any machine with no stored seed, and independent of file order.
Adding example 74 does not reshuffle the first 73.

Materialised as JSONL with resolved offsets, plus `manifest.json` recording versions and
composition:

```
ml/data/splits/train.jsonl
ml/data/splits/dev.jsonl
ml/data/splits/test.jsonl
ml/data/splits/manifest.json
```

## 8. Adding examples

1. Append to `ml/data/raw/constructed_examples.yaml` with a new unique `id`.
2. Annotate mentions with exact substrings and valid concept keys.
3. Write `expected_indicators` from the instrument specification.
4. Tag it for the robustness slices it exercises.
5. `python ml/scripts/build_dataset.py --validate-concepts`
6. Re-run the evaluations and check whether the change helps.

Priorities for expansion, in order:

- **More `substantial` / `extensive` examples** — currently 3 in total.
- **Regional dialect variants** — coverage is unsurveyed and directly bounds recall.
- **Longer, messier narratives** — real input contains more irrelevant content.
- **More negation and hedging** — only 4 negated mentions, in the most safety-critical
  slice.
- **A second annotator** — so agreement can be measured at all.

## 9. Known dataset limitations

| Limitation | Consequence |
|---|---|
| Author-constructed | no external validity |
| Single annotator | annotation reliability unknown |
| Annotator also wrote the terminology | extraction recall is measured partly against concepts the system was built to find |
| Small splits (13–15) | one error moves accuracy ~7 points |
| Skewed toward `limited` | high bands barely tested |
| No real dialect sampling | terminology completeness unverified |
| Test split was inspected during tuning | test figures optimistic; prefer `dev` |

## 10. If a public dataset becomes available

Record, per [`RESEARCH_METHODOLOGY.md`](RESEARCH_METHODOLOGY.md): dataset name, source
URL, licence, version, retrieval date, preprocessing applied, and how its annotation
scheme maps onto the schema above. Keep the constructed set as a separate slice so
results on each remain distinguishable.

---

# Update: multilingual datasets

## Labelled NER dataset — unchanged

Still 73 examples across `train`/`dev`/`test`, covering Hindi (35), Hinglish (23),
English (12) and mixed (3). **No Telugu, Kannada, Malayalam or Tamil examples exist**,
which is why per-language metrics for those four report dashes rather than scores.

Producing one would require a native-speaker clinician to author and annotate
symptom descriptions per language. That is the single highest-value piece of future
work for this project.

## Parallel multilingual dataset — new

`ml/data/multilingual/parallel_cases.yaml`

Structurally different from the NER dataset, because it answers a different question.
The NER dataset has per-example gold *spans*; this one states one clinical meaning per
case and gives an equivalent sentence per language, with the expected concepts written
**once** in canonical form. That is precisely the property under test: equivalent
meaning must reach equivalent canonical concepts regardless of language.

Six cases: the acceptance scenario, two negation cases, code-mixing, an ambiguous
input that must yield nothing, and a short single-word input.

### Provenance

The Telugu, Kannada, Malayalam and Tamil sentences in `acceptance_burning_numb` are
the supervisor-supplied validated sentences, reproduced verbatim, and are the
provenance root for every regional-language term in the terminology. Other cases are
built from that validated vocabulary plus grammatical particles declared in
`negation.yaml`. No clinical term appears in the dataset that is not already in
`knowledge/terminology` with a provenance record.

### Two fields that exist to avoid faking agreement

`per_language_also_expect` and `per_language_also_negate` declare genuine semantic
differences between the validated sentences. The Malayalam expression for burning is
`കത്തുന്ന പോലെ വേദന` — "pain as if burning" — so the Malayalam sentence asserts *pain*
where the English does not. Extracting `symptom.pain` there is correct, and forcing
the concept sets to match would hide a real property of the language.

`expect_language_uncertain_for` similarly declares that uncertainty is expected for
Latin-script single words but *not* for Indic-script ones, since script identifies the
language in the second case.

Both fields exist because the alternative — adjusting the expectation until every
language agrees — would produce a dataset that cannot detect the thing it is for.
