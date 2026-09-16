/**
 * Symptom Assessment page: the primary input surface.
 *
 * Notable behaviour:
 *
 * - Submitting calls `POST /api/assessment`, which runs the real pipeline. The
 *   example prompts are *inputs*, not shortcuts to canned answers: picking one
 *   fills the textarea and the same inference path runs.
 * - Voice input uses the browser's `SpeechRecognition` where available and is
 *   completely absent otherwise. It never blocks typing, per the brief.
 * - Length limits come from `/api/meta`, so the client and server agree without
 *   the numbers being duplicated in the frontend.
 *
 * On the processing indicator - why there is only one stage
 * --------------------------------------------------------
 * An earlier version cycled through six stage captions on a 1.2s timer while the
 * request was in flight. It looked informative and was not: `POST /api/assessment`
 * is a single round trip with no progress stream, so the captions advanced on
 * their own schedule and would happily claim "retrieving supporting evidence"
 * during a connection timeout.
 *
 * This version shows one honest state plus a genuinely measured elapsed time, and
 * lists the pipeline stages as static documentation of what the request does -
 * with no active, current or completed styling on them, because the client cannot
 * know which one is running. Real per-stage numbers do exist, but only afterwards:
 * the response carries `stage_timings_ms`, which the analysis page reports.
 *
 * On the language indicator - script, not language
 * -----------------------------------------------
 * The badge under the textarea names the SCRIPT, computed locally by counting
 * characters. It does not guess the language, because for Latin text that is
 * genuinely ambiguous - "mere pair mein jalan hai" is romanised Hindi, not English
 * - and the backend owns that decision and reports its reasoning. Guessing in the
 * browser would risk contradicting the server on the next screen.
 */

import { useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useMutation, useQueryClient } from '@tanstack/react-query';

import { ErrorState } from '@/components/States';
import { useMeta } from '@/components/MetaProvider';
import { GridTexture } from '@/components/NeuralBackground';
import { SectionHeader } from '@/components/ui';
import { api, queryKeys } from '@/lib/api';
import { detectScript, hasIndicScript } from '@/lib/format';
import { useI18n } from '@/lib/i18n';
import { AnalysisLanguageSelector } from '@/components/LanguageSelector';
import { VoiceInput } from '@/components/VoiceInput';
import { AUTO_SPEECH_VALUE, speechTagFor } from '@/lib/speech';

/**
 * What the request does, in order. Presented as documentation, never as progress:
 * nothing here is highlighted or ticked off, because the client has no way to know
 * which stage the server is in.
 */
const PIPELINE_STAGES = [
  'Normalise text and identify language',
  'Tokenise with the transformer',
  'Run inference over candidate phrases',
  'Ground mentions to clinical concepts',
  'Retrieve supporting evidence',
  'Apply the decision ruleset',
];

