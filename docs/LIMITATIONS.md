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

**No authorisation.** Optional sign-in exists, but no endpoint requires it and there are
no roles or record ownership — a signed-in user can do exactly what an anonymous visitor
can, including reading and deleting every stored assessment. The stack must not be
exposed to a public network without adding authorisation and rate limiting.

**Sign-in has no hardened session transport.** The bearer token is readable by page
script because the frontend and API are cross-origin in development. Mitigated by
server-side revocation; the fix is an `HttpOnly` cookie on a single-origin deployment.
See `AUTHENTICATION.md`.

**Google sign-in depends on Google being reachable.** ID tokens are verified through
Google's `tokeninfo` endpoint rather than validated locally against its JWKS, so an
outage at Google blocks that sign-in method.

**Follow-up questions are not persisted.** The result page can ask about screening items
the description left unaddressed, but the answers live only in the open tab; they are not
stored and do not enter the assessment record.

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

---

# Update: multilingual limitations

Stated plainly, because the gap between "supports six languages" and what is
actually verified is the most misreadable part of this project.

## The binding constraint: terminology coverage

| Language | Concepts with a validated term |
|---|---|
| English, Hindi | 54 / 54 |
| Hinglish | 52 / 54 |
| Telugu, Kannada, Malayalam, Tamil | **5 / 54** |

Detection, localisation and decision support work for all six languages. **Clinical
extraction in the four Dravidian languages covers five concepts**: burning, numbness,
pain, leg and foot. A Telugu description of tingling, weakness, an ulcer or diabetes
history will not ground, because no validated Telugu term exists in the terminology.

This is a deliberate choice over the alternative. Validated Dravidian clinical
terminology exists in the published literature, but the instrument wording is not
freely reproducible, so the options were citing 5 concepts or inventing 49. Concepts
without a validated term render an English label flagged `is_fallback: true`.

**What this means for the claim**: the system demonstrates a genuinely multilingual
*architecture* with verified cross-language concept agreement. It does not
demonstrate clinically complete Dravidian symptom understanding.

## No clinician-annotated corpus for four languages

`ml/reports/ner_evaluation.json` shows per-language F1 for Hindi (0.9744, support 20),
Hinglish (0.6154, support 8), English (0.6667, support 2) and mixed (1.0000, support
7). Telugu, Kannada, Malayalam and Tamil show dashes because there are no labelled
examples — not zeros, and not an inherited average.

Consequence: **no per-language clinical accuracy claim can be made** for those four.
The evidence that they work at all is architectural (cross-language concept
agreement of 1.0000) and mechanical (encoder separation margins +0.2381 to +0.2705),
not clinical.

Note also that English F1 of 0.6667 rests on two gold entities. Read support columns
before F1 columns throughout.

## No professionally reviewed translation

Including Hindi. Every non-English bundle is `project_authored` or
`project_authored_unreviewed`. The UI states this and `/api/languages` reports it.
Unreviewed disclaimers ship the English wording alongside, because that text is
safety-critical.

Detailed clinical recommendation text is **not** translated beyond English and
Hindi. It is passed through with `recommendation_language` declared, rather than
machine-translated unreviewed.

## Romanised Dravidian is not supported

`naa kaalulo mantha` is Latin script with no Hinglish markers, so it classifies as
English and does not ground. Only Hindi has a romanised variant family (163 Hinglish
forms). Supporting romanised Telugu would need marker lexicons and transliterated
variants per language; the resource structure accommodates it, the data does not
exist.

Relatedly, share attribution for romanised code-mixing is unavailable — both halves
are Latin, so `Mere feet mein burning` is reported as Hinglish rather than
"Hindi + English".

## Evaluation set size

73 labelled examples across three splits, 15 in test. Differences of two or three
entities are within noise. The threshold was selected on pooled train+dev precisely
because dev alone (13 examples) gave a completely flat curve. Any single reported F1
should be read with its support count.

## Parallel sentences are not perfectly equivalent

The validated Malayalam expression for burning is `കത്തുന്ന പോലെ വേദന` — "pain as if
burning" — so the Malayalam sentence genuinely asserts pain where the English does
not. Cross-language agreement is measured with that difference declared, not
averaged away. Real semantic differences between languages exist and are not defects.

## Morphological analysis is approximate

Suffix stripping is a curated list of case, number and adverbial markers, not a
morphological analyser. Over-stripping occurs (`ತಿಂಗಳಿಂದ` also yields the fragment
`ತಿಂ`) and is harmless only because stripping *adds* candidate forms and never
replaces the surface form. Stem-changing morphophonology (Tamil `மாதம்` → `மாதங்கள்`)
is out of scope and handled by listing both forms in the resource instead.

## Encoder limits

