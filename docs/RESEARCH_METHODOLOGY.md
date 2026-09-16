# Research methodology

## 1. Problem

Diabetic neuropathy is among the most prevalent chronic complications of diabetes, and
distal symmetric polyneuropathy is its most common form. Screening instruments exist and
are validated — but they exist **in English**, assume a clinical setting, and assume an
administered questionnaire.

Patients describe symptoms in their own language, in their own words, and in India that
frequently means Hindi, romanised Hindi, or a code-mixed sentence containing both plus
borrowed English medical vocabulary. Between that description and a structured screening
instrument sits a translation step that currently has to be performed by a human.

## 2. Research questions

**RQ1.** Can a multilingual transformer extract clinically meaningful structure —
symptoms, body locations, duration, severity, negation — from spontaneous Hindi and
Hinglish symptom descriptions, without task-specific training data?

**RQ2.** Does extraction quality differ between Devanagari Hindi, romanised Hinglish and
code-mixed input, and if so, why?

**RQ3.** Can the extracted structure be combined with a traceable medical knowledge base
to produce decision support that is transparent and reproducible, without a language
model deciding the clinical outcome?

**RQ4.** What are the boundaries of what free text can support, given that a validated
questionnaire assumes an answer for every item?

## 3. Method

### System design as method

The architecture is itself a methodological commitment: **clinical knowledge is data, not
code.** Terminology, knowledge documents and the decision methodology live in versioned
files, are loaded into a database, and are referenced by stable keys. The decision engine
is a generic evaluator containing no clinical content.

Consequences that matter for research rather than engineering:

- the methodology is auditable by a clinician who does not read Python;
- a methodology change is a data change with a version bump, and prior results remain
  attributable to the ruleset they used;
- the clinical logic is a pure function, so it is provably testable in isolation.

### Pipeline

Language identification → offset-preserving normalisation → word tokenisation →
deterministic temporal parsing → candidate span generation → transformer inference →
concept grounding → negation and uncertainty scoping → aggregation → dense knowledge
retrieval → deterministic decision evaluation → explanation trace.

Design choices with a stated rationale are in [`ARCHITECTURE.md`](ARCHITECTURE.md);
the stage-level detail and the bugs that shaped it are in
[`NLP_PIPELINE.md`](NLP_PIPELINE.md).

### Zero-shot rather than supervised, by necessity and by design

No annotated corpus of Hindi/Hinglish clinical symptom text exists. Rather than treat
that as a blocker, the primary extraction backend is **zero-shot**: candidate spans are
embedded and matched against an embedded terminology.

A supervised BIO token-classification backend is fully implemented and runnable
(`ml/scripts/train_ner.py`), so the comparison is available. It is currently untrained,
and the system **reports that honestly** rather than silently falling back.

### Clinical grounding

The decision methodology is an adaptation of the **MNSI questionnaire** (Feldman et al.,
*Diabetes Care* 1994), using the published per-item scoring, its unscored items (4, 10),
its reverse-scored items (7, 13), and its published cut-points (≥ 7 original; ≥ 4 revised
in DCCT/EDIC, Herman et al. 2012).

The adaptation is explicitly **not** the instrument, for a reason developed in
[`DECISION_SUPPORT.md`](DECISION_SUPPORT.md): a questionnaire yields an answer for every
item, free text does not, and silence is not a negative answer. The output therefore
reports an indicator count with its denominator *and* the number of unaddressed items.

Every knowledge item cites a named source, and ingestion **fails** if it does not. That
turns traceability from a convention into a structural property.

## 4. Evaluation design

| Component | Method | Reference |
|---|---|---|
| Entity extraction | strict / relaxed / concept-set P, R, F1 against gold annotation; per-type and per-language breakdown | `evaluate_ner.py` |
| Negation | accuracy on gold entities the system also located | `evaluate_ner.py` |
| Decision engine | indicator P/R/F1, band accuracy, confusion matrix, score MAE, determinism check — in **two modes** | `evaluate_decision.py` |
| Retrieval | precision@k, recall@k, MRR, nDCG@k under distant supervision | `evaluate_retrieval.py` |
| Robustness | slice F1 by language and tag; stability under six input perturbations; latency percentiles | `evaluate_robustness.py` |
| Encoder selection | synonym-versus-unrelated separation margin | `compare_encoders.py` |

