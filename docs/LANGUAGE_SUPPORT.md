# Language Support

What is actually supported per language, and at what depth. The live version of
this table is `GET /api/languages`, computed from the database and the evaluation
reports; the numbers below are a snapshot.

## Summary

| Language | Input | Detection | Terminology | Output | Encoder margin |
|---|---|---|---|---|---|
| English | yes | script + lexicon | 116 variants, 54/54 concepts | reference bundle | n/a (reference) |
| Hindi | yes | Devanagari script | 207 variants, 54/54 concepts | full, unreviewed | +0.2677 |
| Hinglish | yes | marker lexicon | 163 variants, 52/54 concepts | full, unreviewed | n/a (romanised) |
| Telugu | yes | Telugu script | **9 variants, 5/54 concepts** | full, unreviewed | +0.2584 |
| Kannada | yes | Kannada script | **9 variants, 5/54 concepts** | full, unreviewed | +0.2692 |
| Malayalam | yes | Malayalam script | **12 variants, 5/54 concepts** | full, unreviewed | +0.2705 |
| Tamil | yes | Tamil script | **11 variants, 5/54 concepts** | full, unreviewed | +0.2381 |
| Code-mixed | yes | script composition | inherits both sides | dominant non-English | n/a |

**Read the terminology column before concluding anything.** Interface localisation
is complete for all six languages; *clinical terminology* is not. This is the honest
shape of support and the reason `/api/languages` exists.

## What "supported" means at each layer

Support is not one thing. Each layer is independently verifiable:

**Detection** — the language is identified from script or lexicon, with a computed
confidence. Working for all eight varieties.

**Extraction** — user text grounds to canonical concepts. Requires terminology
variants in that language. Working for concepts that have variants; falls back to
no match otherwise, never to a guess.

**Decision support** — operates purely on canonical concept keys, so it is
identical for every language by construction. Verified: all seven acceptance inputs
produce the same 2/13 indicator score.

**Output** — result rendered in the user's language. Working for all six, with
translation status reported per bundle.

## The supervisor-validated sentence set

These are the reference inputs. The Telugu, Kannada, Malayalam and Tamil sentences
are the provenance root for every regional-language term in the terminology.

| Language | Sentence |
|---|---|
| English | My feet have been burning and numb for three months. |
| Hindi | मेरे पैरों में पिछले तीन महीनों से जलन और सुन्नपन है। |
| Telugu | గత మూడు నెలలుగా నా కాళ్లలో మంట మరియు తిమ్మిరి ఉంది. |
| Kannada | ಕಳೆದ ಮೂರು ತಿಂಗಳಿಂದ ನನ್ನ ಕಾಲುಗಳಲ್ಲಿ ಉರಿ ಮತ್ತು ಮರಗಟ್ಟುವಿಕೆ ಇದೆ. |
| Malayalam | കഴിഞ്ഞ മൂന്ന് മാസമായി എന്റെ കാലുകളിൽ കത്തുന്ന പോലെ വേദനയും മരവിപ്പും അനുഭവപ്പെടുന്നു. |
| Tamil | கடந்த மூன்று மாதங்களாக என் கால்களில் எரிச்சலும் உணர்வின்மையும் உள்ளது. |
| Hinglish | Mere pairon mein 3 months se jalan aur sunnpan hai. |
| Code-mixed | Mere feet mein burning aur numbness hai, raat ko zyada hota hai. |

All eight pass the end-to-end acceptance test, reaching identical canonical
concepts. Reproduce with `python scripts/acceptance_multilingual.py`.

## Validated terminology, by concept

The complete set of attributable regional-language terms:

| Concept | Telugu | Kannada | Malayalam | Tamil |
|---|---|---|---|---|
| `symptom.burning` | మంట | ಉರಿ | കത്തുന്ന പോലെ | எரிச்சல் |
| `symptom.numbness` | తిమ్మిరి | ಮರಗಟ್ಟುವಿಕೆ | മരവിപ്പ് | உணர்வின்மை |
| `symptom.pain` | వేదన | ನೋವು | വേദന | வலி |
| `body_location.leg` | కాళ్లు | ಕಾಲುಗಳು | കാലുകൾ | கால்கள் |
| `body_location.foot` | కాళ్లు* | ಕಾಲುಗಳು* | കാലുകൾ* | கால்கள்* |

\* A documented linguistic finding rather than a shortcut: none of the four
languages lexically splits "leg" from "foot" the way English does. The validated
sentences gloss `కాళ్లలో` / `ಕಾಲುಗಳಲ್ಲಿ` / `കാലുകളിൽ` / `கால்களில்` as "my feet".
The same forms are therefore attached to both concepts — canonical on `leg`,
colloquial at weight 0.85 on `foot` — so either grounding is available and the
ambiguity is explicit rather than hidden.

Every other concept has **no** validated Dravidian term and shows an English label
marked `is_fallback: true`. See `docs/TERMINOLOGY_NORMALIZATION.md` for why, and how
to close the gap.

## Interface translation status

| Bundle | Status | Reviewed |
|---|---|---|
| `en` | `reference` | yes (source language) |
| `hi` | `project_authored` | no |
| `te`, `kn`, `ml`, `ta`, `hinglish` | `project_authored_unreviewed` | no |

