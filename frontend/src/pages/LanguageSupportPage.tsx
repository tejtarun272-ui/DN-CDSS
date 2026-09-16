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

import { EmptyState, ErrorState, LoadingState } from '@/components/States';
import { api, queryKeys } from '@/lib/api';
import { useI18n } from '@/lib/i18n';
import type { LanguageSupport } from '@/lib/types';

function CoverageBar({ ratio }: { ratio: number | null }) {
  if (ratio === null) return <span className="text-xs text-slate-400">&mdash;</span>;
  const percent = Math.round(ratio * 100);
  // Colour communicates the honest reading: thin coverage should look thin.
  const tone = percent >= 80 ? 'bg-emerald-500' : percent >= 25 ? 'bg-amber-500' : 'bg-rose-400';
  return (
    <div className="flex items-center gap-2">
      <div
        aria-hidden="true"
        className="h-1.5 w-16 overflow-hidden rounded-full bg-slate-200"
      >
        <div className={`h-full ${tone}`} style={{ width: `${Math.max(percent, 2)}%` }} />
      </div>
      <span className="text-xs tabular-nums text-slate-600">{percent}%</span>
    </div>
  );
}

function MarginCell({ margin }: { margin: number | null }) {
  if (margin === null) {
    return <span className="text-xs text-slate-400">not measured</span>;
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
    <tr className="border-t border-slate-100 align-top">
      <th className="py-3 pr-3 text-left" scope="row">
        <span className="block font-semibold text-slate-900">{language.endonym}</span>
        <span className="block text-xs text-slate-500">{language.display_name}</span>
        {!language.selectable ? (
          <span className="mt-1 inline-block text-[10px] uppercase tracking-wide text-slate-400">
            detected only
          </span>
        ) : null}
      </th>
      <td className="py-3 pr-3">
        <span
          className={`badge ${ui.is_reviewed ? 'bg-emerald-50 text-emerald-800' : 'bg-amber-50 text-amber-800'}`}
        >
          {ui.is_reviewed ? t('languages.reviewed') : t('languages.unreviewed')}
        </span>
        {ui.translation_status ? (
          <span className="mt-1 block text-[11px] text-slate-500">{ui.translation_status}</span>
        ) : null}
      </td>
      <td className="py-3 pr-3">
        <span className="block text-sm tabular-nums text-slate-800">
          {terminology.concepts_covered} / {terminology.matchable_concepts_total}
        </span>
        <CoverageBar ratio={terminology.concept_coverage_ratio} />
      </td>
      <td className="py-3 pr-3 text-sm tabular-nums text-slate-800">
        {terminology.variant_count}
      </td>
      <td className="py-3 pr-3 text-sm tabular-nums text-slate-800">
        {terminology.attributed_variant_count > 0 ? (
          <span className="text-emerald-700">{terminology.attributed_variant_count}</span>
        ) : (
          <span className="text-slate-400">0</span>
        )}
      </td>
      <td className="py-3 pr-3">
        <MarginCell margin={language.encoder_separation_margin} />
      </td>
      <td className="py-3 text-sm tabular-nums text-slate-600">
        {language.assessments.detected_as}
        <span className="text-slate-400"> / </span>
        {language.assessments.rendered_in}
      </td>
    </tr>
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
      <header>
        <h1 className="text-2xl font-bold text-slate-900">{t('languages.title')}</h1>
        <p className="mt-1 max-w-3xl text-sm text-slate-600">{t('languages.intro')}</p>
      </header>

      <section className="card">
        <div className="card-body overflow-x-auto">
          <table className="w-full min-w-[52rem] text-sm">
            <caption className="sr-only">{t('languages.title')}</caption>
            <thead>
              <tr className="text-left text-xs uppercase tracking-wide text-slate-500">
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
          <h2 className="text-base font-bold text-slate-900">How this is measured</h2>
        </div>
        <div className="card-body space-y-3 text-sm leading-relaxed text-slate-700">
          <p>{data.detection.method}</p>
          <p className="rounded-md border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900">
            {data.coverage_caveat}
          </p>
          <dl className="grid gap-2 text-xs sm:grid-cols-2">
            <div>
              <dt className="font-semibold text-slate-600">Encoder</dt>
              <dd className="break-all text-slate-800">{data.encoder.model}</dd>
            </div>
            <div>
              <dt className="font-semibold text-slate-600">Revision</dt>
              <dd className="break-all text-slate-800">
                {data.encoder.revision ?? 'not pinned'}
              </dd>
            </div>
          </dl>
          <p className="text-xs text-slate-500">{data.encoder.note}</p>
        </div>
      </section>
    </div>
  );
}
