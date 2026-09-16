# Clinical data directory

**No patient-level data is committed to this repository.** This directory holds
only the layout and the instructions for placing the source files locally.

```
data/
├── README.md          ← committed
├── raw/               ← gitignored. Place the source spreadsheets here, unmodified.
└── processed/         ← gitignored. Written by the preparation pipeline.
```

## Why nothing here is committed

The provided spreadsheets contain subject-level clinical records (nerve
conduction values, skin-biopsy nerve fibre density, HbA1c) and arrived with **no
licence permitting redistribution**. Committing them would publish clinical
records without a documented basis for doing so.

What *is* committed instead:

| Committed | Where |
|---|---|
| Full dataset profile, including every column and its distribution | `docs/DATASET_PROFILE.md` |
| Column → canonical concept mapping | `docs/CLINICAL_FEATURE_MAPPING.md` |
| Every cleaning decision with affected row counts | `docs/DATA_CLEANING_REPORT.md` |
| Model provenance, metrics and limits | `docs/MODEL_CARD.md` |
| SHA-256 of each source file | below, and in the profile |
| All preparation, training and evaluation code | `ml/scripts/` |
| Aggregate statistics only | `ml/reports/` |

Aggregate statistics are committed because a group mean over 33 subjects is not
re-identifiable. Individual rows are not.

## Expected files

Place these in `data/raw/` exactly as received, without editing them:

| File | SHA-256 | Rows used |
|---|---|---|
| `non diabetic dataset copy.xlsx` | `e95c42cf17c8eb88351405fd01306a44b68c805a29defac72df271bb63b9c1d6` | 82 subjects |
| `Mastersheet.xlsx` | `56637d7b00b69029c41b4f74f24bd320e66957629b54d8d0950150416f8381f0` | 15 patients |

The pipeline verifies these checksums and refuses to run on a file it does not
recognise, so a silently edited or substituted spreadsheet cannot enter the
analysis unnoticed.

## Setup

```bash
mkdir -p data/raw
cp "/path/to/non diabetic dataset copy.xlsx" data/raw/
cp "/path/to/Mastersheet.xlsx" data/raw/

python ml/scripts/profile_clinical_dataset.py data/raw/*.xlsx      # audit
python ml/scripts/prepare_clinical_dataset.py                      # clean + document
python ml/scripts/train_clinical_baselines.py                      # baselines
```

## A note on the filenames

The file named `non diabetic dataset copy.xlsx` is **not** a non-diabetic
dataset. Its own title row reads *"Neuropathy and IENFD Data"*, and it contains
39 subjects with diabetes alongside 42 without. The filename is misleading and is
recorded here rather than trusted. See `docs/DATASET_PROFILE.md`.
