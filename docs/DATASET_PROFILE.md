# Dataset Profile

Audit of the clinical data provided for this project, completed **before** any
integration code was written. Reproduce with:

```bash
python ml/scripts/profile_clinical_dataset.py data/raw/*.xlsx
```

## Headline findings

Four things a reader needs before anything else:

1. **The filename is wrong.** `non diabetic dataset copy.xlsx` is not a
   non-diabetic dataset. Its own title row reads **"Neuropathy and IENFD Data"**
   and it contains 39 subjects with diabetes alongside 42 without.
2. **There is no neuropathy diagnosis label.** The dataset records neuropathy
   *measurements* (nerve fibre density, conduction velocities, sensory thresholds,
   NDS, NSS) but no binary "has neuropathy" outcome. The only recorded categorical
   label is glycaemic group.
3. **Two unrelated files were supplied.** The 82-subject neuropathy cohort, and a
   separate 15-patient diabetic-foot-ulcer treatment trial. Only the first is used.
4. **Symptoms and nerve damage are weakly coupled in this cohort** — a finding with
   direct consequences for the whole project. See the section at the end.

## Files

| File | SHA-256 | Sheets | Role |
|---|---|---|---|
| `non diabetic dataset copy.xlsx` | `e95c42cf…63b9c1d6` | `Blad1` | primary analysis cohort |
| `Mastersheet.xlsx` | `56637d7b…16f8381f` | `Sheet1`, `Sheet2`, `Sheet3` | DFU trial; **not** used for modelling |

Checksums are verified on every pipeline run; a changed file halts processing.

## File 1 — the neuropathy cohort

**82 subjects × 17 columns**, header on row 2, title on row 1. Sheet name `Blad1`
is the default sheet name in Swedish/Danish/Norwegian/Dutch Excel.

### Columns

| Column | Analysis name | Type | n | Missing | Range / values |
|---|---|---|---|---|---|
| Subject ID | `subject_id` | int | 82 | 0 | 1–128, all unique |
| Subject group | `glycaemic_group` | categorical | 81 | 1 | NGT 33, 10+ 28, <10 11, IGT 9 |
| Age baseline | `age_years` | int | 82 | 0 | **57–63 only** (6 distinct values) |
| BMI baseline | `bmi` | float | 82 | 0 | 17.91–43.75, mean 27.56 |
| HbA1c baseline | `hba1c_mmol_mol` | float | 82 | 0 | 18.0–93.5 mmol/mol, mean 33.6 |
| IENFD baseline | `ienfd_baseline` | float | 73 | 9 | 0–6.30, median 2.41 |
| IENFD Follow-up | `ienfd_followup` | float | 73 | 9 | 0–4.36, mean 0.86 |
| delta_IENFD | `ienfd_delta` | float | 73 | 9 | −5.56–0.61, mean −1.53 |
| NDS | `nds_score` | float | 80 | 2 | 0–23, median 5, half-point steps |
| NSS | `nss_score` | float | 80 | 2 | 0–14, median 0 |
| amp_sur | `sural_amplitude_uv` | float | 73 | 9 | 0–18 |
| cv_sur | `sural_conduction_velocity_ms` | float | 73 | 9 | 24–57 |
| cv_per | `peroneal_conduction_velocity_ms` | float | 75 | 7 | 30–80 |
| heat right / left | `heat_threshold_*_c` | float | 77 | 5 | 33.9–48.9 °C |
| cold right / left | `cold_threshold_*_c` | float | 76 / 75 | 6 / 7 | 12.2–30.9 °C |

Complete cases across all columns: **63 of 82**. All plausibility range checks
pass — no data-entry or unit errors detected.

### Variable meanings

| Variable | What it measures | Obtainable from symptom text? |
|---|---|---|
| IENFD | Intraepidermal nerve fibre density, from **skin biopsy**. Gold standard for small-fibre neuropathy. | no |
| NDS | Neuropathy Disability Score — clinical **examination** findings | no |
| NSS | Neuropathy Symptom Score — patient-**reported** symptoms | **partially, yes** |
| amp_sur, cv_sur, cv_per | **Nerve conduction study** amplitudes and velocities | no |
| heat/cold thresholds | **Quantitative sensory testing** | no |
| HbA1c | **Laboratory** glycated haemoglobin | no (can be asked) |
| BMI, age | Anthropometric | no (can be asked) |

That column is the crux of the integration: **one variable family out of seven** is
reachable from what a user types. See `docs/CLINICAL_FEATURE_MAPPING.md`.

### HbA1c units — a trap worth naming

Recorded in **mmol/mol (IFCC)**, not % (DCCT/NGSP). The 18–93 range with a mean of
33.6 is only interpretable that way; read as percentages those values would be
physiologically impossible. Converted explicitly with
`NGSP% = IFCC × 0.09148 + 2.152`, giving 3.8–10.7% (mean 5.2%). Both columns are
kept so neither can be misread.

### Group structure

The cohort has the four-group design the project's requirements ask about:

| Group | Meaning | n | Diabetes? |
|---|---|---|---|
| `NGT` | Normal glucose tolerance — **control** | 33 | no |
| `IGT` | Impaired glucose tolerance — pre-diabetes | 9 | no |
| `<10` | Diabetes, under 10 years | 11 | yes |
| `10+` | Diabetes, 10 years or more | 28 | yes |
| *(missing)* | no group recorded | 1 | unknown |

