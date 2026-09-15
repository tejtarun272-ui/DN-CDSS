# Viva preparation

Questions an examiner is likely to ask, with answers grounded in what this system
actually does. Where a question exposes a real weakness, the answer says so — a
defended weakness reads far better than a dodged one.

---

## A. Scope, safety and framing

**1. What does your system do, in one sentence?**
It reads free-text diabetic neuropathy symptom descriptions in Hindi, Hinglish or
English, extracts clinical concepts using a multilingual transformer, retrieves cited
medical evidence, and reports a transparent indicator count against a published
screening questionnaire with a recommended next step.

**2. Does it diagnose?**
No. It reports how many screening indicators the text supported, out of the
questionnaire's maximum, alongside how many items the text did not address. The output
vocabulary is *indicator*, *evidence*, *recommended evaluation*. The ruleset carries a
`prohibited_output_phrases` list and a test asserts none of them appear in a response.

**3. Why is the score shown as "3 / 13 with 10 items not addressed"?**
Because a bare "3" invites reading it as a severity. A validated questionnaire yields an
answer for every item; free text leaves most unaddressed, and **silence is not a
negative answer**. Showing the denominator and the unaddressed count is the only honest
framing.

**4. Could this harm someone?**
The realistic risk is false reassurance. Three mitigations: a zero score explicitly
states it is not evidence of absence; red flags override the score entirely; and every
output carries the disclaimer plus five standing limitations. The remaining risk is that
a user ignores all of it, which is why the tool is framed as decision support for a
clinician rather than a self-assessment.

**5. Why not just use ChatGPT?**
Three reasons. Traceability — every knowledge item here has a citation the loader
enforces, and a general LLM will fabricate references. Determinism — the clinical
conclusion must be reproducible, and an LLM's is not. Auditability — a supervisor can
read `decision_rules.yaml` and check the mapping against the published instrument.

---

## B. Architecture

**6. What is your single most important design decision?**
Clinical knowledge is data, not code. Grep `decision/engine.py` for "burning": nothing.
The engine is a generic evaluator; the methodology lives in versioned YAML loaded into
PostgreSQL. Methodology changes are data changes, and old assessments keep a foreign key
to the ruleset they actually used.

**7. Why is the decision engine a pure function?**
So the clinical logic is exhaustively testable with no database, model or HTTP —
`test_decision_engine.py` has 30+ assertions — and so a language model can never be free
to invent the outcome.

**8. Why does POST re-read from the database instead of returning the in-memory result?**
Two reasons: the response proves persistence worked, and there is exactly one mapping
function so `POST` and `GET` cannot drift apart. A test asserts byte equality.

**9. Where does the frontend make a clinical decision?**
Nowhere. It renders what the API returns. Even the disclaimer and input limits come from
`/api/meta`, so the backend stays the single source of truth.

**10. Why no `users` table when the brief lists one?**
There is no authentication and the system deliberately collects no identifiers. An
unused table would be dead schema and would invite storing personal data the research
design does not need. Data minimisation is the stronger position. Documented in
`DATABASE.md`.

---

## C. The transformer

**11. Which model, and why that one?**
`paraphrase-multilingual-MiniLM-L12-v2` for zero-shot grounding and retrieval;
`google/muril-base-cased` as the base for supervised fine-tuning. The choice was made
by experiment, not preference — `ml/scripts/compare_encoders.py` reproduces it.

**12. Why not MuRIL for everything? It is Indic-specific and larger.**
Because its raw embeddings are unusable for similarity. Measured separation margin
between synonym and unrelated pairs: MuRIL **+0.0003**, MiniLM **+0.270**. MuRIL places
*everything* at ~0.994 cosine — `जलन` (burning) versus `सिरदर्द` (headache) scores
0.998. No threshold can separate 0.9942 from 0.9939.

**13. Why does that happen?**
Anisotropy, also called representation degeneration. Masked-language-model training
produces embeddings occupying a narrow cone, so cosine similarity carries almost no
discriminative information. Contrastive training — which the sentence encoder has and
MuRIL does not — spreads the space out.