LaBSE has a usable per-language separation margin in all five Indic languages, but
it is anisotropic on very short romanised Latin tokens (pooled margin +0.0840 on the
legacy Hindi/Hinglish short-term pair set). Grounding of isolated romanised words
therefore leans more on the orthographic channel than on the embedding channel.

The model is not fine-tuned. Grounding is zero-shot similarity against terminology
variants.

## Hindi verb inflection is not analysed, so the progressive aspect is missed

Measured gap, not a suspected one. `mere pair jal raha hai` and `मेरे पैर जल रहा है`
("my foot is burning" — the natural way to report a symptom happening now) do **not**
ground a burning symptom. Both return no symptom and the system asks the patient what
they feel instead.

The cause is structural rather than a missing terminology entry. The auxiliary
`रहा`/`रहे`/`raha`/`rahe` is a stopword, and a candidate span may neither contain nor
end with a stopword, so the only span that reaches grounding is the bare verb stem
`जल`/`jal`. Adding that stem as a terminology variant was tried and reverted: it
grounded burning from `mujhe jal peena hai` ("I want to drink water"), because `जल` is
also the Hindi noun for water. Inventing a symptom from a request for water is worse
than missing one.

A correct fix belongs in morphology. `morphological_forms()` exists and handles Telugu,
Kannada, Malayalam and Tamil agglutination, but **it is not wired into the extraction
path at all** — it is currently reached only by tests — and no Hindi suffixes are
configured, because Hindi marks case with separate postpositions. Hindi *verb*
inflection is a different problem from case marking and would need its own suffix set
plus stem-aware candidate generation. That is a larger change than this work
justified, and it is recorded here rather than papered over.

The `jal raha` / `जल रहा` forms remain listed in the terminology and are inert for this
reason. `frag_3` in `messy_cases.yaml` is kept as a declared failing case so the gap
stays visible in the evaluation output.

## Unchanged pre-existing limitations

Everything in the sections above this update still applies: no real patient data,
single annotator, no inter-annotator agreement, research-derived ruleset rather than
the administered MNSI instrument, and no claim of diagnostic validity.

---

# Update: input-method limitations

## Typing has no known limitations

Audited and verified rather than assumed. There is no ASCII filtering, no
Unicode-stripping regex and no character validation anywhere in the stack:
`validate_input` checks only length, the textarea has no `pattern`, the API client
uses `JSON.stringify` with UTF-8, and the columns are `Text`.

Verified byte-exact for all eight input varieties, including correct character
offsets into the original string, by `TestUnicodePreservation` and the acceptance
script.

## Voice: what is not verified

**Per-language dictation support is unverified.** This is the honest headline.

Confirming it requires a browser session, granted microphone permission, and a human
speaking each sentence in each language in each browser. That was not done. The
project therefore:

- offers all six dictation languages
- handles `language-not-supported` at runtime with a message naming the language and
  browser
- states "not verified" rather than filling in a table of ticks

What *is* verified: API presence per browser, that the selected tag reaches the
engine unchanged, that each error class produces distinct advice, that an unsupported
language is reported rather than swallowed, that nothing is fabricated on any failure
path, and that a transcript is analysed identically to typed text.

## Voice: structural limitations of the Web Speech API

These are properties of the API, not of this implementation:

- **No capability enumeration.** No `getSupportedLanguages()`, and an unsupported
  tag does not throw until recognition starts. Advance verification is impossible.
- **No auto-detection.** One language per session. "Auto" uses Hindi and the UI says
  so rather than implying detection.
- **Code-mixed speech is transcribed in one language.** Speaking Tamil with English
  medical terms under `ta-IN` may render the English words in Tamil script or drop
  them. Mixed-script *typing* is fully supported; mixed-language *speech* is limited
  by the engine.
- **Firefox does not implement the API.** Detected and reported; typing is
  unaffected.
- **Chromium dictation is a network service.** It fails offline, which is why
  `network` has its own error class.
- **No confidence score is used.** The API exposes one per alternative, but it is
  inconsistent across engines, so it is not stored or displayed rather than
  presented as meaningful.

## Voice: transcription errors are not silently corrected

Measured, from `ml/reports/input_method_evaluation.json`: of three plausible
orthographic perturbations, **two still ground and one does not**. A dropped
gemination — `सुन्नपन` becoming `सुनपन` — loses `symptom.numbness`, while a nukta
variation and a Hinglish spelling variation survive via the orthographic similarity
channel.

That failure is reported rather than fixed by fuzzy-matching, because blind
correction of a clinical term is inventing content. The design answer is the review
step: the transcript is editable and analysis is a separate deliberate action.

Note also that these perturbations are **constructed**, not sampled from real
recognition output. Measuring real dictation error rates per language would need
recorded speech from native speakers, which this project does not have.

