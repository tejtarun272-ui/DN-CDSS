# Research evaluation

The evaluation apparatus: what can be measured, which script measures it, how to
run it, and how a measurement travels from a script to the screen.

## Scope, and why this document contains no results

Every figure this project has measured already lives in exactly one place:

| You want | Read |
|---|---|
| The actual numbers, and the caveats that qualify them | `EVALUATION.md` |
| The six-language results and their methodology notes | `MULTILINGUAL_EVALUATION.md` |
| Research questions, study design, threats to validity | `RESEARCH_METHODOLOGY.md` |
| What the system cannot do | `LIMITATIONS.md` |
| Dataset composition and provenance | `DATASET.md`, `DATASET_PROFILE.md` |

Repeating a metric here would create a second copy that drifts from the first, and
in a dissertation a stale duplicate is worse than a missing document — an examiner
reading the wrong copy is reading a false claim. So this document covers the
apparatus and defers every number by link.

---

## 1. The rule that shapes all of this

**No measured number is ever written into application code, a template, or a
document as a literal.** Every metric is computed by a script, written to
`ml/reports/*.json`, served by `GET /api/evaluation`, and rendered by the research
dashboard. A report that has not been generated reports itself as
`"Not evaluated yet."` together with the command that would generate it.

The API never returns an unmeasured metric, and the UI never invents one. This is
enforced, not merely intended: `scripts/audit_hardcoding.sh` runs 21 checks in 14
groups, several of which fail the build if a metric, a cohort size or a percentage
appears as a literal in frontend or backend source.

```bash
bash scripts/audit_hardcoding.sh
```

The practical consequence for a demo: an empty `ml/reports/` directory produces a
dashboard that says nothing has been evaluated. That is the correct behaviour.

---

## 2. What each script measures

Thirteen scripts. Each writes one JSON report, except where noted.

### The dataset

| Script | Report | Measures |
|---|---|---|
| `build_dataset.py` | *(splits only)* | Validates the annotation and materialises train/dev/test. `--validate-concepts` also checks every annotated `concept_key` exists in the terminology |
| `profile_clinical_dataset.py` | *(feeds `DATASET_PROFILE.md`)* | Reads the supplied clinical spreadsheets without modifying them. Phase-one reconnaissance: find out what is there before writing integration code |
| `prepare_clinical_dataset.py` | `dataset_preparation.json` | Turns the raw spreadsheet into a validated analysis table plus a cleaning report. Source files are never written |

Splits are assigned by a **hash of the example id**, not by shuffling. The same
example always lands in the same split regardless of file order or how many
examples are added later — a property random assignment does not have, and the
reason the splits are stable across the project's history.

### The NLP path

| Script | Report | Measures |
|---|---|---|
| `evaluate_ner.py` | `ner_evaluation.json` | Entity extraction against the gold annotation: strict and relaxed span match, concept-set agreement, negation, broken down by entity type and by language |
| `calibrate_threshold.py` | `threshold_calibration.json` | Sweeps the grounding similarity threshold and reports the F1-optimal value. Selection pools train+dev; test is held out |
| `compare_encoders.py` | `encoder_comparison.json` | The encoder-selection experiment: per-language separation margin between synonym pairs and unrelated pairs, plus tokeniser fertility |
| `evaluate_retrieval.py` | `retrieval_evaluation.json` | Whether the right knowledge document is retrieved for a detected concept |
| `evaluate_decision.py` | `decision_evaluation.json` | The decision engine, `--mode both` comparing evaluation on gold entities against evaluation on predicted entities |
| `evaluate_robustness.py` | `robustness_evaluation.json` | Slices by language, script and input perturbation |
| `evaluate_cross_language.py` | `cross_language_evaluation.json` | The central multilingual claim: equivalent meaning in any supported language should reach the same canonical concepts |
| `evaluate_messy_input.py` | `messy_input_evaluation.json` | Whether clinical meaning survives typos, missing spaces and repeated characters |
| `evaluate_input_methods.py` | `input_method_evaluation.json` | Whether dictated text behaves like typed text — the claim that voice is an input method, not a second analysis path |

The `--mode both` option on the decision evaluation is the most useful diagnostic in
the set. Evaluating the engine on **gold** entities measures the ruleset; evaluating
it on **predicted** entities measures the ruleset plus every upstream extraction
error. The gap between the two is the extraction cost, isolated.

### The models

| Script | Report | Note |
|---|---|---|
| `train_ner.py` | `ner_training.json` | Fine-tunes the supervised BIO tagger. **Not present in `ml/reports/`, so this has not been run** — consistent with `/model/info` reporting the supervised backend as untrained |
| `train_clinical_baselines.py` | `clinical_baselines.json`, `cohort_reference.json` | Baseline classifiers on the real clinical cohort. `cohort_reference.json` is the aggregate the API serves; subject-level rows are never written to a report |

