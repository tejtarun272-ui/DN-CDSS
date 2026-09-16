/**
 * Tests for the speech-recognition support layer.
 *
 * These cover the parts that are decidable without a real engine: the language
 * table, tag resolution, and error classification. Actual dictation cannot be
 * unit-tested — it needs a microphone, a network service and a human speaking —
 * so browser behaviour is recorded in `docs/VOICE_INPUT.md` from manual testing
 * rather than asserted here.
 *
 * The most important assertions are the ones that guard against dishonesty:
 * that every error class maps to a distinct message, and that
 * `language-not-supported` is the only fatal one.
 */
import { describe, expect, it } from 'vitest';

import {
  AUTO_SPEECH_FALLBACK_TAG,
  AUTO_SPEECH_VALUE,
  SPEECH_LANGUAGES,
  classifySpeechError,
  speechLanguageFor,
  speechTagFor,
  type SpeechErrorCode,
} from '@/lib/speech';

describe('dictation language table', () => {
  it('offers exactly the six supported languages', () => {
    expect(SPEECH_LANGUAGES).toHaveLength(6);
    expect(SPEECH_LANGUAGES.map((entry) => entry.value)).toEqual([
      // Hindi first: it is the primary research language.
      'hindi',
      'english',
      'telugu',
      'kannada',
      'malayalam',
      'tamil',
    ]);
  });

  it('uses well-formed BCP-47 tags', () => {
    for (const entry of SPEECH_LANGUAGES) {
      expect(entry.tag).toMatch(/^[a-z]{2}-[A-Z]{2}$/);
      expect(entry.endonym).toBeTruthy();
      expect(entry.englishName).toBeTruthy();
    }
  });

  it('has distinct tags and endonyms', () => {
    const tags = SPEECH_LANGUAGES.map((entry) => entry.tag);
    const endonyms = SPEECH_LANGUAGES.map((entry) => entry.endonym);
    expect(new Set(tags).size).toBe(tags.length);
    expect(new Set(endonyms).size).toBe(endonyms.length);
  });

  it('matches the backend language values', () => {
    // These must be the internal Language values, or the provenance recorded for
    // a voice assessment would not join against the language tables.
    const backendValues = ['hindi', 'english', 'telugu', 'kannada', 'malayalam', 'tamil'];
    expect(SPEECH_LANGUAGES.map((entry) => entry.value).sort()).toEqual(backendValues.sort());
  });
});

describe('speechTagFor', () => {
  it('resolves each language to its tag', () => {
    expect(speechTagFor('telugu')).toBe('te-IN');
    expect(speechTagFor('tamil')).toBe('ta-IN');
    expect(speechTagFor('hindi')).toBe('hi-IN');
  });

  it('falls back to Hindi for auto, since the API cannot auto-detect', () => {
    // The Web Speech API transcribes one language per session and has no detect
    // mode. Auto therefore uses the primary research language, and the UI says so.
    expect(speechTagFor(AUTO_SPEECH_VALUE)).toBe(AUTO_SPEECH_FALLBACK_TAG);
    expect(AUTO_SPEECH_FALLBACK_TAG).toBe('hi-IN');
  });

  it('falls back rather than throwing on unknown input', () => {
    expect(speechTagFor(null)).toBe('hi-IN');
    expect(speechTagFor(undefined)).toBe('hi-IN');
    expect(speechTagFor('klingon')).toBe('hi-IN');
  });
});

describe('speechLanguageFor', () => {
  it('returns the entry for a known language', () => {
    expect(speechLanguageFor('malayalam')?.endonym).toBe('മലയാളം');
  });

  it('returns null for auto and unknown values', () => {
    // Null rather than a default entry, so the UI can distinguish "no specific
    // language chosen" from "Hindi chosen".
    expect(speechLanguageFor(AUTO_SPEECH_VALUE)).toBeNull();
    expect(speechLanguageFor('klingon')).toBeNull();
    expect(speechLanguageFor(null)).toBeNull();
  });
});

describe('classifySpeechError', () => {
  const cases: Array<[string | undefined, SpeechErrorCode]> = [
    ['not-allowed', 'permission-denied'],
    ['service-not-allowed', 'permission-denied'],
    ['audio-capture', 'no-microphone'],
    ['no-speech', 'no-speech'],
    ['language-not-supported', 'language-not-supported'],
    ['network', 'network'],
    ['aborted', 'aborted'],
    ['something-new-from-a-future-browser', 'unknown'],
    [undefined, 'unknown'],
  ];

  it.each(cases)('maps %s to %s', (raw, expected) => {
    expect(classifySpeechError(raw).code).toBe(expected);
  });

  it('gives every error class a distinct message key', () => {
    // Collapsing these into one generic message was the previous behaviour and is
    // the thing being prevented: "speak louder" and "your browser cannot do this"
    // are not the same advice.
    const keys = cases.map(([raw]) => classifySpeechError(raw).translationKey);
    const distinct = new Set(keys);
    // unknown appears twice in the table, so expect one fewer than the case count.
    expect(distinct.size).toBe(new Set(cases.map(([, code]) => code)).size);
    for (const key of keys) {
      expect(key.startsWith('voice.error')).toBe(true);
    }
  });

  it('treats only language-not-supported as fatal', () => {
    // Fatal means retrying in this browser will not help, which is true for an
    // unsupported language and false for a denied permission or a network blip.
    expect(classifySpeechError('language-not-supported').isFatal).toBe(true);
    for (const raw of ['not-allowed', 'no-speech', 'network', 'audio-capture', 'aborted']) {
      expect(classifySpeechError(raw).isFatal).toBe(false);
    }
  });
});