**The two-mode decision evaluation is the methodological core.** Running the engine on
*gold* entities isolates the clinical logic from extraction error and answers "is the
methodology implemented correctly?". Running the full pipeline answers "how well does the
system work end to end?". Reporting only the second would conflate two different kinds of
error.

Critically, `expected_indicators` were written from the published instrument
specification **independently of engine output**, so gold-mode agreement is a real test
rather than a tautology.

## 5. Findings

### F1 — Zero-shot extraction is viable (RQ1)

Relaxed concept-level F1 of 0.987 (test), 0.955 (dev), 0.873 (train), with negation
accuracy 1.000 across all splits, using no task-specific training data.

### F2 — Raw masked-LM embeddings are unusable for zero-shot clinical similarity

Measured separation margin between synonym and unrelated clinical term pairs:

| | MiniLM (contrastive) | MuRIL (masked LM) |
|---|---|---|
| separation margin | **+0.270** | **+0.0003** |

MuRIL places everything at ~0.994 cosine; `जलन` (burning) versus `सिरदर्द` (headache)
scores 0.998. This is anisotropy / representation degeneration, and its practical
consequence is absolute: **no threshold can work.**

The finding is non-obvious because MuRIL is the more domain-appropriate model on paper —
larger, Indic-specific, trained on both Devanagari and romanised text. Its tokenizer *is*
measurably better for this input. The lesson generalises: measure the property you
actually need, not the property in the model's description.

### F3 — Cross-script span matching is not thresholdable (RQ2)

Because the orthographic channel is structurally zero across scripts, a cross-script
match rests entirely on cosine — and the distributions overlap completely:

- genuine synonym `numbness` / `सुन्नपन` → 0.82
- unrelated `walk` / `चलने से` → 0.93
- unrelated `रहती` / `raat mein` → 0.84

The false pairs score **higher** than the true one. Disabling cross-script matching
improved all three splits (test 0.919 → 0.944, dev 0.892 → 0.906, train 0.805 → 0.841
strict F1), and it costs no coverage because the terminology carries variants in all three
script families.

### F4 — Hinglish outperforms Devanagari Hindi (RQ2)

Concept-level F1: Hinglish **0.930**, code-mixed 0.889, English 0.885, Hindi **0.838**.

Counter-intuitive. The most plausible mechanism: romanised text benefits from both
scoring channels because phonetic folding normalises its spelling variation, whereas
Devanagari relies on the embedding channel alone and faces richer morphological
inflection (`पैर` / `पैरों` / `पाँव` / `तलवे`) that the lexicon must enumerate. This
points directly at morphological normalisation as the highest-value next step.

### F5 — Hindi word order breaks the standard negation algorithm (RQ2)

Hindi is SOV and the negation particle precedes the verb, therefore *follows* the object
it negates (`जलन नहीं है`). Forward-scanning NegEx — the standard clinical NLP approach —
misses **every** Hindi negation, and a missed negation inverts a finding.

Making scope direction a property of each cue resolves it, with measured accuracy 1.000.
Related sub-finding: `और` ("and") must **not** terminate a negation scope, because
coordination inside a single negated noun phrase is normal in Hindi.

### F6 — Deterministic decision support is achievable and verifiable (RQ3)

Gold-mode indicator F1 1.000 and band accuracy 1.000 on test and dev, with a determinism
check passing on all 73 examples. The clinical conclusion is reproducible from
`(input, model version, ruleset version, config fingerprint)`.

### F7 — Free text bounds what a questionnaire adaptation can claim (RQ4)

Typically 3 of 13 items are addressed by a spontaneous description. Reporting a bare score
would misrepresent that; reporting score, denominator and unaddressed count is the honest
form. This is a finding about the *method*, not a limitation to be engineered away —
resolving it needs multi-turn clarification, not better extraction.

## 6. Contributions

1. A working end-to-end system for Hindi/Hinglish clinical symptom understanding with
   knowledge-integrated, explainable decision support.
2. A direction-aware negation adaptation for Hindi SOV word order, with measured accuracy
   and a test suite encoding the linguistic rationale.
3. A reproducible demonstration that raw MuRIL embeddings are unusable for zero-shot
   clinical similarity while its tokenizer is superior — with the separation-margin
   protocol as a reusable model-selection criterion.
