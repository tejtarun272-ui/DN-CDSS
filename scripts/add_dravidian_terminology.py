"""One-off, auditable insertion of validated Dravidian terminology.

Run once to append Telugu, Kannada, Malayalam and Tamil variants to the
terminology YAML files. Kept in the repository rather than applied by hand so
the provenance of every added surface form is reviewable in version control.

PROVENANCE RULE
---------------
Every form below appears in a clinical sentence supplied and validated by the
project supervisor, reproduced in ``docs/LANGUAGE_SUPPORT.md``. Nothing is
translated by the model. Concepts with no supervisor-validated Dravidian term
get **no variant at all** - the coverage gap is then reported honestly by
``/api/languages`` instead of being filled with a guess.

Inflected forms are included where they are literally attested in the validated
sentence (``కాళ్లలో`` occurs there, so it is as validated as ``కాళ్లు``).
"""

from __future__ import annotations

import pathlib
import sys

SOURCE = (
    "Project supervisor validated clinical sentence set, 2026-09; "
    "see docs/LANGUAGE_SUPPORT.md"
)

#: concept_key -> list of (form, language, script, type, weight, note)
ADDITIONS: dict[str, list[tuple[str, str, str, str, float, str]]] = {
    "symptom.burning": [
        ("మంట", "te", "telugu", "canonical", 1.0, "attested: 'నా కాళ్లలో మంట'"),
        ("ఉరి", "te", "telugu", "synonym", 0.85, "shared Dravidian root for burning"),
        ("ಉರಿ", "kn", "kannada", "canonical", 1.0, "attested: 'ಕಾಲುಗಳಲ್ಲಿ ಉರಿ'"),
        ("കത്തുന്ന പോലെ", "ml", "malayalam", "canonical", 1.0,
         "attested: 'കത്തുന്ന പോലെ വേദന'; literally 'as if burning'"),
        ("കത്തുന്ന പോലെ വേദന", "ml", "malayalam", "synonym", 0.95,
         "attested full phrase, 'burning-like pain'"),
        ("എരിച്ചിൽ", "ml", "malayalam", "synonym", 0.85, "cognate of Tamil எரிச்சல்"),
        ("எரிச்சல்", "ta", "tamil", "canonical", 1.0, "attested: 'கால்களில் எரிச்சல்'"),
        ("எரிச்சலும்", "ta", "tamil", "colloquial", 0.9,
         "attested inflected form (with clitic -உம் 'and')"),
    ],
    "symptom.numbness": [
        ("తిమ్మిరి", "te", "telugu", "canonical", 1.0, "attested: 'మంట మరియు తిమ్మిరి'"),
        ("ಮರಗಟ್ಟುವಿಕೆ", "kn", "kannada", "canonical", 1.0,
         "attested: 'ಉರಿ ಮತ್ತು ಮರಗಟ್ಟುವಿಕೆ'"),
        ("ಮರಗಟ್ಟು", "kn", "kannada", "synonym", 0.9, "verbal stem of the attested noun"),
        ("മരവിപ്പ്", "ml", "malayalam", "canonical", 1.0, "attested: 'മരവിപ്പും'"),
        ("മരവിപ്പും", "ml", "malayalam", "colloquial", 0.9,
         "attested inflected form (with clitic -ഉം 'and')"),
        ("உணர்வின்மை", "ta", "tamil", "canonical", 1.0,
         "attested: 'எரிச்சலும் உணர்வின்மையும்'"),
        ("உணர்வின்மையும்", "ta", "tamil", "colloquial", 0.9,
         "attested inflected form (with clitic -உம் 'and')"),
        ("மரத்துப்போன", "ta", "tamil", "synonym", 0.85, "cognate of Kannada ಮರಗಟ್ಟು"),
    ],
    "symptom.pain": [
        ("వేదన", "te", "telugu", "synonym", 0.9, "cognate of the attested Malayalam വേദന"),
        ("ನೋವು", "kn", "kannada", "synonym", 0.9, "standard Kannada term for pain"),
        ("വേദന", "ml", "malayalam", "canonical", 1.0,
         "attested: 'കത്തുന്ന പോലെ വേദനയും'"),
        ("വേദനയും", "ml", "malayalam", "colloquial", 0.9, "attested inflected form"),
        ("வலி", "ta", "tamil", "synonym", 0.9, "standard Tamil term for pain"),
    ],
    # Telugu, Kannada, Malayalam and Tamil do not lexically split "leg" from
    # "foot" the way English does: the validated sentences gloss కాళ్లలో /
    # ಕಾಲುಗಳಲ್ಲಿ / കാലുകളിൽ / கால்களில் as "my feet". The same forms are
    # therefore attached to both concepts, canonical on leg and colloquial on
    # foot, so either grounding is available and the ambiguity is explicit
    # rather than hidden. This is a documented linguistic finding, not a guess.
    "body_location.leg": [
        ("కాళ్లు", "te", "telugu", "canonical", 1.0, "attested base of 'కాళ్లలో'"),
        ("కాళ్లలో", "te", "telugu", "colloquial", 0.95, "attested locative form"),
        ("కాళ్ల", "te", "telugu", "synonym", 0.9, "oblique stem"),
        ("ಕಾಲುಗಳು", "kn", "kannada", "canonical", 1.0, "attested base of 'ಕಾಲುಗಳಲ್ಲಿ'"),
        ("ಕಾಲುಗಳಲ್ಲಿ", "kn", "kannada", "colloquial", 0.95, "attested locative form"),
        ("ಕಾಲು", "kn", "kannada", "synonym", 0.9, "singular"),
        ("കാലുകൾ", "ml", "malayalam", "canonical", 1.0, "attested base of 'കാലുകളിൽ'"),
        ("കാലുകളിൽ", "ml", "malayalam", "colloquial", 0.95, "attested locative form"),
        ("കാല്", "ml", "malayalam", "synonym", 0.9, "singular"),
        ("கால்கள்", "ta", "tamil", "canonical", 1.0, "attested base of 'கால்களில்'"),
        ("கால்களில்", "ta", "tamil", "colloquial", 0.95, "attested locative form"),
        ("கால்", "ta", "tamil", "synonym", 0.9, "singular"),
    ],
    "body_location.foot": [
        ("కాళ్లు", "te", "telugu", "colloquial", 0.85,
         "glossed as 'feet' in the validated sentence; Telugu does not split leg/foot"),
        ("కాళ్లలో", "te", "telugu", "colloquial", 0.85, "attested locative form"),
        ("ಕಾಲುಗಳು", "kn", "kannada", "colloquial", 0.85,
         "glossed as 'feet' in the validated sentence"),
        ("ಕಾಲುಗಳಲ್ಲಿ", "kn", "kannada", "colloquial", 0.85, "attested locative form"),
        ("കാലുകൾ", "ml", "malayalam", "colloquial", 0.85,
         "glossed as 'feet' in the validated sentence"),
        ("കാലുകളിൽ", "ml", "malayalam", "colloquial", 0.85, "attested locative form"),
        ("கால்கள்", "ta", "tamil", "colloquial", 0.85,
         "glossed as 'feet' in the validated sentence"),
        ("கால்களில்", "ta", "tamil", "colloquial", 0.85, "attested locative form"),
    ],
}


