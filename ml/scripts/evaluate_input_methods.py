"""Cross-method consistency: does dictated text behave like typed text?

The claim under test is architectural. Voice is an input method, not a second
analysis path, so the same text submitted as `input_method=voice` must produce the
same canonical concepts, evidence, score and category as when submitted as
`input_method=text`. Any difference would mean a voice-specific code path exists.

What this script CANNOT test
----------------------------
Actual speech recognition. Driving a microphone needs a browser session and a human
speaking, so this compares the *pipeline* on identical text rather than comparing a
real transcript against its source. That is the honest boundary: it proves the
downstream path is shared, and says nothing about transcription accuracy.

To approximate transcription error without inventing speech, the script also submits
realistic misrecognitions - a dropped gemination, a missing vowel sign - and reports
whether the concept survives. Those variants are declared in the dataset as
deliberate perturbations, not presented as real recognition output.

Usage:
    python ml/scripts/evaluate_input_methods.py
    python ml/scripts/evaluate_input_methods.py --base-url http://localhost:8010
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _common import print_header, write_report  # noqa: E402

#: (language value, BCP-47 dictation tag, sentence). The sentences are the
#: supervisor-validated set, identical to those used elsewhere.
CASES: list[tuple[str, str, str]] = [
    ("hindi", "hi-IN", "मेरे पैरों में पिछले तीन महीनों से जलन और सुन्नपन है।"),
    ("english", "en-IN", "My feet have been burning and numb for three months."),
    ("telugu", "te-IN", "గత మూడు నెలలుగా నా కాళ్లలో మంట మరియు తిమ్మిరి ఉంది."),
    ("kannada", "kn-IN", "ಕಳೆದ ಮೂರು ತಿಂಗಳಿಂದ ನನ್ನ ಕಾಲುಗಳಲ್ಲಿ ಉರಿ ಮತ್ತು ಮರಗಟ್ಟುವಿಕೆ ಇದೆ."),
    (
        "malayalam",
        "ml-IN",
        "കഴിഞ്ഞ മൂന്ന് മാസമായി എന്റെ കാലുകളിൽ കത്തുന്ന പോലെ വേദനയും മരവിപ്പും ഉണ്ട്.",
    ),
    ("tamil", "ta-IN", "கடந்த மூன்று மாதங்களாக என் கால்களில் எரிச்சலும் உணர்வின்மையும் உள்ளது."),
]

#: Plausible misrecognitions, as (label, correct, perturbed, concept that should
#: survive). These are ORTHOGRAPHIC perturbations of validated terms - a dropped
#: gemination, a missing vowel sign - of the kind dictation actually produces.
#: They are not real recognition output and are not presented as such.
TRANSCRIPTION_VARIANTS: list[tuple[str, str, str, str]] = [
    (
        "hindi gemination dropped",
        "मेरे पैरों में सुन्नपन है",
        "मेरे पैरों में सुनपन है",
        "symptom.numbness",
    ),
    (
        "hindi nukta variation",
        "मुझे ज़्यादा जलन होती है",
        "मुझे ज्यादा जलन होती है",
        "symptom.burning",
    ),
    (
        "hinglish spelling variation",
        "mere pairon mein jalan hai",
        "mere pairon mein jalann hai",
        "symptom.burning",
    ),
]


def post(base: str, payload: dict[str, Any]) -> dict[str, Any]:
    request = urllib.request.Request(
        f"{base}/api/assessment",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=180) as response:
        return json.loads(response.read())


def clinical_view(payload: dict[str, Any]) -> dict[str, Any]:
    """The parts of a response that must not depend on how the text arrived."""
    decision = payload.get("decision") or {}
    return {
        "concepts": sorted(
            {e["concept_key"] for e in payload["entities"] if e.get("concept_key")}
        ),
        "negated": sorted(
            {
                e["concept_key"]
                for e in payload["entities"]
                if e.get("concept_key") and e["is_negated"]
            }
        ),
        "evidence_count": len(payload.get("evidence") or []),
        "indicator_score": decision.get("indicator_score"),
        "category_key": decision.get("category_key"),
        "detected_language": payload["language"]["language"],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://localhost:8010")
    args = parser.parse_args()
    base = args.base_url.rstrip("/")

    print_header("Cross-method consistency: typed vs dictated")
    print("  Compares the pipeline on IDENTICAL text submitted both ways.")
    print("  Speech recognition itself is not exercised - see docs/VOICE_INPUT.md.")
    print()

    rows: list[dict[str, Any]] = []
    mismatches = 0

    print(f"  {'language':10s} {'identical':>9s} {'concepts':>8s} {'score':>6s}  detected")
    print("  " + "-" * 58)
    for language, tag, text in CASES:
        try:
            typed = post(base, {"text": text, "input_method": "text"})
            dictated = post(
                base, {"text": text, "input_method": "voice", "speech_language": tag}
            )
        except urllib.error.HTTPError as exc:
            print(f"  {language:10s} REQUEST FAILED {exc.code}")
            mismatches += 1
            continue

        typed_view = clinical_view(typed)
        dictated_view = clinical_view(dictated)
        identical = typed_view == dictated_view
        if not identical:
            mismatches += 1

        # Provenance must differ; everything clinical must not.
        provenance_ok = (
            typed["input_method"] == "text"
            and typed["speech_language"] is None
            and dictated["input_method"] == "voice"
            and dictated["speech_language"] == tag
        )
        if not provenance_ok:
            mismatches += 1

        print(
            f"  {language:10s} {str(identical):>9s} {len(dictated_view['concepts']):8d} "
            f"{str(dictated_view['indicator_score']):>6s}  {dictated_view['detected_language']}"
        )
        rows.append(
            {
                "language": language,
                "speech_language": tag,
                "clinical_output_identical": identical,
                "provenance_recorded_correctly": provenance_ok,
                "typed": typed_view,
                "dictated": dictated_view,
            }
        )

    # -- transcription-error tolerance ------------------------------------
    print()
    print("  transcription-error tolerance (orthographic perturbations)")
    print("  " + "-" * 58)
    variant_rows: list[dict[str, Any]] = []
    for label, correct, perturbed, expected_concept in TRANSCRIPTION_VARIANTS:
        baseline = post(base, {"text": correct, "input_method": "text"})
        varied = post(
            base, {"text": perturbed, "input_method": "voice", "speech_language": "hi-IN"}
        )
        baseline_has = expected_concept in clinical_view(baseline)["concepts"]
        varied_has = expected_concept in clinical_view(varied)["concepts"]
        status = "survives" if varied_has else "lost"
        print(f"  {label:30s} baseline={str(baseline_has):5s} perturbed={status}")
        variant_rows.append(
            {
                "label": label,
                "expected_concept": expected_concept,
                "baseline_found": baseline_has,
                "perturbed_found": varied_has,
            }
        )

    summary = {
        "languages_compared": len(rows),
        "clinical_output_identical_for_all": all(
            row["clinical_output_identical"] for row in rows
        ),
        "provenance_correct_for_all": all(
            row["provenance_recorded_correctly"] for row in rows
        ),
        "mismatches": mismatches,
        "transcription_variants_tested": len(variant_rows),
        "transcription_variants_surviving": sum(
            1 for row in variant_rows if row["perturbed_found"]
        ),
    }

    print()
    print("  " + "-" * 58)
    print(f"  clinical output identical for all languages: "
          f"{summary['clinical_output_identical_for_all']}")
    print(f"  provenance recorded correctly              : "
          f"{summary['provenance_correct_for_all']}")
    print(f"  perturbed forms still grounding            : "
          f"{summary['transcription_variants_surviving']}/{summary['transcription_variants_tested']}")

    write_report(
        "input_method_evaluation",
        {
            "summary": summary,
            "cases": rows,
            "transcription_variants": variant_rows,
            "method": (
                "Identical text submitted with input_method=text and "
                "input_method=voice; the clinical view (concepts, negation, "
                "evidence count, indicator score, category, detected language) must "
                "match exactly, while provenance fields must differ. Speech "
                "recognition is NOT exercised: driving a microphone requires a "
                "browser session and human speech. Transcription variants are "
                "deliberate orthographic perturbations of validated terms, not real "
                "recognition output."
            ),
            "limitations": [
                "Does not measure speech-to-text accuracy.",
                "Does not verify per-language browser dictation support.",
                "Transcription variants are constructed, not sampled from real "
                "recognition errors.",
            ],
        },
    )
    return 1 if mismatches else 0


if __name__ == "__main__":
    raise SystemExit(main())