4. The finding that cross-script span matching is not thresholdable with current
   multilingual encoders, and a terminology design that makes disabling it costless.
5. An architecture in which clinical methodology is fully externalised as versioned data,
   with source traceability enforced at ingestion.
6. A reusable evaluation harness separating engine correctness from extraction
   correctness.

## 7. Threats to validity

**Construct.** "Indicators expressible in spontaneous text" is a narrower construct than
"MNSI-Q score", and the relationship between them is unmeasured.

**Internal.** Thresholds were tuned while inspecting the test split — disclosed, and
visible in the test > dev > train ordering. Splits of 13–15 examples make single errors
move accuracy by ~7 points.

**External.** Author-constructed data cannot represent real patient language. Real input
will be noisier, more dialectal and more code-mixed.

**Annotation.** Single annotator, agreement unmeasured. The annotator also authored the
terminology, so extraction recall is measured partly against concepts the system was
built to find. Note this circularity does **not** affect the decision metrics, whose
expectations derive from the published instrument.

**No baseline.** No comparison against a keyword baseline, a prompted general-purpose
LLM, or a commercial clinical NLP system. Absolute F1 figures are therefore hard to
situate.

## 8. Ethics

No human subjects, no patient data, no ethics approval required for the work as
conducted — precisely because no real clinical data was used.

The system is framed throughout as decision support, never diagnosis. The main
foreseeable harm is **false reassurance**, mitigated by: a zero score explicitly stating
it is not evidence of absence; red flags overriding the score; the disclaimer on every
response and page; and five standing limitations attached to every assessment.

Medical content is paraphrased from cited sources, never reproduced at length, with
licence notes recorded per source.

## 9. Reproducibility

Every assessment records model version, ruleset version, corpus and terminology versions,
and a configuration fingerprint. Dependencies are pinned exactly. Data splits are
assigned by hashing example ids, so no seed needs storing. Every evaluation report embeds
its environment and full configuration.

```bash
cp .env.example .env && docker compose up -d db
pip install -r backend/requirements.txt -r backend/requirements-dev.txt
cd backend && alembic upgrade head && cd ..
python scripts/init_knowledge.py
python ml/scripts/build_dataset.py --validate-concepts
python ml/scripts/compare_encoders.py
for s in test dev train; do
  python ml/scripts/evaluate_ner.py --split $s
  python ml/scripts/evaluate_decision.py --split $s --mode both
done
python ml/scripts/evaluate_retrieval.py --split test
python ml/scripts/evaluate_robustness.py --split all
```

## 10. Future work

Ordered by value, not ease.

1. **Real annotated clinical data** under ethics approval — unlocks everything else.
2. **Train and evaluate the supervised backend** — the zero-shot-versus-supervised
   comparison is set up and unreported.
3. **Devanagari morphological normalisation** — the likely cause of F4.
4. **Baseline comparisons** — keyword, prompted LLM — to situate the numbers.
5. **Systematic ablation** of the four scoring factors.
6. **Confidence calibration** so similarities can be read as probabilities.
7. **Multi-turn clarification** — addresses F7 at its root.
8. **Dialect survey** across regions to bound terminology completeness.
9. **Clinical validation** against examination and nerve conduction studies.
10. **Usability study** with patients and clinicians.

## 11. Primary sources

- Feldman EL, Stevens MJ, Thomas PK, Brown MB, Canal N, Greene DA. *A practical two-step
  quantitative clinical and electrophysiological assessment for the diagnosis and staging
  of diabetic neuropathy.* Diabetes Care. 1994;17(11):1281-1289.
- Herman WH, Pop-Busui R, Braffett BH, et al. *Use of the Michigan Neuropathy Screening
  Instrument as a measure of distal symmetrical peripheral neuropathy in Type 1
  diabetes.* Diabet Med. 2012;29(7):937-944.
- Pop-Busui R, Boulton AJM, Feldman EL, et al. *Diabetic Neuropathy: A Position Statement
  by the American Diabetes Association.* Diabetes Care. 2017;40(1):136-154.
- Bus SA, Sacco ICN, Monteiro-Soares M, et al. *Guidelines on the prevention of foot
  ulcers in persons with diabetes (IWGDF 2023 update).*
