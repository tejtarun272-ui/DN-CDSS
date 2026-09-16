/**
 * Speech recognition lifecycle as a hook.
 *
 * Extracted from the assessment page so the page stays readable and the state
 * machine is testable on its own.
 *
 * Two guarantees this hook exists to enforce
 * ------------------------------------------
 * 1. **It never fabricates a transcript.** There is no example-text fallback on
 *    any error path. If recognition fails, `error` is set and `transcript` stays
 *    empty. A plausible-looking invented symptom description would be worse than
 *    an honest failure in a clinical tool.
 * 2. **It never submits.** The hook only reports a transcript; the caller decides
 *    what to do with it. The user always gets to read and correct the text before
 *    analysis, because dictation errors are expected and silently analysing a
 *    misheard symptom is the failure mode to avoid.
 */
import { useCallback, useEffect, useRef, useState } from 'react';

import {
  classifySpeechError,
  getSpeechRecognition,
  speechTagFor,
  type SpeechErrorInfo,
  type SpeechRecognitionLike,
} from './speech';

export interface UseSpeechRecognitionOptions {
  /** Internal language value, or `auto`. Read at start time, not at mount. */
  language: string;
  /** Called with each stable chunk of recognised speech. */
  onFinalTranscript: (text: string) => void;
}

export interface UseSpeechRecognitionResult {
  /** True while the engine is listening. */
  isListening: boolean;
  /** Unstable text the engine is still revising. Feedback only, never submitted. */
  interimTranscript: string;
  error: SpeechErrorInfo | null;
  /** True once the engine has accepted this language in this session. */
  isLanguageVerified: boolean;
  /** BCP-47 tag actually handed to the engine on the last start. */
  activeTag: string | null;
  start: () => void;
  stop: () => void;
  reset: () => void;
  isSupported: boolean;
}

export function useSpeechRecognition({
  language,
  onFinalTranscript,
}: UseSpeechRecognitionOptions): UseSpeechRecognitionResult {
  const [isListening, setListening] = useState(false);
  const [interimTranscript, setInterim] = useState('');
  const [error, setError] = useState<SpeechErrorInfo | null>(null);
  const [isLanguageVerified, setLanguageVerified] = useState(false);
  const [activeTag, setActiveTag] = useState<string | null>(null);

  const recognitionRef = useRef<SpeechRecognitionLike | null>(null);
  // Held in a ref so the recognition callbacks, which are created once per start,
  // always call the current handler rather than a stale closure.
  const onFinalRef = useRef(onFinalTranscript);
  onFinalRef.current = onFinalTranscript;

  const isSupported = getSpeechRecognition() !== null;

  // Changing language invalidates the previous verification: Chromium accepting
  // hi-IN says nothing about whether it accepts ml-IN.
  useEffect(() => {
    setLanguageVerified(false);
  }, [language]);

  // Abort any in-flight recognition on unmount, so navigating away does not leave
  // the microphone indicator on.
  useEffect(
    () => () => {
      try {
        recognitionRef.current?.abort();
      } catch {
        /* the engine may already have torn down; nothing to recover */
      }
      recognitionRef.current = null;
    },
    [],
  );

  const stop = useCallback(() => {
    try {
      recognitionRef.current?.stop();
    } catch {
      /* stop() throws if not started; harmless */
    }
    setListening(false);
    setInterim('');
  }, []);

  const reset = useCallback(() => {
    setError(null);
    setInterim('');
  }, []);

  const start = useCallback(() => {
    setError(null);
    setInterim('');

    const Recognition = getSpeechRecognition();
    if (!Recognition) {
      setError({
        code: 'not-supported',
        translationKey: 'voice.errorNotSupported',
        isFatal: true,
      });
      return;
    }

    const tag = speechTagFor(language);
    let recognition: SpeechRecognitionLike;
    try {
      recognition = new Recognition();
    } catch {
      setError({ code: 'start-failed', translationKey: 'voice.errorStartFailed', isFatal: false });
      return;
    }

    recognition.lang = tag;
    // Keep listening across natural pauses: a patient describing symptoms pauses
    // to think, and a single-shot session would cut them off mid-description.
    recognition.continuous = true;
    // Interim results drive the live "listening" feedback. They are shown but never
    // written into the symptom text, because they get revised.
    recognition.interimResults = true;
    recognition.maxAlternatives = 1;

    recognition.onstart = () => {
      setListening(true);
      // The engine started without rejecting the tag, which is the only positive
      // evidence available that this language is usable here.
      setLanguageVerified(true);
    };

    recognition.onresult = (event) => {
      let finalChunk = '';
      let interimChunk = '';
      // Walk only the results the engine has newly touched.
      for (let index = event.resultIndex; index < event.results.length; index += 1) {
        const result = event.results[index];
        const alternative = result?.[0];
        if (!alternative) continue;
        if (result.isFinal) {
          finalChunk += alternative.transcript;
        } else {
          interimChunk += alternative.transcript;
        }
      }
      setInterim(interimChunk.trim());
      const settled = finalChunk.trim();
      if (settled) {
        // Hand the stable text to the caller, which appends it to the textarea for
        // the user to review and correct.
        onFinalRef.current(settled);
      }
    };

    recognition.onerror = (event) => {
      const info = classifySpeechError(event.error);
      // `aborted` is what a deliberate stop() produces; reporting it as a failure
      // would show an error every time the user pressed Stop.
      if (info.code !== 'aborted') {
        setError(info);
      }
      if (info.code === 'language-not-supported') {
        setLanguageVerified(false);
      }
      setListening(false);
      setInterim('');
    };

    recognition.onend = () => {
      setListening(false);
      setInterim('');
    };

    recognitionRef.current = recognition;
    setActiveTag(tag);
    try {
      recognition.start();
      // Optimistic: onstart confirms, onerror corrects. Without this the button
      // would not change state until the engine responds, which can take a moment.
      setListening(true);
    } catch {
      setError({ code: 'start-failed', translationKey: 'voice.errorStartFailed', isFatal: false });
      setListening(false);
    }
  }, [language]);

  return {
    isListening,
    interimTranscript,
    error,
    isLanguageVerified,
    activeTag,
    start,
    stop,
    reset,
    isSupported,
  };
}
