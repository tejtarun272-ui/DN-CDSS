#!/usr/bin/env python
"""Validate the annotated dataset and materialise train/dev/test splits.

Usage
-----
::

    python ml/scripts/build_dataset.py
    python ml/scripts/build_dataset.py --validate-concepts   # also check the DB

What it validates
-----------------
* every gold mention occurs literally in its example text (offsets are resolved,
  never hand-written);
* no duplicate example ids;
* every ``expected_indicator`` exists in the active decision ruleset;
* with ``--validate-concepts``, every gold ``concept`` key exists in the
  terminology tables.

Splits are assigned by hashing the example id, so they are stable as the dataset
grows and reproducible on any machine without storing a random seed.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from typing import Any

from _common import (
    SPLITS_DIR,
    SPLIT_RATIOS,
    load_raw_examples,
    print_header,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--validate-concepts",
        action="store_true",
        help="Check gold concept keys against the terminology in the database.",
    )
    args = parser.parse_args()

    print_header("Dataset build")

    examples, metadata = load_raw_examples()
    print(f"  loaded            : {len(examples)} examples")
    print(f"  dataset version   : {metadata['dataset_version']}")
    print(f"  schema version    : {metadata['annotation_schema_version']}")
    print(f"  annotator         : {metadata['annotator']}")
    print(f"  provenance        : {metadata['provenance']}")

    problems: list[str] = []

    # ---- ruleset indicator validation ----------------------------------
    known_indicators: set[str] = set()
    known_bands: set[str] = set()
    try:
        from app.core.config import get_settings
        from app.nlp.resources import load_yaml

        settings = get_settings()
        ruleset = load_yaml(settings.decision_rules_path)
        known_indicators = {
            str(item.get("key")) for item in (ruleset.get("indicators") or [])
        }
        known_bands = {
            str(item.get("key")) for item in (ruleset.get("evidence_strength_bands") or [])
        }
        print(f"  ruleset indicators: {len(known_indicators)} (from {settings.decision_rules_path.name})")
    except Exception as exc:  # noqa: BLE001 - validation is best-effort here
        problems.append(f"could not read the decision ruleset for validation: {exc}")

    if known_indicators:
        for example in examples:
            for indicator in example.expected_indicators:
                if indicator not in known_indicators:
                    problems.append(
                        f"{example.id}: expected_indicator {indicator!r} is not defined in the ruleset"
                    )
    if known_bands:
        for example in examples:
            if example.expected_band and example.expected_band not in known_bands:
                problems.append(
                    f"{example.id}: expected_band {example.expected_band!r} is not a ruleset band"
                )

    # ---- concept validation (optional, needs the database) --------------
    if args.validate_concepts:
        try:
            from sqlalchemy import select

            from app.db.models import TerminologyConcept
            from app.db.session import session_scope

            with session_scope() as session:
                known_concepts = {
                    key for (key,) in session.execute(select(TerminologyConcept.concept_key)).all()
                }
            print(f"  terminology       : {len(known_concepts)} concepts in database")
            for example in examples:
                for entity in example.entities:
                    if entity.concept_key and entity.concept_key not in known_concepts:
                        problems.append(
                            f"{example.id}: concept {entity.concept_key!r} is not in the terminology"
                        )
        except Exception as exc:  # noqa: BLE001
            problems.append(f"concept validation skipped: {exc}")

    # ---- report ---------------------------------------------------------
    by_split = Counter(example.split for example in examples)
    by_language = Counter(example.language for example in examples)
    by_band = Counter(example.expected_band for example in examples)
    entity_types = Counter(
        entity.entity_type for example in examples for entity in example.entities
    )
    tags = Counter(tag for example in examples for tag in example.tags)
    negated = sum(1 for e in examples for entity in e.entities if entity.negated)

    print("-" * 78)
    print("Composition")
    print(f"  splits            : {dict(sorted(by_split.items()))}  (target {SPLIT_RATIOS})")
    print(f"  languages         : {dict(sorted(by_language.items()))}")
    print(f"  expected bands    : {dict(sorted(by_band.items()))}")
    print(f"  gold entities     : {sum(entity_types.values())}")
    print(f"  entity types      : {dict(sorted(entity_types.items()))}")
    print(f"  negated mentions  : {negated}")
    print(f"  distinct tags     : {len(tags)}")

    if problems:
        print("-" * 78)
        print(f"VALIDATION FAILED ({len(problems)} problem(s)):")
        for problem in problems:
            print(f"  - {problem}")
        return 2

    # ---- write splits ---------------------------------------------------
    SPLITS_DIR.mkdir(parents=True, exist_ok=True)
    written: dict[str, int] = {}
    for split in SPLIT_RATIOS:
        rows = [example for example in examples if example.split == split]
        path = SPLITS_DIR / f"{split}.jsonl"
        with path.open("w", encoding="utf-8") as handle:
            for example in rows:
                handle.write(json.dumps(example.to_dict(), ensure_ascii=False) + "\n")
        written[split] = len(rows)
        print(f"  wrote {path.relative_to(SPLITS_DIR.parents[2])}: {len(rows)} examples")

    manifest: dict[str, Any] = {
        **metadata,
        "total_examples": len(examples),
        "splits": written,
        "split_ratios": SPLIT_RATIOS,
        "split_assignment": "sha256(example_id) mapped onto the ratio intervals",
        "languages": dict(sorted(by_language.items())),
        "entity_types": dict(sorted(entity_types.items())),
        "expected_bands": dict(sorted(by_band.items())),
        "tags": dict(sorted(tags.items())),
    }
    manifest_path = SPLITS_DIR / "manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(f"  wrote manifest    : {manifest_path.name}")
    print("=" * 78)
    print("Dataset build OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