- National Institute for Health and Care Excellence. *Diabetic foot problems: prevention
  and management.* NICE guideline NG19.
- NIDDK (NIH). *Peripheral Neuropathy.*
- Chapman WW, Bridewell W, Hanbury P, Cooper GF, Buchanan BG. *A simple algorithm for
  identifying negated findings and diseases in discharge summaries.* J Biomed Inform.
  2001;34(5):301-310.
- Cormack GV, Clarke CLA, Buettcher S. *Reciprocal rank fusion outperforms Condorcet and
  individual rank learning methods.* SIGIR 2009.

---

# Update: multilingual extension

## Additional research question

**RQ-M.** Can a single transformer-based clinical NLP pipeline extract equivalent
canonical clinical concepts from symptom descriptions in typologically different
Indian languages — Indo-Aryan Hindi and four Dravidian languages — without
per-language clinical logic?

Operationalised as: for equivalent clinical meaning expressed in each language, does
the pipeline converge on the same canonical concept set, the same retrieved evidence
and the same decision outcome?

**Answer, with evidence.** Yes, within the terminology coverage available.
Cross-language agreement with expected concepts 1.0000, mean pairwise agreement
0.9479, negation agreement 14/14, and all eight acceptance inputs produce an identical
2/13 indicator score with the same six evidence items
(`ml/reports/cross_language_evaluation.json`, `scripts/acceptance_multilingual.py`).

## Method

Comparative architecture evaluation rather than a per-language accuracy study, which
the available data does not support. Three measurement layers:

1. **Mechanism** — per-language encoder separation margin. Measures whether the model
   can represent each language at all, independently of downstream data.
2. **Architecture** — canonical concept agreement across parallel input. Measures
   whether the shared pipeline is genuinely shared.
3. **Integration** — end-to-end acceptance including round-trip identity and
   language-override invariance.

Layer 1 matters because it is decidable without a labelled corpus per language, which
is exactly the constraint this project operates under.

## Contributions specific to the multilingual work

1. **An empirical negative result with practical consequence.** A widely used
   multilingual sentence encoder,
   `paraphrase-multilingual-MiniLM-L12-v2`, tokenises Telugu, Kannada, Malayalam and
   Tamil with zero `<unk>` tokens while producing *negative* separation margins for
   three of them. Tokeniser coverage is not semantic coverage, and the distinction is
   invisible to the checks practitioners usually run.
2. **A per-language selection criterion.** Pooled margins hide single-language
   failure; `min(per_language_margin)` does not. Applied, the two criteria select
   opposite models.
3. **An enforced terminology provenance mechanism.** Per-variant verification levels
   with loader-level rejection of unattributed claims, and API-level coverage
   reporting, as a concrete answer to fabricated low-resource medical terminology.
4. **Documented handling of Dravidian agglutination** in a clinical extraction
   pipeline, including the safety property that makes approximate morphology
   acceptable: stripping adds candidate forms and never replaces the surface form.
5. **A per-cue negation scope model** validated across five verb-final languages,
   where forward-only NegEx fails identically in all of them.

## Threats to validity, added

- **Construct validity.** The parallel dataset was authored by the project, not
  sampled from clinical text. Cross-language agreement could partly reflect the
  sentences being constructed from the same validated vocabulary. Mitigated by keeping
  the encoder-margin evidence independent of that dataset.
- **Coverage confound.** Dravidian terminology covers 5/54 concepts, so any
  cross-language comparison is restricted to concepts that exist in all languages. A
  low score for those languages would measure the terminology gap rather than the
  model, so the two causes are reported separately.
- **Single-annotator provenance.** Regional-language terms trace to one supervisor-
  validated sentence set. No inter-rater agreement statistic exists for them.
- **Sample size.** 15 test examples, 37 gold entities. Differences of two or three
  entities are noise, evidenced by the 15-example and 60-example sets ranking
  thresholds in opposite order.

## Future work, prioritised

1. **A clinician-annotated corpus per Dravidian language.** The single highest-value
   item: it unblocks every per-language accuracy claim currently withheld.
2. **Native-speaker validation of the remaining 49 concepts**, closing the coverage
   gap by validation rather than generation.
3. **Romanised Dravidian support** — marker lexicons and transliterated variants.
4. **Professional review of the interface translations**, including Hindi.
5. **Supervised token classification** fine-tuned on the multilingual corpus from (1),
   comparing against the current zero-shot grounding.