const INPUT_TIPS = [
  'Write the way you speak. Grammar, spelling and complete sentences are not required.',
  'Mixing languages is fine, including English clinical words inside an Indic sentence.',
  'Say when it started and whether it is worse at night, if you know.',
  'If a symptom is absent, say so plainly - a denial is recorded as a denial.',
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
  const [elapsedMs, setElapsedMs] = useState(0);
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  const minChars = meta?.input_min_chars ?? 3;
  const maxChars = meta?.input_max_chars ?? 2000;

  const trimmed = text.trim();
  const tooShort = trimmed.length > 0 && trimmed.length < minChars;
  const tooLong = trimmed.length > maxChars;
  const canSubmit = trimmed.length >= minChars && !tooLong;
  const isIndic = hasIndicScript(text);

  // Local, deterministic, and cheap. Recomputed only when the text changes.
  const script = useMemo(() => detectScript(text), [text]);

  const mutation = useMutation({
    mutationFn: (value: string) =>
      api.createAssessment(value, {
        language: analysisLanguage,
        inputMethod,
        // Recorded only for voice, and only as the BCP-47 tag actually used, so
        // cross-method research comparison has the provenance it needs.
        speechLanguage: inputMethod === 'voice' ? speechTagFor(speechLanguage) : null,
      }),
    onSuccess: (assessment) => {
      // Seed the cache so the analysis page renders instantly without refetching.
      queryClient.setQueryData(queryKeys.assessment(assessment.id), assessment);
      queryClient.invalidateQueries({ queryKey: ['assessments'] });
      queryClient.invalidateQueries({ queryKey: queryKeys.statistics });
      navigate(`/analysis/${assessment.id}`);
    },
  });

  // Elapsed time is measured, not simulated. It is the only progress signal the
  // client can honestly offer for a single-round-trip request.
  useEffect(() => {
    if (!mutation.isPending) {
      setElapsedMs(0);
      return;
    }
    const startedAt = performance.now();
    const timer = window.setInterval(() => {
      setElapsedMs(performance.now() - startedAt);
    }, 100);
    return () => window.clearInterval(timer);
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

  const counterTone = tooLong
    ? 'text-danger-ink'
    : trimmed.length > maxChars * 0.9
      ? 'text-warn-ink'
      : 'text-muted';

  return (
    <div className="space-y-6">
      {/* ---------------------------------------------------------- heading */}
      <header className="relative isolate overflow-hidden rounded-2xl border border-line bg-surface px-5 py-6 sm:px-7 sm:py-8">
        <GridTexture />
        <div className="relative max-w-3xl">
          <p className="eyebrow">Clinical decision support</p>
          <h1 className="mt-1.5 text-2xl font-bold tracking-tight text-ink sm:text-3xl">
            {t('assessment.title')}
          </h1>
          <p className="mt-2 max-w-2xl text-sm leading-relaxed text-muted">
            Describe the symptoms in your own words, by typing or speaking, in any supported
            language. The text is analysed by a multilingual transformer, grounded against a clinical
            terminology, and scored against a published screening questionnaire.
          </p>
        </div>
      </header>

      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_20rem]">
        {/* ==================================================== input column */}
        <div className="space-y-6">
          <form className="card" onSubmit={handleSubmit}>
            <div className="card-body space-y-5">
              {/*
                Input method. Typing and speaking are two ways to fill the SAME
                textarea and feed the SAME pipeline - there is no separate voice
                analysis path. The choice is recorded as provenance so typed and
                spoken input can be compared in the research dashboard.
              */}
              <fieldset>
                <legend className="eyebrow mb-2">{t('voice.sectionLabel')}</legend>
                <div className="inline-flex rounded-xl border border-line bg-subtle p-1">
                  {(['text', 'voice'] as const).map((method) => (
                    <button
                      aria-pressed={inputMethod === method}
                      className={`flex items-center gap-2 rounded-lg px-3.5 py-2 text-sm font-semibold transition-all duration-200 ${
                        inputMethod === method
                          ? 'bg-surface text-accent-ink shadow-sm'
                          : 'text-muted hover:text-ink'
                      }`}
                      disabled={mutation.isPending || isListening}
                      key={method}
                      onClick={() => setInputMethod(method)}
                      type="button"
                    >
                      {method === 'text' ? (
                        <svg
                          aria-hidden="true"
                          className="h-4 w-4"
                          fill="none"
                          stroke="currentColor"
                          strokeLinecap="round"
                          strokeWidth="2"
                          viewBox="0 0 24 24"
                        >
                          <path d="M4 7h16M4 12h10M4 17h7" />
                        </svg>
                      ) : (
                        <svg
                          aria-hidden="true"
                          className="h-4 w-4"
                          fill="none"
                          stroke="currentColor"
                          strokeLinecap="round"
                          strokeWidth="2"
                          viewBox="0 0 24 24"
                        >
                          <rect height="11" rx="3" width="7" x="8.5" y="2.5" />
                          <path d="M5 11a7 7 0 0 0 14 0M12 18v3.5" />
                        </svg>
                      )}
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
                <div className="flex flex-wrap items-baseline justify-between gap-2">
                  <label className="label" htmlFor="symptom-text">
                    {t('assessment.inputLabel')}
                  </label>
                  {/*
                    Script, not language. Local and exact; the language decision
                    belongs to the server and appears on the result page.
                  */}
                  {script.script ? (
                    <span
                      aria-live="polite"
                      className="badge bg-accent-tint text-accent-ink"
                      title="Script is detected locally from the characters. The language is determined by the server when you analyse."
                    >
                      <svg
                        aria-hidden="true"
                        className="h-3 w-3"
                        fill="none"
                        stroke="currentColor"
                        strokeLinecap="round"
                        strokeWidth="2"
                        viewBox="0 0 24 24"
                      >
                        <path d="M4 7V5h16v2M9 19h6M12 5v14" />
                      </svg>
                      {script.script} script
                      {script.isMixed ? ' \u00b7 mixed' : ''}
                    </span>
                  ) : null}
                </div>

                {/*
                  One textarea for both input methods. A dictated transcript lands
                  here for review and correction before analysis, which is why voice
                  never submits on its own.
                */}
                {inputMethod === 'voice' && hasTranscript ? (
                  <p className="mt-1.5 flex items-start gap-1.5 text-xs text-accent-ink">
                    <svg
                      aria-hidden="true"
                      className="mt-0.5 h-3.5 w-3.5 shrink-0"
                      fill="none"
                      stroke="currentColor"
                      strokeLinecap="round"
                      strokeWidth="2"
                      viewBox="0 0 24 24"
                    >
                      <path d="M12 8v5M12 16.5v.01" />
                      <circle cx="12" cy="12" r="9" />
                    </svg>
                    {t('voice.reviewNotice')}
                  </p>
                ) : null}

                <div className="relative mt-2">
                  <textarea
                    aria-describedby="symptom-help symptom-count"
                    aria-invalid={tooShort || tooLong}
                    className={`textarea min-h-40 resize-y leading-relaxed ${isIndic ? 'font-hindi' : ''}`}
                    disabled={mutation.isPending}
                    id="symptom-text"
                    maxLength={maxChars + 200}
                    onChange={(event) => setText(event.target.value)}
                    placeholder={t('assessment.placeholder')}
                    ref={textareaRef}
                    rows={7}
                    value={text}
                    {...(isIndic ? { lang: 'hi' } : {})}
                  />
                  {/*
                    The label deliberately does not repeat "symptom description":
                    that phrase belongs to the textarea's own label, and duplicating
                    it makes an accessible-name lookup ambiguous for assistive tech
                    and for tests alike.
                  */}
                  {text.length > 0 && !mutation.isPending ? (
                    <button
                      aria-label="Clear input"
                      className="absolute right-2.5 top-2.5 grid h-7 w-7 place-items-center rounded-md
                                 text-faint transition-colors hover:bg-subtle hover:text-ink"
                      onClick={() => {
                        setText('');
                        setHasTranscript(false);
                        mutation.reset();
                        textareaRef.current?.focus();
                      }}
                      title="Clear"
                      type="button"
                    >
                      <svg
                        aria-hidden="true"
                        className="h-4 w-4"
                        fill="none"
                        stroke="currentColor"
                        strokeLinecap="round"
                        strokeWidth="2"
                        viewBox="0 0 24 24"
                      >
                        <path d="M6 6l12 12M18 6L6 18" />
                      </svg>
                    </button>
                  ) : null}
                </div>

                <div className="mt-2 flex flex-wrap items-center justify-between gap-2">
                  <p className="text-xs text-muted" id="symptom-help">
                    No personal details are requested. Do not include your name or contact
                    information.
                  </p>
                  <p
                    aria-live="polite"
                    className={`text-xs font-semibold tabular-nums ${counterTone}`}
                    id="symptom-count"
                  >
                    {trimmed.length} / {maxChars}
                  </p>
                </div>

                {tooShort ? (
                  <p className="mt-1.5 text-xs text-danger-ink" role="alert">
                    Please write at least {minChars} characters.
                  </p>
                ) : null}
                {tooLong ? (
                  <p className="mt-1.5 text-xs text-danger-ink" role="alert">
                    Please shorten the description to {maxChars} characters or fewer.
                  </p>
                ) : null}
              </div>

              {/*
                Output-language control. Defaults to automatic detection, and is
                highlighted after a low-confidence detection so the user is prompted
                only when the system is genuinely unsure - never as a required step.
              */}
              <div className="rounded-xl border border-line-soft bg-subtle p-3.5">
                <AnalysisLanguageSelector
                  disabled={mutation.isPending}
                  highlight={mutation.data?.language.is_uncertain ?? false}
                  onChange={setAnalysisLanguage}
                  value={analysisLanguage}
                />
              </div>

              {mutation.data?.language.is_uncertain ? (
                <p
                  className="rounded-lg border border-warn-line bg-warn-tint px-3 py-2 text-xs text-warn-ink"
                  role="status"
                >
                  {t('result.uncertainLanguage')}
                </p>
              ) : null}

              <div className="flex flex-wrap items-center gap-3 border-t border-line-soft pt-4">
                <button className="btn-primary" disabled={!canSubmit || mutation.isPending} type="submit">
                  {mutation.isPending ? (
                    <>
                      <span
                        aria-hidden="true"
                        className="h-4 w-4 animate-spin rounded-full border-2 border-current border-t-transparent"
                      />
                      {t('assessment.analysing')}
                      {'\u2026'}
                    </>
                  ) : (
                    <>
                      {t('assessment.submit')}
                      <svg
                        aria-hidden="true"
                        className="h-4 w-4"
                        fill="none"
                        stroke="currentColor"
                        strokeLinecap="round"
                        strokeLinejoin="round"
                        strokeWidth="2"
                        viewBox="0 0 24 24"
                      >
                        <path d="M5 12h14M13 6l6 6-6 6" />
                      </svg>
                    </>
                  )}
                </button>
                <button
                  className="btn-ghost"
                  disabled={mutation.isPending || text.length === 0}
                  onClick={() => {
                    setText('');
                    setHasTranscript(false);
                    mutation.reset();
                  }}
                  type="button"
                >
                  Clear
                </button>
              </div>

              {/* ------------------------------------------ processing state */}
              {mutation.isPending ? (
                <div className="overflow-hidden rounded-xl border border-line bg-accent-tint">
                  <div className="p-4">
                    <p
                      aria-live="polite"
                      className="flex items-center gap-2.5 text-sm font-semibold text-accent-ink"
                      role="status"
                    >
                      {/* Three-dot pulse rather than a spinner: it reads as
                          "working" without implying a measured percentage. */}
                      <span aria-hidden="true" className="flex gap-1">
                        {[0, 1, 2].map((dot) => (
                          <span
                            className="motion-decorative h-1.5 w-1.5 rounded-full bg-current animate-breathe"
                            key={dot}
                            style={{ animationDelay: `${dot * 0.18}s` }}
                          />
                        ))}
                      </span>
                      Understanding your symptoms
                      {'\u2026'}
                      <span className="ml-auto text-xs font-medium tabular-nums opacity-70">
                        {(elapsedMs / 1000).toFixed(1)}s
                      </span>
                    </p>
                    <p className="mt-2 text-xs leading-relaxed text-accent-ink/80">
                      The first analysis after the server starts also loads the transformer, which
                      can take a little longer. This is one request, so the steps below are what it
                      runs &mdash; not a progress bar.
                    </p>
                    {/*
                      Static list. No stage is marked current or complete, because
                      the request returns once and exposes no intermediate state.
                      Measured per-stage timings appear on the result page.
                    */}
                    <ul className="mt-3 grid gap-x-4 gap-y-1 sm:grid-cols-2">
                      {PIPELINE_STAGES.map((stage) => (
                        <li
                          className="flex items-center gap-2 text-xs text-accent-ink/75"
                          key={stage}
                        >
                          <span
                            aria-hidden="true"
                            className="h-1 w-1 shrink-0 rounded-full bg-current opacity-60"
                          />
                          {stage}
                        </li>
                      ))}
                    </ul>
                  </div>
                  {/* Indeterminate bar: continuously travelling, never claiming a
                      position. */}
                  <div className="h-0.5 overflow-hidden bg-accent/15">
                    <div
                      className="motion-decorative h-full w-1/3 rounded-full bg-accent"
                      style={{ animation: 'shimmer 1.4s linear infinite', backgroundSize: '100% 100%' }}
                    />
                  </div>
                </div>
              ) : null}

              {mutation.isError ? (
                <ErrorState error={mutation.error} onRetry={() => mutation.mutate(trimmed)} />
              ) : null}
            </div>
          </form>

          {/* ----------------------------------------------------- examples */}
          {meta?.example_inputs?.length ? (
            <section aria-labelledby="examples-heading">
              <SectionHeader
                description="These fill the box above. Each one is analysed live by the same pipeline - there are no stored answers."
                eyebrow="Try it"
                id="examples-heading"
                title="Example descriptions"
              />
              <ul className="grid gap-2.5 sm:grid-cols-2">
                {meta.example_inputs.map((example, index) => (
                  <li
                    className="animate-enter"
                    key={example.label}
                    style={{ '--delay': `${index * 50}ms` } as React.CSSProperties}
                  >
                    <button
                      className="card card-interactive h-full w-full p-4 text-left disabled:opacity-50"
                      disabled={mutation.isPending}
                      onClick={() => {
                        setText(example.text);
                        mutation.reset();
                        textareaRef.current?.focus();
                      }}
                      type="button"
                    >
                      <span className="block text-[11px] font-bold uppercase tracking-wider text-accent-ink">
                        {example.label}
                      </span>
                      <span
                        className={`mt-1.5 block text-sm leading-relaxed text-ink-soft ${
                          hasIndicScript(example.text) ? 'font-hindi' : ''
                        }`}
                        {...(hasIndicScript(example.text) ? { lang: 'hi' } : {})}
                      >
                        {example.text}
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            </section>
          ) : null}
        </div>

        {/* ================================================== context column */}
        <aside className="space-y-4 lg:sticky lg:top-28 lg:self-start">
          <section aria-labelledby="tips-heading" className="card">
            <div className="card-header">
              <h2 className="text-sm font-bold text-ink" id="tips-heading">
                Writing your description
              </h2>
            </div>
            <div className="card-body">
              <ul className="space-y-2.5">
                {INPUT_TIPS.map((tip) => (
                  <li className="flex gap-2.5 text-xs leading-relaxed text-muted" key={tip}>
                    <svg
                      aria-hidden="true"
                      className="mt-0.5 h-3.5 w-3.5 shrink-0 text-accent-ink"
                      fill="none"
                      stroke="currentColor"
                      strokeLinecap="round"
                      strokeLinejoin="round"
                      strokeWidth="2.2"
                      viewBox="0 0 24 24"
                    >
                      <path d="M4 12.5l5 5 11-11" />
                    </svg>
                    {tip}
                  </li>
                ))}
              </ul>
            </div>
          </section>

          {/* Supported input styles, straight from /api/meta. */}
          {meta?.supported_languages?.length ? (
            <section aria-labelledby="languages-heading" className="card">
              <div className="card-header">
                <h2 className="text-sm font-bold text-ink" id="languages-heading">
                  Supported input styles
                </h2>
              </div>
              <div className="card-body">
                <dl className="space-y-2.5">
                  {meta.supported_languages.map((language) => (
                    <div
                      className="rounded-lg border border-line-soft bg-subtle px-3 py-2"
                      key={language.code}
                    >
                      <dt className="text-xs font-semibold text-ink">{language.label}</dt>
                      <dd
                        className={`mt-0.5 text-xs leading-relaxed text-muted ${
                          hasIndicScript(language.example) ? 'font-hindi' : ''
                        }`}
                        {...(hasIndicScript(language.example) ? { lang: 'hi' } : {})}
                      >
                        {language.example}
                      </dd>
                    </div>
                  ))}
                </dl>
              </div>
            </section>
          ) : null}

          <p className="rounded-xl border border-warn-line bg-warn-tint px-3.5 py-3 text-xs leading-relaxed text-warn-ink">
            This is a research prototype. It produces screening evidence for discussion with a
            clinician, not a diagnosis.
          </p>
        </aside>
      </div>
    </div>
  );
}