**14. Then why keep MuRIL at all?**
Its tokenizer is measurably better for this data: it keeps `जलन`, `पैरों`, `raat`,
`pair`, `bahut` as whole words where MiniLM fragments them (`▁ra` + `at`). It is
pretrained on Devanagari *and romanised* Indic text. For supervised token classification
the model learns its own decision boundary, so anisotropy is irrelevant and the
tokenizer advantage dominates.

**15. How would you make MuRIL usable for similarity?**
Whitening or all-but-the-top post-processing to reduce anisotropy, or fine-tune with a
contrastive objective on paired clinical terms. Both are future work.

**16. Is this "really" a transformer project, or a lookup table?**
A 12-layer, 118M-parameter transformer runs a forward pass on every request, over
candidate spans generated from the user's own text. The subword tokens it produced are
stored and displayed per assessment. Retrieval is dense over transformer embeddings.
Extraction generalises to unseen spellings — which is exactly what a lookup table
cannot do.

**17. How do you manage model lifecycle?**
`ModelRegistry` keys instances by `(checkpoint, revision, max_length, pooling)` behind a
re-checked lock, so concurrent first requests cannot load two copies. Roles sharing a
checkpoint share one instance. Loading is lazy, so MuRIL's ~1 GB is never downloaded
unless the supervised backend is enabled. All inference is under
`torch.inference_mode()`.

---

## D. Hindi and Hinglish

**18. What is the hardest language-specific problem you solved?**
Negation. Hindi is SOV and the negation particle sits before the verb, therefore *after*
the object it negates: `जलन नहीं है`. Classic NegEx scans forward from the cue, so it
finds nothing here and records burning as **present** — inverting a clinical finding.

**19. How did you fix it?**
Each cue in `negation.yaml` declares its scope direction (`preceding` for Hindi/Hinglish,
`following` for English), and one generic engine handles both word orders. A test asserts
the resource contains cues in both directions, because if it ever contained only
`following`, Hindi negation would be silently undetectable.

**20. Why is `और` not a scope terminator when `लेकिन` is?**
Because coordination inside a single negated noun phrase is normal in Hindi:
`जलन और सुन्नपन नहीं है` denies *both*. Treating `और` as a boundary would leave the
second finding wrongly positive. `लेकिन` genuinely introduces a contrastive clause.
Guarded by `test_coordination_keeps_both_findings_in_scope`.

**21. What is the nukta problem?**
The nukta (U+093C) is a combining dot distinguishing loan consonants (`ज` → `ज़`). Hindi
writers omit it freely, so `ज़्यादा` and `ज्यादा` are the same word. Unicode places these
sequences on the **composition exclusion list**, so they are always two codepoints — my
single-character normalisation map silently skipped all eight entries. Fixed with an
explicit `drop_nukta_after` list.

**22. Why are `ड़` and `ढ़` excluded from that folding?**
They are distinct Hindi phonemes (retroflex flaps), not optional diacritics. `बड़ा`
(big) is not `बडा`. Folding them would merge different words. A test guards this.

**23. How do you handle Hinglish spelling variation?**
A phonetic folder — ordered regex rules for vowel length (`aa`→`a`), aspiration
(`ph`→`f`), and common substitutions (`z`→`j`) — applied to Latin text only, used
*solely* to compute the orthographic similarity channel. It is lossy and never
displayed or fed to the model.

**24. A bug you found in that folder?**
Its final rule strips non-ASCII. Applied to Devanagari it erased the entire string, so
the orthographic channel silently returned 0.0 for **all** Hindi input and exact matches
scored 0.75 instead of 1.00. Fixed by making the folder script-aware.

