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

**10. You added sign-in. Doesn't that make the clinical data identifiable?**
No, and that was the design question. `assessments` has no `user_id` column and no
clinical table references an account, so signing in controls who may use the application
without attaching a person to their symptom description. The schema originally had no
identity tables at all on data-minimisation grounds; when sign-in became a requirement,
the property worth keeping was not "no accounts" but "no link between an account and a
clinical row". Two tests enforce it: one scans the assessments table for any column
mentioning a user, another scans `app/auth/` for imports of a clinical model. Sign-in is
also off by default, and no endpoint requires it. `AUTHENTICATION.md`, `DATABASE.md`.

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

---

# Multilingual NLP viva questions

Questions specific to the multilingual upgrade. Answers reference measurements in
`ml/reports/` so a claim can always be traced to a run.

## Architecture

**1. Where exactly does your pipeline stop caring about language, and why there?**
At the canonical concept key. Grounding maps a surface span in any script to a
language-independent key such as `symptom.burning`; from that point the negation
boolean, retrieval, the decision ruleset and the explanation see only keys and
numbers. Placing the boundary there means a language-detection error can change the
*wording* of the output but never a clinical finding —
`test_language_choice_changes_presentation_not_findings` proves it.

**2. Why not translate everything to English first and reuse the Hindi pipeline?**
Every clinical result would then depend on translation quality for five languages,
and translation errors would be indistinguishable from extraction errors. Grounding
each language's own surface forms against its own terminology variants keeps failures
attributable.

**3. How would you add Bengali?** Eight data steps, no clinical-code change: Unicode
block in `SCRIPT_BLOCKS`, `Language` enum entry, `script_languages` and
`language_codes` in `normalization.yaml`, stopwords/morphology/negation/temporal
resources, terminology variants with provenance, a localisation bundle, a frontend
locale file, and a parallel evaluation case. Step eight is non-negotiable: run
`compare_encoders.py` and confirm the per-language separation margin exceeds 0.15,
because that is the step that caught the previous encoder failing four languages.

**4. Your decision engine has no language parameter. How do you prove it?**
Structurally, `grep -rn "language" backend/app/decision/` finds nothing relevant.
Empirically, all eight acceptance inputs yield an identical 2/13 indicator score
with the same fired indicators.

## Model

**5. Why did you change the encoder, and how did you decide?**
Measured per-language separation margin — mean synonym cosine minus mean unrelated
cosine. `paraphrase-multilingual-MiniLM-L12-v2` scored −0.0486 (te), −0.1380 (kn),
−0.1654 (ml), +0.0662 (ta). A negative margin means unrelated terms score *higher*
than synonyms, so no threshold can separate them. LaBSE scores +0.2381 to +0.2705
across all five Indic languages.

**6. That model tokenised Telugu with zero `<unk>` tokens. Why wasn't that enough?**
Tokeniser coverage is not semantic coverage. XLM-R's vocabulary covers the scripts,
but MiniLM's sentence embeddings were distilled on a parallel corpus that included
Hindi, Gujarati and Marathi and excluded the four Dravidian languages. The tokeniser
works; the vector space is unaligned. Checking for `<unk>` would have produced a
false pass — the same class of error as MuRIL, where excellent Hindi tokenisation
coexisted with anisotropic embeddings at ≈0.998 cosine for unrelated words.

**7. Why is LaBSE better here specifically?** It is trained with a translation-ranking
objective over parallel sentences in 109 languages. That objective *is* the
"same concept expressed in different languages" alignment the canonical-concept layer
needs, so cross-lingual alignment is the property being optimised rather than a
side-effect.

**8. LaBSE's pooled separation margin is +0.0840, lower than MiniLM's +0.2701. Why
select it?** Because the pooled figure averages over the legacy Hindi/Hinglish pair
set, which includes very short romanised tokens where LaBSE is anisotropic. A
multilingual system applies one configured threshold across all languages, so the
decision-relevant statistic is the **worst** per-language margin. By that criterion
LaBSE is +0.2381 and MiniLM is −0.1654. The report's criterion field records this.

