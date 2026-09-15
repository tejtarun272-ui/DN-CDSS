/**
 * History page: stored assessments with filters and pagination.
 *
 * The empty state is deliberate and specific ("no assessments stored yet") rather
 * than a blank table, because an empty database and a broken query must look
 * different to the user.
 */

import { useState } from 'react';
import { Link } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { EmptyState, ErrorState, LoadingState } from '@/components/States';
import { api, queryKeys } from '@/lib/api';
import {
  evidenceStrengthClasses,
  formatMs,
  formatRelative,
  hasDevanagari,
  humaniseKey,
  languageLabel,
} from '@/lib/format';

const PAGE_SIZE = 15;

const LANGUAGE_OPTIONS = ['', 'hindi', 'hinglish', 'english', 'mixed'] as const;
const STRENGTH_OPTIONS = [
  '',
  'insufficient_information',
  'limited',
  'moderate',
  'substantial',
  'extensive',
] as const;

export function HistoryPage() {
  const queryClient = useQueryClient();
  const [offset, setOffset] = useState(0);
  const [language, setLanguage] = useState<string>('');
  const [strength, setStrength] = useState<string>('');

  const params = {
    limit: PAGE_SIZE,
    offset,
    ...(language ? { language } : {}),
    ...(strength ? { evidence_strength: strength } : {}),
  };

  const { data, isLoading, isError, error, refetch, isFetching } = useQuery({
    queryKey: queryKeys.assessments(params),
    queryFn: () => api.listAssessments(params),
  });

  const remove = useMutation({
    mutationFn: (id: string) => api.deleteAssessment(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['assessments'] });
      queryClient.invalidateQueries({ queryKey: queryKeys.statistics });
    },
  });

  const total = data?.total ?? 0;
  const showing = data?.items.length ?? 0;
  const hasFilters = language !== '' || strength !== '';

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">Assessment history</h1>
          <p className="mt-1 text-sm text-slate-600">
            Every stored assessment, newest first. Records are pseudonymous: only the description and
            its analysis are kept, with no personal identifiers.
          </p>
        </div>
        <Link to="/assessment" className="btn-primary">
          New assessment
        </Link>
      </header>

      <div className="card">
        <div className="card-body">
          <div className="flex flex-wrap items-end gap-4">
            <div>
              <label htmlFor="filter-language" className="label">
                Input language
              </label>
              <select
                id="filter-language"
                value={language}
                onChange={(event) => {
                  setLanguage(event.target.value);
                  setOffset(0);
                }}
                className="input mt-1 w-48"
              >
                {LANGUAGE_OPTIONS.map((value) => (
                  <option key={value || 'all'} value={value}>
                    {value === '' ? 'All languages' : languageLabel(value)}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label htmlFor="filter-strength" className="label">
                Evidence strength
              </label>
              <select
                id="filter-strength"
                value={strength}
                onChange={(event) => {
                  setStrength(event.target.value);
                  setOffset(0);
                }}
                className="input mt-1 w-56"
              >
                {STRENGTH_OPTIONS.map((value) => (
                  <option key={value || 'all'} value={value}>
                    {value === '' ? 'All bands' : humaniseKey(value)}
                  </option>
                ))}
              </select>
            </div>
            {hasFilters ? (
              <button
                type="button"
                onClick={() => {
                  setLanguage('');
                  setStrength('');
                  setOffset(0);
                }}
                className="btn-ghost"
              >
                Clear filters
              </button>
            ) : null}
            <p aria-live="polite" className="ml-auto text-sm text-slate-500">
              {isFetching ? 'Updating\u2026' : `${total} record${total === 1 ? '' : 's'}`}
            </p>
          </div>
        </div>
      </div>

      {isLoading ? <LoadingState title="Loading history" /> : null}
      {isError ? <ErrorState error={error} onRetry={() => refetch()} /> : null}

      {!isLoading && !isError && showing === 0 ? (
        <EmptyState
          title={hasFilters ? 'No assessments match these filters' : 'No assessment data available yet'}
          description={
            hasFilters
              ? 'Try clearing the filters to see all stored records.'
              : 'Run an assessment and it will appear here.'
          }
          action={
            hasFilters ? (
              <button
                type="button"
                onClick={() => {
                  setLanguage('');
                  setStrength('');
                }}
                className="btn-secondary"
              >
                Clear filters
              </button>
            ) : (
              <Link to="/assessment" className="btn-primary">
                Start an assessment
              </Link>
            )
          }
        />
      ) : null}

      {showing > 0 ? (
        <>
          <ul className="space-y-3">
            {data?.items.map((item) => (
              <li key={item.id} className="card">
                <div className="card-body">
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="badge bg-slate-100 text-slate-700">
                          {languageLabel(item.detected_language)}
                        </span>
                        {item.evidence_strength ? (
                          <span className={`badge ${evidenceStrengthClasses(item.evidence_strength)}`}>
                            {humaniseKey(item.evidence_strength)}
                          </span>
                        ) : null}
                        {item.red_flag_count > 0 ? (
                          <span className="badge bg-alert-50 text-alert-700 ring-1 ring-alert-200">
                            {item.red_flag_count} red flag{item.red_flag_count === 1 ? '' : 's'}
                          </span>
                        ) : null}
                        <span className="text-xs text-slate-500">
                          {formatRelative(item.created_at)}
                        </span>
                      </div>
                      <p
                        {...(hasDevanagari(item.input_preview) ? { lang: 'hi' } : {})}
                        className={`mt-2 text-sm text-slate-800 ${
                          hasDevanagari(item.input_preview) ? 'font-hindi' : ''
                        }`}
                      >
                        {item.input_preview}
                      </p>
                      <p className="mt-1.5 text-xs text-slate-500">
                        {item.indicator_score !== null && item.max_assessable_score !== null
                          ? `${item.indicator_score} / ${item.max_assessable_score} indicators`
                          : 'no decision stored'}
                        {' \u00b7 '}
                        {item.symptom_count} symptom{item.symptom_count === 1 ? '' : 's'}
                        {' \u00b7 '}
                        {item.evidence_count} evidence passage{item.evidence_count === 1 ? '' : 's'}
                        {' \u00b7 '}
                        {formatMs(item.processing_ms)}
                      </p>
                    </div>
                    <div className="flex shrink-0 gap-2">
                      <Link to={`/analysis/${item.id}`} className="btn-secondary">
                        View
                      </Link>
                      <button
                        type="button"
                        onClick={() => {
                          if (
                            window.confirm(
                              'Delete this assessment and all of its analysis records? This cannot be undone.',
                            )
                          ) {
                            remove.mutate(item.id);
                          }
                        }}
                        disabled={remove.isPending}
                        className="btn-ghost text-alert-700 hover:bg-alert-50"
                      >
                        Delete
                      </button>
                    </div>
                  </div>
                </div>
              </li>
            ))}
          </ul>

          {remove.isError ? <ErrorState error={remove.error} compact /> : null}

          {total > PAGE_SIZE ? (
            <nav aria-label="Pagination" className="flex items-center justify-between gap-3">
              <button
                type="button"
                onClick={() => setOffset((value) => Math.max(0, value - PAGE_SIZE))}
                disabled={offset === 0}
                className="btn-secondary"
              >
                Previous
              </button>
              <p className="text-sm text-slate-600">
                {offset + 1}&ndash;{offset + showing} of {total}
              </p>
              <button
                type="button"
                onClick={() => setOffset((value) => value + PAGE_SIZE)}
                disabled={offset + showing >= total}
                className="btn-secondary"
              >
                Next
              </button>
            </nav>
          ) : null}
        </>
      ) : null}
    </div>
  );
}