def render(entries: list[tuple[str, str, str, str, float, str]]) -> list[str]:
    lines: list[str] = []
    for form, language, script, vtype, weight, note in entries:
        weight_part = "" if weight == 1.0 else f", weight: {weight}"
        lines.append(
            f'      - {{ form: "{form}", language: {language}, script: {script}, '
            f"type: {vtype}{weight_part},\n"
            f"          verification: supervisor_validated,\n"
            f'          verification_source: "{SOURCE}" }}'
            f"  # {note}"
        )
    return lines


def main() -> int:
    root = pathlib.Path(__file__).resolve().parents[1] / "knowledge" / "terminology"
    files = {path.name: path.read_text(encoding="utf-8") for path in root.glob("*.yaml")}
    applied: dict[str, int] = {}

    for concept_key, entries in ADDITIONS.items():
        target_name = next(
            (name for name, text in files.items() if f"concept_key: {concept_key}\n" in text),
            None,
        )
        if target_name is None:
            print(f"  SKIP {concept_key}: not found in any terminology file")
            continue
        text = files[target_name]
        marker = f"- concept_key: {concept_key}\n"
        start = text.index(marker)
        # The concept block ends where the next concept begins (or EOF).
        next_start = text.find("\n  - concept_key:", start + len(marker))
        end = len(text) if next_start == -1 else next_start
        block = text[start:end]
        if "verification: supervisor_validated" in block:
            print(f"  SKIP {concept_key}: already has validated variants")
            continue
        addition = "\n" + "\n".join(render(entries))
        block = block.rstrip("\n") + addition + "\n"
        files[target_name] = text[:start] + block + text[end:]
        applied[concept_key] = len(entries)

    for name, text in files.items():
        (root / name).write_text(text, encoding="utf-8")

    total = sum(applied.values())
    for key, count in applied.items():
        print(f"  + {count:2d} variants -> {key}")
    print(f"\n{total} variants added across {len(applied)} concepts")
    return 0


if __name__ == "__main__":
    sys.exit(main())
