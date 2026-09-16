# Evaluation

## 1. Read this before quoting any number

**The dataset is author-constructed.** 73 examples written for this project. They are
not real clinical records, not consultation transcripts, and not drawn from any patient
dataset. Every report file repeats this.

**Thresholds were tuned while inspecting the `test` split.** That is a methodological
error, disclosed rather than hidden. `test` scores are therefore optimistic. `dev` was
not inspected during tuning and is the more honest indicator; `train` is the largest
sample and shows the most realistic error profile.

Note the ordering in the results below: **test > dev > train**. In a properly held-out
setup you would not expect that. It is the signature of test-set inspection.

**No clinical validation exists.** There are no clinician-assigned labels, no nerve
conduction study comparison, no measured sensitivity or specificity against a
reference standard. Nothing here supports a claim about real-world screening
performance.

**Single annotator, no agreement measured.** All annotation is the project author's.
Inter-annotator agreement is unmeasured, so annotation reliability is unknown.

## 2. Reproducing everything

```bash
python ml/scripts/build_dataset.py --validate-concepts

python ml/scripts/evaluate_ner.py       --split test    # and dev, train
python ml/scripts/evaluate_decision.py  --split test --mode both
python ml/scripts/evaluate_retrieval.py --split test
python ml/scripts/evaluate_robustness.py --split all
python ml/scripts/compare_encoders.py
```

Reports land in `ml/reports/*.json` and are surfaced by `GET /api/evaluation` and the
research dashboard. A report that has not been generated reports itself as
`"Not evaluated yet."` with the command — the API never returns an unmeasured metric.

Every report embeds `generated_at`, the environment (Python, torch, transformers
versions) and the full `configuration` including the fingerprint, so a number can
always be tied to the code and settings that produced it.

## 3. Dataset

| | |
|---|---|
| Examples | 73 |
| Gold entities | 206 |
| Splits | train 45 / dev 13 / test 15 |
| Languages | Hindi 35, Hinglish 23, English 12, code-mixed 3 |
| Expected bands | limited 38, moderate 16, insufficient 16, substantial 2, extensive 1 |
| Negated mentions | 4 |
| Distinct robustness tags | 69 |

Splits are assigned by `sha256(example_id)` mapped onto the ratio intervals — stable as
the dataset grows, reproducible with no stored seed, and independent of file order.

**Offsets are resolved, never hand-written.** `build_dataset.py` locates each gold
mention in its text and **fails loudly** if it cannot, so a typo in an annotation is a
hard error rather than a silently missing label.

The class balance is skewed toward `limited`: only 3 examples reach `substantial` or
`extensive`. Band accuracy on the high bands therefore rests on very few examples.

## 4. Entity extraction

`evaluate_ner.py`. Three matching schemes, because they answer different questions:

- **strict** — entity type + exact character span + concept key
- **relaxed** — entity type + *overlapping* span + concept key
- **concept set** — set agreement on concepts, ignoring spans entirely

Relaxed and concept-set are the downstream-relevant ones: the decision engine consumes
*concepts*, not offsets, so a mention found with slightly different boundaries is still
clinically correct.

| | test | dev | train |
|---|---|---|---|
| strict P / R / F1 | 0.971 / 0.919 / **0.944** | 0.936 / 0.879 / **0.906** | 0.826 / 0.857 / **0.841** |
| relaxed P / R / F1 | 0.974 / 1.000 / **0.987** | 0.941 / 0.970 / **0.955** | 0.835 / 0.914 / **0.873** |
| concept-set F1 | 0.933 | 0.833 | 0.860 |
| negation accuracy | 1.000 | 1.000 | 1.000 |

**Optional gold entities** (annotated but not required — multi-word phrasings the
lexicon may express differently) are excluded from the recall denominator and never
counted as false positives. Stated in the report's `matching_policy`.

**Negation accuracy is evaluated only on entities the system also found**, because a
negation label is undefined for a missed mention.

### By input language (all splits, concept level)

