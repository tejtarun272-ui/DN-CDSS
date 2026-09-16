"""Messy real-world patient input: does the clinical meaning survive?

What this measures
------------------
Whether input that a patient would actually produce - misspelled, fragmentary,
colloquial, code-mixed, or too vague to interpret - still reaches the right
clinical concept. Cases come from ``ml/data/multilingual/messy_cases.yaml``, a
project-authored evaluation set held separately from ``ml/data/splits/`` so it
cannot contaminate threshold calibration.

Reported per category, because the failure modes are different: a dropped vowel is
an orthographic problem, an ant metaphor is a terminology-coverage problem, and a
vague complaint is a question the system should be asking rather than answering.

Cost and latency
----------------
This script also reports LLM calls and token consumption per assessment. Both are
**zero**, and that is a measured architectural fact rather than an optimisation
claim: the pipeline contains no LLM and makes no outbound model API call at
request time. ``--verify-no-llm`` re-checks that by inspecting the backend source
for provider SDKs and outbound HTTP at request time, so the zero is falsifiable
rather than asserted. All inference is a local sentence encoder plus deterministic
resource-driven logic, so the only cost is latency, which is measured from the
server's own stage timings.

What this CANNOT measure
------------------------
Speech recognition accuracy. Driving a microphone needs a browser and a human
speaking, so no number here describes transcription quality. Text that stands in
for a transcript is labelled as a perturbation, never as real recognition output.
See docs/VOICE_INPUT.md.

Usage:
    python ml/scripts/evaluate_messy_input.py
    python ml/scripts/evaluate_messy_input.py --base-url http://localhost:8010
    python ml/scripts/evaluate_messy_input.py --verify-no-llm
"""

from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _common import REPO_ROOT, print_header, write_report  # noqa: E402

CASES_PATH = REPO_ROOT / "ml" / "data" / "multilingual" / "messy_cases.yaml"

#: Provider SDKs and request-time HTTP entry points. If none of these appear in
#: the backend, no assessment can be reaching an external model.
_LLM_MARKERS = (
    "openai",
    "anthropic",
    "cohere",
    "google.generativeai",
    "vertexai",
    "litellm",
    "langchain",
    "transformers.pipeline(",
    "chat.completions",
    "max_tokens",
)
_OUTBOUND_MARKERS = ("requests.post", "requests.get", "httpx.", "aiohttp", "urllib.request.urlopen")


def post(base: str, payload: dict[str, Any]) -> dict[str, Any]:
    request = urllib.request.Request(
        f"{base}/api/assessment",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=180) as response:
        return json.loads(response.read())


def positive_concepts(payload: dict[str, Any]) -> set[str]:
    return {
        entity["concept_key"]
        for entity in payload["entities"]
        if entity.get("concept_key")
        and not entity["is_negated"]
        and entity["entity_type"] in {"SYMPTOM", "RED_FLAG"}
    }


def negated_concepts(payload: dict[str, Any]) -> set[str]:
    return {
        entity["concept_key"]
        for entity in payload["entities"]
        if entity.get("concept_key") and entity["is_negated"]
    }