---

## 3. Running everything

```bash
# Dataset first: everything downstream reads the splits.
python ml/scripts/build_dataset.py --validate-concepts

# Core evaluation. Repeat per split to see the train > dev > test profile.
python ml/scripts/evaluate_ner.py        --split test
python ml/scripts/evaluate_decision.py   --split test --mode both
python ml/scripts/evaluate_retrieval.py  --split test
python ml/scripts/evaluate_robustness.py --split all

# Multilingual and input-robustness claims.
python ml/scripts/evaluate_cross_language.py
python ml/scripts/evaluate_messy_input.py
python ml/scripts/evaluate_input_methods.py

# Model selection and calibration. Re-run after changing an encoder.
python ml/scripts/compare_encoders.py
python ml/scripts/calibrate_threshold.py
```

These need the database populated (`scripts/init_knowledge.py`) and the encoder
available, because they exercise the real pipeline rather than a mock. That is
deliberate: an evaluation of a stubbed pipeline measures the stub.

There is also an end-to-end acceptance check against a **running** API, which
exercises the full requested path in all supported languages:

```bash
python scripts/acceptance_multilingual.py
```

---

## 4. The report envelope

`ml/scripts/_common.py::write_report` gives every report the same four-part
envelope, so the API can surface any of them without special-casing:

```json
{
  "report": "ner_evaluation",
  "generated_at": "…UTC ISO-8601…",
  "environment": { "python": "…", "torch": "…", "transformers": "…", "platform": "…" },
  "configuration": { "…settings.public_config()…", "resource_fingerprint": "…" },
  "metrics": { "…script-specific…" }
}
```

Scripts append their own keys — `evaluate_ner.py` adds `split`, `example_count`,
`backend_override`, `per_example` and `dataset_note`.

`configuration` is the same `public_config()` that `/api/model/info` returns, and it
embeds the `resource_fingerprint`. **That is the link that makes a number
attributable.** A metric can always be tied back to the exact settings, model
revisions and thresholds that produced it, and if the fingerprint in a report does
not match the fingerprint the API currently reports, the number is stale. Check that
before quoting anything.

`per_example` is worth reading rather than skipping to the aggregate. An F1 hides
which examples failed; the per-example block names them.

---

## 5. How a number reaches the screen

```
ml/scripts/evaluate_*.py
    -> ml/reports/<name>.json          (the only place metrics exist)
    -> model_service.list_evaluation_reports()   reads the directory
    -> GET /api/evaluation
    -> DashboardPage / ModelPage       renders, or renders the "not evaluated" state
```

No step in that chain contains a literal. Deleting `ml/reports/` and reloading the
dashboard is the fastest way to confirm it.

---

## 6. What is deliberately not evaluated

Stated plainly because the absence of these is the honest boundary of every claim
the project can make.

- **No clinical validation.** No clinician-assigned labels, no nerve conduction
  study comparison, no sensitivity or specificity against a reference standard.
  Nothing measured here supports a claim about real-world screening performance.
- **No real patient free text.** The annotated dataset is author-constructed for
  this project. It is not consultation transcripts and not drawn from any patient
  record.
- **No inter-annotator agreement.** Single annotator, so annotation reliability is
  unknown.
- **No user study.** Nothing measures whether a patient understands the output, or
  whether a clinician finds it useful.
- **Thresholds were tuned while the test split was visible.** This is disclosed in
  `EVALUATION.md` rather than hidden, and it is why test scores there exceed dev
  scores — the signature of test-set inspection.

None of these gaps are hard to state. Stating them is what separates a research
prototype from a product claim.

---

## 7. Adding an evaluation

1. Write `ml/scripts/evaluate_<thing>.py`, importing `ml/scripts/_common.py` for
   path resolution, dataset loading and `write_report`. Do not hand-roll the
   envelope; the API depends on its shape.
2. Call `write_report("<thing>_evaluation", metrics, extra)`.
3. Confirm `GET /api/evaluation` lists it and that the dashboard renders both the
   populated and the missing state. The missing state is the one that gets skipped
   and the one users hit first.
4. Add the finding to `EVALUATION.md`, with its caveats. Not here.
5. Re-run `bash scripts/audit_hardcoding.sh` to confirm no literal slipped into the
   frontend while you were wiring it up.

---

## 8. Where to read next

- `EVALUATION.md` — the results, and how to read them
- `MULTILINGUAL_EVALUATION.md` — the six-language results
- `RESEARCH_METHODOLOGY.md` — research questions and study design
- `LIMITATIONS.md` — the full boundary of what this system can claim
- `TESTING.md` — the software test suite, which is a different thing from this
- `MODEL_PIPELINE.md` — what to re-run after changing a model
