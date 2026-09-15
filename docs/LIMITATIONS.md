# Limitations

Stated plainly. A research prototype that overstates itself is worse than one that
does less.

---

## 1. Clinical limitations

**It does not diagnose.** It reports symptom indicators mapped onto a published
screening questionnaire, plus retrieved evidence and a recommended next step. No
diagnostic claim is made anywhere in the output, and the wording is constrained by the
`prohibited_output_phrases` list in the ruleset.

**It is not a validated instrument.** The mapping from free text to questionnaire items
has never been evaluated against clinician-assigned labels or nerve conduction studies.
Its sensitivity and specificity are **unknown**.

**It cannot perform the examination.** The MNSI has two components; the questionnaire is
only the first. Foot inspection, vibration sense (tuning fork), monofilament testing and
ankle reflexes cannot be assessed from text at all — and the instrument's published
screening performance depends on them.

**A low score cannot exclude anything.** Published guidance notes that up to about half
of people with diabetic neuropathy report no symptoms. A zero indicator count means the
*text* contained no scorable information, nothing more. The system says this explicitly
whenever the score is zero.

**These symptoms are not specific.** Burning, numbness and tingling in the feet also
occur in vitamin B12 deficiency, thyroid disease, kidney disease, peripheral artery
disease and drug toxicity. Only clinical evaluation can distinguish them. Leg pain on
walking in particular overlaps strongly with peripheral artery disease.

**Silence is not denial.** The core methodological caveat. A questionnaire yields an
answer for every item; free text leaves most items unaddressed. The output reports
addressed and unaddressed counts separately for exactly this reason.

**No triage guarantee.** Red flags override the score, but red-flag detection depends on
the person having described the finding. A wound that is not mentioned is not detected.

---

## 2. Technical limitations

### Extraction

**Terminology coverage bounds recall.** The zero-shot backend can only ground concepts
present in the curated terminology (78 concepts, 486 variants). A regional dialect word
absent from it is missed, and dialect coverage has not been surveyed.

**Cross-script matching is disabled.** Measured: the encoder's cross-script cosine is
not discriminative for short spans — unrelated `walk`/`चलने से` scores 0.93 while the
true synonym `numbness`/`सुन्नपन` scores 0.82. Disabling it removed the dominant
false-positive class, but it means **a concept lacking a variant in the user's script
will be missed**. Terminology completeness matters more as a direct result.

**Multi-word phrases are the weakest slice.** Long clinical phrases
(`गरम ठंडा पता नहीं चलता`) score F1 ≈ 0.67. `EXTRACTION_MAX_NGRAM=6` helps but
stopword boundary filtering still blocks some spans, and the candidate count grows
quadratically with the window.

**No morphological analysis.** Devanagari inflection (`पैर` / `पैरों` / `पाँव` /
`तलवे`) must be enumerated in the lexicon rather than handled by a stemmer. This is the
most likely reason Hindi (F1 0.838) underperforms Hinglish (0.930).

**Confidence scores are not calibrated.** They are fused similarities. A score of 0.8
does **not** mean an 80% chance of correctness. Labelled as similarity everywhere it
appears, but a user could still misread it.

**Uppercase Latin input degrades matching** (stability 0.865, the weakest perturbation
slice). Case folding happens in the orthographic channel but not before embedding.

### Attribute attachment

**Proximity-based, not syntactic.** Severity and location are attached to the nearest
symptom by character distance. In a complex sentence this can attach an attribute to the
wrong symptom. Used only for display grouping, never for scoring — but the displayed
grouping can still mislead.

**Duration is not attached to a specific symptom.** The maximum duration found is
applied to all symptoms in the text. `"burning for 3 months and numbness for 2 weeks"`
will report 3 months for both.

### Negation

**Window-based, not syntactic.** A 3-token backward window for Hindi cues works on the
tested constructions but will fail on long-distance or nested negation. There is no
parse tree.

**No double-negative handling.** `पता नहीं चला` ("did not notice") contains a negation
cue, so a concept grounded to that span is marked negated — which may be the wrong
polarity for a phrase that is itself a lexicalised negative.

### Retrieval

**Relevance judgements are distant supervision**, derived from document-declared
concepts, not human annotation. Precision@6 (0.411) is partly an artefact of that
labelling.

**Small corpus.** 25 documents, 36 chunks. Retrieval quality at this scale says little
about behaviour over a realistic corpus.

