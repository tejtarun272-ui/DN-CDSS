/**
 * Language Support page.
 *
 * This page exists to make the multilingual claim falsifiable. A row of six
 * language buttons proves nothing, so everything here is read from
 * `GET /api/languages`, which computes it from the live database and the
 * evaluation reports:
 *
 * - how many concepts actually have a validated term in each language
 * - how many of those terms have a citable source
 * - whether the interface translation has been reviewed
 * - the measured encoder separation margin per language
 *
 * Where a number is unavailable the page says so rather than showing a zero that
 * could be read as a measurement.
 */
import { useQuery } from '@tanstack/react-query';

import { GridTexture } from '@/components/NeuralBackground';
import { EmptyState, ErrorState, LoadingState } from '@/components/States';
import { api, queryKeys } from '@/lib/api';
import { SPEECH_LANGUAGES, detectSpeechEngine, isSpeechRecognitionSupported } from '@/lib/speech';
import { useI18n } from '@/lib/i18n';
import type { LanguageSupport } from '@/lib/types';

function CoverageBar({ ratio }: { ratio: number | null }) {
  if (ratio === null) return <span className="text-xs text-faint">&mdash;</span>;
  const percent = Math.round(ratio * 100);
  // Colour communicates the honest reading: thin coverage should look thin.
  const tone = percent >= 80 ? 'bg-emerald-500' : percent >= 25 ? 'bg-amber-500' : 'bg-rose-400';
  return (
    <div className="flex items-center gap-2">
      <div
        aria-hidden="true"
        className="h-1.5 w-16 overflow-hidden rounded-full bg-subtle"
      >
        <div className={`h-full ${tone}`} style={{ width: `${Math.max(percent, 2)}%` }} />
      </div>
      <span className="text-xs tabular-nums text-muted">{percent}%</span>
    </div>
  );
}

function MarginCell({ margin }: { margin: number | null }) {
  if (margin === null) {
    return <span className="text-xs text-faint">not measured</span>;
  }
  // 0.15 is the threshold documented in ml/scripts/compare_encoders.py: below it
  // no single similarity threshold can separate synonyms from unrelated terms.
  const usable = margin > 0.15;
  return (
    <span
      className={`text-xs font-medium tabular-nums ${usable ? 'text-emerald-700' : 'text-rose-700'}`}
      title={usable ? 'Usable for similarity grounding' : 'Below the usable threshold of 0.15'}
    >
      {margin >= 0 ? '+' : ''}
      {margin.toFixed(4)}
    </span>
  );
}

function LanguageRow({ language }: { language: LanguageSupport }) {
  const { t } = useI18n();
  const { terminology, interface: ui } = language;
  return (
    <tr className="border-t border-line-soft align-top">
      <th className="py-3 pr-3 text-left" scope="row">
        <span className="block font-semibold text-ink">{language.endonym}</span>
        <span className="block text-xs text-muted">{language.display_name}</span>
        {!language.selectable ? (
          <span className="mt-1 inline-block text-[10px] uppercase tracking-wide text-faint">
            detected only
          </span>
        ) : null}
      </th>
      <td className="py-3 pr-3">
        <span
          className={`badge ${ui.is_reviewed ? 'bg-emerald-50 text-emerald-800' : 'bg-warn-tint text-warn-ink'}`}
        >
          {ui.is_reviewed ? t('languages.reviewed') : t('languages.unreviewed')}
        </span>
        {ui.translation_status ? (
          <span className="mt-1 block text-[11px] text-muted">{ui.translation_status}</span>
        ) : null}
      </td>
      <td className="py-3 pr-3">
        <span className="block text-sm tabular-nums text-ink">
          {terminology.concepts_covered} / {terminology.matchable_concepts_total}
        </span>
        <CoverageBar ratio={terminology.concept_coverage_ratio} />
      </td>
      <td className="py-3 pr-3 text-sm tabular-nums text-ink">
        {terminology.variant_count}
      </td>
      <td className="py-3 pr-3 text-sm tabular-nums text-ink">
        {terminology.attributed_variant_count > 0 ? (
          <span className="text-emerald-700">{terminology.attributed_variant_count}</span>
        ) : (
          <span className="text-faint">0</span>
        )}
      </td>
      <td className="py-3 pr-3">
        <MarginCell margin={language.encoder_separation_margin} />
      </td>
      <td className="py-3 text-sm tabular-nums text-muted">
        {language.assessments.detected_as}
        <span className="text-faint"> / </span>
        {language.assessments.rendered_in}
      </td>
    </tr>
  );
}