---

# Update: real clinical dataset

## Additional research questions

**RQ-D1.** Do peripheral nerve measures discriminate dysglycaemic subjects from
age-matched normoglycaemic controls?

*Answerable, and answered.* Logistic regression on 11 baseline measures, ROC-AUC
0.726 ± 0.118 against a 0.500 majority baseline, repeated stratified 5×10 CV, seed
20260916. Nerve fibre density carries most of the signal (permutation importance
+0.061). Better than chance, far from clinically useful at n=81.

**RQ-D2.** How closely does self-reported symptom burden track objective nerve
damage?

*Answerable, and the answer is consequential.* Spearman ρ between −0.178 and +0.015
against four objective measures, **none significant** (p 0.13–0.90), with 46 of 80
subjects reporting no symptoms. This places an empirical ceiling on symptom-based
screening — including this project's own approach.

**RQ-D3 — not answerable.** Can a neuropathy classifier be trained on this dataset?
No. There is no recorded neuropathy diagnosis, and the NDS instrument version is
undocumented so no defensible cutoff exists. Recorded here as a negative result about
data availability rather than quietly worked around.

## Method

Audit-first. The dataset was profiled completely before any integration code was
written, which is what surfaced the three facts that shaped everything after:

1. the filename (`non diabetic dataset`) contradicts the contents (39 diabetic
   subjects, title "Neuropathy and IENFD Data")
2. a naive read of the second file reports 94 rows where 15 are patients
3. HbA1c is in mmol/mol, not %, so a units error would have been silent and severe

Each would have produced a confidently wrong result if the pipeline had been written
first and the data inspected afterwards.

## Leakage control as a first-class decision

HbA1c is excluded from the features. The glycaemic groups are **defined by** glucose
tolerance, so HbA1c restates the label rather than predicting it. Including it would
have produced a strong, circular, publishable-looking result.

This is worth recording as methodology rather than a footnote: the most damaging
leakage is the kind that improves your metrics and looks like a clinical variable.

Also excluded: post-baseline measurements (`ienfd_followup`, `ienfd_delta`), the
age-matched `age_years`, the identifier, and every label-derived column.

## Contributions specific to the dataset work

1. **A documented negative result on label availability.** The dataset cannot support
   the project's nominal target, and the reason is instrument ambiguity rather than
   sample size. Stated rather than circumvented.
2. **An empirically measured ceiling on symptom-based screening.** RQ-D2 quantifies,
   in real data, the limit of what any symptom-reading tool can achieve. The
   application now carries that caveat in its own output.
3. **A privacy boundary enforced in code.** The application reads a pre-computed
   aggregate report and refuses to load one containing subject-level fields, so no
   request can reach patient data. Verified by test and by audit.
4. **A reproducible pipeline over non-redistributable data.** Checksums, seeds,
   documented cleaning ledger, aggregate-only committed artefacts, and instructions
   to obtain the source — reproducible without publishing the records.

## Threats to validity, added

- **Undocumented provenance.** No basis to assess selection bias, representativeness
  or generalisability. The strongest single limitation.
- **Informative missingness.** IENFD and NCS missing for 9 subjects each, plausibly
  those declining an invasive test, which may correlate with severity. Bias direction
  unknown.
- **Single cohort, no external validation.**
- **Age-restricted at 57–63**, so nothing transfers across age.
- **Instrument ambiguity** in both NDS and NSS, which limits comparison to published
  cohorts.
- **The symptom-score analogy is imperfect.** The application's extracted concept
  count and the study's NSS are both ordinal symptom-burden measures but not the same
  instrument, so the reference percentile is indicative and labelled as such.

## Future work, revised priority

1. **Obtain the NDS instrument specification.** A single documented fact would unlock
   a defensible neuropathy target and change what this dataset can support. Highest
   value for lowest effort of anything on this list.
2. **Obtain dataset provenance and licence**, which would permit external comparison
   and possibly redistribution.
3. **A clinician-annotated multilingual symptom corpus** — still the prerequisite for
   any per-language clinical accuracy claim.
4. **Replicate RQ-D2 in a larger cohort.** If symptom–pathology decoupling holds, it
   is a substantive argument about the limits of symptom-based screening generally,
   not just here.