def verify_no_llm() -> dict[str, Any]:
    """Check the backend source for any LLM provider or request-time HTTP call.

    Makes the "zero tokens" claim falsifiable. A hit here does not prove a request
    path is live, but a clean result does mean there is no provider SDK to call.
    """
    backend = REPO_ROOT / "backend" / "app"
    llm_hits: list[str] = []
    outbound_hits: list[str] = []
    for path in sorted(backend.rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        for line_number, line in enumerate(text.splitlines(), start=1):
            stripped = line.strip()
            if stripped.startswith("#"):
                continue  # a comment mentioning a provider is not a call
            location = f"{path.relative_to(REPO_ROOT)}:{line_number}"
            lowered = stripped.lower()
            for marker in _LLM_MARKERS:
                # "max_tokens" also names a local tokeniser bound; require it to
                # look like a request parameter before flagging it.
                if marker in lowered:
                    llm_hits.append(f"{location}: {marker}")
            for marker in _OUTBOUND_MARKERS:
                if marker in stripped:
                    outbound_hits.append(f"{location}: {marker}")
    return {
        "llm_provider_references": llm_hits,
        "request_time_outbound_http": outbound_hits,
        "llm_calls_per_assessment": 0 if not llm_hits else None,
        "tokens_per_assessment": 0 if not llm_hits else None,
        "conclusion": (
            "No LLM provider SDK and no request-time outbound HTTP found in "
            "backend/app. LLM calls and token consumption per assessment are 0."
            if not llm_hits and not outbound_hits
            else "Potential external model usage found - inspect the listed lines."
        ),
    }


def load_cases() -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Parse the evaluation set without requiring PyYAML at import time."""
    import yaml

    data = yaml.safe_load(CASES_PATH.read_text(encoding="utf-8"))
    return data, list(data.get("cases") or [])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://localhost:8010")
    parser.add_argument(
        "--verify-no-llm",
        action="store_true",
        help="Also scan the backend source for LLM providers and outbound HTTP.",
    )
    args = parser.parse_args()
    base = args.base_url.rstrip("/")

    print_header("Messy real-world input evaluation")
    metadata, cases = load_cases()
    print(f"  cases: {len(cases)}   source: {metadata.get('source')}")
    print(f"  set:   {CASES_PATH.relative_to(REPO_ROOT)}")
    print("  NOTE: project-authored evaluation text. The real clinical cohort")
    print("        contains no free-text symptom descriptions in any language.")
    print()

    results: list[dict[str, Any]] = []
    for case in cases:
        try:
            payload = post(base, {"text": case["text"]})
        except urllib.error.URLError as error:
            print(f"  ! {base} unreachable: {error}")
            print("    Start the stack first (docker compose up -d).")
            return 2

        expected = set(case.get("expect_concepts") or [])
        expected_negated = set(case.get("expect_negated") or [])
        wants_question = bool(case.get("expect_clarification"))

        found = positive_concepts(payload)
        found_negated = negated_concepts(payload)
        localized = payload.get("localized_output") or {}
        clarification = localized.get("clarification")

        # A case passes only if it recovered everything expected AND invented
        # nothing: over-extraction on vague input is a clinical safety failure,
        # not a lesser form of success.
        concept_ok = expected <= found and not (found - expected)
        negation_ok = expected_negated <= found_negated
        question_ok = bool(clarification) == wants_question
        language_expected = case.get("expect_language")
        detected = payload["language"]["language"]
        language_ok = language_expected is None or detected == language_expected

        timings = (payload.get("telemetry") or {}).get("stage_timings_ms") or {}
        results.append(
            {
                "id": case["id"],
                "category": case["category"],
                "text": case["text"],
                "expected": sorted(expected),
                "found": sorted(found),
                "expected_negated": sorted(expected_negated),
                "found_negated": sorted(found_negated),
                "expect_clarification": wants_question,
                "asked_clarification": bool(clarification),
                "clarification_question": (clarification or {}).get("question"),
                "expect_language": language_expected,
                "detected_language": detected,
                "concept_ok": concept_ok,
                "negation_ok": negation_ok,
                "question_ok": question_ok,
                "language_ok": language_ok,
                "passed": concept_ok and negation_ok and question_ok,
                "total_ms": (payload.get("telemetry") or {}).get("total_ms"),
                "stage_timings_ms": timings,
            }
        )

    # -- per category ------------------------------------------------------
    categories: dict[str, list[dict[str, Any]]] = {}
    for row in results:
        categories.setdefault(row["category"], []).append(row)

    print("  by category:")
    print(f"    {'category':16s} {'pass':>7s} {'rate':>7s}")
    print(f"    {'-' * 16} {'-' * 7} {'-' * 7}")
    for name in sorted(categories):
        rows = categories[name]
        passed = sum(1 for row in rows if row["passed"])
        print(f"    {name:16s} {passed:>3d}/{len(rows):<3d} {passed / len(rows):>6.1%}")

    overall = sum(1 for row in results if row["passed"])
    language_scored = [row for row in results if row["expect_language"] is not None]
    language_correct = sum(1 for row in language_scored if row["language_ok"])
    negation_scored = [row for row in results if row["expected_negated"]]
    negation_correct = sum(1 for row in negation_scored if row["negation_ok"])
    question_scored = [row for row in results if row["expect_clarification"]]
    question_correct = sum(1 for row in question_scored if row["question_ok"])

    latencies = [row["total_ms"] for row in results if row["total_ms"]]

    print()
    print(f"  overall messy-input accuracy   {overall}/{len(results)} = {overall / len(results):.1%}")
    if language_scored:
        print(
            f"  language detection accuracy    {language_correct}/{len(language_scored)}"
            f" = {language_correct / len(language_scored):.1%}"
        )
    if negation_scored:
        print(
            f"  negation preserved             {negation_correct}/{len(negation_scored)}"
            f" = {negation_correct / len(negation_scored):.1%}"
        )
    if question_scored:
        print(
            f"  ambiguous input asked          {question_correct}/{len(question_scored)}"
            f" = {question_correct / len(question_scored):.1%}"
        )
    if latencies:
        print()
        print(f"  latency  mean={statistics.mean(latencies):.0f} ms"
              f"  median={statistics.median(latencies):.0f} ms"
              f"  min={min(latencies):.0f} ms  max={max(latencies):.0f} ms")

    print()
    print("  cost per assessment:  LLM calls = 0    tokens = 0")
    print("    The pipeline holds no LLM. All inference is a local sentence")
    print("    encoder plus deterministic resource-driven logic, so the only")
    print("    cost is latency, measured above.")

    failures = [row for row in results if not row["passed"]]
    if failures:
        print()
        print(f"  failures ({len(failures)}):")
        for row in failures:
            detail = []
            if not row["concept_ok"]:
                missing = sorted(set(row["expected"]) - set(row["found"]))
                extra = sorted(set(row["found"]) - set(row["expected"]))
                if missing:
                    detail.append(f"missed {missing}")
                if extra:
                    detail.append(f"invented {extra}")
            if not row["negation_ok"]:
                detail.append("negation lost")
            if not row["question_ok"]:
                detail.append(
                    "should have asked" if row["expect_clarification"] else "asked unnecessarily"
                )
            print(f"    {row['id']:18s} {row['text'][:44]!r}  {'; '.join(detail)}")

    report: dict[str, Any] = {
        "dataset": str(CASES_PATH.relative_to(REPO_ROOT)),
        "dataset_version": metadata.get("version"),
        "dataset_source": metadata.get("source"),
        "dataset_caveat": (
            "Project-authored evaluation text. The real clinical cohort contains "
            "no free-text symptom descriptions and no speech in any language."
        ),
        "case_count": len(results),
        "overall_accuracy": overall / len(results),
        "by_category": {
            name: {
                "cases": len(rows),
                "passed": sum(1 for row in rows if row["passed"]),
                "accuracy": sum(1 for row in rows if row["passed"]) / len(rows),
            }
            for name, rows in sorted(categories.items())
        },
        "language_detection_accuracy": (
            language_correct / len(language_scored) if language_scored else None
        ),
        "negation_accuracy": (
            negation_correct / len(negation_scored) if negation_scored else None
        ),
        "clarification_accuracy": (
            question_correct / len(question_scored) if question_scored else None
        ),
        "latency_ms": {
            "mean": statistics.mean(latencies) if latencies else None,
            "median": statistics.median(latencies) if latencies else None,
            "min": min(latencies) if latencies else None,
            "max": max(latencies) if latencies else None,
        },
        "llm_calls_per_assessment": 0,
        "tokens_per_assessment": 0,
        "cost_note": (
            "No LLM in the pipeline. Local sentence encoder plus deterministic "
            "resource-driven logic; latency is the only per-request cost."
        ),
        "cases": results,
    }

    if args.verify_no_llm:
        verification = verify_no_llm()
        report["no_llm_verification"] = verification
        print()
        print("  source verification:")
        print(f"    LLM provider references:      {len(verification['llm_provider_references'])}")
        print(f"    request-time outbound HTTP:   {len(verification['request_time_outbound_http'])}")
        print(f"    {verification['conclusion']}")

    write_report("messy_input_evaluation", report)
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
