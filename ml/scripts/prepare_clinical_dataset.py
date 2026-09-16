"""Turn the provided clinical spreadsheet into a validated analysis table.

Reads `data/raw/`, writes `data/processed/` and a cleaning report. The source files
are never modified.

Design commitments
------------------
* **Checksums are verified.** The pipeline refuses to run on a file whose SHA-256
  does not match the audited version, so a silently edited spreadsheet cannot
  enter the analysis.
* **Nothing is dropped silently.** Every operation appends to a ledger recording
  the original condition, what was done, why, and how many rows or cells it
  touched. The ledger becomes `docs/DATA_CLEANING_REPORT.md`.
* **No value is imputed.** Missing clinical measurements stay missing. Imputing a
  nerve conduction velocity or an HbA1c would invent a measurement that was never
  taken, and downstream models handle missingness explicitly instead.
* **No label is derived from a cutoff this project cannot justify.** See the note
  on NDS below.

The NDS problem, stated once
----------------------------
`NDS` (Neuropathy Disability Score) ranges 0-23 here in half-point steps. Two
instrument families share that name: the widely-cited UK version scores **0-10**
and has established cutoffs (>=3 mild, >=6 at-risk foot), while extended
Dyck-style versions score considerably higher. A 0-23 observed range is
incompatible with the 0-10 version, and the accompanying documentation does not
say which instrument was used.

Applying a 0-10 cutoff to a 0-23 scale would manufacture a neuropathy label out of
a mis-read instrument. This pipeline therefore keeps NDS as an **ordinal severity
measure** and does not binarise it. The only classification target used is
`Subject group`, which is recorded in the data rather than inferred.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[2]
RAW_DIR = REPO_ROOT / "data" / "raw"
PROCESSED_DIR = REPO_ROOT / "data" / "processed"
REPORT_DIR = REPO_ROOT / "ml" / "reports"
DOCS_DIR = REPO_ROOT / "docs"

#: Source files, with the checksum each was audited at.
SOURCES: dict[str, dict[str, Any]] = {
    "cohort": {
        "filename": "non diabetic dataset copy.xlsx",
        "sha256": "e95c42cf17c8eb88351405fd01306a44b68c805a29defac72df271bb63b9c1d6",
        "sheet": "Blad1",
        "header_row": 1,
        "id_column": "Subject ID",
        "title_in_file": "Neuropathy and IENFD Data",
        "role": "primary analysis cohort",
    },
    "dfu_trial": {
        "filename": "Mastersheet.xlsx",
        "sha256": "56637d7b00b69029c41b4f74f24bd320e66957629b54d8d0950150416f8381f0",
        "sheet": "Sheet1",
        "header_row": 0,
        "id_column": "Unnamed: 0",
        "title_in_file": None,
        "role": (
            "separate diabetic-foot-ulcer treatment study, 15 patients; profiled "
            "for completeness, NOT used for modelling"
        ),
    },
}

#: Raw column -> analysis column. Renaming is documented rather than silent so a
#: reader can always trace an analysis variable back to its spreadsheet column.
COLUMN_RENAMES: dict[str, str] = {
    "Subject ID": "subject_id",
    "Subject group": "glycaemic_group",
    "Age baseline": "age_years",
    "BMI baseline": "bmi",
    "HbA1c baseline": "hba1c_mmol_mol",
    "IENFD baseline": "ienfd_baseline",
    "IENFD Follow-up": "ienfd_followup",
    "delta_IENFD (follow-up - baseline)": "ienfd_delta",
    "NDS": "nds_score",
    "NSS": "nss_score",
    "amp_sur": "sural_amplitude_uv",
    "cv_sur": "sural_conduction_velocity_ms",
    "cv_per": "peroneal_conduction_velocity_ms",
    "heat right": "heat_threshold_right_c",
    "heat left": "heat_threshold_left_c",
    "cold right": "cold_threshold_right_c",
    "cold left": "cold_threshold_left_c",
}

#: Plausibility bounds for range checking. Deliberately wide - the intent is to
#: catch data-entry errors and unit confusion, not to trim clinical outliers,
#: which in a neuropathy cohort are the informative subjects.
PLAUSIBLE_RANGES: dict[str, tuple[float, float]] = {
    "age_years": (18.0, 100.0),
    "bmi": (12.0, 60.0),
    "hba1c_mmol_mol": (15.0, 200.0),
    "ienfd_baseline": (0.0, 20.0),
    "ienfd_followup": (0.0, 20.0),
    "nds_score": (0.0, 40.0),
    "nss_score": (0.0, 20.0),
    "sural_amplitude_uv": (0.0, 60.0),
    "sural_conduction_velocity_ms": (0.0, 90.0),
    "peroneal_conduction_velocity_ms": (0.0, 90.0),
    "heat_threshold_right_c": (25.0, 52.0),
    "heat_threshold_left_c": (25.0, 52.0),
    "cold_threshold_right_c": (0.0, 32.0),
    "cold_threshold_left_c": (0.0, 32.0),
}

#: Recorded group -> whether the subject has diabetes, and an ordinal severity of
#: glycaemic exposure. Taken from the recorded values, not inferred from labs.
GROUP_META: dict[str, dict[str, Any]] = {
    "NGT": {
        "label": "Normal glucose tolerance (control)",
        "has_diabetes": False,
        "dysglycaemia": False,
        "exposure_rank": 0,
    },
    "IGT": {
        "label": "Impaired glucose tolerance (pre-diabetes)",
        "has_diabetes": False,
        "dysglycaemia": True,
        "exposure_rank": 1,
    },
    "<10": {
        "label": "Diabetes, duration under 10 years",
        "has_diabetes": True,
        "dysglycaemia": True,
        "exposure_rank": 2,
    },
    "10+": {
        "label": "Diabetes, duration 10 years or more",
        "has_diabetes": True,
        "dysglycaemia": True,
        "exposure_rank": 3,
    },
}


@dataclass
class Ledger:
    """Append-only record of every decision, for the cleaning report."""

    entries: list[dict[str, Any]] = field(default_factory=list)

    def record(
        self,
        *,
        operation: str,
        condition: str,
        reason: str,
        affected: int,
        detail: str | None = None,
    ) -> None:
        self.entries.append(
            {
                "operation": operation,
                "original_condition": condition,
                "reason": reason,
                "records_affected": affected,
                "detail": detail,
            }
        )
        marker = "  " if affected == 0 else "* "
        print(f"  {marker}{operation}: {affected} affected — {reason}")


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(65536), b""):
            digest.update(block)
    return digest.hexdigest()


def hba1c_mmol_mol_to_percent(value: float) -> float:
    """IFCC (mmol/mol) to DCCT/NGSP (%).

    The cohort records HbA1c in mmol/mol - a 18-93 range with a mean near 34 is
    only interpretable as IFCC units. The rest of this project, and the clinical
    knowledge base, use %, so the conversion is applied explicitly and both
    columns are kept. Reading 34 as "34%" would be a catastrophic unit error.

    Master equation: NGSP% = (IFCC * 0.09148) + 2.152
    """
    return value * 0.09148 + 2.152


def load_cohort(path: Path, ledger: Ledger) -> pd.DataFrame:
    spec = SOURCES["cohort"]
    raw = pd.read_excel(
        path, sheet_name=spec["sheet"], header=spec["header_row"], engine="openpyxl"
    )
    total_rows = len(raw)

    # Rows without a numeric subject id are spreadsheet artefacts, not subjects.
    identified = raw[pd.to_numeric(raw[spec["id_column"]], errors="coerce").notna()].copy()
    ledger.record(
        operation="drop non-record rows",
        condition=f"{total_rows} rows read from sheet {spec['sheet']!r}",
        reason=(
            "rows with no numeric Subject ID are blank separators or spreadsheet "
            "artefacts, not subjects"
        ),
        affected=total_rows - len(identified),
    )

    unknown = set(identified.columns) - set(COLUMN_RENAMES)
    if unknown:
        # Loud rather than silent: an unexpected column means the source changed
        # and the mapping needs review before the column is quietly discarded.
        raise SystemExit(
            f"Unmapped columns in {path.name}: {sorted(unknown)}. "
            "Add them to COLUMN_RENAMES (and the feature mapping doc) first."
        )
    frame = identified.rename(columns=COLUMN_RENAMES)
    ledger.record(
        operation="rename columns",
        condition="spreadsheet headers with spaces, mixed case and units in names",
        reason="stable snake_case identifiers; mapping documented in CLINICAL_FEATURE_MAPPING.md",
        affected=len(COLUMN_RENAMES),
    )

    frame["subject_id"] = pd.to_numeric(frame["subject_id"], errors="coerce").astype("Int64")

    duplicates = int(frame["subject_id"].duplicated().sum())
    ledger.record(
        operation="check duplicate subject ids",
        condition=f"{len(frame)} identified subject rows",
        reason="a repeated subject would double-count and leak across any split",
        affected=duplicates,
    )
    if duplicates:
        raise SystemExit("Duplicate subject ids found; resolve before proceeding.")

    numeric_columns = [c for c in frame.columns if c not in ("subject_id", "glycaemic_group")]
    for column in numeric_columns:
        before = frame[column].notna().sum()
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
        after = frame[column].notna().sum()
        if before != after:
            ledger.record(
                operation=f"coerce {column} to numeric",
                condition=f"{before} non-null values, some non-numeric",
                reason="non-numeric entries in a measurement column cannot be analysed",
                affected=int(before - after),
                detail="coerced to missing rather than guessed",
            )

    # -- glycaemic group ---------------------------------------------------
    frame["glycaemic_group"] = frame["glycaemic_group"].astype("string").str.strip()
    missing_group = int(frame["glycaemic_group"].isna().sum())
    ledger.record(
        operation="flag missing glycaemic group",
        condition=f"{len(frame)} subjects",
        reason=(
            "Subject group is the only recorded label; a subject without one cannot "
            "be used for supervised work, but is retained for descriptive statistics"
        ),
        affected=missing_group,
        detail="retained in the table, excluded from modelling by the training script",
    )

    unexpected = set(frame["glycaemic_group"].dropna().unique()) - set(GROUP_META)
    if unexpected:
        raise SystemExit(f"Unexpected glycaemic group values: {sorted(unexpected)}")

    frame["has_diabetes"] = frame["glycaemic_group"].map(
        lambda g: GROUP_META[g]["has_diabetes"] if pd.notna(g) else pd.NA
    ).astype("boolean")
    frame["dysglycaemia"] = frame["glycaemic_group"].map(
        lambda g: GROUP_META[g]["dysglycaemia"] if pd.notna(g) else pd.NA
    ).astype("boolean")
    frame["glycaemic_exposure_rank"] = frame["glycaemic_group"].map(
        lambda g: GROUP_META[g]["exposure_rank"] if pd.notna(g) else pd.NA
    ).astype("Int64")
    ledger.record(
        operation="derive has_diabetes / dysglycaemia / exposure rank",
        condition="recorded Subject group values NGT, IGT, <10, 10+",
        reason=(
            "restating the RECORDED group as booleans and an ordinal rank. No "
            "clinical inference is added: the grouping is taken as given"
        ),
        affected=int(frame["glycaemic_group"].notna().sum()),
    )

    # -- HbA1c unit conversion --------------------------------------------
    converted = frame["hba1c_mmol_mol"].notna().sum()
    frame["hba1c_percent"] = frame["hba1c_mmol_mol"].apply(
        lambda v: round(hba1c_mmol_mol_to_percent(v), 2) if pd.notna(v) else pd.NA
    ).astype("Float64")
    ledger.record(
        operation="add hba1c_percent alongside hba1c_mmol_mol",
        condition=(
            f"HbA1c recorded in mmol/mol (observed range "
            f"{frame['hba1c_mmol_mol'].min():.1f}-{frame['hba1c_mmol_mol'].max():.1f})"
        ),
        reason=(
            "the clinical knowledge base and decision ruleset use DCCT/NGSP %; "
            "both units are kept so neither can be misread"
        ),
        affected=int(converted),
        detail="NGSP% = IFCC * 0.09148 + 2.152; original column retained unchanged",
    )

    # -- range checks ------------------------------------------------------
    for column, (low, high) in PLAUSIBLE_RANGES.items():
        if column not in frame:
            continue
        series = frame[column]
        outside = int(((series < low) | (series > high)).sum())
        ledger.record(
            operation=f"range check {column}",
            condition=f"plausible bounds [{low}, {high}]",
            reason=(
                "detects data-entry and unit errors. Values are NOT trimmed: in a "
                "neuropathy cohort the extremes are the informative subjects"
            ),
            affected=outside,
            detail="flagged only; no records altered",
        )

    # -- missingness -------------------------------------------------------
    missing = {c: int(frame[c].isna().sum()) for c in frame.columns if frame[c].isna().any()}
    complete = int((frame.isna().sum(axis=1) == 0).sum())
    ledger.record(
        operation="missing-value analysis",
        condition=f"{len(frame)} subjects x {len(frame.columns)} columns",
        reason=(
            "NOT imputed. Imputing a nerve conduction velocity or skin-biopsy value "
            "would invent a measurement that was never taken; models handle "
            "missingness explicitly instead"
        ),
        affected=sum(missing.values()),
        detail=f"complete cases across all columns: {complete}; per column: {missing}",
    )

    frame = frame.sort_values("subject_id").reset_index(drop=True)
    return frame


def profile_dfu_trial(path: Path, ledger: Ledger) -> dict[str, Any]:
    """Record what the second file is, and why it is not used for modelling."""
    spec = SOURCES["dfu_trial"]
    raw = pd.read_excel(
        path, sheet_name=spec["sheet"], header=spec["header_row"], engine="openpyxl"
    )
    ids = pd.to_numeric(raw[spec["id_column"]], errors="coerce")
    records = int(ids.notna().sum())
    ledger.record(
        operation="profile DFU trial sheet, exclude from modelling",
        condition=f"{len(raw)} rows read, of which {records} carry a patient number",
        reason=(
            "a separate diabetic-foot-ulcer treatment study: pre/post wound healing "
            "in treatment vs control. Different research question, different "
            "outcome, and 15 patients cannot support supervised learning. The "
            "remaining rows are pasted analysis blocks (p-values, group means), "
            "not patients"
        ),
        affected=records,
    )
    return {
        "filename": path.name,
        "sha256": sha256_of(path),
        "rows_in_sheet": int(len(raw)),
        "patient_records": records,
        "used_for_modelling": False,
        "exclusion_reason": (
            "Separate research question (DFU wound healing under treatment vs "
            "control), n=15, and the sheet mixes patient rows with pasted summary "
            "statistics. Retained in documentation for completeness."
        ),
    }


def write_cleaning_report(
    ledger: Ledger, cohort: pd.DataFrame, sources: dict[str, Any]
) -> Path:
    lines: list[str] = [
        "# Data Cleaning Report",
        "",
        "Generated by `ml/scripts/prepare_clinical_dataset.py`. Every operation the",
        "pipeline performs is listed, whether or not it changed anything, so a reader",
        "can see what was checked as well as what was altered.",
        "",
        f"- Generated: `{datetime.now(UTC).isoformat()}`",
        f"- Subjects in the analysis table: **{len(cohort)}**",
        f"- Columns in the analysis table: **{len(cohort.columns)}**",
        "",
        "## Source files",
        "",
        "| File | SHA-256 | Role |",
        "|---|---|---|",
    ]
    for entry in sources.values():
        lines.append(
            f"| `{entry['filename']}` | `{entry['sha256'][:16]}…` | {entry['role']} |"
        )

    lines += [
        "",
        "## Guiding rules",
        "",
        "1. **The source files are never modified.** Checksums are verified on every",
        "   run; a changed file stops the pipeline.",
        "2. **No record is silently dropped.** Rows removed are only spreadsheet",
        "   artefacts without a subject identifier, and the count is recorded below.",
        "3. **No value is imputed.** Missing clinical measurements remain missing.",
        "4. **No outlier is trimmed.** Range checks flag; they do not alter. In a",
        "   neuropathy cohort the extreme values are the informative subjects.",
        "5. **No clinical label is derived from an unjustifiable cutoff.** See the NDS",
        "   note below.",
        "",
        "## Operations",
        "",
        "| Operation | Original condition | Reason | Records affected |",
        "|---|---|---|---|",
    ]
    for entry in ledger.entries:
        detail = f" <br/>*{entry['detail']}*" if entry["detail"] else ""
        lines.append(
            f"| {entry['operation']} | {entry['original_condition']} | "
            f"{entry['reason']}{detail} | {entry['records_affected']} |"
        )

    lines += [
        "",
        "## Why NDS was not turned into a neuropathy label",
        "",
        "`NDS` ranges **0–23** here, in half-point steps. Two instrument families",
        "share the name: the widely-cited UK version scores **0–10** with established",
        "cutoffs (≥3 mild, ≥6 at-risk foot), while extended Dyck-style versions score",
        "considerably higher. An observed maximum of 23 is incompatible with the 0–10",
        "version, and the supplied material does not state which instrument was used.",
        "",
        "Applying a 0–10 cutoff to a 0–23 scale would manufacture a neuropathy label",
        "from a mis-read instrument. NDS is therefore kept as an **ordinal severity",
        "measure** and never binarised. The only classification target used anywhere",
        "in this project is `glycaemic_group`, which is recorded in the data.",
        "",
        "## Distribution of the recorded label",
        "",
        "| Group | Meaning | n |",
        "|---|---|---|",
    ]
    counts = cohort["glycaemic_group"].value_counts(dropna=False)
    for group, meta in GROUP_META.items():
        lines.append(f"| `{group}` | {meta['label']} | {int(counts.get(group, 0))} |")
    missing_group = int(cohort["glycaemic_group"].isna().sum())
    lines.append(f"| *(missing)* | no group recorded | {missing_group} |")

    lines += [
        "",
        "## Missing values per column",
        "",
        "| Column | Missing | % of subjects |",
        "|---|---|---|",
    ]
    for column in cohort.columns:
        count = int(cohort[column].isna().sum())
        if count:
            lines.append(f"| `{column}` | {count} | {100 * count / len(cohort):.1f}% |")

    path = DOCS_DIR / "DATA_CLEANING_REPORT.md"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--raw-dir", type=Path, default=RAW_DIR, help="Directory holding the source files."
    )
    parser.add_argument(
        "--allow-checksum-mismatch",
        action="store_true",
        help="Proceed even if a source checksum differs from the audited version.",
    )
    args = parser.parse_args()

    print("=" * 78)
    print("Preparing clinical dataset")
    print("=" * 78)

    cohort_path = args.raw_dir / SOURCES["cohort"]["filename"]
    if not cohort_path.is_file():
        print(f"\nSource file not found: {cohort_path}")
        print("See data/README.md for setup instructions.")
        return 1

    resolved_sources: dict[str, Any] = {}
    for key, spec in SOURCES.items():
        path = args.raw_dir / spec["filename"]
        if not path.is_file():
            print(f"  note: optional source missing, skipping — {spec['filename']}")
            continue
        digest = sha256_of(path)
        if digest != spec["sha256"]:
            message = (
                f"Checksum mismatch for {spec['filename']}\n"
                f"  expected {spec['sha256']}\n  found    {digest}"
            )
            if not args.allow_checksum_mismatch:
                print(f"\n{message}\nRefusing to proceed. The audited profile describes "
                      "a different file.")
                return 1
            print(f"  WARNING: {message}")
        resolved_sources[key] = {**spec, "sha256": digest, "path": str(path)}

    ledger = Ledger()
    print("\nCohort file:")
    cohort = load_cohort(cohort_path, ledger)

    dfu_info = None
    dfu_path = args.raw_dir / SOURCES["dfu_trial"]["filename"]
    if dfu_path.is_file():
        print("\nSecond file:")
        dfu_info = profile_dfu_trial(dfu_path, ledger)

    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    out_csv = PROCESSED_DIR / "cohort.csv"
    cohort.to_csv(out_csv, index=False)

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    # Aggregate-only summary: safe to commit, unlike the row-level table.
    summary = {
        "generated_at": datetime.now(UTC).isoformat(),
        "sources": {
            key: {k: v for k, v in entry.items() if k != "path"}
            for key, entry in resolved_sources.items()
        },
        "dfu_trial": dfu_info,
        "cohort": {
            "subjects": int(len(cohort)),
            "columns": [str(c) for c in cohort.columns],
            "group_counts": {
                str(k): int(v)
                for k, v in cohort["glycaemic_group"].value_counts(dropna=False).items()
            },
            "missing_per_column": {
                str(c): int(cohort[c].isna().sum())
                for c in cohort.columns
                if cohort[c].isna().any()
            },
            "complete_cases": int((cohort.isna().sum(axis=1) == 0).sum()),
        },
        "cleaning_operations": ledger.entries,
    }
    (REPORT_DIR / "dataset_preparation.json").write_text(
        json.dumps(summary, indent=2, default=str), encoding="utf-8"
    )

    report_path = write_cleaning_report(ledger, cohort, resolved_sources)

    print()
    print("=" * 78)
    print(f"  analysis table : {out_csv.relative_to(REPO_ROOT)}  "
          f"({len(cohort)} subjects x {len(cohort.columns)} columns)")
    print(f"  cleaning report: {report_path.relative_to(REPO_ROOT)}")
    print(f"  summary json   : {(REPORT_DIR / 'dataset_preparation.json').relative_to(REPO_ROOT)}")
    print("=" * 78)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
