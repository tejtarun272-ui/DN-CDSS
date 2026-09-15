#!/usr/bin/env python
"""Fine-tune a token-classification (BIO NER) model for clinical entities.

Usage
-----
::

    python ml/scripts/train_ner.py                       # defaults
    python ml/scripts/train_ner.py --epochs 12 --lr 3e-5
    python ml/scripts/train_ner.py --output ml/artifacts/ner-muril

Then enable the supervised backend::

    # in .env
    CLINICAL_MODEL_LOCAL_PATH=./ml/artifacts/ner-muril
    EXTRACTION_BACKEND=token_classification    # or hybrid

Why MuRIL is the base model here
--------------------------------
The zero-shot grounding backend uses a contrastively trained sentence encoder,
because raw masked-LM embeddings are too anisotropic for similarity. Supervised
token classification has the opposite requirement: it needs a good *tokenizer* and
good contextual token representations, and it learns its own decision boundary, so
anisotropy is irrelevant. MuRIL is pretrained on Devanagari **and** romanised
Indic text and tokenises Hindi and Hinglish as whole words, which is exactly what
BIO tagging over this data needs.

Honest expectations
-------------------
The seed dataset is small (order 10^2 examples, author-constructed). A model
trained on it will overfit and must not be presented as a validated clinical NER
system. Its purpose is to make the supervised path *real and runnable*, so the two
extraction strategies can be compared on identical inputs with
``ml/scripts/evaluate_ner.py --backend token_classification``.

The script writes a training report next to the checkpoint, including the label
set, per-epoch losses and dev metrics, so a run is reproducible and reportable.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from _common import GoldExample, REPO_ROOT, load_split, print_header, write_report

#: Entity types the tagger learns. DURATION and ONSET are deliberately excluded:
#: they are produced by the deterministic compositional parser, which recovers the
#: *value* as well as the span, and a tagger cannot.
TAGGED_ENTITY_TYPES = [
    "SYMPTOM",
    "BODY_LOCATION",
    "SEVERITY",
    "FREQUENCY",
    "TEMPORAL_PATTERN",
    "RISK_FACTOR",
    "MEDICAL_HISTORY",
    "AGGRAVATING_FACTOR",
    "RELIEVING_FACTOR",
    "RED_FLAG",
]


def build_label_list() -> list[str]:
    """``O`` plus ``B-``/``I-`` for each tagged type."""
    labels = ["O"]
    for entity_type in TAGGED_ENTITY_TYPES:
        labels.extend([f"B-{entity_type}", f"I-{entity_type}"])
    return labels


def encode_example(
    example: GoldExample,
    tokenizer: Any,
    label_to_id: dict[str, int],
    max_length: int,
) -> dict[str, Any] | None:
    """Tokenise and project character-level gold spans onto subword labels.

    Uses ``return_offsets_mapping`` so alignment is exact. Subword tokens whose
    character span falls inside a gold entity get ``I-``, and the first such token
    gets ``B-``. Special tokens get ``-100``, the ignore index for the loss.
    """
    encoding = tokenizer(
        example.text,
        return_offsets_mapping=True,
        truncation=True,
        max_length=max_length,
    )
    offsets = encoding["offset_mapping"]
    labels: list[int] = []

    spans = [
        (entity.char_start, entity.char_end, entity.entity_type)
        for entity in example.entities
        if entity.entity_type in TAGGED_ENTITY_TYPES
    ]
    spans.sort()
    started: set[tuple[int, int]] = set()

    for start, end in offsets:
        if start == end:  # special token
            labels.append(-100)
            continue
        assigned = "O"
        for span_start, span_end, entity_type in spans:
            if start >= span_start and end <= span_end:
                key = (span_start, span_end)
                if key in started:
                    assigned = f"I-{entity_type}"
                else:
                    assigned = f"B-{entity_type}"
                    started.add(key)
                break
        labels.append(label_to_id[assigned])

    if all(label in (-100, label_to_id["O"]) for label in labels) and spans:
        # Alignment produced nothing despite annotations: skip rather than train
        # on a silently empty target.
        return None

    encoding.pop("offset_mapping")
    encoding["labels"] = labels
    return dict(encoding)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--epochs", type=int, default=10)
    parser.add_argument("--lr", type=float, default=5e-5)
    parser.add_argument("--batch-size", type=int, default=8)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument(
        "--output",
        default="ml/artifacts/ner-clinical",
        help="Directory for the fine-tuned checkpoint (relative to the repo root).",
    )
    parser.add_argument(
        "--base-model",
        default="",
        help="Override CLINICAL_MODEL_NAME for this run.",
    )
    args = parser.parse_args()

    import numpy as np
    import torch
    from torch.utils.data import DataLoader
    from transformers import (
        AutoModelForTokenClassification,
        AutoTokenizer,
        DataCollatorForTokenClassification,
        get_linear_schedule_with_warmup,
    )

    from app.core.config import get_settings
    from app.core.logging import configure_logging
    from app.nlp.encoder import _resolve_device

    configure_logging()
    settings = get_settings()
    base_model = args.base_model or settings.clinical_model_name
    output_dir = (REPO_ROOT / args.output).resolve()

    print_header("Token-classification fine-tuning")
    print(f"  base model : {base_model}")
    print(f"  output     : {output_dir}")
    print(f"  epochs     : {args.epochs}   lr={args.lr}   batch={args.batch_size}")

    torch.manual_seed(args.seed)
    np.random.seed(args.seed)

    labels = build_label_list()
    label_to_id = {label: index for index, label in enumerate(labels)}
    id_to_label = {index: label for label, index in label_to_id.items()}
    print(f"  labels     : {len(labels)} ({len(TAGGED_ENTITY_TYPES)} entity types)")

    train_examples = load_split("train")
    dev_examples = load_split("dev")

    load_kwargs: dict[str, Any] = {}
    if settings.model_cache_dir is not None:
        load_kwargs["cache_dir"] = str(settings.model_cache_dir)
    if settings.clinical_model_revision:
        load_kwargs["revision"] = settings.clinical_model_revision

    tokenizer = AutoTokenizer.from_pretrained(base_model, **load_kwargs)
    model = AutoModelForTokenClassification.from_pretrained(
        base_model,
        num_labels=len(labels),
        id2label=id_to_label,
        label2id=label_to_id,
        **load_kwargs,
    )

    max_length = settings.clinical_model_max_length
    train_features = [
        feature
        for example in train_examples
        if (feature := encode_example(example, tokenizer, label_to_id, max_length))
    ]
    dev_features = [
        feature
        for example in dev_examples
        if (feature := encode_example(example, tokenizer, label_to_id, max_length))
    ]
    print(f"  train      : {len(train_features)} usable of {len(train_examples)}")
    print(f"  dev        : {len(dev_features)} usable of {len(dev_examples)}")

    if not train_features:
        print("No usable training features; aborting.")
        return 2

    device = _resolve_device(settings.model_device)
    model.to(device)
    collator = DataCollatorForTokenClassification(tokenizer=tokenizer)
    train_loader = DataLoader(
        train_features, batch_size=args.batch_size, shuffle=True, collate_fn=collator
    )
    dev_loader = DataLoader(
        dev_features, batch_size=args.batch_size, shuffle=False, collate_fn=collator
    )

    optimizer = torch.optim.AdamW(model.parameters(), lr=args.lr)
    total_steps = max(1, len(train_loader) * args.epochs)
    scheduler = get_linear_schedule_with_warmup(
        optimizer, num_warmup_steps=int(0.1 * total_steps), num_training_steps=total_steps
    )

    def evaluate_dev() -> dict[str, float]:
        """Token-level micro P/R/F1 over non-``O`` labels."""
        if not dev_features:
            return {}
        model.eval()
        true_positive = false_positive = false_negative = 0
        total_loss = 0.0
        with torch.inference_mode():
            for batch in dev_loader:
                batch = {key: value.to(device) for key, value in batch.items()}
                output = model(**batch)
                total_loss += float(output.loss)
                predictions = output.logits.argmax(dim=-1)
                gold = batch["labels"]
                mask = gold != -100
                for predicted_label, gold_label in zip(
                    predictions[mask].tolist(), gold[mask].tolist()
                ):
                    predicted_entity = predicted_label != label_to_id["O"]
                    gold_entity = gold_label != label_to_id["O"]
                    if predicted_entity and gold_entity and predicted_label == gold_label:
                        true_positive += 1
                    elif predicted_entity and not (gold_entity and predicted_label == gold_label):
                        false_positive += 1
                    if gold_entity and predicted_label != gold_label:
                        false_negative += 1
        precision = (
            true_positive / (true_positive + false_positive)
            if (true_positive + false_positive)
            else 0.0
        )
        recall = (
            true_positive / (true_positive + false_negative)
            if (true_positive + false_negative)
            else 0.0
        )
        f1 = 2 * precision * recall / (precision + recall) if (precision + recall) else 0.0
        return {
            "loss": round(total_loss / max(1, len(dev_loader)), 4),
            "precision": round(precision, 4),
            "recall": round(recall, 4),
            "f1": round(f1, 4),
        }

    history: list[dict[str, Any]] = []
    print("-" * 78)
    for epoch in range(1, args.epochs + 1):
        model.train()
        epoch_loss = 0.0
        for batch in train_loader:
            batch = {key: value.to(device) for key, value in batch.items()}
            optimizer.zero_grad()
            output = model(**batch)
            output.loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            optimizer.step()
            scheduler.step()
            epoch_loss += float(output.loss)
        train_loss = epoch_loss / max(1, len(train_loader))
        dev_metrics = evaluate_dev()
        history.append({"epoch": epoch, "train_loss": round(train_loss, 4), **dev_metrics})
        rendered = " ".join(f"{key}={value}" for key, value in dev_metrics.items())
        print(f"  epoch {epoch:>2}/{args.epochs}  train_loss={train_loss:.4f}  {rendered}")

    output_dir.mkdir(parents=True, exist_ok=True)
    model.save_pretrained(output_dir)
    tokenizer.save_pretrained(output_dir)

    training_report: dict[str, Any] = {
        "base_model": base_model,
        "output_dir": str(output_dir),
        "labels": labels,
        "tagged_entity_types": TAGGED_ENTITY_TYPES,
        "hyperparameters": {
            "epochs": args.epochs,
            "learning_rate": args.lr,
            "batch_size": args.batch_size,
            "seed": args.seed,
            "max_length": max_length,
            "device": device,
        },
        "dataset": {
            "train_examples": len(train_examples),
            "train_features": len(train_features),
            "dev_examples": len(dev_examples),
            "dev_features": len(dev_features),
            "provenance": "author-constructed; not real clinical data",
        },
        "history": history,
        "final_dev_metrics": history[-1] if history else {},
        "caveat": (
            "Trained on a small author-constructed dataset. Overfitting is expected; "
            "these figures are not evidence of clinical validity."
        ),
    }
    (output_dir / "training_report.json").write_text(
        json.dumps(training_report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    write_report("ner_training", training_report)

    print("=" * 78)
    print(f"Checkpoint saved to {output_dir}")
    print("Enable it with:")
    print(f"  CLINICAL_MODEL_LOCAL_PATH={Path(args.output)}")
    print("  EXTRACTION_BACKEND=token_classification   # or hybrid")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