**Retrieval does not influence the decision.** Evidence is retrieved and displayed but
the indicator score is computed only from extracted concepts. This is deliberate — it
keeps the score interpretable — but it means retrieved evidence is contextual rather
than contributory.

### System

**No authentication.** Every endpoint is open. The stack must not be exposed to a
public network without adding authentication, authorisation and rate limiting.

**Single-turn only.** The system cannot ask a follow-up question, which is exactly how a
clinician would resolve the unaddressed questionnaire items.

**Not load tested.** Concurrency, memory behaviour under sustained load and model
thread-safety under high parallelism are unmeasured. The design assumes a small number
of concurrent users.

**Cold-start latency.** The first request of a fresh process takes 5–90 s (model load,
plus download on a cold cache). `MODEL_LOAD_ON_STARTUP=true` moves the cost to startup
but does not remove it.

**Frontend API URL is baked in at build time.** Vite inlines `VITE_*`, so changing the
API URL requires rebuilding the frontend image.

---

## 3. Research limitations

**No real clinical data.** All 73 examples are author-constructed. Real patient
narratives would contain more noise, more dialect variation, more irrelevant content and
different distributions of everything.

**Single annotator.** The author wrote the examples, the annotations *and* the
terminology. Inter-annotator agreement is unmeasured, so annotation reliability is
unknown. Worse, annotation and system share a vocabulary, so extraction recall is
measured partly against concepts the system was built to find.

**Test-set inspection.** Thresholds were tuned while looking at test-split output. Test
figures are therefore optimistic, which is visible in the test > dev > train ordering.
`dev` is the more honest number.

**Small splits.** 13–15 examples in dev and test. One error moves accuracy by ~7
percentage points, so differences of a few points are not meaningful.

**Skewed class balance.** Only 3 of 73 examples reach the `substantial` or `extensive`
bands, so performance on high-evidence cases rests on almost no data.

**Supervised backend unevaluated.** The comparison between zero-shot grounding and
fine-tuned NER is fully implemented and runnable but has not been run, so the paper's
most interesting comparison is currently unreported.

**No baseline comparison.** No comparison against a simple keyword baseline, against a
general-purpose LLM prompted to do the same task, or against a commercial clinical NLP
system. Without a baseline the absolute F1 figures are hard to interpret.

**No ablation study.** The scoring function has four multiplicative factors. Their
individual contributions were observed while debugging but not measured systematically
in a single controlled ablation.

**Construct validity gap.** "Indicators expressible in spontaneous free text" is a
narrower construct than "MNSI-Q score", and the relationship between them is unmeasured.

---

## 4. What would be needed to go further

Roughly in order of value.

| Step | Unlocks |
|---|---|
| Ethics approval and clinician collaboration | everything below |
| Real patient narratives, clinician-annotated | external validity |
| Second annotator, agreement measured | annotation reliability |
| Reference standard (examination and/or nerve conduction) | actual sensitivity and specificity |
| Baseline comparisons (keyword, prompted LLM) | interpretable effect size |
| Systematic ablation of the four scoring factors | which components actually earn their place |
| Train and evaluate the supervised backend | zero-shot versus supervised comparison |
| Confidence calibration on a labelled set | scores that can be read as probabilities |
| Devanagari morphological normalisation | the likely cause of the Hindi/Hinglish gap |
| Multi-turn clarification | resolves the unaddressed-items problem at its root |
| Dialect survey across regions | terminology completeness |
| Authentication, audit logging, rate limiting | any deployment beyond a local machine |
| Usability study with patients and clinicians | whether the output is interpreted correctly |

---

## 5. Where these limitations are surfaced

Not only in this document:

- **In the API** — `decision.limitations` on every assessment, `disclaimer` on every
  response, and `available: false` with an explanation for the untrained backend.
- **In the UI** — a limitations panel on every result, the unaddressed-items count
  beside the score, the disclaimer in the footer of every page, and a dedicated
  *About & disclaimer* page with a research-limitations section.
- **In the ruleset** — `standing_limitations` in
  `knowledge/rules/decision_rules.yaml`, so they are versioned with the methodology.
- **In the knowledge base** — `concept_free_text_adaptation_limits` is a retrievable
  document, so the caveat can surface as evidence in context.
- **In the reports** — every `ml/reports/*.json` embeds a dataset provenance note.

That redundancy is deliberate. A limitation recorded only in a document nobody reads is
not a mitigation.
