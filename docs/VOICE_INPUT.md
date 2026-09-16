# Voice Input

Spoken symptom entry, and an honest account of what browsers can and cannot do.

## The one-sentence architecture

Voice is an **input method**, not a second analysis path. Dictation produces text;
that text enters the same pipeline as typed text and is indistinguishable from it
downstream.

```
  microphone → browser speech engine → transcript
                                            │
                                            ▼
                              symptom textarea  ◄── typing also lands here
                                            │
                              user reviews and corrects
                                            │
                                     "Analyse symptoms"
                                            │
                                            ▼
                        ONE pipeline: detect → transformer → concepts
                                    → retrieval → decision → localised output
```

There is no voice-specific clinical logic anywhere. `input_method` is recorded as
provenance and read only by the research dashboard. Asserted by
`test_typed_and_dictated_text_produce_identical_clinical_output`, which submits
identical text both ways and requires identical concepts, evidence, score and
category.

## Root cause of the previous limitation

`AssessmentPage.tsx` set the recognition language from the **interface locale**:

```ts
recognition.lang = SPEECH_LOCALES[locale] ?? 'en-IN';
```

So dictation language was a side-effect of which language the *buttons* were in. A
user reading the English interface could not dictate Telugu, and there was no
control to change it. Three smaller problems came with it:

| Problem | Effect |
|---|---|
| `interimResults = false` | no feedback while speaking; the UI looked frozen |
| `continuous = false` | session ended at the first pause, cutting off a description |
| only `not-allowed` distinguished | "speak louder" and "your browser cannot do this" produced the same message |

Fixed by giving dictation its own language state, defaulting to Hindi as the
primary research language, and extracting the whole lifecycle into
`useSpeechRecognition`.

## Technology

**Web Speech API** — `SpeechRecognition`, or `webkitSpeechRecognition` on WebKit.
Chosen deliberately over a server-side service:

- **No audio leaves the browser to this application.** The browser returns text.
  Nothing is recorded, uploaded to this backend, or stored. For clinical speech
  that is a meaningful privacy property, not a technicality.
- **No API key, no per-request cost, no extra dependency.** A cloud STT service
  would add all three plus an audio upload path for patient voice.

The trade-off is accepted honestly: browser coverage is uneven, and the API gives
no way to enumerate it. A server-side engine would offer better and more uniform
Indic coverage. That is recorded in `docs/LIMITATIONS.md` as future work rather
than pretended away.

## What cannot be detected in advance

**The Web Speech API exposes no list of supported languages.** There is no
`getSupportedLanguages()`, and assigning an unsupported tag to `recognition.lang`
does not throw. The only reliable signal is the `language-not-supported` error
raised *after* `start()`.

Consequences, all of which the implementation follows:

- The Language Support page cannot show a verified per-language support badge, and
  does not. It names the engine detected and what that engine family is
  *documented* to cover, labelled as such.
- A language is marked usable in a session only after the engine has accepted it
  (`isLanguageVerified` is set from `onstart`).
- The failure message names the language and the browser, turning a dead end into
  a next step.

## Dictation languages offered

Hindi first, being the primary research language.

| Language | Tag | Notes |
|---|---|---|
| हिन्दी Hindi | `hi-IN` | default |
| English | `en-IN` | Indian English |
| తెలుగు Telugu | `te-IN` | |
| ಕನ್ನಡ Kannada | `kn-IN` | |
| മലയാളം Malayalam | `ml-IN` | |
| தமிழ் Tamil | `ta-IN` | |
| Auto | `hi-IN` | see below |

### "Auto" does not auto-detect

The API transcribes **one language per session** and has no detection mode. Auto
therefore uses Hindi, and the UI says exactly that rather than implying the engine
is choosing.