**9. What did changing the encoder cost?** 471M parameters instead of 118M,
768-dimensional vectors instead of 384, full re-embedding of 527 variants and 36
chunks, and threshold recalibration from 0.62 to 0.84.

## Detection

**10. Your detector reports 1.00 confidence for a single Telugu word but 0.25 for a
single romanised word. Isn't that inconsistent?** No, it reflects different evidence.
Telugu script is written by exactly one supported language, so one word identifies
it almost deterministically. A single Latin word identifies nothing — script is
uninformative and the marker lexicon has one token — so confidence is low and
`is_uncertain` triggers the manual selector. Reporting uncertainty for the Telugu
case would be false modesty.

**11. Why not a neural language-ID model?** Script ratio plus a function-word lexicon
is explainable in the UI ("62% of letters are Telugu"), and for five languages in
disjoint Unicode blocks it is near-deterministic. A neural score would be less
accurate here and unexplainable.

**12. How do you avoid the fake-confidence problem?** Confidence is margin × evidence.
Margin is how far the deciding ratio cleared its threshold; evidence is how much text
the decision rests on. Without the second factor, one marker-matching word gives
ratio 1.0 and therefore confidence 1.0 for `"jalan"`.
`test_confidence_is_never_a_constant` asserts the values actually vary.

**13. What does `mixed` mean in your schema?** A composition status, not a language.
When it is returned, `components` lists the languages present with shares, and the UI
renders "Hindi + English". `primary_language` names the dominant non-English
component, which selects the output bundle.

## Regional-language NLP

**14. What is the biggest structural difference between Hindi and Tamil for your
pipeline?** Agglutination. Hindi marks case with a separate postposition
(`पैरों में`, two tokens) so the base noun is directly matchable. Tamil suffixes it
(`கால்கள்` + `இல்` → `கால்களில்`, one token), so whitespace tokenisation plus exact
matching finds the Hindi form and misses the Tamil one.

**15. How do you handle it, and why is your approach safe?** Two mechanisms. LaBSE
bridges inflected-to-base semantically with a worst-case margin of +0.2360. Suffix
stripping additionally supplies the orthographic channel. It is safe because
`morphological_forms()` returns the surface form **plus** every stem and the caller
scores all of them — an over-eager strip can only add a form that fails to match, it
can never lose a match the surface form would have made.

