/**
 * Browser speech recognition: capability probing, language table, error mapping.
 *
 * Separated from the React hook so the parts that are pure data or pure functions
 * can be tested without a DOM.
 *
 * An honest note on capability detection
 * --------------------------------------
 * The Web Speech API does **not** expose the set of languages an engine supports.
 * There is no `getSupportedLanguages()`, and setting `recognition.lang` to an
 * unsupported tag does not throw. The only reliable signal is the
 * `language-not-supported` error raised *after* `start()`.
 *
 * So this module cannot tell you in advance whether Malayalam dictation works in
 * the current browser, and it does not pretend to. It ships a table of what each
 * engine family is *documented* to support, clearly labelled as such, and the hook
 * reports the actual runtime outcome. A language is only ever marked verified
 * after the engine has accepted it in this session.
 */

/** Vendor-prefixed browser speech recognition, narrowed to what we use. */
export interface SpeechRecognitionLike {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  maxAlternatives: number;
  start: () => void;
  stop: () => void;
  abort: () => void;
  onresult:
    | ((event: {
        resultIndex: number;
        results: ArrayLike<ArrayLike<{ transcript: string; confidence?: number }> & { isFinal?: boolean }>;
      }) => void)
    | null;
  onerror: ((event: { error?: string; message?: string }) => void) | null;
  onend: (() => void) | null;
  onstart: (() => void) | null;
  onspeechend: (() => void) | null;
}

type SpeechRecognitionConstructor = new () => SpeechRecognitionLike;

export function getSpeechRecognition(): SpeechRecognitionConstructor | null {
  if (typeof window === 'undefined') return null;
  const scope = window as unknown as {
    SpeechRecognition?: SpeechRecognitionConstructor;
    webkitSpeechRecognition?: SpeechRecognitionConstructor;
  };
  return scope.SpeechRecognition ?? scope.webkitSpeechRecognition ?? null;
}

export function isSpeechRecognitionSupported(): boolean {
  return getSpeechRecognition() !== null;
}

/**
 * Which engine family is running, because language coverage differs sharply
 * between them and the honest advisory shown to the user depends on it.
 *
 * Deliberately coarse: this is used to phrase a caveat, never to gate a feature.
 */
export type SpeechEngine = 'chromium' | 'webkit' | 'other' | 'none';

