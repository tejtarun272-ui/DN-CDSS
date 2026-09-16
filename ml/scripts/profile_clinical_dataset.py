"""Profile the provided clinical spreadsheets WITHOUT modifying them.

Phase 1 of dataset integration: find out what is actually there before writing any
integration code. Reads only; never writes to the source files.

Spreadsheets authored by clinicians for their own analysis are not tidy datasets.
They typically contain the patient table plus several pasted analysis blocks -
significance legends, group means, p-values - in the same sheet. A naive
`pd.read_excel` therefore reports a row count that is mostly not patients, which
is exactly the kind of number that gets copied into a report as "n=94".

This script separates the two, so the audit reports the real patient count.

Usage:
    python ml/scripts/profile_clinical_dataset.py <file.xlsx> [more.xlsx ...]
    python ml/scripts/profile_clinical_dataset.py --json out.json <file.xlsx>
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

import pandas as pd


def file_digest(path: Path) -> str:
    """SHA-256 of the source file, so a profile can be tied to an exact version."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(65536), b""):
            digest.update(block)
    return digest.hexdigest()


def looks_like_header_row(row: pd.Series) -> bool:
    """True when a row looks like column names rather than data.

    Clinician spreadsheets often start with a title row, so the real header sits
    one or more rows down and pandas labels everything ``Unnamed: N``.
    """
    values = [str(v).strip() for v in row.tolist() if str(v).strip() not in ("", "nan")]
    if len(values) < 4:
        return False
    # Header cells are short labels and mostly non-numeric.
    numeric = sum(1 for v in values if v.replace(".", "", 1).replace("-", "", 1).isdigit())
    return numeric <= 1 and all(len(v) <= 40 for v in values)


def find_header_row(frame: pd.DataFrame, limit: int = 6) -> int | None:
    for index in range(min(limit, len(frame))):
        if looks_like_header_row(frame.iloc[index]):
            return index
    return None


def profile_column(series: pd.Series) -> dict[str, Any]:
    non_null = series.dropna()
    profile: dict[str, Any] = {
        "dtype": str(series.dtype),
        "non_null": int(non_null.size),
        "missing": int(series.isna().sum()),
        "unique": int(non_null.nunique()),
    }
    # Try a numeric reading even for object columns: clinician sheets mix numbers
    # with notes like "132" and "not done" in the same column.
    numeric = pd.to_numeric(non_null, errors="coerce").dropna()
    if numeric.size and numeric.size >= max(1, int(0.6 * non_null.size)):
        profile["numeric_like"] = True
        profile["numeric_count"] = int(numeric.size)
        profile["min"] = float(numeric.min())
        profile["max"] = float(numeric.max())
        profile["mean"] = round(float(numeric.mean()), 4)
        profile["median"] = float(numeric.median())
    else:
        profile["numeric_like"] = False
        counts = non_null.astype(str).str.strip().value_counts()
        profile["values"] = {str(k): int(v) for k, v in counts.head(12).items()}
    return profile


def split_patient_block(frame: pd.DataFrame, id_column: str) -> tuple[pd.DataFrame, int]:
    """Rows that are actual records, and the count of trailing non-record rows.

    A record is a row with a parseable identifier in the ID column. Analysis blocks
    pasted below the table have no identifier, which is what separates them.
    """
    ids = pd.to_numeric(frame[id_column], errors="coerce")
    is_record = ids.notna()
    if not is_record.any():
        return frame.iloc[0:0], len(frame)
    last = int(is_record[::-1].idxmax()) if is_record.any() else 0
    # Keep only rows up to the final identified record, then drop unidentified rows
    # inside that range (blank separator rows).
    head = frame.loc[:last]
    records = head[pd.to_numeric(head[id_column], errors="coerce").notna()]
    return records, len(frame) - len(records)


