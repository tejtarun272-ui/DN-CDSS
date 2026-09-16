/**
 * Voice dictation controls.
 *
 * Owns the microphone button, the dictation-language selector, the listening
 * state and the error surface. The transcript itself goes into the page's
 * symptom textarea via `onTranscript`, so the user reads and edits it there
 * before analysing - this component never triggers analysis.
 *
 * Accessibility notes, since voice input is largely an accessibility feature:
 * - the recording state is announced via `role="status"` and `aria-live`, not
 *   conveyed by colour alone
 * - the button carries `aria-pressed` so its state is readable
 * - errors use `role="alert"`
 * - every control is reachable and operable from the keyboard
 * - dictation is never required; the textarea remains fully usable
 */
import { useI18n } from '../lib/i18n';
import {
  AUTO_SPEECH_VALUE,
  SPEECH_LANGUAGES,
  detectSpeechEngine,
  speechLanguageFor,
} from '../lib/speech';
import { useSpeechRecognition } from '../lib/useSpeechRecognition';

interface VoiceInputProps {
  /** Appends a settled transcript chunk to the symptom text. */
  onTranscript: (text: string) => void;
  /** Dictation language value, or `auto`. */
  language: string;
  onLanguageChange: (value: string) => void;
  disabled?: boolean;
  /** Reports listening state up, so the page can label the textarea. */
  onListeningChange?: (listening: boolean) => void;
}

export function VoiceInput({
  onTranscript,
  language,
  onLanguageChange,
  disabled = false,
  onListeningChange,
}: VoiceInputProps) {
  const { t } = useI18n();
  const engine = detectSpeechEngine();
  const speech = useSpeechRecognition({ language, onFinalTranscript: onTranscript });

  const selected = speechLanguageFor(language);

  function toggle() {
    if (speech.isListening) {
      speech.stop();
      onListeningChange?.(false);
    } else {
      speech.start();
      onListeningChange?.(true);
    }
  }

  // No engine at all: say so once, plainly, and get out of the way. The textarea
  // is unaffected, so this is a missing convenience rather than a blocked task.
  if (!speech.isSupported) {
    return (
      <p className="rounded-md border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-600">
        {t('voice.errorNotSupported')}
      </p>
    );
  }

  return (
    <div className="space-y-2 rounded-md border border-slate-200 bg-slate-50 p-3">
      <div className="flex flex-wrap items-end gap-3">
        <div className="min-w-[10rem]">
          <label className="label text-xs" htmlFor="speech-language">
            {t('voice.languageLabel')}
          </label>
          <select
            aria-describedby="speech-language-help"
            className="w-full rounded-md border border-slate-300 bg-white px-2 py-1.5 text-sm text-slate-800 focus:border-sky-500 focus:outline-none focus:ring-2 focus:ring-sky-200"
            disabled={disabled || speech.isListening}
            id="speech-language"
            onChange={(event) => onLanguageChange(event.target.value)}
            value={language}
          >
            {/*
              Auto-detect first, because it is the default and the path a patient
              should normally take. The explicit languages follow as an optional
              override for when browser dictation mishears a language.
            */}
            <option value={AUTO_SPEECH_VALUE}>{t('voice.languageAuto')}</option>
            {SPEECH_LANGUAGES.map((entry) => (
              <option key={entry.value} value={entry.value}>
                {entry.endonym}
              </option>
            ))}
          </select>
        </div>

        <button
          aria-pressed={speech.isListening}
          className={
            speech.isListening
              ? 'btn bg-alert-500 text-white hover:bg-alert-600'
              : 'btn-secondary'
          }
          disabled={disabled}
          onClick={toggle}
          type="button"
        >
          <span aria-hidden="true">{speech.isListening ? '\u25A0' : '\u25CF'}</span>
          {speech.isListening ? t('voice.stop') : t('voice.start')}
        </button>
      </div>

      {/*
        Auto-detect is the default, but it is not engine-level detection, and the
        notice says so. The Web Speech API transcribes one language per session
        and has no detect mode, so the audio pass has to start from some tag.
        Stating that is better than implying a capability the API lacks - and the
        detection that decides the clinical language, run on the transcript by the
        same code path as typed input, genuinely is automatic.
      */}
      <p className="text-xs text-slate-500" id="speech-language-help">
        {language === AUTO_SPEECH_VALUE ? t('voice.autoNotice') : t('voice.languageHelp')}
      </p>

      {/* Live region: recording state must be announced, not only coloured. */}
      <div aria-atomic="true" aria-live="polite" role="status">
        {speech.isListening ? (
          <p className="flex items-center gap-2 text-sm font-medium text-alert-700">
            <span
              aria-hidden="true"
              className="inline-block h-2 w-2 animate-pulse rounded-full bg-alert-500"
            />
            {t('voice.listening')}
            {selected ? ` (${selected.endonym})` : ''}
          </p>
        ) : null}
        {speech.interimTranscript ? (
          <p className="mt-1 text-sm italic text-slate-500">
            {/* Interim text is unstable and is never written into the symptom
                field; it exists so the user can see recognition is working. */}
            {speech.interimTranscript}
          </p>
        ) : null}
      </div>

      {speech.error ? (
        <div
          className="rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-900"
          role="alert"
        >
          <p>{t(speech.error.translationKey)}</p>
          {/*
            Only shown for language-not-supported, which is the one error where
            the cause is the browser rather than the user or the network. Naming
            the engine turns a dead end into an actionable next step.
          */}
          {speech.error.code === 'language-not-supported' ? (
            <p className="mt-1">
              {t('voice.engineCaveat', {
                language: selected?.englishName ?? t('voice.languageAuto'),
                engine: engine === 'webkit' ? 'Safari' : engine === 'chromium' ? 'Chrome' : 'this browser',
              })}
            </p>
          ) : null}
        </div>
      ) : null}

      {/*
        Standing advisory for engines with known-narrow Indic coverage. Phrased as
        "may not be available" because it genuinely cannot be determined until the
        engine is asked - the API exposes no supported-language list.
      */}
      {engine === 'webkit' || engine === 'other' ? (
        <p className="text-xs text-slate-500">{t('voice.engineLimited')}</p>
      ) : null}
    </div>
  );
}