export function detectSpeechEngine(): SpeechEngine {
  if (typeof window === 'undefined' || !isSpeechRecognitionSupported()) return 'none';
  const ua = navigator.userAgent;
  const scope = window as unknown as { SpeechRecognition?: unknown };
  // Chrome, Edge and other Chromium browsers route dictation through Google's
  // service and cover the Indian languages this project needs.
  if (/Chrome|Chromium|Edg\//.test(ua) && !/OPR\//.test(ua)) return 'chromium';
  // Safari exposes only the webkit-prefixed constructor and uses Apple's
  // on-device or server recognition, with narrower Indic coverage.
  if (/Safari/.test(ua) && !scope.SpeechRecognition) return 'webkit';
  return 'other';
}

/** A selectable dictation language. */
export interface SpeechLanguageOption {
  /** Internal language value, matching the backend `Language` values. */
  value: string;
  /** BCP-47 tag handed to the recognition engine. */
  tag: string;
  /** Name in the language itself. */
  endonym: string;
  /** English name, for the caveat text. */
  englishName: string;
}

/**
 * Dictation languages, Hindi first because it is the primary research language.
 *
 * `tag` values are the BCP-47 identifiers the Web Speech API expects. Whether a
 * given engine honours a given tag is a runtime question - see the module note.
 */
export const SPEECH_LANGUAGES: readonly SpeechLanguageOption[] = [
  { value: 'hindi', tag: 'hi-IN', endonym: 'हिन्दी', englishName: 'Hindi' },
  { value: 'english', tag: 'en-IN', endonym: 'English', englishName: 'English' },
  { value: 'telugu', tag: 'te-IN', endonym: 'తెలుగు', englishName: 'Telugu' },
  { value: 'kannada', tag: 'kn-IN', endonym: 'ಕನ್ನಡ', englishName: 'Kannada' },
  { value: 'malayalam', tag: 'ml-IN', endonym: 'മലയാളം', englishName: 'Malayalam' },
  { value: 'tamil', tag: 'ta-IN', endonym: 'தமிழ்', englishName: 'Tamil' },
] as const;

/**
 * The tag used when the user selects "Auto Detect".
 *
 * This is the honest limit of the Web Speech API: it transcribes *one* language
 * per session and has no auto-detect mode. Selecting Auto therefore falls back to
 * the primary research language, Hindi, and the UI says so rather than implying
 * the engine is detecting anything.
 *
 * Note that the *clinical* language detection is unaffected and genuinely
 * automatic - it runs on the transcript server-side, so speaking English while
 * Auto is selected still yields a correctly detected English assessment if the
 * engine transcribes it.
 */
export const AUTO_SPEECH_VALUE = 'auto';
export const AUTO_SPEECH_FALLBACK_TAG = 'hi-IN';

export function speechTagFor(value: string | null | undefined): string {
  if (!value || value === AUTO_SPEECH_VALUE) return AUTO_SPEECH_FALLBACK_TAG;
  return SPEECH_LANGUAGES.find((entry) => entry.value === value)?.tag ?? AUTO_SPEECH_FALLBACK_TAG;
}

export function speechLanguageFor(value: string | null | undefined): SpeechLanguageOption | null {
  if (!value || value === AUTO_SPEECH_VALUE) return null;
  return SPEECH_LANGUAGES.find((entry) => entry.value === value) ?? null;
}

/**
 * Error classes the Web Speech API can raise, mapped to what the user should do.
 *
 * `translationKey` resolves in the interface locale; `isFatal` distinguishes "try
 * again" from "this will not work here, type instead".
 */
export type SpeechErrorCode =
  | 'not-supported'
  | 'permission-denied'
  | 'no-microphone'
  | 'no-speech'
  | 'language-not-supported'
  | 'network'
  | 'aborted'
  | 'start-failed'
  | 'unknown';

export interface SpeechErrorInfo {
  code: SpeechErrorCode;
  translationKey: string;
  /** True when retrying in this browser will not help. */
  isFatal: boolean;
}

/**
 * Map a raw `SpeechRecognitionErrorEvent.error` string onto a handled class.
 *
 * Every branch here corresponds to a distinct user action, which is the reason
 * they are not collapsed into one generic message: "speak louder" and "your
 * browser cannot do this" are not the same advice.
 */
export function classifySpeechError(raw: string | undefined): SpeechErrorInfo {
  switch (raw) {
    case 'not-allowed':
    case 'service-not-allowed':
      // The user or the platform denied microphone access.
      return { code: 'permission-denied', translationKey: 'voice.errorPermission', isFatal: false };
    case 'audio-capture':
      // No usable input device.
      return { code: 'no-microphone', translationKey: 'voice.errorNoMicrophone', isFatal: false };
    case 'no-speech':
      // Engine heard nothing. Common and recoverable.
      return { code: 'no-speech', translationKey: 'voice.errorNoSpeech', isFatal: false };
    case 'language-not-supported':
      // The decisive case: this engine cannot transcribe the chosen language.
      return {
        code: 'language-not-supported',
        translationKey: 'voice.errorLanguageUnsupported',
        isFatal: true,
      };
    case 'network':
      // Chromium dictation is a network service.
      return { code: 'network', translationKey: 'voice.errorNetwork', isFatal: false };
    case 'aborted':
      return { code: 'aborted', translationKey: 'voice.errorAborted', isFatal: false };
    default:
      return { code: 'unknown', translationKey: 'voice.errorUnknown', isFatal: false };
  }
}
