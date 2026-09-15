/**
 * Loading, error and empty states.
 *
 * These exist as first-class components because a research tool that silently
 * shows nothing is indistinguishable from one that is broken. Every data surface
 * in this app renders exactly one of: loading, error, empty, or content.
 *
 * `ErrorState` reads the typed `ApiError.code` so a missing knowledge base or an
 * unloaded model produces an actionable message with the command to fix it,
 * rather than a generic failure.
 */

import type { ReactNode } from 'react';

import { ApiError } from '@/lib/api';
import { config } from '@/lib/config';

export function Spinner({ label = 'Loading' }: { label?: string }) {
  return (
    <span
      role="status"
      aria-live="polite"
      className="inline-flex items-center gap-2 text-sm text-slate-500"
    >
      <span
        aria-hidden="true"
        className="h-4 w-4 animate-spin rounded-full border-2 border-slate-300 border-t-brand-600"
      />
      <span>{label}</span>
    </span>
  );
}

export function LoadingState({
  title = 'Loading',
  description,
}: {
  title?: string;
  description?: string;
}) {
  return (
    <div className="card">
      <div className="card-body flex flex-col items-center gap-3 py-12 text-center">
        <span
          aria-hidden="true"
          className="h-8 w-8 animate-spin rounded-full border-2 border-slate-200 border-t-brand-600"
        />
        <p role="status" aria-live="polite" className="text-sm font-medium text-slate-700">
          {title}
        </p>
        {description ? <p className="max-w-md text-sm text-slate-500">{description}</p> : null}
      </div>
    </div>
  );
}

/** Remediation hints keyed by the backend's stable error codes. */
const REMEDIATION: Record<string, { title: string; hint: string; command?: string }> = {
  knowledge_base_unavailable: {
    title: 'Knowledge base not initialised',
    hint: 'The clinical knowledge base has not been ingested into the database yet, so evidence cannot be retrieved.',
    command: 'python scripts/init_knowledge.py',
  },
  decision_rules_unavailable: {
    title: 'Decision ruleset not loaded',
    hint: 'No active decision ruleset exists, so no assessment can be produced.',
    command: 'python scripts/init_knowledge.py',
  },
  model_unavailable: {
    title: 'Language model unavailable',
    hint: 'The transformer could not be loaded. This is usually a missing download or no network access on first run.',
    command: 'python scripts/download_models.py',
  },
  database_unavailable: {
    title: 'Database unreachable',
    hint: 'PostgreSQL is not accepting connections.',
    command: 'docker compose up -d db',
  },
  network_error: {
    title: 'Cannot reach the API',
    hint: 'The backend is not responding. Confirm it is running and that the configured API URL is correct.',
    command: 'uvicorn app.main:app --reload --port "$API_PORT"',
  },
  timeout: {
    title: 'Request timed out',
    hint: 'The first analysis after start-up also loads the model, which can take a while. Try again.',
  },
};

export function ErrorState({
  error,
  onRetry,
  compact = false,
}: {
  error: unknown;
  onRetry?: () => void;
  compact?: boolean;
}) {
  const apiError = error instanceof ApiError ? error : null;
  const code = apiError?.code ?? 'unknown_error';
  const guidance = REMEDIATION[code];

  const title = guidance?.title ?? 'Something went wrong';
  const message =
    apiError?.message ??
    (error instanceof Error ? error.message : 'An unexpected error occurred.');

  return (
    <div
      role="alert"
      className={`rounded-xl border border-alert-200 bg-alert-50 ${compact ? 'p-3' : 'p-5'}`}
    >
      <div className="flex items-start gap-3">
        <span aria-hidden="true" className="mt-0.5 text-lg leading-none">
          &#9888;
        </span>
        <div className="min-w-0 flex-1">
          <h3 className="text-sm font-semibold text-alert-700">{title}</h3>
          <p className="mt-1 text-sm text-slate-700">{message}</p>
          {guidance?.hint ? <p className="mt-2 text-sm text-slate-600">{guidance.hint}</p> : null}
          {guidance?.command ? (
            <pre className="mt-2 overflow-x-auto rounded-lg bg-slate-900 px-3 py-2 text-xs text-slate-100">
              <code>{guidance.command}</code>
            </pre>
          ) : null}
          {/* Technical detail is only shown in development builds. */}
          {config.isDev && apiError?.technicalMessage ? (
            <details className="mt-2">
              <summary className="cursor-pointer text-xs font-medium text-slate-500">
                Technical detail (development only)
              </summary>
              <pre className="mt-1 max-h-48 overflow-auto rounded bg-slate-100 p-2 text-xs text-slate-600">
                {apiError.technicalMessage}
                {apiError.detail ? `\n\n${JSON.stringify(apiError.detail, null, 2)}` : ''}
              </pre>
            </details>
          ) : null}
          {onRetry ? (
            <button type="button" onClick={onRetry} className="btn-secondary mt-3">
              Try again
            </button>
          ) : null}
        </div>
      </div>
    </div>
  );
}

export function EmptyState({
  title,
  description,
  action,
  icon = '\u2014',
}: {
  title: string;
  description?: string;
  action?: ReactNode;
  icon?: string;
}) {
  return (
    <div className="card">
      <div className="card-body flex flex-col items-center gap-2 py-12 text-center">
        <span aria-hidden="true" className="text-2xl text-slate-300">
          {icon}
        </span>
        <p className="text-sm font-semibold text-slate-700">{title}</p>
        {description ? <p className="max-w-md text-sm text-slate-500">{description}</p> : null}
        {action ? <div className="mt-2">{action}</div> : null}
      </div>
    </div>
  );
}