| | Precision | Recall | F1 | Support |
|---|---|---|---|---|
| Hinglish | 0.946 | 0.914 | **0.930** | 58 |
| Code-mixed | 0.800 | 1.000 | 0.889 | 8 |
| English | 1.000 | 0.794 | 0.885 | 34 |
| Hindi (Devanagari) | 0.808 | 0.870 | **0.838** | 92 |

Hinglish outperforming Devanagari Hindi is counter-intuitive and worth reporting. Most
plausible explanation: romanised text benefits from *both* channels — the phonetic
folder normalises spelling variation — whereas Devanagari leans on the embedding channel
alone and faces richer morphological inflection (`पैर` / `पैरों` / `पाँव` / `तलवे`)
that the lexicon must enumerate. This points at morphological normalisation as the
highest-value next step.

## 5. Decision engine

`evaluate_decision.py --mode both`. Two modes, deliberately separated:

**`gold`** — engine run on the gold annotated entities. Isolates the clinical logic:
does the engine implement the documented MNSI item mapping? Errors here are engine bugs
or annotation-versus-specification disagreements, never extraction errors.

**`pipeline`** — end-to-end from raw text. Compounds extraction error with engine
behaviour.

| | test | dev | train |
|---|---|---|---|
| gold indicator F1 | **1.000** | **1.000** | 0.973 |
| gold band accuracy | **1.000** | **1.000** | 0.933 |
| gold score exact-match | 1.000 | 1.000 | 0.933 |
| gold determinism | PASS | PASS | PASS |
| pipeline indicator F1 | 0.941 | 0.889 | 0.899 |
| pipeline band accuracy | **1.000** | 0.923 | 0.822 |
| pipeline score MAE | 0.200 | 0.077 | 0.200 |

**This is not circular.** `expected_indicators` and `expected_band` were written from
the published MNSI item specification, independently of engine output. Perfect gold-mode
scores on test and dev therefore mean the engine faithfully implements the documented
mapping.

**Determinism** is checked by running the engine twice per example on identical input
and requiring byte-identical output. It passes on all 73 examples.

The three train-split gold disagreements arise from the `requires_any_symptom` guards
added after evaluation (an aggravating factor alone should not fire a symptom item) —
judgement calls where the annotation and the specification can reasonably differ. They
are listed per-example in the report.

A full confusion matrix over the five bands is included in the report.

## 6. Retrieval

`evaluate_retrieval.py`, test split, k = 6.

| | |
|---|---|
| Hit rate (≥ 1 relevant passage) | **1.000** |
| MRR | 0.844 |
| nDCG@6 | 0.567 |
| Precision@6 | 0.411 |
| Recall@6 | 0.377 |
| Similarity range | 0.298 – 0.809 (mean 0.516) |
| Examples with no results | 0 |

**Relevance is distant supervision.** A document counts as relevant when its declared
`related_concepts` intersect the example's gold concepts. Those declarations were
written when each document was authored and cited, for an independent reason — but they
are **not** human relevance judgements, and the report says so in a
`relevance_judgement` field.

Precision@6 is modest largely by construction: with k = 6 and typically 2–4
declared-relevant documents, several slots are necessarily filled by
related-but-not-declared passages. MRR 0.844 with a 100% hit rate is the more meaningful
reading — the top result is usually relevant.

Queries are built from **predicted** concepts, not gold, matching production behaviour.
Evaluating on gold concepts would measure a component the running system never sees.

## 7. Robustness

`evaluate_robustness.py --split all`.

### Perturbation stability

Each example is re-run under a transformation that should not change the clinical
reading; stability is the Jaccard similarity of the concept sets.

| Perturbation | Mean Jaccard | Unchanged |
|---|---|---|
| Whitespace irregularity | **1.000** | 73/73 |
| Devanagari digits | **1.000** | 73/73 |
| Trailing irrelevant clause | **1.000** | 73/73 |
| Punctuation removed | 0.995 | 72/73 |
| Character repetition | 0.963 | 67/73 |
| Uppercase (Latin only) | **0.865** | 28/38 |