This is not the same as clinical language detection, which *is* automatic: it runs
on the transcript server-side. Speaking English with Auto selected still produces a
correctly detected English assessment, provided the engine transcribes the English.
The two are separate concerns and the code keeps them separate — see
`test_speech_language_is_not_the_detected_language`, which sets a Telugu dictation
tag on English text and asserts detection still reports English.

## Browser support — what is verified and what is not

**Per-language dictation accuracy in this project has NOT been verified.**

Stating that plainly rather than filling in a table of ticks. Verifying it requires
a browser session, granted microphone access, and a human speaking each sentence in
each language in each browser. That was not done, so it is not claimed. The manual
procedure at the end of this document is what would establish it.

### What *is* verified

| Fact | How |
|---|---|
| The API is present or absent per browser | feature detection, `frontend/src/lib/speech.ts` |
| A tag is passed to the engine unchanged | `VoiceInput.test.tsx`, stubbed engine |
| Each error class produces distinct advice | `speech.test.ts`, `VoiceInput.test.tsx` |
| An unsupported language is reported, not swallowed | `VoiceInput.test.tsx` |
| Nothing is fabricated on any failure path | `VoiceInput.test.tsx` + audit check |
| A transcript is analysed identically to typed text | `test_typed_and_dictated_text_produce_identical_clinical_output` |

### Engine availability

Determinable without speaking, and the only browser claim made here. Browsers
present on the development machine (macOS 26.6):

| Browser | Version | `SpeechRecognition` API |
|---|---|---|
| Google Chrome | 152.0.7977.84 | yes, `webkitSpeechRecognition` |
| Safari | 26.6.2 | yes, `webkitSpeechRecognition` |
| Brave | 147.1.89.143 | yes (Chromium), though Brave may block the service by default |
| Firefox | not installed | **no** — Firefox does not implement the API |

### What is documented upstream, not measured here

Offered as orientation, explicitly labelled as second-hand:

- **Chromium** browsers route dictation through a Google network service, which is
  documented to cover a broad set of Indian languages. This is why the UI treats
  Chromium as the widest-coverage option — but the project has not confirmed each
  language.
- **Safari/WebKit** uses Apple's recognition. Coverage depends in part on which
  dictation languages are installed on the machine, so it varies between devices
  and cannot be stated as a fixed capability.
- **Firefox** does not implement the API at all. The UI detects this, reports it,
  and hides the dictation control. Typing is unaffected.

### Why the application does not depend on any of this

All six languages are offered. If an engine declines one, it raises
`language-not-supported`, and the UI shows a message naming the language and the
browser. Runtime behaviour is the source of truth, which is the correct design given
that the API cannot be interrogated in advance.

## Error handling

Every distinct failure gets distinct advice, because the right user action differs.
Mapped in `frontend/src/lib/speech.ts::classifySpeechError`.

| API error | Class | Message intent | Fatal |
|---|---|---|---|
| `not-allowed`, `service-not-allowed` | `permission-denied` | Microphone access is required; you can type instead | no |
| `audio-capture` | `no-microphone` | No microphone found; you can type instead | no |
| `no-speech` | `no-speech` | Nothing heard; try again or type | no |
| `language-not-supported` | `language-not-supported` | This browser cannot transcribe that language | **yes** |
| `network` | `network` | Recognition needs a network connection | no |
| `aborted` | `aborted` | Recording stopped — **not surfaced as an error** | no |
| constructor/`start()` throws | `start-failed` | Could not start; you can type instead | no |
| anything else | `unknown` | Recognition failed; you can type instead | no |

Two details worth noting. `aborted` is what a deliberate Stop produces, so
surfacing it would show an error every time the user pressed Stop. And `isFatal`
distinguishes "try again" from "this will not work in this browser" — only the
unsupported-language case is fatal.

All messages are localised into all six languages.

## What is never done

- **No fabricated transcript.** There is no example-text fallback on any failure
  path. If recognition fails, an error is shown and the textarea is untouched. A
  plausible-looking invented symptom description would be worse than an honest
  failure in a clinical tool. Asserted by
  `test_never_fabricates_a_transcript_on_any_failure_path` and by an audit check
  that greps for literal strings being passed into the transcript path.
