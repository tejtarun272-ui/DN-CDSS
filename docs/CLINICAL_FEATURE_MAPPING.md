# Clinical Feature Mapping

How the real dataset's variables relate to the application's canonical clinical
concepts, and — more importantly — where they do not.

## The bridge, and its actual width

The requirement asks for a mapping layer:

```
free text → transformer → clinical entities → canonical concepts
          → dataset-compatible features → decision-support model
```

That layer exists. But an honest account has to state how much traffic it can
carry, and the answer is: **one variable family out of seven.**

| Dataset variable family | Obtained by | From symptom text? |
|---|---|---|
| NSS (symptom score) | patient report | **partially, yes** |
| NDS (disability score) | clinical examination | no |
| IENFD | skin biopsy | no |
| Nerve conduction (amp_sur, cv_sur, cv_per) | electrophysiology | no |
| Quantitative sensory testing (heat/cold) | thermal testing device | no |
| HbA1c | laboratory assay | no — **can be asked** |
| BMI, age | physical measurement | no — **can be asked** |

A user typing *"मेरे पैरों में जलन और सुन्नपन है"* supplies symptom information.
They cannot supply a skin-biopsy nerve fibre density. This is why the cohort model
is **not** wired into the assessment pipeline: doing so would require inventing its
inputs, and the requirement is explicit that a missing HbA1c must never become a
normal HbA1c.

## Full column mapping

| Dataset column | Analysis name | Meaning | Type | Canonical concept | NLP? | Decision support? | ML? | Notes |
|---|---|---|---|---|---|---|---|---|
| Subject ID | `subject_id` | study-internal sequential id | int | — | no | no | **no** | identifier; excluded from features |
| Subject group | `glycaemic_group` | NGT / IGT / <10 / 10+ | cat | `risk_factor.diabetes`, `medical_history.diabetes_duration` | partial | **yes** | **target** | the only recorded label |
| Age baseline | `age_years` | age in years | int | — | no | no | **no** | range 57–63; no usable variance |
| BMI baseline | `bmi` | body mass index | float | — | no | no | yes | no canonical concept; app does not extract BMI |
| HbA1c baseline | `hba1c_mmol_mol` | glycated haemoglobin, IFCC | float | `risk_factor.poor_glycaemic_control` | no | **yes** if user supplies | **excluded — leakage** | see leakage note |
| — | `hba1c_percent` | same, DCCT/NGSP | float | as above | no | yes | excluded | derived conversion |
| IENFD baseline | `ienfd_baseline` | intraepidermal nerve fibre density | float | `clinical_concept.loss_of_protective_sensation` (related, not equivalent) | no | no | yes | strongest predictor in the baseline |
| IENFD Follow-up | `ienfd_followup` | same, at follow-up | float | as above | no | no | **no** | post-baseline; excluded |
| delta_IENFD | `ienfd_delta` | change over follow-up | float | as above | no | no | **no** | derived from follow-up; excluded |
| NDS | `nds_score` | Neuropathy Disability Score | float | `clinical_concept.foot_examination` | no | no | yes | **never binarised** — see below |
| NSS | `nss_score` | Neuropathy Symptom Score | float | symptom concepts collectively | **yes** | **yes** | yes | the one text-reachable family |
| amp_sur | `sural_amplitude_uv` | sural nerve amplitude | float | `clinical_concept.nerve_conduction_study` | no | no | yes | |
| cv_sur | `sural_conduction_velocity_ms` | sural conduction velocity | float | as above | no | no | yes | 2nd strongest predictor |
| cv_per | `peroneal_conduction_velocity_ms` | peroneal conduction velocity | float | as above | no | no | yes | |
| heat right / left | `heat_threshold_*_c` | warm detection threshold | float | `clinical_concept.vibration_test` (sensory testing family) | no | no | yes | negative permutation importance |
| cold right / left | `cold_threshold_*_c` | cold detection threshold | float | as above | no | no | yes | `symptom.temperature_insensitivity` is the nearest symptom analogue |

## The NSS ↔ symptom-concept relationship

This is the only genuine mapping, so it deserves precision about what it is and is
not.

The application extracts canonical symptom concepts from text:

```
"मुझे पिछले 6 महीनों से दोनों पैरों में जलन, सुन्नपन और झनझनाहट है"
  → symptom.burning, symptom.numbness, symptom.tingling
  → body_location.foot
  → duration 182.62 days
```

The cohort records `nss_score`, an ordinal symptom-burden score from the study's
Neuropathy Symptom Score instrument.

**These are analogous, not equivalent.** Both are ordinal symptom-burden measures on
a comparable range (extracted concept counts 0–~8; NSS observed 0–14), but:

- the NSS instrument version is not documented
- NSS item weighting is unknown; the application counts distinct concepts
- NSS was administered by a clinician; the application reads free text

