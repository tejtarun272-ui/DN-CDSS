"""Shared helpers for the ML scripts.

Kept separate so every script resolves paths, loads the dataset and writes report
files in exactly the same way. Reports are JSON with a fixed envelope
(``generated_at``, ``dataset``, ``configuration``, ``metrics``) so the API can
surface any of them without special-casing.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import platform
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

DATA_DIR = REPO_ROOT / "ml" / "data"
RAW_DIR = DATA_DIR / "raw"
SPLITS_DIR = DATA_DIR / "splits"
REPORTS_DIR = REPO_ROOT / "ml" / "reports"

#: Deterministic split proportions. Assignment is by a hash of the example id, so
#: the same example always lands in the same split regardless of file order or
#: how many examples are added later - a property random shuffling does not have.
SPLIT_RATIOS: dict[str, float] = {"train": 0.6, "dev": 0.2, "test": 0.2}


@dataclass(slots=True)
class GoldEntity:
    """One annotated mention with resolved character offsets."""

    mention: str
    entity_type: str
    char_start: int
    char_end: int
    concept_key: str | None = None
    negated: bool = False
    optional: bool = False
    duration_days: float | None = None
    onset: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "mention": self.mention,
            "entity_type": self.entity_type,
            "char_start": self.char_start,
            "char_end": self.char_end,
            "concept_key": self.concept_key,
            "negated": self.negated,
            "optional": self.optional,
            "duration_days": self.duration_days,
            "onset": self.onset,
        }


@dataclass(slots=True)
class GoldExample:
    """One annotated example."""

    id: str
    text: str
    language: str
    entities: list[GoldEntity] = field(default_factory=list)
    expected_indicators: list[str] = field(default_factory=list)
    expected_band: str = ""
    tags: list[str] = field(default_factory=list)
    exclude_from_ner: bool = False
    split: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "text": self.text,
            "language": self.language,
            "split": self.split,
            "tags": self.tags,
            "exclude_from_ner": self.exclude_from_ner,
            "entities": [entity.to_dict() for entity in self.entities],
            "expected_indicators": self.expected_indicators,
            "expected_band": self.expected_band,
        }


def assign_split(example_id: str) -> str:
    """Deterministically map an id to a split."""
    digest = hashlib.sha256(example_id.encode("utf-8")).hexdigest()
    position = int(digest[:8], 16) / 0xFFFFFFFF
    cumulative = 0.0
    for name, ratio in SPLIT_RATIOS.items():
        cumulative += ratio
        if position < cumulative:
            return name
    return "test"


def load_raw_examples(path: Path | None = None) -> tuple[list[GoldExample], dict[str, Any]]:
    """Parse the annotated YAML and resolve mention offsets.

    Raises ``ValueError`` when a mention cannot be located, which is the guard
    that keeps the annotation honest: a typo in a gold mention becomes a hard
    failure rather than a silently missing label.
    """
    import yaml

    path = path or (RAW_DIR / "constructed_examples.yaml")
    if not path.exists():
        msg = f"Annotated dataset not found: {path}"
        raise FileNotFoundError(msg)

    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    metadata = {
        "dataset_version": document.get("dataset_version", "unknown"),
        "annotation_schema_version": document.get("annotation_schema_version", "unknown"),
        "annotator": document.get("annotator", "unknown"),
        "source_file": path.name,
        "provenance": (
            "Constructed by the project author. Not real clinical data. "
            "See ml/data/raw/constructed_examples.yaml and docs/DATASET.md."
        ),
    }

    examples: list[GoldExample] = []
    for entry in document.get("examples") or []:
        example_id = str(entry["id"])
        text = str(entry["text"])
        entities: list[GoldEntity] = []
        cursor_used: list[tuple[int, int]] = []

        for raw in entry.get("entities") or []:
            mention = str(raw["mention"])
            # Find the first occurrence not already claimed by another gold
            # entity, so a word repeated in one sentence gets distinct offsets.
            start = -1
            search_from = 0
            while True:
                candidate = text.find(mention, search_from)
                if candidate == -1:
                    break
                end = candidate + len(mention)
                if not any(candidate < used_end and end > used_start for used_start, used_end in cursor_used):
                    start = candidate
                    break
                search_from = candidate + 1
            if start == -1:
                start = text.find(mention)
            if start == -1:
                msg = (
                    f"Gold mention {mention!r} does not occur in example {example_id!r}. "
                    "Fix the annotation; offsets are resolved from the text, never guessed."
                )
                raise ValueError(msg)
            end = start + len(mention)
            cursor_used.append((start, end))
            entities.append(
                GoldEntity(
                    mention=mention,
                    entity_type=str(raw["type"]).upper(),
                    char_start=start,
                    char_end=end,
                    concept_key=(str(raw["concept"]) if raw.get("concept") else None),
                    negated=bool(raw.get("negated", False)),
                    optional=bool(raw.get("optional", False)),
                    duration_days=(
                        float(raw["duration_days"]) if raw.get("duration_days") is not None else None
                    ),
                    onset=(str(raw["onset"]) if raw.get("onset") else None),
                )
            )

        examples.append(
            GoldExample(
                id=example_id,
                text=text,
                language=str(entry.get("language", "unknown")),
                entities=entities,
                expected_indicators=[str(item) for item in (entry.get("expected_indicators") or [])],
                expected_band=str(entry.get("expected_band", "")),
                tags=[str(item) for item in (entry.get("tags") or [])],
                exclude_from_ner=bool(entry.get("exclude_from_ner", False)),
                split=assign_split(example_id),
            )
        )

    return examples, metadata


def load_split(name: str) -> list[GoldExample]:
    """Read a materialised split written by ``build_dataset.py``."""
    path = SPLITS_DIR / f"{name}.jsonl"
    if not path.exists():
        msg = (
            f"Split file not found: {path}. Run `python ml/scripts/build_dataset.py` first."
        )
        raise FileNotFoundError(msg)
    examples: list[GoldExample] = []
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            payload = json.loads(line)
            examples.append(
                GoldExample(
                    id=payload["id"],
                    text=payload["text"],
                    language=payload["language"],
                    entities=[
                        GoldEntity(
                            mention=item["mention"],
                            entity_type=item["entity_type"],
                            char_start=item["char_start"],
                            char_end=item["char_end"],
                            concept_key=item.get("concept_key"),
                            negated=bool(item.get("negated", False)),
                            optional=bool(item.get("optional", False)),
                            duration_days=item.get("duration_days"),
                            onset=item.get("onset"),
                        )
                        for item in payload.get("entities", [])
                    ],
                    expected_indicators=payload.get("expected_indicators", []),
                    expected_band=payload.get("expected_band", ""),
                    tags=payload.get("tags", []),
                    exclude_from_ner=bool(payload.get("exclude_from_ner", False)),
                    split=payload.get("split", name),
                )
            )
    return examples


def prf(true_positive: int, false_positive: int, false_negative: int) -> dict[str, float]:
    """Precision, recall and F1 with explicit zero handling.

    Returning 0.0 for an undefined metric (rather than raising or omitting it)
    keeps report shapes stable, and the supporting counts are always included so
    a 0.0 can be distinguished from "nothing to score".
    """
    precision = true_positive / (true_positive + false_positive) if (true_positive + false_positive) else 0.0
    recall = true_positive / (true_positive + false_negative) if (true_positive + false_negative) else 0.0
    f1 = (
        2 * precision * recall / (precision + recall)
        if (precision + recall) > 0
        else 0.0
    )
    return {
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1, 4),
        "true_positive": true_positive,
        "false_positive": false_positive,
        "false_negative": false_negative,
        "support": true_positive + false_negative,
    }


def environment_info() -> dict[str, Any]:
    """Recorded in every report so a result can be tied to its environment."""
    info: dict[str, Any] = {
        "python": platform.python_version(),
        "platform": platform.platform(),
    }
    try:
        import torch

        info["torch"] = torch.__version__
    except ImportError:  # pragma: no cover - torch is a hard dependency in practice
        info["torch"] = None
    try:
        import transformers

        info["transformers"] = transformers.__version__
    except ImportError:  # pragma: no cover
        info["transformers"] = None
    return info


def write_report(name: str, metrics: dict[str, Any], extra: dict[str, Any] | None = None) -> Path:
    """Write a report JSON with the standard envelope."""
    from app.core.config import get_settings

    settings = get_settings()
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    payload: dict[str, Any] = {
        "report": name,
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "environment": environment_info(),
        "configuration": settings.public_config(),
        "metrics": metrics,
    }
    if extra:
        payload.update(extra)
    path = REPORTS_DIR / f"{name}.json"
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def print_header(title: str) -> None:
    print("=" * 78)
    print(title)
    print("=" * 78)


__all__ = [
    "BACKEND_DIR",
    "DATA_DIR",
    "GoldEntity",
    "GoldExample",
    "RAW_DIR",
    "REPORTS_DIR",
    "REPO_ROOT",
    "SPLITS_DIR",
    "SPLIT_RATIOS",
    "assign_split",
    "environment_info",
    "load_raw_examples",
    "load_split",
    "prf",
    "print_header",
    "write_report",
]