**25. Why does Hinglish outperform Hindi (F1 0.930 vs 0.838)?**
Counter-intuitive and worth reporting. Most plausible explanation: romanised text
benefits from both channels because the folder normalises spelling variation, whereas
Devanagari relies on the embedding channel alone and faces richer morphological
inflection (`पैर`/`पैरों`/`पाँव`/`तलवे`) that the lexicon must enumerate. It points
directly at morphological normalisation as the next step.

---

## E. Extraction

**26. Explain your grounding score.**
`score = (0.75·cosine + 0.25·trigram_dice) × variant_weight × length_factor × alignment`,
then a cross-script policy, a threshold, and winner-take-all per span. The embedding term
generalises to unseen paraphrases; the orthographic term absorbs Hinglish spelling
variation. Each covers the other's failure mode.

**27. Why does `length_factor` exist?**
Because `"pair"` scored 0.783 against `barefoot_walking` via the variant `"nange pair"`.
Sentence embeddings of short phrases are dominated by any shared token. Scaling by the
content-token length ratio removed that whole class of false positive.

**28. And `alignment`?**
Because `"pair chalta"` ("I walk") scored 0.97 cosine against `"pair kat gaya"` ("the
foot was cut off"), inventing an amputation. The length factor did not help because
`gaya` is a stopword, so both sides had two content tokens. Token-level alignment sees
`chalta` has no counterpart for `kat` and collapses the score.

**29. Why is cross-script matching disabled?**
Because it was the source of *every* remaining false positive, and it is not
thresholdable. Measured: unrelated `walk`/`चलने से` = 0.93, `रहती`/`raat mein` = 0.84,
while the genuine synonym `numbness`/`सुन्नपन` = 0.82. The false pairs score *higher*
than the true one.

**30. What does disabling it cost?**
A concept lacking a variant in the user's script is missed. Acceptable because the
terminology carries Devanagari, romanised and English variants for every concept — and
the change improved **all three** splits (test 0.919→0.944, dev 0.892→0.906, train
0.805→0.841), which is evidence it generalises rather than overfits.

**31. How do you know these are fixes and not overfitting?**
Each was verified on dev and train, not only on the split being inspected. The
cross-script change improved all three. I also state clearly that thresholds were tuned
while inspecting test, so test figures are optimistic — visible in the test > dev > train
ordering.

**32. A mistake you made while implementing these fixes?**
The first version of token alignment compared *folded* variant tokens against
*unfolded* span tokens. `raat` versus the folded `rat` misaligned and recall dropped from
0.926 to 0.778. Both sides must be tokenised from the same representation.

---

## F. Retrieval

**33. Why multi-query instead of embedding the whole description?**
A description mentioning burning, numbness and a duration averages into a vector that
matches nothing well. One query per detected concept plus one for the full input keeps
each query focused.

**34. Why Reciprocal Rank Fusion?**
It needs only ranks, not calibrated scores — and cosine values from queries of different
lengths are not comparable. `k = 60` from Cormack, Clarke & Buettcher (SIGIR 2009).

**35. Why NumPy instead of FAISS?**
36 chunks. One matrix product is faster than building an approximate index and returns
*exact* neighbours. FAISS is implemented behind a config flag for benchmarking.

**36. Your retrieval precision@6 is 0.411. Is that bad?**
It is partly an artefact of the labelling: with k = 6 and typically 2–4
declared-relevant documents, several slots are necessarily filled by
related-but-not-declared passages. MRR 0.844 with a 100% hit rate is the meaningful
reading. And relevance here is distant supervision from document-declared concepts, not
human judgement — stated in the report.

**37. Does retrieved evidence affect the score?**
No, deliberately. The score comes only from extracted concepts, which keeps it
interpretable as instrument items. Evidence is contextual.

---

## G. Decision support

**38. Where do your thresholds come from?**
Published MNSI cut-points: ≥ 7 originally (Feldman 1994), ≥ 4 reported as improving
performance in DCCT/EDIC (Herman 2012). They are used only to *order* evidence strength,
never to assert a screening threshold was met — because free text is not an administered
questionnaire.

**39. Which MNSI items are unscored, and did you reproduce that?**
Items 4 (muscle cramps) and 10 (generalised weakness) award zero points for either
answer. Yes — they fire, display, and add nothing. That is only possible because scoring
lives in data; a hardcoded `if` would have quietly given them a point.

**40. What are reverse-scored items?**
Items 7 and 13: the point is awarded for the *inability* to tell hot from cold, and the
*inability* to sense the feet. My terminology encodes the inability directly as a
concept, so presence of the concept fires the item.

**41. Why not train a classifier to predict the band?**
Three reasons: no labelled clinical data to train on; a learned classifier is not
auditable against the published instrument; and the brief requires the decision to be
deterministic and testable. A classifier is a reasonable extension *once* real labels
exist.

**42. How do you know the engine is correct?**
`evaluate_decision.py --mode gold` runs it on gold entities and gets indicator F1 1.000
and band accuracy 1.000 on test and dev, plus a determinism check that runs it twice and
requires identical output. The expectations were written from the instrument
specification independently of engine output, so it is not circular.

**43. What happens on a ruleset typo?**
It raises. An unknown predicate raises `ConfigurationError` rather than evaluating false
— a typo must not silently change clinical behaviour. A ruleset with no unconditional
fallback also raises. Both are tested.

**44. Give an example where evaluation changed your methodology.**
`nange pair chalta hoon` ("I walk barefoot") fired `legs_hurt_when_walking`, because
`aggravating_factor.walking` was in that item's concept set. An aggravating factor is a
qualifier, not a finding. I added `requires_any_symptom: true` to that item and to
`feet_sensitive_to_touch` — a data change, no code change.

---

## H. Evaluation and rigour

**45. Why is your test score higher than your train score?**
Because I tuned thresholds while inspecting test-split output. That is a methodological
error and I disclose it: dev is the more honest indicator. The test > dev > train ordering
is precisely the signature of test-set inspection.

**46. Biggest threat to validity?**
That the data is author-constructed and single-annotated, and that I wrote the
terminology as well as the annotations. Extraction recall is therefore measured partly
against concepts the system was built to find.

**47. Why not use a public dataset?**
None exists: there is no public corpus of Hindi/Hinglish diabetic-neuropathy symptom
narratives with clinical entity annotation. Building one from real patients needs ethics
approval and clinical collaboration, outside this project's scope.

**48. How do you avoid pretending synthetic data is real?**
The dataset file opens with a provenance block stating it is author-constructed and not
clinical data; `_common.py` propagates that note into every report; and each report
embeds `dataset_note`.

**49. What is missing from your evaluation?**
Clinical sensitivity/specificity, agreement with clinicians, inter-annotator agreement,
confidence calibration, a baseline comparison, a systematic ablation of the four scoring
factors, and the supervised-backend comparison — which is implemented and runnable but
unrun. All listed in `LIMITATIONS.md`.

**50. How are splits assigned?**
By `sha256(example_id)` mapped onto the ratio intervals. Deterministic, stable as the
dataset grows, reproducible with no stored seed, independent of file order.

---

## I. Engineering

**51. How is the "no hardcoding" rule actually enforced?**
Configuration is one validated `Settings` class read from the environment. Clinical
content is YAML → PostgreSQL. The engine has no clinical literals. The frontend takes
its API URL from `VITE_API_BASE_URL` and its identity from `/api/meta`. A test asserts
no credential appears in any response body.

**52. Isn't putting knowledge in YAML just hardcoding in another file?**
No, and the distinction matters. Hardcoding means logic and content are entangled in
code, so changing content requires changing code. Here content is versioned, validated
on load, source-attributed, queryable, exposed through an API for audit, and swappable
without touching a line of Python. The engine is genuinely generic.

**53. What breaks if PostgreSQL goes down mid-request?**
`session_scope` translates `OperationalError` into `DatabaseUnavailableError` → HTTP 503
with the remediation command. `/api/health` reports `degraded` with the component named.
No stack trace reaches the client.

**54. How do you handle the model failing to load?**
`ModelUnavailableError` → HTTP 503 with a hint pointing at
`scripts/download_models.py`. The frontend maps the code to that message. Not a 500.

**55. Why does the test suite use SQLite when production is PostgreSQL?**
So it passes with no database server, and so it continuously proves the ORM layer stays
dialect-neutral. The schema is created by **Alembic**, not `create_all`, so migrations
are exercised on every run — which is how I caught `func.now()` being un-executable on
SQLite.

**56. How do you protect patient text?**
It is stored because it is the research datum, but no identifiers are collected.
Server-side logging of it is off by default: `safe_text_meta` logs length, word count
and a non-reversible hash instead. Assessments are deletable via the API.

**57. What is the request-id mechanism for?**
A `contextvars.ContextVar` set by middleware, so a log line emitted deep inside the
pipeline carries it automatically, and returned as `X-Request-ID` for correlation.

---

## J. Reproducibility

**58. How would I reproduce one of your results in six months?**
Every assessment stores `model_version_id` (checkpoint, revision, parameters, device),
`ruleset_id`, `corpus_version`, `terminology_version` and `config_fingerprint` — a hash
of the scientifically relevant settings. Same fingerprint plus same input gives the same
output; a test asserts it.

**59. Why does the fingerprint exclude hosts and ports?**
Because they cannot change a result. Including them would make the same science look
different on two machines. It hashes model names, revisions, thresholds, weights,
chunking and retrieval parameters only.

**60. Are your dependencies pinned?**
Exactly, in `requirements.txt`, with the reason stated in the file: an unpinned range
silently changes model or tokeniser behaviour between runs.

---

## K. Live demonstration

**61. Show me it working on text it has never seen.**
Ask the examiner to type something. Then show: highlighted mentions (offsets prove it
read *their* text), the eight-stage explanation, the real subword tokens, a mention's
`score_components` broken into cosine / Dice / length factor / alignment, the cited
evidence, and `n / 13` with the unaddressed count.

**62. Prove there is no hardcoded answer.**
Grep for a symptom name in the engine — nothing. Point at the score components, which
differ per input. Type a novel spelling and watch it still ground. Type `सिर में दर्द है`
and show it correctly yields **zero** indicators.

**63. Show a failure.**
`nange pair chalta hoon, chot lagi pata nahi chala`. Explain what fires, what does not,
and why — then show the ruleset guard added in response. Owning a known failure is
stronger than claiming none.

---

## L. Questions to be ready for but hope for

**64. What would you do differently?**
Build the evaluation harness *before* tuning anything, and hold the test split back
properly. Every threshold decision here would then have been made on dev.

**65. What is the most interesting thing you learned?**
That a bigger, more domain-specific model can be worse for a task than a smaller general
one, for a reason (anisotropy) that has nothing to do with domain knowledge. It changed
how I evaluate model choices: measure the property you actually need, not the property
in the model's description.

**66. What is genuinely novel?**
Four things: the direction-aware negation adaptation for Hindi SOV word order; the
measured demonstration that raw MuRIL embeddings are unusable for zero-shot clinical
similarity while its tokenizer is superior; the finding that cross-script span matching
is not thresholdable with these encoders; and a fully data-driven separation of clinical
methodology from application code, with traceability enforced at ingestion.

**67. Where would you take this next?**
In order: real annotated clinical data with ethics approval; train and evaluate the
supervised backend for the zero-shot-versus-supervised comparison; Devanagari
morphological normalisation to close the Hindi/Hinglish gap; multi-turn clarification to
address the unaddressed-items problem at its root.

**68. If a clinician asked to use this tomorrow, what would you say?**
Not yet, and here is exactly why: no clinical validation, unknown sensitivity and
specificity, it cannot perform the examination the instrument depends on, and it has no
authentication. What it *is* ready for is as a research instrument for studying how
patients describe these symptoms in Hindi, and as a foundation for a properly validated
study.
