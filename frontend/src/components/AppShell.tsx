/**
 * Application chrome: skip link, header, navigation, footer disclaimer.
 *
 * Accessibility choices that are deliberate:
 * - a skip link is the first focusable element, so keyboard users can bypass the
 *   navigation (WCAG 2.4.1);
 * - the current page is marked with `aria-current="page"`, not colour alone;
 * - the mobile navigation is a real `<details>`/`<summary>` disclosure, which is
 *   keyboard and screen-reader operable without any JavaScript state.
 *
 * The disclaimer in the footer is rendered on every page, in English and Hindi,
 * and its text comes from `/api/meta` (i.e. from the active decision ruleset).
 */

import { NavLink, Outlet } from 'react-router-dom';

import { useMeta } from './MetaProvider';
import { InterfaceLanguageSelector } from './LanguageSelector';
import { useI18n } from '@/lib/i18n';

/**
 * Navigation. Labels are i18n keys, not literals, so the chrome follows the
 * selected interface language.
 */
const NAV_ITEMS: Array<{ to: string; labelKey: string; end?: boolean }> = [
  { to: '/', labelKey: 'nav.home', end: true },
  { to: '/assessment', labelKey: 'nav.assessment' },
  { to: '/history', labelKey: 'nav.history' },
  { to: '/evidence', labelKey: 'nav.evidence' },
  { to: '/dashboard', labelKey: 'nav.dashboard' },
  { to: '/model', labelKey: 'nav.model' },
  { to: '/languages', labelKey: 'nav.languages' },
  { to: '/cohort', labelKey: 'nav.cohort' },
  { to: '/about', labelKey: 'nav.about' },
];

function navClasses({ isActive }: { isActive: boolean }): string {
  return [
    'rounded-lg px-3 py-2 text-sm font-medium transition-colors',
    isActive ? 'bg-brand-50 text-brand-800' : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900',
  ].join(' ');
}

export function AppShell() {
  const { appShortName, appName, meta, isError } = useMeta();
  const { t } = useI18n();

  return (
    <div className="flex min-h-screen flex-col">
      <a
        href="#main"
        className="sr-only-focusable absolute left-4 top-4 z-50 rounded-lg bg-brand-700 px-4 py-2 text-sm font-semibold text-white"
      >
        Skip to main content
      </a>

      <header className="sticky top-0 z-40 border-b border-slate-200 bg-white/95 backdrop-blur">
        <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
          <div className="flex items-center justify-between gap-4 py-3">
            <NavLink to="/" className="flex min-w-0 items-center gap-3">
              <span
                aria-hidden="true"
                className="grid h-9 w-9 shrink-0 place-items-center rounded-lg bg-brand-700 text-sm font-bold text-white"
              >
                DN
              </span>
              <span className="min-w-0">
                <span className="block truncate text-sm font-bold text-slate-900">
                  {appShortName}
                </span>
                <span className="block truncate text-xs text-slate-500">
                  Research prototype &middot; not a diagnostic device
                </span>
              </span>
            </NavLink>

            <div className="flex items-center gap-2">
              {meta?.app_env && meta.app_env !== 'production' ? (
                <span className="badge hidden bg-slate-100 text-slate-600 sm:inline-flex">
                  {meta.app_env}
                </span>
              ) : null}
              {meta?.app_version ? (
                <span className="badge hidden bg-slate-100 text-slate-600 sm:inline-flex">
                  v{meta.app_version}
                </span>
              ) : null}
              {isError ? (
                <span className="badge bg-alert-50 text-alert-700 ring-1 ring-alert-200">
                  API unreachable
                </span>
              ) : null}
              {/*
                Interface language. Separate from the per-assessment output
                language on the assessment form: this one is a persistent user
                preference for the application chrome.
              */}
              <InterfaceLanguageSelector />
            </div>
          </div>

          {/* Desktop navigation */}
          <nav aria-label="Primary" className="hidden gap-1 pb-2 lg:flex">
            {NAV_ITEMS.map((item) => (
              <NavLink key={item.to} to={item.to} end={item.end} className={navClasses}>
                {t(item.labelKey)}
              </NavLink>
            ))}
          </nav>

          {/* Mobile navigation: native disclosure, no JS state required */}
          <details className="pb-2 lg:hidden">
            <summary className="btn-secondary w-full cursor-pointer list-none justify-between">
              <span>Menu</span>
              <span aria-hidden="true">&#9662;</span>
            </summary>
            <nav aria-label="Primary" className="mt-2 flex flex-col gap-1">
              {NAV_ITEMS.map((item) => (
                <NavLink key={item.to} to={item.to} end={item.end} className={navClasses}>
                  {t(item.labelKey)}
                </NavLink>
              ))}
            </nav>
          </details>
        </div>
      </header>

      <main id="main" className="mx-auto w-full max-w-7xl flex-1 px-4 py-6 sm:px-6 lg:px-8 lg:py-8">
        <Outlet />
      </main>

      <footer className="mt-8 border-t border-slate-200 bg-white">
        <div className="mx-auto max-w-7xl px-4 py-6 sm:px-6 lg:px-8">
          <div className="rounded-xl border border-amber-200 bg-amber-50 p-4">
            <h2 className="text-sm font-semibold text-amber-900">Medical disclaimer</h2>
            {meta ? (
              <>
                <p className="mt-1 text-sm text-amber-900">{meta.disclaimer_en}</p>
                {meta.disclaimer_hi ? (
                  <p lang="hi" className="mt-2 text-sm text-amber-900">
                    {meta.disclaimer_hi}
                  </p>
                ) : null}
              </>
            ) : (
              <p className="mt-1 text-sm text-amber-900">
                This tool is a research prototype for clinical decision support. It does not
                provide a diagnosis and does not replace assessment by a qualified clinician.
              </p>
            )}
          </div>
          <p className="mt-4 text-xs text-slate-500">
            {appName}
            {meta?.app_version ? ` \u00b7 version ${meta.app_version}` : ''} \u00b7 M.Tech research
            project. Knowledge base items carry their original source and citation; nothing shown is
            generated medical content.
          </p>
        </div>
      </footer>
    </div>
  );
}