So the application places a user's symptom count against the cohort's NSS
distribution as a **percentile**, explicitly labelled indicative, and never treats
the two as the same scale. Implemented in
`backend/app/research/cohort.py::symptom_percentile`, exposed as
`cohort_context.percentile`.

Negated symptoms are excluded from the count. A denied symptom is not symptom
burden, and including it would invert the clinical meaning.

## Concepts the application extracts that the dataset does not record

The application's terminology covers 54 matchable concepts. The dataset records
none of these:

`symptom.pain_on_walking`, `symptom.cramps`, `symptom.imbalance`,
`symptom.dry_cracked_skin`, `symptom.swelling`, `symptom.allodynia`,
`symptom.hypersensitivity`, `temporal_pattern.nocturnal`,
`aggravating_factor.*`, `relieving_factor.*`, `risk_factor.smoking`,
`risk_factor.alcohol`, `risk_factor.barefoot_walking`,
`risk_factor.hypertension`, `risk_factor.hyperlipidaemia`,
`risk_factor.kidney_disease`, `medical_history.foot_ulcer`,
`medical_history.amputation`, `red_flag.*`

**Consequence:** the dataset cannot validate most of the application's concept
inventory. It covers symptom burden in aggregate, diabetes status and duration, and
objective nerve function — a genuinely useful but narrow slice.

This is worth stating the other way round too: the application extracts clinically
relevant information that this dataset never captured, so the dataset is not a
ceiling on what the application should extract.

## Concepts the dataset records that the application cannot extract

IENFD, nerve conduction values and thermal thresholds have no path from typed
symptoms. The application's terminology contains related *reference-only* concepts
(`clinical_concept.nerve_conduction_study`, `clinical_concept.monofilament_test`)
used to link knowledge documents, but these are not extractable findings — they name
investigations, not patient-reportable facts.

## Leakage: why HbA1c is excluded from the model

The most important methodological decision in the modelling script.

The glycaemic groups (NGT / IGT / diabetes) are **defined by glucose tolerance**.
HbA1c is a glycaemic measure. Using it to predict glycaemic group is therefore
circular — it restates the label rather than predicting it, and would produce an
impressive, meaningless result.

Excluded for the same class of reason:

| Feature | Why excluded |
|---|---|
| `hba1c_mmol_mol`, `hba1c_percent` | leakage: restates the label |
| `ienfd_followup`, `ienfd_delta` | measured after baseline; unavailable to a baseline-time model |
| `age_years` | no usable variance (57–63) and would not transfer |
| `subject_id` | identifier |
| `has_diabetes`, `dysglycaemia`, `glycaemic_exposure_rank` | derived from the label |

Recorded in `ml/reports/clinical_baselines.json` under `features_excluded`, and
served at `/api/research/cohort/model`.

## Why NDS is not turned into a neuropathy label

`NDS` ranges **0–23** here in half-point steps. Two instrument families share the
name: the widely-cited UK version scores **0–10** with established cutoffs (≥3 mild,
≥6 at-risk foot), while extended Dyck-style versions score considerably higher. An
observed maximum of 23 is incompatible with the 0–10 version, and the supplied
material does not say which instrument was used.

Applying a 0–10 cutoff to a 0–23 scale would manufacture a neuropathy label out of a
mis-read instrument — precisely the fabrication the project forbids. NDS is
therefore kept as an ordinal severity **measure** and never binarised.

If the instrument version were documented, this decision should be revisited: a
validated cutoff would unlock a genuine neuropathy target and change what this
dataset can support.

## Handling missing user information

When the application needs a value the user has not supplied, it does not invent one.

| Situation | Behaviour |
|---|---|
| Diabetes status not mentioned | absent from risk factors; not assumed false |
| Diabetes explicitly denied | recorded as **negated**, not as absent |
| Duration not stated | no duration in the result; not defaulted to 0 |
| HbA1c unknown | not used; **never** substituted with a normal value |
| BMI unknown | not used |
| Nerve conduction / IENFD unknown | not applicable — never requested from a user |

The rule from the requirements holds throughout: *unknown* is never silently
converted to `0`, to `false`, or to "normal". The decision ruleset distinguishes
`assessed` from `unassessed` items and reports `max_assessable_score` accordingly,
so a sparse description yields a smaller denominator rather than a falsely low score.

## Reproducing this mapping

```bash
python ml/scripts/profile_clinical_dataset.py data/raw/*.xlsx   # column audit
python ml/scripts/prepare_clinical_dataset.py                   # applies the renames
python ml/scripts/train_clinical_baselines.py                   # features and exclusions
curl -s localhost:8010/api/research/cohort/model | jq .features_excluded
```

The rename table lives in `ml/scripts/prepare_clinical_dataset.py::COLUMN_RENAMES`,
and the pipeline **fails loudly** on an unmapped column rather than dropping it, so
a changed source file cannot silently lose a variable.