/**
 * Typing and voice support, with the browser caveat stated plainly.
 *
 * The Web Speech API exposes no list of supported languages, so this cannot
 * report verified per-language dictation support - and says so instead of
 * implying a check happened. What it can report is the engine actually running
 * and what that engine family is documented to cover.
 */
function InputMethodSupport() {
  const supported = isSpeechRecognitionSupported();
  const engine = detectSpeechEngine();

  const engineLabel =
    engine === 'chromium'
      ? 'Chromium (Chrome, Edge)'
      : engine === 'webkit'
        ? 'WebKit (Safari)'
        : engine === 'other'
          ? 'Other'
          : 'None detected';

  return (
    <section className="card">
      <div className="card-header">
        <h2 className="text-base font-bold text-ink">Input methods</h2>
      </div>
      <div className="card-body space-y-4">
        <div className="grid gap-4 sm:grid-cols-2">
          <div className="rounded-md border border-emerald-200 bg-emerald-50 p-3">
            <h3 className="text-sm font-semibold text-emerald-900">Typing</h3>
            <p className="mt-1 text-xs text-emerald-900">
              Works for every language above. Unicode is preserved end to end and
              verified byte-for-byte by an automated round-trip test. The language
              selector never restricts which characters you can type.
            </p>
          </div>
          <div className="rounded-md border border-line bg-subtle p-3">
            <h3 className="text-sm font-semibold text-ink">Voice</h3>
            <p className="mt-1 text-xs text-ink-soft">
              Uses the browser&rsquo;s built-in Web Speech API. No audio is sent to
              this application or stored: the browser returns text, which is then
              analysed exactly like typed input.
            </p>
            <p className="mt-1 text-xs font-medium text-ink">
              Engine detected: {engineLabel}
              {supported ? '' : ' \u2014 dictation unavailable'}
            </p>
          </div>
        </div>

        <div>
          <h3 className="text-sm font-semibold text-ink">
            Dictation languages offered
          </h3>
          <ul className="mt-1 flex flex-wrap gap-2">
            {SPEECH_LANGUAGES.map((entry) => (
              <li
                className="rounded-md bg-subtle px-2 py-1 text-xs text-ink"
                key={entry.value}
              >
                {entry.endonym}{' '}
                <code className="text-[10px] text-muted">{entry.tag}</code>
              </li>
            ))}
          </ul>
        </div>

        {/*
          The honest limitation. Not hedging for its own sake: the API genuinely
          provides no way to enumerate supported languages, so any per-language
          "supported" badge here would be a guess presented as a fact.
        */}
        <div className="rounded-md border border-warn-line bg-warn-tint p-3 text-xs leading-relaxed text-warn-ink">
          <p className="font-semibold">Browser speech-recognition limitations</p>
          <ul className="mt-1 list-disc space-y-1 pl-4">
            <li>
              The Web Speech API does not expose which languages an engine
              supports, and setting an unsupported language does not raise an error
              until recognition starts. This page therefore cannot verify
              per-language dictation support in advance, and does not claim to.
            </li>
            <li>
              Chromium browsers route dictation through a network service and
              generally cover all six languages. Safari uses Apple&rsquo;s
              recognition with narrower Indic coverage. Firefox does not implement
              the API at all.
            </li>
            <li>
              &ldquo;Auto&rdquo; does not auto-detect: the API transcribes one
              language per session, so Auto uses Hindi. The clinical language of
              the resulting text is still detected automatically.
            </li>
            <li>
              An unsupported language surfaces a specific message naming the
              language and browser. Dictation is never required &mdash; typing
              always works.
            </li>
          </ul>
        </div>
      </div>
    </section>
  );
}

