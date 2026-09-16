# Multilingual Evaluation

What is measured, how, and — importantly — what these numbers do **not** support.

## Two questions, two evaluations

They are different and must not be conflated:

**1. Is the architecture genuinely multilingual?** Does equivalent clinical meaning
in any supported language converge on the same canonical concepts? This is
answerable with the parallel dataset, and the answer is yes.

**2. How accurate is clinical extraction per language?** This needs a
clinician-annotated corpus per language. **That does not exist for this project.**
Any per-language precision/recall table here would be measuring a handful of
constructed sentences, and would be misleading if read as clinical accuracy.

The dashboard reflects this: it reports per-language F1 only for languages that
appear in the labelled dataset, and "Not evaluated yet." otherwise. It does not
fabricate rows to fill the table.

## Cross-language consistency

`python ml/scripts/evaluate_cross_language.py`
→ `ml/reports/cross_language_evaluation.json`

The central architectural test. For each parallel case it runs the real pipeline
over every language variant and compares canonical concept sets.

### Metrics

- **Agreement with expected** — Jaccard overlap between extracted symptom concepts
  and the case's expected canonical set.
- **Pairwise agreement** — Jaccard overlap between every *pair* of languages for the
  same case. This is the number that says whether a Tamil speaker and a Hindi
  speaker get the same clinical reading.
- **Negation agreement** — exact match on which concepts were denied. Reported
  separately, not averaged in, because a negation error is the most clinically
  dangerous failure here.

Jaccard over concept *sets*, deliberately not string match on mentions: that would
be a translation test, not a concept test. Two empty sets score 1.0, because
agreeing that nothing was found is genuine agreement — the expected result for the
ambiguous and fully-negated cases.

### Confidence is deliberately NOT compared

Terminology coverage and variant weights differ per language, so identical
confidences across languages would indicate a bug, not correctness. Tamil symptom
confidence lands at 0.90 because the attested `எரிச்சலும்` is registered as a
colloquial variant at weight 0.9, while Telugu `మంట` is canonical at 1.0. That
difference is honest and expected.

### Current results

| Metric | Value |
|---|---|
| Mean agreement with expected concepts | **1.0000** |
| Mean pairwise cross-language agreement | **0.9479** |
| Negation agreement | **14 / 14** |

Per case:

| Case | Languages | Pairwise agreement |
|---|---|---|
| `acceptance_burning_numb` | 7 | 0.9048 |
| `negation_no_numbness` | 7 | 0.8571 |
| `negation_all_denied` | 7 | 1.0000 |
| `code_mixed_english_terms` | 6 | 1.0000 |
| `ambiguous_vague_sensation` | 3 | 1.0000 |
| `short_single_word` | 6 | 1.0000 |

Pairwise sits below 1.0 on the first two cases for a reason that is **not** a
defect: the validated Malayalam expression for burning is `കത്തുന്ന പോലെ വേദന`,
literally "pain as if burning", so it genuinely asserts *pain* in addition. The
English "burning and numb" does not. The dataset declares that via
`per_language_also_expect` rather than forcing the sets to match, because smoothing
it over would hide a real property of the language.

## The parallel dataset

`ml/data/multilingual/parallel_cases.yaml`

Each case states one clinical meaning, gives an equivalent sentence per language,
and lists the expected concepts **once** in canonical form — which is exactly the
property under test.

| Case | Tests |
|---|---|
| `acceptance_burning_numb` | the architectural acceptance scenario |
| `negation_no_numbness` | one symptom present, one explicitly denied |
| `negation_all_denied` | everything denied; no positives may appear |
| `code_mixed_english_terms` | English clinical terms inside Indic sentences |
| `ambiguous_vague_sensation` | vague input must yield **nothing**, not a guess |
| `short_single_word` | low-confidence detection, per-script asymmetry |

### Provenance

The Telugu, Kannada, Malayalam and Tamil sentences in `acceptance_burning_numb` are
the supervisor-supplied validated sentences, reproduced verbatim. Other cases are
constructed from that same validated vocabulary plus the grammatical particles
declared in `negation.yaml`. **No clinical term appears in the dataset that is not
already in `knowledge/terminology` with a provenance record.**

### What it is not

Constructed examples, not real clinical data, and far too small for a clinical
accuracy claim. It tests architectural equivalence.