Uppercase is the weakest slice and a genuine finding: case folding happens in the
orthographic channel but not before embedding. The natural fix is to lower-case before
encoding, which is untested here.

### Slices with notable weakness

| Tag | F1 | Reading |
|---|---|---|
| `negation` | **1.000** | the most safety-critical slice is the strongest |
| `short` | 1.000 | minimal inputs handled |
| `misspelling` | 1.000 | phonetic folding works |
| `long` | 0.947 | long inputs fine |
| `reverse_scored` | 0.667 | multi-word phrases like `गरम ठंडा पता नहीं चलता` |
| `temperature` | 0.667 | same root cause |
| `loss_of_sensation` | 0.667 | same root cause |
| `walking_pain` | 0.706 | qualifier-versus-finding ambiguity |

The recurring cause is **long multi-word clinical phrases**. Raising
`EXTRACTION_MAX_NGRAM` from 4 to 6 improved train indicator F1 0.879 → 0.899 and band
accuracy 0.800 → 0.822; going further has diminishing returns because stopword
boundary filtering blocks some spans entirely.

### Out-of-scope inputs

3 checked. One (`सिर में दर्द है और बुखार भी है` — headache and fever) produced
concepts: `symptom.pain` and `red_flag.infection_signs` (fever *is* a declared
infection sign). Arguably correct behaviour, and importantly it produced **zero scored
indicators** and band `insufficient_information`, so the clinical output was right.

### Latency (extraction stage only)

| p50 | p90 | p99 | max |
|---|---|---|---|
| 17 ms | 33 ms | 137 ms | 5.6 s |

The maximum is the first call, which pays Apple Silicon MPS kernel compilation.

## 8. Encoder selection

`compare_encoders.py` — the experiment that decided the architecture.

| | MiniLM | MuRIL |
|---|---|---|
| synonym mean cosine | 0.686 | 0.994 |
| unrelated mean cosine | 0.416 | 0.994 |
| **separation margin** | **+0.270** | **+0.0003** |
| usable for zero-shot similarity | yes | **no** |

Criterion: `separation_margin > 0.15`. See [`TRANSFORMER.md`](TRANSFORMER.md).

## 9. What is NOT evaluated

Stated plainly because these are the gaps a reviewer will look for.

| Not measured | Why it matters | What it would need |
|---|---|---|
| Clinical sensitivity / specificity | the only measure that matters for screening | ethics approval, real patients, reference standard |
| Agreement with clinicians | is the extraction clinically acceptable? | clinician annotation of the same texts |
| Inter-annotator agreement | annotation reliability is unknown | a second annotator |
| Confidence calibration | scores are similarities, not probabilities | a labelled set and a reliability diagram |
| Supervised NER backend | the comparison is set up but unrun | `train_ner.py`, then `evaluate_ner.py --backend token_classification` |
| Real dialect coverage | terminology completeness bounds recall | a survey of regional variants |
| Concurrency / load | single-user assumption | load testing |
| Human factors | can a patient interpret the output correctly? | usability study |

## 10. Threats to validity

**Construct validity.** Free-text indicator count is not the MNSI-Q score. The
construct being measured is "indicators expressible in spontaneous text", which is
narrower than the instrument.

**Internal validity.** Test-set inspection during tuning inflates test figures. Small
splits (13–15 examples) make single errors move accuracy by 7 percentage points.

**External validity.** Author-constructed data cannot represent how patients actually
write. Real input will contain more noise, more dialect, more code-mixing, and more
irrelevant content.

**Annotation validity.** The annotator also wrote the terminology, so annotation and
system share a vocabulary — recall is measured against concepts the system was built to
find, which is a circularity in the *extraction* metrics (though not in the decision
metrics, whose expectations come from the published instrument).

## 11. Honest summary

What the evaluation **does** support:

- the decision engine provably implements the documented item mapping, deterministically;
- extraction finds annotated concepts at relaxed F1 0.87–0.99 depending on split;
- negation — the most safety-critical component — is correct on every gold case tested;
- the pipeline is stable under realistic input noise;
- the model-selection decision is reproducible and quantitatively justified;
- retrieval surfaces a relevant cited passage for every example.