export function LanguageSupportPage() {
  const { t } = useI18n();
  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: queryKeys.languages(),
    queryFn: () => api.languages(),
  });

  if (isLoading) return <LoadingState title={t('common.loading')} />;
  if (isError) {
    return <ErrorState error={error} onRetry={() => void refetch()} />;
  }
  if (!data || data.languages.length === 0) {
    return <EmptyState title={t('common.empty')} />;
  }

  return (
    <div className="space-y-4">
      <header className="relative isolate overflow-hidden rounded-2xl border border-line bg-surface px-5 py-6 sm:px-7">
        <GridTexture />
        <div className="relative max-w-3xl">
          <p className="eyebrow">Coverage</p>
          <h1 className="mt-1.5 text-2xl font-bold tracking-tight text-ink sm:text-3xl">
            {t('languages.title')}
          </h1>
          <p className="mt-2 text-sm leading-relaxed text-muted">{t('languages.intro')}</p>
        </div>
      </header>

      {/*
        The research framing, stated before the table. Hindi is the primary
        research language of the project title and has the deepest terminology,
        evaluation set and documentation; the others are additional input
        languages. Presenting them as a flat list of equals would overstate the
        latter.
      */}
      <section className="card">
        <div className="card-body grid gap-4 sm:grid-cols-3">
          <div>
            <h2 className="text-xs font-bold uppercase tracking-wide text-muted">
              Primary research language
            </h2>
            <p className="mt-1 text-lg font-semibold text-ink">हिन्दी &middot; Hindi</p>
            <p className="mt-0.5 text-xs text-muted">
              Deepest terminology, the only labelled evaluation set, first-class
              documentation.
            </p>
          </div>
          <div>
            <h2 className="text-xs font-bold uppercase tracking-wide text-muted">
              Additional input languages
            </h2>
            <p className="mt-1 text-sm text-ink">
              English &middot; తెలుగు &middot; ಕನ್ನಡ &middot; മലയാളം &middot; தமிழ்
            </p>
            <p className="mt-0.5 text-xs text-muted">
              Same pipeline, shallower clinical terminology. See the table below.
            </p>
          </div>
          <div>
            <h2 className="text-xs font-bold uppercase tracking-wide text-muted">
              Code-mixed
            </h2>
            <p className="mt-1 text-sm text-ink">Hinglish &middot; Indic + English</p>
            <p className="mt-0.5 text-xs text-muted">
              Reported by composition, e.g. &ldquo;Hindi + English&rdquo;.
            </p>
          </div>
        </div>
      </section>

      <InputMethodSupport />

      <section className="card">
        <div className="card-body overflow-x-auto">
          <table className="w-full min-w-[52rem] text-sm">
            <caption className="sr-only">{t('languages.title')}</caption>
            <thead>
              <tr className="text-left text-xs uppercase tracking-wide text-muted">
                <th className="pb-2 pr-3" scope="col">
                  {t('assessment.languageLabel')}
                </th>
                <th className="pb-2 pr-3" scope="col">
                  {t('languages.interface')}
                </th>
                <th className="pb-2 pr-3" scope="col">
                  {t('languages.conceptsCovered')}
                </th>
                <th className="pb-2 pr-3" scope="col">
                  {t('languages.variants')}
                </th>
                <th className="pb-2 pr-3" scope="col">
                  {t('languages.attributed')}
                </th>
                <th className="pb-2 pr-3" scope="col">
                  {t('languages.encoderMargin')}
                </th>
                <th className="pb-2" scope="col">
                  {t('languages.detectedAs')} / {t('languages.renderedIn')}
                </th>
              </tr>
            </thead>
            <tbody>
              {data.languages.map((language) => (
                <LanguageRow key={language.language} language={language} />
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section className="card">
        <div className="card-header">
          <h2 className="text-base font-bold text-ink">How this is measured</h2>
        </div>
        <div className="card-body space-y-3 text-sm leading-relaxed text-ink-soft">
          <p>{data.detection.method}</p>
          <p className="rounded-md border border-warn-line bg-warn-tint p-3 text-xs text-warn-ink">
            {data.coverage_caveat}
          </p>
          <dl className="grid gap-2 text-xs sm:grid-cols-2">
            <div>
              <dt className="font-semibold text-muted">Encoder</dt>
              <dd className="break-all text-ink">{data.encoder.model}</dd>
            </div>
            <div>
              <dt className="font-semibold text-muted">Revision</dt>
              <dd className="break-all text-ink">
                {data.encoder.revision ?? 'not pinned'}
              </dd>
            </div>
          </dl>
          <p className="text-xs text-muted">{data.encoder.note}</p>
        </div>
      </section>
    </div>
  );
}
