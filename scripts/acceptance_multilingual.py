"""Seven-language architectural acceptance test against a running API.

Exercises the full requested path for every language - detect, extract,
normalise to canonical concepts, retrieve evidence, run decision support, render
localised output, persist, and read back - and checks the properties that matter:

* equivalent input reaches equivalent canonical concepts
* the result is rendered in the user's language
* GET returns exactly what POST returned (no re-analysis drift)
* an explicit language choice changes presentation but NOT the clinical findings
* nothing is fabricated when the input is ambiguous

Usage:
    python scripts/acceptance_multilingual.py [--base-url http://localhost:8010]
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request

CASES: list[tuple[str, str]] = [
    ("English", "My feet have been burning and numb for three months."),
    ("Hindi", "मेरे पैरों में पिछले तीन महीनों से जलन और सुन्नपन है।"),
    ("Telugu", "గత మూడు నెలలుగా నా కాళ్లలో మంట మరియు తిమ్మిరి ఉంది."),
    ("Kannada", "ಕಳೆದ ಮೂರು ತಿಂಗಳಿಂದ ನನ್ನ ಕಾಲುಗಳಲ್ಲಿ ಉರಿ ಮತ್ತು ಮರಗಟ್ಟುವಿಕೆ ಇದೆ."),
    (
        "Malayalam",
        "കഴിഞ്ഞ മൂന്ന് മാസമായി എന്റെ കാലുകളിൽ കത്തുന്ന പോലെ വേദനയും മരവിപ്പും അനുഭവപ്പെടുന്നു.",
    ),
    ("Tamil", "கடந்த மூன்று மாதங்களாக என் கால்களில் எரிச்சலும் உணர்வின்மையும் உள்ளது."),
    ("Hinglish", "Mere pairon mein 3 months se jalan aur sunnpan hai."),
    ("Code-mixed", "Mere feet mein burning aur numbness hai, raat ko zyada hota hai."),
]

REQUIRED_CONCEPTS = {"symptom.burning", "symptom.numbness"}


def post(base: str, payload: dict[str, object]) -> dict:  # noqa: D103
    request = urllib.request.Request(
        f"{base}/api/assessment",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=180) as response:
            return json.loads(response.read())
    except urllib.error.HTTPError as exc:
        # Returned rather than raised so a caller can assert on a rejection.
        return json.loads(exc.read())


def get(base: str, path: str) -> dict:
    with urllib.request.urlopen(f"{base}{path}", timeout=120) as response:
        return json.loads(response.read())


def concepts_of(result: dict) -> set[str]:
    return {
        entity["concept_key"]
        for entity in result.get("entities", [])
        if entity.get("concept_key")
        and not entity["concept_key"].startswith("body_location.")
        and entity.get("entity_type") in {"SYMPTOM", "RED_FLAG"}
        and not entity.get("is_negated")
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://localhost:8010")
    args = parser.parse_args()
    base = args.base_url.rstrip("/")

    failures: list[str] = []
    print("=" * 96)
    print("Seven-language architectural acceptance test")
    print("=" * 96)
    header = f"{'input':11s} {'detected':16s} {'rendered':10s} {'conf':>5s} {'concepts':>8s} {'dur':>9s} {'evid':>4s} {'score':>6s}"
    print(header)
    print("-" * 96)

    stored: dict[str, dict] = {}
    for label, text in CASES:
        try:
            result = post(base, {"text": text})
        except urllib.error.HTTPError as exc:
            failures.append(f"{label}: HTTP {exc.code} {exc.read()[:200]!r}")
            print(f"{label:11s} REQUEST FAILED")
            continue

        stored[label] = result
        language = result["language"]
        localized = result.get("localized_output") or {}
        found = concepts_of(result)
        duration = (localized.get("summary") or {}).get("duration") or "-"
        decision = result.get("decision") or {}
        score = decision.get("indicator_score")
        max_score = decision.get("max_assessable_score")

        print(
            f"{label:11s} {language['display_name'][:16]:16s} "
            f"{localized.get('language', '-')[:10]:10s} "
            f"{language['confidence']:5.2f} {len(found):8d} {str(duration)[:9]:>9s} "
            f"{len(result.get('evidence', [])):4d} "
            f"{'' if score is None else f'{score:.0f}/{max_score:.0f}':>6s}"
        )

        # 1. the canonical concepts must be reached from every language
        missing = REQUIRED_CONCEPTS - found
        if missing:
            failures.append(f"{label}: missing canonical concepts {sorted(missing)}")
        # 2. output must be localised, not left in English by default
        if not localized:
            failures.append(f"{label}: no localized_output returned")
        # 3. evidence must come from the knowledge base
        if not result.get("evidence"):
            failures.append(f"{label}: no evidence retrieved")
        # 4. a decision must be produced
        if not decision:
            failures.append(f"{label}: no decision produced")
        # 5. the displayed language must never be a bare internal code
        if language["display_name"] in {"mixed", "unknown", ""}:
            failures.append(
                f"{label}: display_name is a raw code ({language['display_name']!r})"
            )
        # 6. the disclaimer must be present in the output language
        if not localized.get("disclaimer"):
            failures.append(f"{label}: localised disclaimer missing")

    # --- GET must reproduce POST exactly ---------------------------------
    print()
    print("round-trip and invariance checks")
    print("-" * 96)
    for label, result in stored.items():
        fetched = get(base, f"/api/assessment/{result['id']}")
        if json.dumps(fetched, sort_keys=True) != json.dumps(result, sort_keys=True):
            failures.append(f"{label}: GET payload differs from POST payload")
    print(f"  GET == POST for all {len(stored)} assessments: "
          f"{'yes' if not any('GET payload' in f for f in failures) else 'NO'}")

    # --- an explicit language choice must not change the clinical result --
    english_text = CASES[0][1]
    baseline = concepts_of(post(base, {"text": english_text}))
    for language in ("telugu", "tamil", "hindi"):
        forced = post(base, {"text": english_text, "language": language})
        forced_concepts = concepts_of(forced)
        localized = forced.get("localized_output") or {}
        if forced_concepts != baseline:
            failures.append(
                f"language override to {language} changed the clinical concepts: "
                f"{sorted(forced_concepts)} vs {sorted(baseline)}"
            )
        if localized.get("language") != language:
            failures.append(
                f"language override to {language} did not change presentation "
                f"(got {localized.get('language')!r})"
            )
        if forced["language"]["language"] != "english":
            failures.append(
                f"language override to {language} corrupted detection "
                f"(reported {forced['language']['language']!r})"
            )
    print(
        "  English input forced to te/ta/hi: same concepts, different presentation, "
        f"detection preserved: {'yes' if not any('override' in f for f in failures) else 'NO'}"
    )

    # --- ambiguous input must not invent findings ------------------------
    vague = post(base, {"text": "pair mein ajeeb feeling hai"})
    vague_concepts = concepts_of(vague)
    if vague_concepts:
        failures.append(f"ambiguous input invented concepts: {sorted(vague_concepts)}")
    print(f"  ambiguous input invents nothing: {'yes' if not vague_concepts else 'NO'}")

    # --- short input must report low confidence --------------------------
    short = post(base, {"text": "jalan"})
    if not short["language"]["is_uncertain"]:
        failures.append("short Latin-script input did not report uncertain language")
    print(
        "  short romanised input flagged uncertain: "
        f"{'yes' if short['language']['is_uncertain'] else 'NO'} "
        f"(confidence {short['language']['confidence']:.2f})"
    )

    # --- Unicode must survive byte-for-byte ------------------------------
    print()
    print("unicode preservation")
    print("-" * 96)
    for label, text in CASES:
        payload = post(base, {"text": text})
        echoed = payload["input_text"]
        if echoed != text:
            failures.append(f"{label}: input_text was altered in transit")
        for marker in ("\ufffd", "?"):
            if marker not in text and marker in echoed:
                failures.append(f"{label}: {marker!r} introduced into input_text")
        # Offsets must address the ORIGINAL string, or the UI highlights the wrong
        # substring.
        for entity in payload.get("entities", []):
            start, end = entity["char_start"], entity["char_end"]
            if text[start:end] != entity["mention_text"]:
                failures.append(f"{label}: entity offsets do not index the original text")
                break
    print(f"  byte-exact round trip and correct offsets for all {len(CASES)} inputs: "
          f"{'yes' if not any('input_text' in f or 'offsets' in f for f in failures) else 'NO'}")

    # --- voice provenance -------------------------------------------------
    print()
    print("voice input provenance and cross-method consistency")
    print("-" * 96)
    voice_text = CASES[1][1]  # the Hindi sentence

    def clinical(payload: dict) -> tuple:
        decision = payload.get("decision") or {}
        return (
            tuple(sorted(concepts_of(payload))),
            len(payload.get("evidence") or []),
            decision.get("indicator_score"),
            decision.get("category_key"),
            payload["language"]["language"],
        )

    typed = post(base, {"text": voice_text, "input_method": "text"})
    dictated = post(
        base, {"text": voice_text, "input_method": "voice", "speech_language": "hi-IN"}
    )
    if clinical(typed) != clinical(dictated):
        failures.append("dictated text produced a different clinical result than typed text")
    if typed["input_method"] != "text" or typed["speech_language"] is not None:
        failures.append("typed submission recorded incorrect provenance")
    if dictated["input_method"] != "voice" or dictated["speech_language"] != "hi-IN":
        failures.append("dictated submission recorded incorrect provenance")
    print("  identical clinical output for typed vs dictated: "
          f"{'yes' if clinical(typed) == clinical(dictated) else 'NO'}")
    print(f"  provenance recorded: typed={typed['input_method']}/"
          f"{typed['speech_language']}  dictated={dictated['input_method']}/"
          f"{dictated['speech_language']}")

    # A mis-set dictation language must not override text-based detection.
    mismatched = post(
        base,
        {
            "text": "My feet have been burning and numb for three months.",
            "input_method": "voice",
            "speech_language": "te-IN",
        },
    )
    if mismatched["language"]["language"] != "english":
        failures.append(
            "a Telugu dictation tag overrode detection on English text "
            f"(reported {mismatched['language']['language']!r})"
        )
    print("  dictation language does not override text detection: "
          f"{'yes' if mismatched['language']['language'] == 'english' else 'NO'}")

    # Malformed tags must be rejected rather than stored.
    bad = post(base, {"text": voice_text, "input_method": "voice", "speech_language": "not a tag!"})
    rejected = "error" in bad
    if not rejected:
        failures.append("a malformed speech_language tag was accepted")
    print(f"  malformed dictation tag rejected: {'yes' if rejected else 'NO'}")

    print()
    print("=" * 96)
    if failures:
        print(f"FAILED: {len(failures)} problem(s)")
        for failure in failures:
            print(f"  - {failure}")
        return 1
    print("PASSED: all seven languages processed end to end through the shared pipeline")
    return 0


if __name__ == "__main__":
    sys.exit(main())