What it does **not** support: any claim about screening accuracy in real patients.

---

# Update: multilingual evaluation

Full treatment in `docs/MULTILINGUAL_EVALUATION.md`. Summary of what is new.

## New scripts

| Script | Report | Purpose |
|---|---|---|
| `ml/scripts/evaluate_cross_language.py` | `cross_language_evaluation.json` | canonical concept agreement across languages |
| `ml/scripts/calibrate_threshold.py` | `threshold_calibration.json` | derive `extraction_min_similarity` for an encoder |
| `scripts/acceptance_multilingual.py` | console | 7-language end-to-end against a running API |

`ml/scripts/compare_encoders.py` was extended to report **per-language** separation
margins and tokeniser fertility for all six scripts, and its selection criterion
changed from the pooled margin to `min(per_language_margin) > 0.15`.

That criterion change was necessary, not cosmetic. The pooled margin rates the
previous encoder as usable on the strength of Hindi while three of its four Dravidian
margins are negative. A multilingual system applies one configured threshold across
every language, so the weakest language decides.

## Headline results

| Measure | Value |
|---|---|
| Cross-language agreement with expected concepts | 1.0000 |
| Mean pairwise cross-language agreement | 0.9306 |
| Negation agreement across languages | 14 / 14 |
| Worst per-language encoder margin (LaBSE) | +0.2381 |
| Strict span F1, test split | 0.9014 |
| Concept-set F1, test split | 0.8636 |
| Negation accuracy, test split | 1.0000 |
| Messy-input accuracy (41 cases) | 0.9756 |

### Effect of the messy-input work on these numbers

Adding tolerance for misspelled and colloquial input moved three of them, measured
before and after on the same splits:

| Measure | Before | After |
|---|---|---|
| Strict span F1, test split | 0.8986 | **0.9014** |
| Concept-set F1, test split | 0.8605 | **0.8636** |
| Strict span F1, train+dev (selection set) | 0.9270 | 0.9071 |
| Negation accuracy, test split | 1.0000 | 1.0000 |
| Mean pairwise cross-language agreement | 0.9479 | 0.9306 |

Read the two F1 rows together. Held-out performance improved slightly - recall rose
from 0.8378 to 0.8649, one more true positive against one more false positive - while
the *selection* set lost ground. That direction is expected: the selection set is
where the previous threshold was fitted, so relaxing spelling strictness costs most
there and least on unseen data. The held-out split is the number that describes
generalisation, and both its F1 measures moved up.

Both drops are small relative to the split sizes stated below and should not be read
as significant on 15 examples.

The pairwise cross-language drop is not a defect. It fell because one sentence in the
code-mixed parallel group - the Hinglish one - uniquely says "raat ko zyada hota hai"
("worse at night"), and severity is now extracted from it. The sentence genuinely
contains a concept its translations do not, so lower agreement *between* languages is
the correct reading; agreement with the expected concept set stayed at 1.0000. The
extra is declared per language in `parallel_cases.yaml` rather than suppressed.

## Methodology notes worth carrying forward

**Threshold selection moved from `dev` to pooled `train+dev`.** On `dev` alone (13
examples) strict F1 was flat across the entire 0.50–0.90 sweep — no signal at all.
Pooling to 60 examples produced a genuine curve peaking at 0.84. Nothing is trained
at the grounding stage, so pooling is legitimate; `test` stays held out.

**Small-sample caution is now stated with every number.** The test split is 15
examples and 37 gold entities, so a three-entity difference moves strict F1 by about
8 points. The 15-example split and the 60-example selection set rank thresholds in
*opposite* order, which is the clearest available evidence that differences of this
size are noise.

**Per-language slices report dashes, not zeros.** `metrics.by_language` covers only
languages present in the labelled dataset — Hindi (support 20), Hinglish (8), mixed
(7), English (2). Telugu, Kannada, Malayalam and Tamil have no labelled examples and
show no score rather than a fabricated one.
