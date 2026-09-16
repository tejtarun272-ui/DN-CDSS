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

import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useMutation, useQueryClient } from '@tanstack/react-query';

import { ErrorState } from '@/components/States';
import { useMeta } from '@/components/MetaProvider';
import { api, queryKeys } from '@/lib/api';
import { hasIndicScript } from '@/lib/format';
import { useI18n } from '@/lib/i18n';
import { AnalysisLanguageSelector } from '@/components/LanguageSelector';
import { VoiceInput } from '@/components/VoiceInput';
import { AUTO_SPEECH_VALUE, speechTagFor } from '@/lib/speech';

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

  const { t } = useI18n();
  const [text, setText] = useState('');
  // null = detect automatically, which is the default. The user is never
  // forced to classify their own language.
  const [analysisLanguage, setAnalysisLanguage] = useState<string | null>(null);
  // Which control the user is using. Both feed the SAME pipeline; this only
  // decides which input affordance is shown and is recorded as provenance.
  const [inputMethod, setInputMethod] = useState<'text' | 'voice'>('text');
  // Dictation language, independent of the interface locale. Defaults to
  // auto-detect: the patient is never asked to classify their own language
  // before speaking, which matches the typing path, where analysisLanguage is
  // also null by default.
  //
  // What "auto" can and cannot mean here is worth stating precisely. The Web
  // Speech API must be handed one BCP-47 tag per session and exposes no detect
  // mode, so auto cannot mean engine-level detection - it resolves to the
  // primary research language for the audio pass (see AUTO_SPEECH_FALLBACK_TAG).
  // The language of the words is then identified from the transcript by the same
  // server-side detector the typing path uses. VoiceInput says this plainly
  // rather than implying a capability the browser lacks.
  const [speechLanguage, setSpeechLanguage] = useState<string>(AUTO_SPEECH_VALUE);
  const [isListening, setIsListening] = useState(false);
  // True once a transcript has arrived, so the review prompt can be shown.
  const [hasTranscript, setHasTranscript] = useState(false);
  const [stageIndex, setStageIndex] = useState(0);

  const minChars = meta?.input_min_chars ?? 3;
  const maxChars = meta?.input_max_chars ?? 2000;

  const trimmed = text.trim();
  const tooShort = trimmed.length > 0 && trimmed.length < minChars;
  const tooLong = trimmed.length > maxChars;
  const canSubmit = trimmed.length >= minChars && !tooLong;

  const mutation = useMutation({
    mutationFn: (value: string) =>
      api.createAssessment(value, {
        language: analysisLanguage,
        inputMethod,
        // Recorded only for voice, and only as the BCP-47 tag actually used, so
        // cross-method research comparison has the provenance it needs.
        speechLanguage:
          inputMethod === 'voice' ? speechTagFor(speechLanguage) : null,
      }),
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

  /**
   * Append a settled transcript chunk to the symptom text.
   *
   * Appends rather than replaces, so a user can dictate in several passes, and
   * so anything already typed is never destroyed. The text lands in the same
   * textarea as typed input and is **not** submitted: dictation errors are
   * expected, and the user must be able to read and correct the transcript
   * before analysis.
   */
  function appendTranscript(chunk: string) {
    setHasTranscript(true);
    setText((current) => (current ? `${current} ${chunk}` : chunk));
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
          {/*
            Input method. Typing and speaking are two ways to fill the SAME
            textarea and feed the SAME pipeline - there is no separate voice
            analysis path. The choice is recorded as provenance so typed and
            spoken input can be compared in the research dashboard.
          */}
          <fieldset>
            <legend className="label text-xs">{t('voice.sectionLabel')}</legend>
            <div className="mt-1 inline-flex rounded-md border border-slate-300 bg-white p-0.5">
              {(['text', 'voice'] as const).map((method) => (
                <button
                  aria-pressed={inputMethod === method}
                  className={`rounded px-3 py-1.5 text-sm font-medium transition-colors ${
                    inputMethod === method
                      ? 'bg-brand-700 text-white'
                      : 'text-slate-700 hover:bg-slate-100'
                  }`}
                  disabled={mutation.isPending || isListening}
                  key={method}
                  onClick={() => setInputMethod(method)}
                  type="button"
                >
                  {method === 'text' ? t('voice.methodTyping') : t('voice.methodSpeaking')}
                </button>
              ))}
            </div>
          </fieldset>

          {inputMethod === 'voice' ? (
            <VoiceInput
              disabled={mutation.isPending}
              language={speechLanguage}
              onLanguageChange={setSpeechLanguage}
              onListeningChange={setIsListening}
              onTranscript={appendTranscript}
            />
          ) : null}

          <div>
            <label htmlFor="symptom-text" className="label">
              Symptom description
            </label>

            {/*
              One textarea for both input methods. A dictated transcript lands
              here for review and correction before analysis, which is why voice
              never submits on its own.
            */}
            {inputMethod === 'voice' && hasTranscript ? (
              <p className="mt-1 text-xs text-brand-800">{t('voice.reviewNotice')}</p>
            ) : null}

            <textarea
              id="symptom-text"
              value={text}
              onChange={(event) => setText(event.target.value)}
              rows={6}
              maxLength={maxChars + 200}
              disabled={mutation.isPending}
              aria-describedby="symptom-help symptom-count"
              aria-invalid={tooShort || tooLong}
              placeholder={t('assessment.placeholder')}
              className={`input mt-2 min-h-32 resize-y ${hasIndicScript(text) ? 'font-hindi' : ''}`}
              {...(hasIndicScript(text) ? { lang: 'hi' } : {})}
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
          </div>

          {/*
            Output-language control. Defaults to automatic detection, and is
            highlighted after a low-confidence detection so the user is prompted
            only when the system is genuinely unsure - never as a required step.
          */}
          <AnalysisLanguageSelector
            disabled={mutation.isPending}
            highlight={mutation.data?.language.is_uncertain ?? false}
            onChange={setAnalysisLanguage}
            value={analysisLanguage}
          />

          {mutation.data?.language.is_uncertain ? (
            <p className="rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-900" role="status">
              {t('result.uncertainLanguage')}
            </p>
          ) : null}

          <div className="flex flex-wrap items-center gap-3">
            <button type="submit" disabled={!canSubmit || mutation.isPending} className="btn-primary">
              {mutation.isPending ? `${t('assessment.analysing')}\u2026` : t('assessment.submit')}
            </button>
            <button
              type="button"
              onClick={() => {
                setText('');
                setHasTranscript(false);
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
                      {...(hasIndicScript(example.text) ? { lang: 'hi' } : {})}
                      className={`mt-1 block text-sm text-slate-700 ${
                        hasIndicScript(example.text) ? 'font-hindi' : ''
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
                    {...(hasIndicScript(language.example) ? { lang: 'hi' } : {})}
                    className={`mt-0.5 text-sm text-slate-600 ${
                      hasIndicScript(language.example) ? 'font-hindi' : ''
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
