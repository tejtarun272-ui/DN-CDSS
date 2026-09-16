# Model Card

Two distinct models exist in this project. Conflating them would be the single
easiest way to misread the whole system, so they are documented separately.

| | Model A | Model B |
|---|---|---|
| **Purpose** | clinical language understanding | cohort classification baseline |
| **Input** | free-text symptom description | tabular nerve measurements |
| **Output** | canonical clinical concepts | glycaemic group |
| **In the assessment path?** | **yes** | **no** |
| **Trained by this project?** | no (zero-shot) | yes |
| **Predicts neuropathy?** | no | **no** |

---

# Model A — LaBSE, clinical language understanding

## Purpose

Map a symptom description in any supported language onto language-independent
canonical clinical concepts. This is the model in the request path.

## Identity

| Field | Value |
|---|---|
| Model | `sentence-transformers/LaBSE` |
| Revision | `836121a0533e5664b21c7aacc5d22951f2b8b25b` (pinned) |
| Paper | Feng et al., [Language-agnostic BERT Sentence Embedding](https://aclanthology.org/2022.acl-long.62/), ACL 2022 |
| Parameters | 471 M |
| Embedding dimension | 768 |
| Tokenizer | WordPiece, 501 k vocabulary |
| Licence | Apache-2.0 |
| Task as used | sentence/phrase embedding for similarity |
| Fine-tuned? | **No.** Zero-shot similarity against terminology variants |

A second model, `google/muril-base-cased`, is configured for an optional supervised
token-classification path and is not used by default.

## Why this model

Selected on measured per-language separation margin, not on its model card. The
previous default (`paraphrase-multilingual-MiniLM-L12-v2`) tokenises all six scripts
without a single `<unk>` yet has **negative** margins for Telugu, Kannada and
Malayalam — unrelated terms scoring higher than synonyms. Full comparison in
`docs/MODEL_STRATEGY.md`; margins in `ml/reports/encoder_comparison.json`.

| Language | LaBSE margin |
|---|---|
| Hindi | +0.2677 |
| Telugu | +0.2584 |
| Kannada | +0.2692 |
| Malayalam | +0.2705 |
| Tamil | +0.2381 |

## Evaluation

On 73 labelled examples authored for this project (**not** real clinical data), test
split n=15:

| Metric | Value |
|---|---|
| Strict span F1 | 0.8986 |
| Relaxed span F1 | 0.9143 |
| Concept-set F1 | 0.8471 |
| Negation accuracy | 1.0000 |
| Cross-language concept agreement | 1.0000 |

Per-language F1 with support counts is in `docs/MULTILINGUAL_EVALUATION.md`. The
test split is small enough that two- or three-entity differences are noise.

## Limitations

- **Not clinically validated.** No claim of clinical accuracy is made.
- Evaluated on constructed examples, not real patient text.
- Dravidian terminology covers 5 of 54 concepts, so extraction in those languages
  is limited by the terminology, not the model.
- Anisotropic on very short romanised tokens.
- No labelled evaluation data for Telugu, Kannada, Malayalam or Tamil.

## Intended and prohibited use

**Intended:** research prototype for multilingual clinical symptom understanding;
extracting structured concepts for decision support that a clinician reviews.

**Prohibited:** diagnosis; any use where a missed symptom could cause harm without
clinician review; deployment as a medical device; any claim of validated clinical
accuracy.

---

# Model B — cohort classification baseline

## Purpose

Answer one research question on the real clinical cohort:

> Do peripheral nerve measures discriminate dysglycaemic subjects from age-matched
> normoglycaemic controls?

**It is a research artefact.** It is not consulted during an assessment.

## The three things most likely to be misread

1. **It does not predict neuropathy.** The dataset contains no recorded neuropathy
   diagnosis. The target is glycaemic group.
2. **It is not in the assessment path.** Its features are skin-biopsy and
   electrophysiology measurements, unobtainable from typed symptoms. Using it would
   require inventing its inputs.
3. **n = 81.** Every metric is a repeated cross-validation estimate with dispersion,
   and the dispersion is wide.

## Dataset

| Field | Value |
|---|---|
| Source | provided spreadsheet, title "Neuropathy and IENFD Data" |
| SHA-256 | `e95c42cf17c8eb88351405fd01306a44b68c805a29defac72df271bb63b9c1d6` |
| Subjects | 82 (81 with a recorded label) |
| Complete cases | 63 |
| Provenance | **undocumented** — institution, country, population, ethics, licence |
| Licence | **undocumented**; raw data not redistributed |

## Population

Age-matched at **57–63 years**. Groups: NGT 33, IGT 9, diabetes <10 y 11, diabetes
10+ y 28.

Nothing here transfers to other age groups, and no claim is made about which
population this represents.

## Target

`dysglycaemia` — NGT versus {IGT, <10, 10+}. Recorded, not derived. Class
distribution 48 / 33.

`NDS` was **not** binarised into a neuropathy label: it spans 0–23 here, published
cutoffs belong to the 0–10 instrument version, and the version used is undocumented.
Applying the wrong cutoff would manufacture a label. See
`docs/DATA_CLEANING_REPORT.md`.

## Features

Eleven baseline measurements: `bmi`, `ienfd_baseline`, `nds_score`, `nss_score`,
`sural_amplitude_uv`, `sural_conduction_velocity_ms`,
`peroneal_conduction_velocity_ms`, `heat_threshold_right_c`,
`heat_threshold_left_c`, `cold_threshold_right_c`, `cold_threshold_left_c`.

### Excluded, and why

| Feature | Reason |
|---|---|
| `hba1c_mmol_mol`, `hba1c_percent` | **Leakage.** The groups are defined by glucose tolerance; HbA1c restates the label |
| `ienfd_followup`, `ienfd_delta` | measured after baseline |
| `age_years` | no usable variance (57–63) |
| `subject_id` | identifier |
| `has_diabetes`, `dysglycaemia`, `glycaemic_exposure_rank` | derived from the label |

The HbA1c exclusion is the most consequential decision here. Including it would
yield a strong, circular result.

## Preprocessing

- No imputation of the dataset. Missing measurements stay missing.
- Median imputation **inside** the CV pipeline, fitted on training folds only. The
  distinction matters: imputing the dataset would fabricate measurements; imputing
  within folds is a modelling step that cannot leak.
- Standardisation for logistic regression only.
- `HistGradientBoosting` handles missingness natively, serving as a check that
  imputation is not driving the result.

## Training and evaluation

Repeated stratified 5-fold cross-validation, 10 repeats, seed `20260916`. Repeated
CV because a single split gives ~16 test subjects, where two subjects move accuracy
by 12 points.

| Model | Accuracy | Balanced accuracy | ROC-AUC |
|---|---|---|---|
| majority baseline | 0.593 ± 0.028 | 0.500 ± 0.000 | 0.500 ± 0.000 |
| **logistic regression** | 0.657 ± 0.110 | **0.658 ± 0.111** | **0.726 ± 0.118** |
| random forest | 0.628 ± 0.110 | 0.622 ± 0.110 | 0.689 ± 0.102 |
| gradient boosting | 0.633 ± 0.095 | 0.614 ± 0.101 | 0.652 ± 0.116 |

Logistic regression, the simplest model, wins — expected at this sample size.

Read the dispersion: ROC-AUC 0.726 ± 0.118 means fold estimates ranging roughly
0.49–0.93. The model is better than chance and far from clinically useful.

### Permutation importance

| Feature | Importance |
|---|---|
| `ienfd_baseline` | +0.0613 ± 0.0683 |
| `sural_conduction_velocity_ms` | +0.0200 ± 0.0369 |
| `heat_threshold_right_c` | −0.0080 |
| `bmi` | −0.0093 |
| `cold_threshold_right_c` | −0.0240 |

Nerve fibre density carries most of the signal — clinically coherent, since it is
the gold-standard small-fibre measure. Thermal thresholds have *negative*
importance: they are noise at this sample size, and that is reported rather than
hidden.

## Known biases

- **Age**: 57–63 only.
- **Group imbalance**: 48 dysglycaemic vs 33 control, handled with class weighting.
- **Missingness is not random**: IENFD and nerve conduction are missing for 9
  subjects each, plausibly those who declined an invasive or uncomfortable test —
  which may correlate with severity.
- **Population unknown**: no basis for assessing demographic representativeness.
- **Single cohort**: no external validation.

## Intended and prohibited use

**Intended:** demonstrating a reproducible pipeline on real clinical data;
exploratory analysis of which nerve measures separate dysglycaemic subjects from
controls; a documented example of leakage control and honest small-sample reporting.

**Prohibited:** clinical decision-making; screening any individual; use as a
neuropathy classifier — **it is not one**; any claim of clinical validity; use with
patients outside 57–63 years.

## Reproducing

```bash
python ml/scripts/prepare_clinical_dataset.py
python ml/scripts/train_clinical_baselines.py --save-model
```

Seed `20260916`. Reports: `ml/reports/clinical_baselines.json`,
`ml/reports/cohort_reference.json`. Artefacts are gitignored — a model fitted on
non-redistributable data should not be shipped either, because the weights encode it.

---

# How the dataset actually reaches the application

Model B is not in the request path. What the dataset contributes is **measured
context**:

```
symptom text → Model A → canonical concepts → decision support
                                    │
                                    ├→ symptom count → percentile in the real cohort
                                    └→ the measured symptom-vs-pathology caveat
```

Served as `cohort_context` on every assessment. It carries a percentile and, more
importantly, this finding from the cohort itself:

| Symptom score vs | Spearman ρ | p | n |
|---|---|---|---|
| IENFD | −0.155 | 0.193 | 72 |
| Sural amplitude | −0.134 | 0.261 | 72 |
| Sural conduction velocity | +0.015 | 0.904 | 72 |
| Peroneal conduction velocity | −0.178 | 0.129 | 74 |

46 of 80 subjects reported no symptoms, one with complete nerve fibre loss.

**No association reaches significance.** A symptom-reading screening tool — which is
what this application is — therefore has an empirical ceiling: it cannot detect
nerve damage the patient does not feel.

Demonstrating that from real data is a more defensible contribution than a model
trained on a label the dataset does not contain.
