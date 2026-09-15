#!/usr/bin/env python
"""Ingest terminology, knowledge corpus and decision rules into the database.

Usage
-----
::

    python scripts/init_knowledge.py            # incremental (skips unchanged)
    python scripts/init_knowledge.py --reembed  # force re-embedding everything
    python scripts/init_knowledge.py --check    # validate YAML only, no writes

Run this after editing anything under ``knowledge/``. It is idempotent: rows are
upserted by their stable keys, and content-addressed hashes mean unchanged
documents are not re-chunked or re-embedded.

``--check`` is useful in CI and before committing: it validates the corpus,
terminology and ruleset (including that every document cites a declared source)
inside a transaction that is then rolled back.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import delete  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.core.errors import AppError  # noqa: E402
from app.core.logging import configure_logging, get_logger  # noqa: E402
from app.db.models import KnowledgeChunk, TerminologyVariant  # noqa: E402
from app.db.session import session_scope  # noqa: E402
from app.knowledge.loader import ingest_all  # noqa: E402
from app.knowledge.retriever import invalidate_vector_index  # noqa: E402
from app.nlp.terminology import invalidate_terminology_cache  # noqa: E402

logger = get_logger("scripts.init_knowledge")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--reembed",
        action="store_true",
        help="Discard stored embeddings so every chunk and variant is re-encoded.",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Validate resources without committing any change.",
    )
    args = parser.parse_args()

    settings = get_settings()
    configure_logging(settings)

    print("=" * 78)
    print("Knowledge base ingestion")
    print("=" * 78)
    print(f"  database         : {settings.redacted_database_url()}")
    print(f"  corpus dir       : {settings.knowledge_corpus_dir}")
    print(f"  terminology dir  : {settings.terminology_dir}")
    print(f"  rules file       : {settings.decision_rules_path}")
    print(f"  retrieval model  : {settings.retrieval_model_name}")
    print(f"  concept model    : {settings.effective_concept_model_name}")
    print(f"  mode             : {'check-only' if args.check else 'write'}")
    print("-" * 78)

    try:
        with session_scope(settings) as session:
            if args.reembed:
                # Clearing the embedding columns (not the rows) forces the loader
                # to re-encode while preserving ids and foreign keys.
                session.execute(
                    delete(KnowledgeChunk)
                )
                session.query(TerminologyVariant).update(
                    {
                        TerminologyVariant.embedding: None,
                        TerminologyVariant.embedding_model: None,
                        TerminologyVariant.embedding_dim: None,
                    },
                    synchronize_session=False,
                )
                session.flush()
                print("  cleared existing chunks and variant embeddings (--reembed)")

            report = ingest_all(session, settings)

            if args.check:
                session.rollback()
                print("  rolled back (check-only mode)")
    except AppError as exc:
        print("-" * 78)
        print(f"FAILED: {exc.technical_message}")
        if exc.detail:
            for key, value in exc.detail.items():
                print(f"    {key}: {value}")
        return 2
    except Exception as exc:  # noqa: BLE001 - CLI boundary
        print("-" * 78)
        print(f"FAILED: {type(exc).__name__}: {exc}")
        return 2

    invalidate_terminology_cache()
    invalidate_vector_index()

    print("-" * 78)
    print("Result")
    print(f"  corpus version       : {report.corpus_version}")
    print(f"  terminology version  : {report.terminology_version}")
    print(
        f"  documents            : {report.documents_created} created, "
        f"{report.documents_updated} updated, {report.documents_unchanged} unchanged"
    )
    print(f"  chunks               : {report.chunks_written} written, {report.chunks_embedded} embedded")
    print(
        f"  concepts             : {report.concepts_created} created, "
        f"{report.concepts_updated} updated"
    )
    print(
        f"  variants             : {report.variants_written} written, "
        f"{report.variants_embedded} embedded"
    )
    print(
        f"  rulesets             : {report.rulesets_created} created, "
        f"{report.rulesets_updated} updated"
    )
    if report.warnings:
        print(f"  warnings ({len(report.warnings)}):")
        for warning in report.warnings:
            print(f"    - {warning}")
    print("=" * 78)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