## Voice: privacy posture

No audio reaches this application. The browser performs recognition and returns
text; only the text is stored, exactly as typed text would be. On Chromium the audio
does reach Google's speech service — a property of the browser, disclosed here
because a user of a clinical tool should know.

## Future work

1. **Verify per-language dictation** in Chrome, Safari and Edge with native
   speakers, and replace "not verified" with measurements.
2. **Measure real transcription error rates** per language from recorded speech.
3. **Evaluate a server-side STT engine** for uniform Indic coverage — at the cost of
   an audio upload path and the privacy trade-off that implies.

---

# Update: real clinical dataset limitations

The dataset supplied for this project is real, and its limits are substantial. They
are listed before any of its findings, because the findings only mean anything read
against them.

## The dataset does not contain the project's target

**There is no recorded neuropathy diagnosis.** The cohort records neuropathy
*measurements* — nerve fibre density, conduction velocities, sensory thresholds, NDS,
NSS — but no binary outcome. The only recorded categorical label is glycaemic group
(NGT / IGT / diabetes <10 y / diabetes 10+ y).

A neuropathy label was **not** derived, because deriving one honestly is not
possible here: `NDS` spans 0–23, published cutoffs (≥3, ≥6) belong to the **0–10**
instrument version, and the supplied material does not say which instrument was
used. Applying a 0–10 cutoff to a 0–23 scale would manufacture a label from a
mis-read instrument.

Consequence: the baseline model predicts **glycaemic status, not neuropathy**, and is
not used during a symptom assessment.

## Sample size

82 subjects, 81 with a recorded label, 63 complete cases. Every metric is a repeated
cross-validation estimate reported with dispersion, and the dispersion is wide:
ROC-AUC 0.726 ± 0.118 means fold estimates spanning roughly 0.49–0.93.

This dataset is suitable for **exploratory analysis and baseline evaluation**. It is
not sufficient for a production clinical model, and no claim is made that it is.

## Age is not studiable

The cohort is age-matched at **57–63 years** — six distinct values. Age was excluded
from the features for lack of usable variance, and nothing found here transfers to
other age groups.

## Provenance is undocumented

Institution, country, population, recruitment, inclusion and exclusion criteria,
ethics approval, licence and collection date are all **absent** from the supplied
material.

Therefore: no claim is made that this cohort is Indian, hospital-derived, or
representative of any population. Because the licence is undocumented, the raw data
is not committed or redistributed.

## Almost none of its features are reachable from symptom text

One variable family of seven. IENFD requires a skin biopsy; conduction velocities
require electrophysiology; thermal thresholds require a testing device. A user typing
a symptom description cannot supply any of them.

This is why the cohort model is not wired into the assessment: doing so would mean
inventing its inputs, and the project's rule is that a missing HbA1c must never
become a normal HbA1c.

## The finding that bounds the whole project

In this cohort, **self-reported symptoms are not significantly associated with any
objective measure of nerve damage**:

| Symptom score vs | Spearman ρ | p | n |
|---|---|---|---|
| IENFD | −0.155 | 0.193 | 72 |
| Sural amplitude | −0.134 | 0.261 | 72 |
| Sural conduction velocity | +0.015 | 0.904 | 72 |
| Peroneal conduction velocity | −0.178 | 0.129 | 74 |

**46 of 80 subjects reported no symptoms at all**, with a median IENFD of 2.67 — and
one of them had complete nerve fibre loss while reporting nothing.

A screening tool that reads symptoms — which is exactly what this application is —
therefore has an empirical ceiling. It cannot detect nerve damage a patient does not
feel, and no improvement in language processing changes that. The ceiling is a
property of the clinical problem.

This is the most important limitation in this document, and arguably the project's
most useful result: it is demonstrated from real data rather than assumed.

## Missingness is probably not random

IENFD and nerve conduction values are missing for 9 subjects each. Plausibly those
who declined an invasive or uncomfortable test — which may correlate with the
severity the test would have revealed. Median imputation inside the CV pipeline
cannot correct for that, and the resulting bias direction is unknown.

## The second supplied file is unusable for modelling

`Mastersheet.xlsx` is a 15-patient diabetic-foot-ulcer treatment trial. Different
research question, different outcome, and a sheet that mixes patient rows with pasted
summary statistics — a naive read reports 94 rows, of which 79 are not patients. It is
documented and excluded.

## What was NOT done, deliberately

- No neuropathy label derived from an unjustifiable cutoff.
- No imputation of the dataset itself.
- No outlier trimming — in a neuropathy cohort the extremes are the informative
  subjects.
- No HbA1c in the features: the groups are defined by glucose tolerance, so it
  restates the label.
- No claim that the model predicts neuropathy.
- No patient-level data committed, served, or displayed.