## Per-language NER slices

`python ml/scripts/evaluate_ner.py --split test`
→ `ml/reports/ner_evaluation.json`, `metrics.by_language`

| Language | Precision | Recall | F1 | Support |
|---|---|---|---|---|
| Hindi | 1.0000 | 0.9500 | 0.9744 | 20 |
| Mixed | 1.0000 | 1.0000 | 1.0000 | 7 |
| Hinglish | 0.8000 | 0.5000 | 0.6154 | 8 |
| English | 1.0000 | 0.5000 | 0.6667 | 2 |
| Telugu | — | — | — | 0 |
| Kannada | — | — | — | 0 |
| Malayalam | — | — | — | 0 |
| Tamil | — | — | — | 0 |

Read the support column before the F1 column. English F1 of 0.6667 rests on **two**
gold entities; one miss moves it by 25 points. These slices indicate where to look,
not how well the system performs.

The four Dravidian languages have no labelled examples, so they show no scores. The
honest position is a dash, not a zero and not an inherited average.

## Encoder comparison

`python ml/scripts/compare_encoders.py` → `ml/reports/encoder_comparison.json`

Measures per-language separation margin and tokeniser fertility across candidate
encoders. The selection criterion is `min(per_language_margin) > 0.15` — the
weakest supported language decides, because one configured threshold serves all of
them. Full results and reasoning in `docs/MODEL_STRATEGY.md`.

This is where the Dravidian evidence lives, because it measures the *mechanism*
directly rather than inferring it from a small labelled set.

## Threshold calibration

`python ml/scripts/calibrate_threshold.py --splits train,dev --metric strict_f1`
→ `ml/reports/threshold_calibration.json`

Sweeps `extraction_min_similarity` on pooled train+dev with **test held out**.
Selecting on test would be fitting to the test set.

A methodological note worth recording: selecting on `dev` alone (13 examples) was
tried first and was uninformative — strict F1 was flat across the entire 0.50–0.90
range. Pooling train+dev (60 examples) produced a genuine curve with a clear maximum
at 0.84. Nothing is trained at this stage, so pooling is legitimate.

## Acceptance test

`python scripts/acceptance_multilingual.py --base-url http://localhost:8010`

End-to-end against a running API. Beyond concept agreement it asserts properties
that only appear at the integration level:

- `GET` returns byte-identical output to the `POST` that created it
- forcing the output language changes presentation but **not** the concept set, and
  does not corrupt detection
- ambiguous input produces no symptoms
- short romanised input reports low confidence and sets `is_uncertain`
- every response carries a localised disclaimer

Current result: all eight inputs (six languages + Hinglish + code-mixed) reach the
same 2 canonical concepts, 6 evidence items and 2/13 decision score — which is the
clearest single demonstration that the decision layer is language-independent.

## Known evaluation limitations

1. **No clinician-annotated corpus for Telugu, Kannada, Malayalam or Tamil.** The
   binding limitation on all per-language accuracy claims.
2. **Small labelled set overall** — 73 examples across three splits. Differences of
   two or three entities are within noise.
3. **Terminology coverage confounds language comparison.** Dravidian languages cover
   5 of 54 concepts, so a low score there measures the terminology gap rather than
   the model. These are separate causes and the reports keep them separate.
4. **Constructed, not clinical, inputs.** No real patient text at any point.
5. **Parallel sentences are not perfectly equivalent.** The Malayalam case above is
   the clearest example; genuine semantic differences between languages exist and
   are declared rather than averaged away.
6. **Single annotator.** No inter-annotator agreement statistic.

## Reproducing everything

```bash
python ml/scripts/build_dataset.py --validate-concepts
python ml/scripts/compare_encoders.py
python ml/scripts/calibrate_threshold.py --splits train,dev --metric strict_f1
python ml/scripts/evaluate_ner.py --split test
python ml/scripts/evaluate_cross_language.py
python ml/scripts/evaluate_decision.py
python ml/scripts/evaluate_retrieval.py
python ml/scripts/evaluate_robustness.py
python scripts/acceptance_multilingual.py --base-url http://localhost:8010
```

Reports land in `ml/reports/`. Each embeds its environment, configuration
fingerprint and dataset version, so a number can always be traced to the run that
produced it.