- **No auto-submit.** The hook reports a transcript; the page appends it to the
  textarea. Analysis requires an explicit click, because dictation errors are
  expected and silently analysing a misheard symptom is the failure to avoid.
- **No audio storage.** Only the resulting text is stored, exactly as typed text
  would be.
- **No claim of support that was not observed.** See the table above.

## Interim vs final results

`interimResults = true` and `continuous = true`.

Interim text is unstable — the engine revises it as more audio arrives — so it is
**displayed** as feedback and **never written into the symptom field**. Only
`isFinal` results are appended. Asserted by
`test_passes_settled_transcripts_up_but_never_interim_text`.

`continuous = true` because a patient describing symptoms pauses to think, and a
single-shot session would cut them off mid-description.

## Transcription errors are the user's to correct

Speech recognition mishears. Intended `सुन्नपन` may arrive as `सुनपन`.

The pipeline already tolerates some spelling variation through the orthographic
similarity channel, which compares character trigrams over folded forms, so a
near-miss can still ground. But **no blind correction is applied** — silently
rewriting a symptom word would be inventing clinical content.

The design answer is the review step: the transcript lands in an editable textarea
with a prompt to check it, and analysis is a separate deliberate action.

## Accessibility

Voice input is largely an accessibility feature, so the controls are held to that
standard:

- recording state announced via `role="status"` with `aria-live="polite"`, and
  carried on the button as `aria-pressed` — never conveyed by colour alone
- errors in `role="alert"`
- every control keyboard-operable, with visible focus
- the language selector has a label and `aria-describedby` help text
- **dictation is never required**; the textarea is always fully usable
- the pulsing recording dot is `aria-hidden`, with the text label carrying the
  meaning

## Provenance recorded

| Field | Meaning |
|---|---|
| `input_method` | `text` or `voice` |
| `speech_language` | BCP-47 tag the engine was asked to use; `NULL` for typed input |
| `detected_language` | language found **in the transcript** — independent of the above |

`speech_language` is stored only for voice: recording a dictation tag for typed
input would imply a recognition step that never happened and would corrupt the
cross-method statistics. Asserted by
`test_typed_input_never_stores_a_speech_language`.

The value is shape-validated as a BCP-47 style tag — permissive about *which* tags,
since engines accept a wide undocumented set and rejecting a valid one would block
a working language, but strict enough that the field cannot carry arbitrary text.

## Files

| Path | Responsibility |
|---|---|
| `frontend/src/lib/speech.ts` | engine detection, language table, error classification |
| `frontend/src/lib/useSpeechRecognition.ts` | recognition lifecycle as a hook |
| `frontend/src/components/VoiceInput.tsx` | controls, listening state, error surface |
| `frontend/src/pages/AssessmentPage.tsx` | input-method toggle, transcript handling |
| `backend/app/schemas/assessment.py` | request/response provenance fields |
| `backend/app/db/models.py` | `input_method`, `speech_language` columns |

## Manual test procedure

Automated tests cover the contract with a stubbed engine. Real dictation needs a
human, so this is the manual procedure:

1. Open `http://localhost:5180/assessment` in Chrome.
2. Choose **Speaking**, then a dictation language.
3. Click **Speak instead of typing** and allow microphone access.
4. Confirm "Listening…" appears and interim text updates while speaking.
5. Speak the validated sentence for that language (`docs/LANGUAGE_SUPPORT.md`).
6. Confirm the transcript appears **in the correct script** in the textarea.
7. Edit a word to confirm it is editable.
8. Click **Analyse symptoms**.
9. Confirm the result matches what typing the same sentence produces.

Then verify the failure paths: deny microphone permission, disconnect the network
mid-session, and select a language the browser declines. Each must show its own
message, and none may insert text.
