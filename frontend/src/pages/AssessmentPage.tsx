/**
 * Symptom Assessment page: the primary input surface.
 *
 * Notable behaviour:
 *
 * - Submitting calls `POST /api/assessment`, which runs the real pipeline. The
 *   example prompts are *inputs*, not shortcuts to canned answers: picking one
 *   fills the textarea and the same inference path runs.
 * - The loading state names the pipeline stages, because a cold start also loads
 *   the transformer and can take tens of seconds; a bare spinner would look hung.
 * - Voice input uses the browser's `SpeechRecognition` where available and is
 *   completely absent otherwise. It never blocks typing, per the brief.
 * - Length limits come from `/api/meta`, so the client and server agree without
 *   the numbers being duplicated in the frontend.
 */

import { useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useMutation, useQueryClient } from '@tanstack/react-query';

import { ErrorState } from '@/components/States';
import { useMeta } from '@/components/MetaProvider';
import { api, queryKeys } from '@/lib/api';
import { hasDevanagari } from '@/lib/format';

/** Minimal shape of the vendor-prefixed browser speech API. */
interface SpeechRecognitionLike {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  start: () => void;
  stop: () => void;
  onresult: ((event: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void) | null;
  onerror: ((event: { error?: string }) => void) | null;
  onend: (() => void) | null;
}

type SpeechRecognitionConstructor = new () => SpeechRecognitionLike;

function getSpeechRecognition(): SpeechRecognitionConstructor | null {
  if (typeof window === 'undefined') return null;
  const candidate =
    (window as unknown as { SpeechRecognition?: SpeechRecognitionConstructor }).SpeechRecognition ??
    (window as unknown as { webkitSpeechRecognition?: SpeechRecognitionConstructor })
      .webkitSpeechRecognition;
  return candidate ?? null;
}

const PIPELINE_STAGES = [
  'Normalising text and identifying language',
  'Tokenising with the transformer',
  'Running inference over candidate phrases',
  'Grounding mentions to clinical concepts',
  'Retrieving supporting evidence',
  'Applying the decision ruleset',
];

export function AssessmentPage() {
  const { meta } = useMeta();
  const navigate = useNavigate();
  const queryClient = useQueryClient();

  const [text, setText] = useState('');
  const [listening, setListening] = useState(false);
  const [voiceError, setVoiceError] = useState<string | null>(null);
  const [stageIndex, setStageIndex] = useState(0);
  const recognitionRef = useRef<SpeechRecognitionLike | null>(null);

  const speechSupported = useMemo(() => getSpeechRecognition() !== null, []);
  const minChars = meta?.input_min_chars ?? 3;
  const maxChars = meta?.input_max_chars ?? 2000;

  const trimmed = text.trim();
  const tooShort = trimmed.length > 0 && trimmed.length < minChars;
  const tooLong = trimmed.length > maxChars;
  const canSubmit = trimmed.length >= minChars && !tooLong;

  const mutation = useMutation({
    mutationFn: (value: string) => api.createAssessment(value),
    onSuccess: (assessment) => {
      // Seed the cache so the analysis page renders instantly without refetching.
      queryClient.setQueryData(queryKeys.assessment(assessment.id), assessment);
      queryClient.invalidateQueries({ queryKey: ['assessments'] });
      queryClient.invalidateQueries({ queryKey: queryKeys.statistics });
      navigate(`/analysis/${assessment.id}`);
    },
  });

  // Advance the stage caption while the request is in flight. Purely indicative:
  // it describes the pipeline order, and is not a progress measurement.
  useEffect(() => {
    if (!mutation.isPending) {
      setStageIndex(0);
      return;
    }
    const timer = setInterval(() => {
      setStageIndex((index) => Math.min(index + 1, PIPELINE_STAGES.length - 1));
    }, 1200);
    return () => clearInterval(timer);
  }, [mutation.isPending]);

  useEffect(() => {
    return () => {
      recognitionRef.current?.stop();
    };
  }, []);

  function toggleVoice() {
    setVoiceError(null);
    if (listening) {
      recognitionRef.current?.stop();
      setListening(false);
      return;
    }
    const Recognition = getSpeechRecognition();
    if (!Recognition) {
      setVoiceError('Speech recognition is not available in this browser.');
      return;
    }
    const recognition = new Recognition();
    // hi-IN covers Hindi dictation; the transcript is inserted as plain text and
    // then travels the identical pipeline as typed input.
    recognition.lang = 'hi-IN';
    recognition.continuous = false;
    recognition.interimResults = false;
    recognition.onresult = (event) => {
      const transcript = Array.from({ length: event.results.length }, (_, index) => {
        const result = event.results[index];
        return result?.[0]?.transcript ?? '';
      })
        .join(' ')
        .trim();
      if (transcript) {
        setText((current) => (current ? `${current} ${transcript}` : transcript));
      }
    };
    recognition.onerror = (event) => {
      setVoiceError(
        event.error === 'not-allowed'
          ? 'Microphone permission was denied. You can type instead.'
          : 'Speech recognition failed. You can type instead.',
      );
      setListening(false);
    };
    recognition.onend = () => setListening(false);
    recognitionRef.current = recognition;
    try {
      recognition.start();
      setListening(true);
    } catch {
      setVoiceError('Could not start speech recognition. You can type instead.');
      setListening(false);
    }
  }

  function handleSubmit(event: React.FormEvent) {
    event.preventDefault();
    if (canSubmit && !mutation.isPending) {
      mutation.mutate(trimmed);
    }
  }

  return (
    <div className="mx-auto max-w-4xl space-y-6">
      <header>
        <h1 className="text-2xl font-bold text-slate-900">Symptom assessment</h1>
        <p className="mt-1 text-sm text-slate-600">
          Describe the symptoms in Hindi, Hinglish or English, in your own words. The text is
          analysed by a multilingual transformer, grounded against a clinical terminology, and scored
          against a published screening questionnaire.
        </p>
      </header>

      <form onSubmit={handleSubmit} className="card">
        <div className="card-body space-y-4">
          <div>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <label htmlFor="symptom-text" className="label">
                Symptom description
              </label>
              {speechSupported ? (
                <button
                  type="button"
                  onClick={toggleVoice}
                  aria-pressed={listening}
                  className={listening ? 'btn bg-alert-500 text-white' : 'btn-secondary'}
                >
                  <span aria-hidden="true">{listening ? '\u25A0' : '\u25CF'}</span>
                  {listening ? 'Stop recording' : 'Speak in Hindi'}
                </button>
              ) : null}
            </div>

            <textarea
              id="symptom-text"
              value={text}
              onChange={(event) => setText(event.target.value)}
              rows={6}
              maxLength={maxChars + 200}
              disabled={mutation.isPending}
              aria-describedby="symptom-help symptom-count"
              aria-invalid={tooShort || tooLong}
              placeholder="उदाहरण: मेरे पैरों में तीन महीने से जलन और सुन्नपन है, रात में ज्यादा होता है"
              className={`input mt-2 min-h-32 resize-y ${hasDevanagari(text) ? 'font-hindi' : ''}`}
              {...(hasDevanagari(text) ? { lang: 'hi' } : {})}
            />

            <div className="mt-1.5 flex flex-wrap items-center justify-between gap-2">
              <p id="symptom-help" className="text-xs text-slate-500">
                No personal details are requested. Do not include your name or contact information.
              </p>
              <p
                id="symptom-count"
                aria-live="polite"
                className={`text-xs font-medium ${tooLong ? 'text-alert-700' : 'text-slate-500'}`}
              >
                {trimmed.length} / {maxChars}
              </p>
            </div>

            {tooShort ? (
              <p role="alert" className="mt-1 text-xs text-alert-700">
                Please write at least {minChars} characters.
              </p>
            ) : null}
            {tooLong ? (
              <p role="alert" className="mt-1 text-xs text-alert-700">
                Please shorten the description to {maxChars} characters or fewer.
              </p>
            ) : null}
            {voiceError ? (
              <p role="alert" className="mt-1 text-xs text-amber-800">
                {voiceError}
              </p>
            ) : null}
          </div>

          <div className="flex flex-wrap items-center gap-3">
            <button type="submit" disabled={!canSubmit || mutation.isPending} className="btn-primary">
              {mutation.isPending ? 'Analysing\u2026' : 'Analyse symptoms'}
            </button>
            <button
              type="button"
              onClick={() => {
                setText('');
                setVoiceError(null);
                mutation.reset();
              }}
              disabled={mutation.isPending || text.length === 0}
              className="btn-ghost"
            >
              Clear
            </button>
          </div>

          {mutation.isPending ? (
            <div className="rounded-lg border border-brand-200 bg-brand-50 p-4">
              <p
                role="status"
                aria-live="polite"
                className="flex items-center gap-2 text-sm font-medium text-brand-900"
              >
                <span
                  aria-hidden="true"
                  className="h-4 w-4 animate-spin rounded-full border-2 border-brand-300 border-t-brand-700"
                />
                {PIPELINE_STAGES[stageIndex]}
              </p>
              <p className="mt-1.5 text-xs text-brand-800">
                The first analysis after the server starts also loads the transformer, which can take
                a little longer.
              </p>
            </div>
          ) : null}

          {mutation.isError ? (
            <ErrorState error={mutation.error} onRetry={() => mutation.mutate(trimmed)} />
          ) : null}
        </div>
      </form>

      {/* ------------------------------------------------------- examples */}
      {meta?.example_inputs?.length ? (
        <section aria-labelledby="examples-heading" className="card">
          <div className="card-header">
            <div>
              <h2 id="examples-heading" className="text-base font-bold text-slate-900">
                Example descriptions
              </h2>
              <p className="mt-0.5 text-xs text-slate-500">
                These fill the box above. Each one is analysed live by the same pipeline &mdash;
                there are no stored answers.
              </p>
            </div>
          </div>
          <div className="card-body">
            <ul className="space-y-2">
              {meta.example_inputs.map((example) => (
                <li key={example.label}>
                  <button
                    type="button"
                    onClick={() => {
                      setText(example.text);
                      mutation.reset();
                    }}
                    disabled={mutation.isPending}
                    className="w-full rounded-lg border border-slate-200 p-3 text-left transition-colors hover:border-brand-300 hover:bg-brand-50 disabled:opacity-50"
                  >
                    <span className="block text-xs font-medium uppercase tracking-wide text-brand-700">
                      {example.label}
                    </span>
                    <span
                      {...(hasDevanagari(example.text) ? { lang: 'hi' } : {})}
                      className={`mt-1 block text-sm text-slate-700 ${
                        hasDevanagari(example.text) ? 'font-hindi' : ''
                      }`}
                    >
                      {example.text}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          </div>
        </section>
      ) : null}

      {/* --------------------------------------------- supported languages */}
      {meta?.supported_languages?.length ? (
        <section aria-labelledby="languages-heading" className="card">
          <div className="card-header">
            <h2 id="languages-heading" className="text-base font-bold text-slate-900">
              Supported input styles
            </h2>
          </div>
          <div className="card-body">
            <dl className="grid gap-3 sm:grid-cols-2">
              {meta.supported_languages.map((language) => (
                <div key={language.code} className="rounded-lg bg-slate-50 p-3">
                  <dt className="text-sm font-semibold text-slate-800">{language.label}</dt>
                  <dd
                    {...(hasDevanagari(language.example) ? { lang: 'hi' } : {})}
                    className={`mt-0.5 text-sm text-slate-600 ${
                      hasDevanagari(language.example) ? 'font-hindi' : ''
                    }`}
                  >
                    {language.example}
                  </dd>
                </div>
              ))}
            </dl>
          </div>
        </section>
      ) : null}
    </div>
  );
}