**Non-diabetic is not the same as healthy.** NGT and IGT are both non-diabetic, but
IGT is a distinct dysglycaemic state, and NGT controls in this cohort still show a
median IENFD of 2.7 — reduced nerve fibre density is present in the control group
too. The pipeline preserves all four groups and never collapses non-diabetic into
"healthy".

Group means show a clinically coherent gradient, which is reassuring for data
quality:

| Group | HbA1c mmol/mol | IENFD | NDS | NSS | BMI |
|---|---|---|---|---|---|
| NGT | 24.3 | **3.17** | 6.17 | 1.33 | 25.7 |
| IGT | 25.4 | 1.62 | 7.94 | 1.33 | 28.4 |
| <10 | 29.3 | 1.90 | 9.45 | 1.55 | 28.1 |
| 10+ | **47.7** | 1.84 | 7.50 | 2.19 | 29.3 |

## File 2 — the DFU treatment trial

`Mastersheet.xlsx`, `Sheet1`: reported by a naive read as **95 rows × 28 columns**,
but only **15 rows are patients**. The other 79 are blank separators and pasted
analysis blocks — significance legends, group means, standard deviations,
p-values, and summary tables for monofilament, VPT and stress/wellbeing.

This is why the pipeline separates record rows from sheet rows: "n=94" would be a
plausible-looking and completely wrong figure to put in a report.

Content: a pre/post treatment-vs-control study of diabetic foot ulcer healing —
DFU grade at day 1 and day 35–40, wound size, healing %, HbA1c change, and
monofilament/VPT change direction.

**Excluded from modelling** for three independent reasons: a different research
question (wound healing under treatment, not neuropathy screening), n=15, and a
sheet structure that mixes patients with summary statistics. Documented here for
completeness. Sheets 2 and 3 are empty.

## Privacy

Checked for direct identifiers: **none found.** No names, contact details,
addresses, hospital or record numbers, or dates. `Subject ID` is a study-internal
sequential number with no external meaning.

Handling regardless:

- `subject_id` is **excluded from model features** — it is an identifier, not a
  clinical variable, and its numbering could correlate with recruitment order.
- Raw and processed data are **gitignored**; nothing patient-level is committed.
- The web application reads a **pre-computed aggregate report**, never the analysis
  table, so no request can return a subject-level record.
- The loader **refuses to serve** the aggregate file if a subject-level field ever
  appears in it.

## Provenance — largely undocumented

| Field | Status |
|---|---|
| Dataset name | "Neuropathy and IENFD Data" (title row in the file) |
| Source / institution | **not documented** |
| Country / population | **not documented** |
| Collection methodology | **not documented** |
| Inclusion / exclusion criteria | **not documented** |
| Ethics approval | **not documented** |
| Licence | **not documented** |
| Version / collection date | **not documented** |

Two circumstantial observations, offered as observations only: the sheet name
`Blad1` is a Nordic/Dutch Excel default, and HbA1c in mmol/mol is standard European
practice. **Neither is evidence of origin** and no claim about the population is
made anywhere in this project.

Because the licence is undocumented, the raw files are **not committed** and the
project does not redistribute them. See `data/README.md`.

## What this dataset can and cannot support

### Can

- **Descriptive cohort statistics** — real group sizes and measure distributions
  (`/api/research/cohort`).
- **A recorded-label classification baseline** — do nerve measures discriminate
  dysglycaemic subjects from age-matched controls? Achieved ROC-AUC 0.726 ± 0.118.
- **Reference placement** of a user's symptom burden against a measured cohort,
  with the measured caveat attached.
- **Validating the concept mapping** — does the application's canonical concept set
  cover what a real clinical sheet records?

### Cannot

- **Train a neuropathy classifier.** No neuropathy label exists. Deriving one would
  require a cutoff on an instrument whose version is undetermined.
- **Support a production clinical model.** n=82, 63 complete cases.
- **Study age as a risk factor.** Age-matched at 57–63.
- **Supply symptom text.** No free text in any language; the NLP layer is entirely
  separate.
- **Represent any named population.** Provenance undocumented.
- **Feed the symptom assessment pipeline directly.** Its features are biopsy, NCS
  and QST measurements, unobtainable from typed symptoms.

## The finding that matters most

In this cohort, **self-reported symptom burden is not significantly associated with
any objective measure of nerve damage**:

| Symptom score vs | Spearman ρ | p | n |
|---|---|---|---|
| IENFD (nerve fibre density) | −0.155 | 0.193 | 72 |
| Sural amplitude | −0.134 | 0.261 | 72 |
| Sural conduction velocity | +0.015 | 0.904 | 72 |
| Peroneal conduction velocity | −0.178 | 0.129 | 74 |

And **46 of 80 subjects reported no symptoms at all**, with a median IENFD of 2.67
— one of them had complete fibre loss (IENFD = 0) while reporting nothing.

Directionally the signs are mostly as expected, and symptomatic subjects do have a
lower median IENFD (1.79 vs 2.67). But none of the associations reaches
significance, and most of the cohort is asymptomatic despite measurable nerve
pathology.

**Implication for this project.** A screening tool that reads symptoms — which is
what this application is — has an intrinsic ceiling: it cannot detect nerve damage
the patient does not feel. That is a property of the clinical problem, not of the
language processing, and no amount of transformer quality changes it. It is now
stated in `docs/LIMITATIONS.md`, surfaced in the assessment response as
`cohort_context.symptom_pathology_caveat`, and shown in the research dashboard.

Being able to demonstrate this from real data is a more valuable contribution than
a model trained on a label the dataset does not contain.