def profile_sheet(path: Path, sheet_name: str) -> dict[str, Any]:
    raw = pd.read_excel(path, sheet_name=sheet_name, header=None, engine="openpyxl")
    report: dict[str, Any] = {
        "sheet": sheet_name,
        "raw_shape": [int(raw.shape[0]), int(raw.shape[1])],
    }
    if raw.empty:
        report["empty"] = True
        return report

    header_index = find_header_row(raw)
    report["detected_header_row"] = header_index
    if header_index is None:
        report["note"] = "No header row detected; reporting positional columns only."
        report["columns"] = {
            f"col_{i}": profile_column(raw.iloc[:, i]) for i in range(raw.shape[1])
        }
        return report

    frame = pd.read_excel(
        path, sheet_name=sheet_name, header=header_index, engine="openpyxl"
    )
    frame = frame.dropna(axis=1, how="all")
    report["columns_after_header"] = [str(c) for c in frame.columns]

    # The first column with a mostly-integer sequence is the record identifier.
    id_column = None
    for column in frame.columns:
        numeric = pd.to_numeric(frame[column], errors="coerce").dropna()
        if numeric.size >= 5 and (numeric == numeric.astype(int)).all():
            id_column = column
            break
    report["detected_id_column"] = str(id_column) if id_column is not None else None

    if id_column is not None:
        records, discarded = split_patient_block(frame, id_column)
        report["record_rows"] = int(len(records))
        report["non_record_rows"] = int(discarded)
        report["duplicate_ids"] = int(
            pd.to_numeric(records[id_column], errors="coerce").duplicated().sum()
        )
        target = records
    else:
        report["record_rows"] = None
        target = frame

    report["columns"] = {
        str(column): profile_column(target[column]) for column in target.columns
    }
    report["fully_empty_columns"] = [
        str(column) for column in target.columns if target[column].isna().all()
    ]
    return report


def profile_file(path: Path) -> dict[str, Any]:
    book = pd.ExcelFile(path, engine="openpyxl")
    return {
        "file": path.name,
        "absolute_path": str(path),
        "size_bytes": path.stat().st_size,
        "sha256": file_digest(path),
        "sheets": [profile_sheet(path, name) for name in book.sheet_names],
        "sheet_names": list(book.sheet_names),
    }


def render(report: dict[str, Any]) -> None:
    print("=" * 78)
    print(f"FILE: {report['file']}")
    print(f"  size   : {report['size_bytes']:,} bytes")
    print(f"  sha256 : {report['sha256']}")
    print(f"  sheets : {report['sheet_names']}")
    print("=" * 78)

    for sheet in report["sheets"]:
        print()
        print(f"-- sheet {sheet['sheet']!r}: raw shape {sheet['raw_shape']}")
        if sheet.get("empty"):
            print("   EMPTY sheet")
            continue
        print(f"   header row detected at index : {sheet.get('detected_header_row')}")
        print(f"   identifier column            : {sheet.get('detected_id_column')}")
        records = sheet.get("record_rows")
        if records is not None:
            print(f"   ACTUAL RECORD ROWS           : {records}")
            print(f"   non-record rows in sheet     : {sheet.get('non_record_rows')}"
                  "   (blank separators + pasted analysis blocks)")
            print(f"   duplicate identifiers        : {sheet.get('duplicate_ids')}")
        if sheet.get("fully_empty_columns"):
            print(f"   fully empty columns          : {sheet['fully_empty_columns']}")

        print()
        print(f"   {'column':26s} {'dtype':9s} {'n':>4s} {'miss':>5s} {'uniq':>5s}  summary")
        print("   " + "-" * 88)
        for name, profile in sheet["columns"].items():
            if profile["numeric_like"]:
                summary = (
                    f"num range {profile['min']:g}..{profile['max']:g} "
                    f"mean {profile['mean']:g}"
                )
            else:
                items = list(profile.get("values", {}).items())[:5]
                summary = ", ".join(f"{k}={v}" for k, v in items)
            print(
                f"   {name[:26]:26s} {profile['dtype'][:9]:9s} {profile['non_null']:4d} "
                f"{profile['missing']:5d} {profile['unique']:5d}  {summary[:58]}"
            )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="+", type=Path)
    parser.add_argument("--json", type=Path, help="Write the full profile as JSON.")
    args = parser.parse_args()

    reports = []
    for path in args.paths:
        if not path.is_file():
            print(f"NOT FOUND: {path}", file=sys.stderr)
            return 1
        report = profile_file(path)
        reports.append(report)
        render(report)

    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(reports, indent=2, default=str), encoding="utf-8")
        print()
        print(f"JSON profile written to {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
