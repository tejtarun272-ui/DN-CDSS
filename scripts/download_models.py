#!/usr/bin/env python
"""Pre-download the configured transformer weights.

Usage
-----
::

    python scripts/download_models.py              # models the running config needs
    python scripts/download_models.py --all        # also the supervised NER base model
    python scripts/download_models.py --check      # report cache state, download nothing

Why this exists
---------------
The first analysis request on a cold cache also downloads ~470 MB of weights, which
makes that request take tens of seconds. Running this once up front moves that cost
somewhere visible, and gives a clear error if the machine has no network access
rather than surfacing it as an HTTP 503 later.

By default it fetches only what the *current* configuration actually uses. The
clinical base model (~950 MB) is only needed if you intend to fine-tune the
supervised backend, so it is behind ``--all``.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import get_settings  # noqa: E402
from app.core.logging import configure_logging  # noqa: E402


def describe_cache(settings) -> str:
    return str(settings.model_cache_dir) if settings.model_cache_dir else "default (~/.cache/huggingface)"


def is_cached(model_name: str, settings) -> bool:
    """True when the tokenizer and weights resolve without network access."""
    from transformers import AutoModel, AutoTokenizer

    kwargs = {"local_files_only": True}
    if settings.model_cache_dir is not None:
        kwargs["cache_dir"] = str(settings.model_cache_dir)
    try:
        AutoTokenizer.from_pretrained(model_name, **kwargs)
        AutoModel.from_pretrained(model_name, **kwargs)
    except Exception:  # noqa: BLE001 - any failure means "not usable offline"
        return False
    return True


def download(model_name: str, revision: str | None, settings) -> tuple[bool, str]:
    from transformers import AutoModel, AutoTokenizer

    kwargs = {}
    if revision:
        kwargs["revision"] = revision
    if settings.model_cache_dir is not None:
        kwargs["cache_dir"] = str(settings.model_cache_dir)

    started = time.perf_counter()
    try:
        AutoTokenizer.from_pretrained(model_name, **kwargs)
        model = AutoModel.from_pretrained(model_name, **kwargs)
    except Exception as exc:  # noqa: BLE001 - CLI boundary
        return False, f"{type(exc).__name__}: {exc}"
    parameters = sum(parameter.numel() for parameter in model.parameters())
    elapsed = time.perf_counter() - started
    return True, f"{parameters / 1e6:.1f}M parameters in {elapsed:.1f}s"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--all",
        action="store_true",
        help="Also download the clinical base model used for supervised fine-tuning.",
    )
    parser.add_argument(
        "--check", action="store_true", help="Report cache state without downloading."
    )
    args = parser.parse_args()

    settings = get_settings()
    configure_logging(settings)

    targets: list[tuple[str, str, str | None]] = [
        ("retrieval", settings.retrieval_model_name, settings.retrieval_model_revision),
    ]
    if settings.effective_concept_model_name != settings.retrieval_model_name:
        targets.append(
            ("concept", settings.effective_concept_model_name, None)
        )
    if args.all:
        targets.append(
            ("clinical", settings.clinical_model_name, settings.clinical_model_revision)
        )

    print("=" * 78)
    print("Model download")
    print("=" * 78)
    print(f"  cache directory : {describe_cache(settings)}")
    print(f"  offline mode    : {settings.model_offline}")
    print(f"  targets         : {len(targets)}")
    if not args.all:
        print(
            f"  note            : the clinical base model "
            f"({settings.clinical_model_name}) is skipped; pass --all if you intend "
            "to fine-tune the supervised backend."
        )
    print("-" * 78)

    failures = 0
    for role, model_name, revision in targets:
        cached = is_cached(model_name, settings)
        if args.check:
            print(f"  {role:<10} {model_name}\n             cached: {'yes' if cached else 'NO'}")
            continue
        if cached:
            print(f"  {role:<10} {model_name}\n             already cached, skipping")
            continue
        print(f"  {role:<10} {model_name}\n             downloading...", flush=True)
        ok, detail = download(model_name, revision, settings)
        if ok:
            print(f"             done: {detail}")
        else:
            print(f"             FAILED: {detail}")
            failures += 1

    print("=" * 78)
    if args.check:
        print("Check complete.")
        return 0
    if failures:
        print(f"{failures} download(s) failed. Check network access and model names.")
        return 2
    print("All required models are available locally.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
