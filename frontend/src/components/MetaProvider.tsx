/**
 * Loads `/api/meta` once and shares it through context.
 *
 * Why: the application name, the medical disclaimer, the input length limits and
 * the example prompts must all come from the backend. `APP_NAME` lives in the
 * environment and the disclaimer lives in the active decision ruleset, so the
 * frontend has no business owning copies of them. Anything that renders one of
 * those values reads it from here.
 *
 * While the request is in flight, `meta` is `null` and consumers fall back to the
 * configured placeholder name. If it fails, the app still renders - a broken meta
 * endpoint should not blank the whole UI - but the failure is surfaced so the
 * header can show a connection warning.
 */

import { createContext, useContext, type ReactNode } from 'react';
import { useQuery } from '@tanstack/react-query';

import { api, queryKeys } from '@/lib/api';
import { config } from '@/lib/config';
import type { Meta } from '@/lib/types';

interface MetaContextValue {
  meta: Meta | null;
  isLoading: boolean;
  isError: boolean;
  /** Backend name when available, otherwise the configured placeholder. */
  appName: string;
  appShortName: string;
}

const MetaContext = createContext<MetaContextValue>({
  meta: null,
  isLoading: true,
  isError: false,
  appName: config.fallbackAppName,
  appShortName: config.fallbackAppName,
});

export function MetaProvider({ children }: { children: ReactNode }) {
  const { data, isLoading, isError } = useQuery({
    queryKey: queryKeys.meta,
    queryFn: () => api.meta(),
    // Application identity does not change while the tab is open.
    staleTime: Infinity,
    retry: 1,
  });

  const meta = data ?? null;

  // Keep the browser tab title in sync with the configured application name.
  if (meta?.app_name && typeof document !== 'undefined') {
    const desired = `${meta.app_short_name || meta.app_name}`;
    if (document.title !== desired) document.title = desired;
  }

  const value: MetaContextValue = {
    meta,
    isLoading,
    isError,
    appName: meta?.app_name ?? config.fallbackAppName,
    appShortName: meta?.app_short_name ?? config.fallbackAppName,
  };

  return <MetaContext.Provider value={value}>{children}</MetaContext.Provider>;
}

export function useMeta(): MetaContextValue {
  return useContext(MetaContext);
}