For the Dravidian bundles, `strings.symptoms_detected` is supervisor-supplied and
reproduced verbatim; the remaining strings were authored for this project and have
**not** been reviewed by a qualified translator. The UI states this, and
`/api/languages` reports it per language.

Every unreviewed bundle carries `disclaimer_en` alongside its translated
disclaimer. That text is safety-critical, so the reader keeps the wording that was
actually reviewed. The loader enforces this — a bundle with a non-reviewed status
and no `disclaimer_en` fails to load.

## Voice input

Browser speech recognition, configured per interface locale:

| Locale | BCP-47 tag |
|---|---|
| English | `en-IN` |
| Hindi | `hi-IN` |
| Telugu | `te-IN` |
| Kannada | `kn-IN` |
| Malayalam | `ml-IN` |
| Tamil | `ta-IN` |
| Hinglish | `hi-IN` (no Hinglish model exists; audio input makes this workable) |

Support is engine- and platform-dependent — Chrome covers all of these on most
platforms, Safari and Firefox cover fewer. An unsupported language surfaces a
message and the user types instead. **Voice is never required**: the core assessment
path does not depend on it.

## Adding a seventh language

No code changes in the clinical layers. In order:

1. **Script** — add the Unicode block to `SCRIPT_BLOCKS` in
   `backend/app/nlp/languages.py`, and the language to the `Language` enum.
2. **Policy** — add `script_languages` and `language_codes` entries in
   `knowledge/linguistics/normalization.yaml`.
3. **Linguistics** — stopwords, morphology suffixes (if agglutinative), negation
   cues with scope direction, numerals and time units.
4. **Terminology** — variants with `verification` and `verification_source`. Without
   these the language is detectable but nothing grounds.
5. **Localisation** — `knowledge/localization/<code>.yaml`, validated against the
   English reference at load time.
6. **Interface** — `frontend/src/locales/<code>/ui.json` plus one entry in
   `frontend/src/lib/i18n.tsx`.
7. **Evaluation** — add the language to `ml/data/multilingual/parallel_cases.yaml`.
8. **Verify the encoder covers it** — `python ml/scripts/compare_encoders.py`. If
   the per-language margin is below 0.15, the encoder cannot support it and no
   amount of terminology will fix that.

Step 8 is the one that cannot be skipped. It is the step that caught the previous
encoder being unusable for four languages.

## Honest limitations

- **Terminology coverage is the binding constraint** for Telugu, Kannada, Malayalam
  and Tamil: 5 of 54 concepts. Detection and output are complete; extraction is not.
- **No interface translation has been professionally reviewed**, including Hindi.
- **No clinician-annotated evaluation corpus** exists for the four Dravidian
  languages, so no per-language clinical accuracy claim is made.
- **Romanised Dravidian** (`naa kaalulo mantha`) is not detected as its language;
  it classifies as English. The resource structure supports fixing this; the marker
  lexicons and transliterated variants do not exist.
- **Detailed clinical recommendation text** is available in English and Hindi only.
  It is passed through with its language declared rather than machine-translated
  into four more languages unreviewed.

---

# Update: input methods

## Both methods, all languages

| Language | Typing | Voice offered | Voice verified |
|---|---|---|---|
| Hindi (primary) | yes | yes, `hi-IN` | not verified |
| English | yes | yes, `en-IN` | not verified |
| Telugu | yes | yes, `te-IN` | not verified |
| Kannada | yes | yes, `kn-IN` | not verified |
| Malayalam | yes | yes, `ml-IN` | not verified |
| Tamil | yes | yes, `ta-IN` | not verified |
| Hinglish | yes | via `hi-IN` | not verified |
| Code-mixed | yes | partial (engines transcribe one language) | not verified |

**Typing is verified** for every language: byte-exact Unicode round-trip plus
correct character offsets, asserted by `TestUnicodePreservation` and by
`scripts/acceptance_multilingual.py`.

**Voice is offered but per-language dictation is not verified.** Confirming it needs
a browser session, microphone permission and a human speaking each sentence in each
browser. That was not done, so it is not claimed. `docs/VOICE_INPUT.md` explains
what *is* verified and gives the procedure.

## Typing is unrestricted by the language selector

Worth stating because it is a natural thing to get wrong: **no selector acts as a
character whitelist.** Interface language English with Hindi text works. Interface
Hindi with English text works. The audit and `TestUnicodePreservation` confirm the
only rejection is on length, and that a short Indic input and a short Latin input
fail with the identical error code.

## Voice controls

- **Input method**: Typing | Speaking. Both fill the same textarea and feed the same
  pipeline.
- **Dictation language**: Hindi (default, primary research language), English,
  Telugu, Kannada, Malayalam, Tamil, Auto.
- **Auto does not auto-detect.** The Web Speech API transcribes one language per
  session and has no detect mode, so Auto uses Hindi. The UI says so. Clinical
  language detection remains automatic — it runs on the transcript.

Dictation language is **independent of the interface language**. It previously
followed the interface locale, which meant a user reading English could not dictate
Telugu.