**16. Why strip iteratively with atomic suffixes instead of matching one long
suffix?** Because agglutination stacks morphemes, and composite entries match false
boundaries. A combined plural+ablative `ಗಳಿಂದ` occurs inside `ತಿಂಗಳಿಂದ` ("for
months"), where the true split is `ತಿಂಗಳು` + `ಇಂದ`; stripping the composite yields
the fragment `ತಿಂ`. Iterating `ಲ್ಲಿ` then `ಗಳ` handles both cases correctly.

**17. Why is virama handling configured per language?** A virama normally signals an
incomplete cluster, so `కాళ్లలో` → `కాళ్` must be rejected in favour of `కాళ్ల`. But
Tamil writes consonant-final words with the pulli, and `கால்` is a complete word.
Applying the rejection globally breaks Tamil, so `allow_virama_final: [ta]` is data.

**18. Why does negation scope run backwards in all six Indic languages?** They are
SOV and the negative particle is clause-final: `நாకు తిమ్మిరి లేదు` is "to-me
numbness is-not". A forward-only NegEx window scopes over the next clause and misses
the symptom, turning a denied symptom into a reported one. Scope direction is
configured per cue, not assumed.

## Terminology and integrity

**19. You support four Dravidian languages but only 5 of 54 concepts have validated
terms. Isn't that a failure?** It is the honest state, deliberately chosen and
reported by `/api/languages`. Validated Dravidian clinical terminology exists in the
literature — a Malayalam S-LANSS validation, DN4 translations — but the item wording
is not freely reproducible. The choice was citing 5 concepts or inventing 49.
Concepts without a validated term fall back to an English label flagged
`is_fallback: true`.

**20. How is that guarantee enforced rather than just documented?** The loader
rejects any variant claiming `supervisor_validated` or `published_instrument`
without a `verification_source`, and `test_regional_variants_cite_a_source` asserts
it over the loaded index.

**21. Why is the same form attached to both `body_location.leg` and
`body_location.foot`?** None of the four languages lexically splits leg from foot the
way English does; the validated sentences gloss `కాళ్లలో` as "my feet". Attaching to
both — canonical on leg, colloquial at 0.85 on foot — makes the ambiguity explicit
rather than forcing a choice the language does not make.

**22. Why is `same_script` compared per script rather than as a boolean?** With six
scripts, a Tamil span and a Telugu variant are both non-Devanagari, so a boolean test
calls them same-script and lets `எரிச்சல்` match `మంట` on cosine alone with
cross-script matching nominally disabled.

## Localisation

**23. Why don't your locale bundles contain symptom names?** They would be a second
copy of the medical vocabulary, free to drift from the one the extractor matches
against, and stripped of provenance. Labels are derived from the canonical
terminology variant for the target language at render time.

**24. How do you avoid machine-translating clinical output?** Localisation reads only
structured data — concept keys, numbers, the decision category key — and renders it
through the locale bundle. It never takes rendered text in one language and produces
rendered text in another. The detailed clinical recommendation is not translated at
all: it is passed through with its language declared.

**25. Why does an unreviewed bundle ship an English disclaimer alongside?** The
disclaimer is safety-critical. If the translation is imperfect, the reader still has
the wording that was reviewed. The loader refuses to load a non-reviewed bundle
without it — a test caught the Hindi bundle missing it, because the original check
keyed off one specific status value instead of deriving from `is_reviewed`.

## Evaluation

**26. What does your cross-language evaluation actually measure?** Jaccard overlap of
canonical concept sets between languages for equivalent input: 1.0000 against
expected concepts, 0.9479 mean pairwise, 14/14 negation agreement.

**27. Why not compare confidence scores across languages?** Terminology coverage and
variant weights differ per language, so equal confidences would indicate a bug.
Tamil scores 0.90 because the attested `எரிச்சலும்` is a colloquial variant at weight
0.9; Telugu `మంట` is canonical at 1.0.

**28. Pairwise agreement is 0.857 on one negation case. What is wrong?** Nothing. The
validated Malayalam expression for burning is `കത്തുന്ന പോലെ വേദന`, literally "pain
as if burning", so it genuinely asserts pain as well while the English does not.
Extracting `symptom.pain` from Malayalam is correct. The dataset declares it with
`per_language_also_expect` rather than forcing agreement, because forcing it would
hide a real property of the language.

**29. Your per-language F1 table has dashes for four languages. Why not run the
evaluation?** There is no clinician-annotated corpus for them. A number computed on
a handful of constructed sentences would be read as clinical accuracy. The dashboard
shows "Not evaluated yet." rather than a fabricated row.

**30. You selected the threshold on train+dev, not dev. Why?** Dev alone is 13
examples and strict F1 was flat across the entire 0.50–0.90 range there — no signal.
Pooling train+dev gives 60 examples and a genuine curve peaking at 0.84. Nothing is
trained at this stage, so pooling is legitimate, and test stays held out.

**31. LaBSE scores 0.8986 on the test split against your committed baseline of
0.9444. Is that a regression?** Not a meaningful one. That is 3 entities out of 37 on
15 examples, and the same split ranks thresholds in the opposite order to the
60-example selection set. On all 73 labelled examples LaBSE is better on Hindi and
Hinglish — strict F1 0.9213 vs 0.8929, false negatives 15–17 vs 21–25. The pooled
comparison is the one to read.

---

# Voice and Unicode input viva questions

**32. Was typed Indian-language input actually broken?**
No. I audited the whole path — textarea, React state, JSON body, backend
validation, database, NLP preprocessing — and found no ASCII filtering, no
Unicode-stripping regex and no character validation. `validate_input` checks only
length. I verified it empirically with a byte-exact round-trip in all eight input
varieties, including that entity offsets still index the original string. Reporting
a fix for a bug that does not exist would have been worse than reporting the finding.

**33. So what was actually broken?**
Voice. `recognition.lang` was set from the *interface locale*, so dictation language
was a side-effect of which language the buttons were in — a user reading the English
UI could not dictate Telugu, and there was no control to change it. Three smaller
faults came with it: `interimResults=false` gave no feedback while speaking,
`continuous=false` ended the session at the first pause, and only `not-allowed` was
distinguished among six error classes.

**34. How do you know voice and typing use the same pipeline?**
`test_typed_and_dictated_text_produce_identical_clinical_output` submits identical
text with `input_method=text` and `input_method=voice` and requires the concepts,
negation set, evidence count, indicator score, category and detected language to
match exactly. `ml/scripts/evaluate_input_methods.py` does the same across all six
languages. `input_method` is provenance read only by the dashboard.

**35. Why can't you tell in advance whether a browser supports Telugu dictation?**
The Web Speech API exposes no capability list — there is no
`getSupportedLanguages()` — and assigning an unsupported tag to `recognition.lang`
does not throw. The only reliable signal is the `language-not-supported` error raised
after `start()`. So the UI offers all six, handles that error by name, and the
Language Support page says support is unverified rather than showing invented ticks.

**36. Your docs say voice is "not verified". Isn't that a weak result?**
It is an accurate one. Verifying per-language dictation needs a browser session,
microphone permission and a human speaking each sentence in each browser. I could
not do that from a shell, so I did not claim it. What I did verify is listed
explicitly: API presence per browser, that the selected tag reaches the engine, that
each error class gives distinct advice, that unsupported languages are reported, that
nothing is fabricated, and that transcripts are analysed identically to typed text.

**37. What does "Auto" do for voice?**
It uses Hindi, and the UI says so. The API transcribes one language per session and
has no detection mode, so an "Auto" that claimed to detect would be lying. The
clinical language detection is genuinely automatic — it runs on the transcript
server-side — so speaking English under Auto still yields a correctly detected
English assessment if the engine transcribes it.

**38. Why is `speech_language` separate from `detected_language`?**
They answer different questions. `speech_language` is what the engine was *asked* to
transcribe; `detected_language` is what was *found in the text*. Conflating them
would let a mis-set selector mislabel an assessment.
`test_speech_language_is_not_the_detected_language` sets a Telugu dictation tag on
English text and asserts detection still reports English.

**39. What happens if speech recognition fails?**
An error specific to the cause, and nothing else. Six classes map to six messages,
because "speak louder" and "your browser cannot do this" are different advice.
Critically there is **no example-text fallback on any path** — asserted by a test and
by an audit check that greps for literal strings entering the transcript path. A
plausible-looking invented symptom description would be worse than an honest failure.

**40. Why doesn't voice submit automatically?**
Because dictation mishears, and silently analysing a misheard symptom is the failure
mode to avoid. The transcript lands in the same editable textarea as typed text with
a prompt to check it, and analysis is a separate deliberate click.

**41. Do you correct transcription errors?**
No, not blindly — rewriting a clinical term is inventing content. The orthographic
similarity channel already tolerates some variation: measured on three plausible
perturbations, two still ground and one does not. A dropped gemination
(`सुन्नपन` → `सुनपन`) loses `symptom.numbness`. I report that rather than adding
fuzzy matching to hide it, because the review step is the correct answer.

**42. Is patient audio stored?**
No audio reaches this application at all. The browser performs recognition and
returns text; only the text is stored, exactly as typed text would be. On Chromium
the audio does reach Google's speech service — a property of the browser, disclosed
in the docs because a user of a clinical tool should know.

**43. Why the Web Speech API rather than a cloud STT service?**
No audio upload from this application, no API key, no per-request cost, no extra
dependency. The trade-off is uneven browser coverage and no capability enumeration,
which is recorded as a limitation with a server-side engine listed as future work
rather than pretended away.

**44. How would you prove the language selector is not a character whitelist?**
`TestUnicodePreservation::test_validation_rejects_only_on_length` submits a
one-character Kannada string and a one-character Latin string and asserts they fail
with the *identical* error code. Rejection is length-based and never
script-dependent, which is exactly what a whitelist regression would break.
