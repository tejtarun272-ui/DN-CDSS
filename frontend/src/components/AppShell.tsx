/**
 * Application chrome: skip link, header, navigation, footer disclaimer.
 *
 * Accessibility choices that are deliberate:
 * - a skip link is the first focusable element, so keyboard users can bypass the
 *   navigation (WCAG 2.4.1);
 * - the current page is marked with `aria-current="page"`, not colour alone;
 * - the mobile menu is a labelled button with `aria-expanded`/`aria-controls`,
 *   closes on Escape and on navigation, and returns focus to its trigger.
 *
 * On the mobile menu markup
 * -------------------------
 * The previous version used a native `<details>` disclosure, which is accessible
 * with no JavaScript but cannot be animated (the element is `display: none` until
 * open, so there is nothing to transition). This version keeps the same semantics
 * by hand and animates height with a `grid-template-rows: 0fr -> 1fr` transition,
 * which is the only way to ease to an intrinsic height without measuring it in JS.
 * `visibility` is toggled alongside so collapsed links leave the tab order.
 *
 * The disclaimer in the footer is rendered on every page, in English and Hindi,
 * and its text comes from `/api/meta` (i.e. from the active decision ruleset).
 */

import { useEffect, useRef, useState } from 'react';
import { NavLink, Outlet, useLocation } from 'react-router-dom';

import { useMeta } from './MetaProvider';
import { AccountButton } from './AccountButton';
import { CommandPalette } from './CommandPalette';
import { InterfaceLanguageSelector } from './LanguageSelector';
import { ThemeToggle } from './ThemeToggle';
import { StatusPill } from './ui';
import { useI18n } from '@/lib/i18n';

/**
 * Primary navigation. Labels are i18n keys, not literals, so the chrome follows
 * the selected interface language.
 *
 * `/cohort` is deliberately absent. It is a research sub-view of the dashboard
 * rather than a top-level destination, and ten items crowded the header at laptop
 * widths. The route still exists and is linked from the Research Dashboard, so
 * nothing became unreachable.
 *
 * The Patient/Researcher control also used to live in this header. It only ever
 * changed the analysis page, so a header position implied a scope it did not have;
 * it now sits beside the tabs it governs.
 */
const NAV_ITEMS: Array<{ to: string; labelKey: string; end?: boolean }> = [
  { to: '/', labelKey: 'nav.home', end: true },
  { to: '/assessment', labelKey: 'nav.assessment' },
  { to: '/history', labelKey: 'nav.history' },
  { to: '/evidence', labelKey: 'nav.evidence' },
  { to: '/dashboard', labelKey: 'nav.dashboard' },
  { to: '/model', labelKey: 'nav.model' },
  { to: '/languages', labelKey: 'nav.languages' },
  { to: '/care', labelKey: 'nav.care' },
  { to: '/about', labelKey: 'nav.about' },
];

/**
 * Desktop navigation item.
 *
 * The active state is carried by two cues, not one: a tinted pill and an
 * underline that scales in from the centre. Colour alone would fail WCAG 1.4.1,
 * and the underline is what makes the change of page feel like movement rather
 * than a repaint.
 */
function DesktopNavItem({ to, end, label }: { to: string; end?: boolean; label: string }) {
  return (
    <NavLink className="group relative shrink-0 px-3 py-2" end={end} to={to}>
      {({ isActive }) => (
        <>
          <span
            aria-hidden="true"
            className={`absolute inset-x-1 inset-y-0.5 -z-10 rounded-lg transition-colors duration-200 ${
              isActive ? 'bg-accent-tint' : 'bg-transparent group-hover:bg-subtle'
            }`}
          />
          <span
            className={`text-sm font-medium transition-colors duration-200 ${
              isActive ? 'text-accent-ink' : 'text-muted group-hover:text-ink'
            }`}
          >
            {label}
          </span>
          <span
            aria-hidden="true"
            className={`absolute inset-x-3 -bottom-px h-0.5 rounded-full bg-accent transition-transform duration-300 ${
              isActive ? 'scale-x-100' : 'scale-x-0'
            }`}
            style={{ transformOrigin: 'center', transitionTimingFunction: 'var(--ease-out-soft)' }}
          />
        </>
      )}
    </NavLink>
  );
}

function MobileNavItem({ to, end, label }: { to: string; end?: boolean; label: string }) {
  return (
    <NavLink
      className={({ isActive }) =>
        `flex items-center justify-between rounded-lg px-3 py-2.5 text-sm font-medium transition-colors ${
          isActive ? 'bg-accent-tint text-accent-ink' : 'text-ink-soft hover:bg-subtle'
        }`
      }
      end={end}
      to={to}
    >
      {({ isActive }) => (
        <>
          <span>{label}</span>
          {isActive ? (
            <span aria-hidden="true" className="h-1.5 w-1.5 rounded-full bg-accent" />
          ) : null}
        </>
      )}
    </NavLink>
  );
}

export function AppShell() {
  const { appShortName, appName, meta, isError } = useMeta();
  const { t } = useI18n();
  const [isMenuOpen, setMenuOpen] = useState(false);
  const menuButtonRef = useRef<HTMLButtonElement>(null);
  const location = useLocation();

  // Navigating is an implicit dismissal; leaving the panel open over the new page
  // would hide the content the user just asked for.
  useEffect(() => {
    setMenuOpen(false);
  }, [location.pathname]);

  // Escape closes and returns focus to the trigger, so keyboard users are not
  // stranded at the end of the document.
  useEffect(() => {
    if (!isMenuOpen) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setMenuOpen(false);
        menuButtonRef.current?.focus();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [isMenuOpen]);

  return (
    <div className="flex min-h-screen flex-col bg-canvas">
      <a
        className="sr-only-focusable absolute left-4 top-4 z-50 rounded-lg bg-accent px-4 py-2 text-sm font-semibold text-on-accent"
        href="#main"
      >
        {t('shell.skipToContent')}
      </a>

      <header className="glass sticky top-0 z-40 border-b border-line">
        <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
          <div className="flex items-center justify-between gap-3 py-3">
            <NavLink className="group flex min-w-0 items-center gap-3" to="/">
              {/*
                Wordmark rather than an icon font or image: two glyphs on a brand
                fill scale cleanly, need no asset, and stay crisp at any density.
              */}
              <span
                aria-hidden="true"
                className="relative grid h-10 w-10 shrink-0 place-items-center overflow-hidden rounded-xl
                           bg-accent text-sm font-bold text-on-accent shadow-sm transition-transform
                           duration-300 group-hover:scale-105"
              >
                <span
                  className="absolute inset-0 opacity-70"
                  style={{
                    backgroundImage:
                      'linear-gradient(135deg, transparent 40%, rgb(255 255 255 / 0.28))',
                  }}
                />
                <span className="relative">DN</span>
              </span>
              <span className="min-w-0">
                <span className="block truncate text-sm font-bold tracking-tight text-ink">
                  {appShortName}
                </span>
                {/*
                  What the acronym stands for. The "research prototype, not
                  diagnostic" cue that used to sit here moved to the badge on the
                  right, so this line can be the product name without the header
                  carrying two sentences of small print.
                */}
                <span className="hidden truncate text-xs text-muted sm:block">
                  {t('shell.tagline')}
                </span>
              </span>
            </NavLink>

            <div className="flex items-center gap-2">
              {/*
                Kept above the fold on purpose. The full disclaimer is in the footer
                of every page, but "this does not diagnose" should not require
                scrolling to discover.
              */}
              <span className="badge hidden bg-warn-tint text-warn-ink md:inline-flex">
                {t('shell.researchPrototype')}
              </span>
              {meta?.app_env && meta.app_env !== 'production' ? (
                <span className="badge hidden bg-subtle text-muted lg:inline-flex">
                  {meta.app_env}
                </span>
              ) : null}
              {meta?.app_version ? (
                <span className="badge hidden bg-subtle text-muted lg:inline-flex">
                  v{meta.app_version}
                </span>
              ) : null}
              {/*
                Shown only when the API is genuinely unreachable. There is no
                positive "connected" badge: a green light on every page would be
                noise, and its absence is the useful signal.
              */}
              {isError ? (
                <StatusPill tone="danger" pulse>
                  {t('shell.apiUnreachable')}
                </StatusPill>
              ) : null}

              {/*
                Interface language. Separate from the per-assessment output
                language on the assessment form: this one is a persistent user
                preference for the application chrome.
              */}
              {/*
                Search across pages, saved assessments, knowledge documents and
                concepts. Mounted here so the Ctrl/Cmd-K listener is alive on every
                route; the trigger button itself only appears from lg up, where
                there is room for it.
              */}
              <CommandPalette />

              <InterfaceLanguageSelector className="hidden sm:inline-flex" />
              <ThemeToggle />
              {/* Renders nothing when the server has sign-in switched off, rather
                  than a disabled control for a feature that does not exist. */}
              <AccountButton />

              <button
                aria-controls="mobile-nav"
                aria-expanded={isMenuOpen}
                aria-label={isMenuOpen ? t('shell.closeMenu') : t('shell.openMenu')}
                className="grid h-9 w-9 place-items-center rounded-lg border border-line bg-surface
                           text-ink-soft transition-colors hover:bg-subtle lg:hidden"
                onClick={() => setMenuOpen((open) => !open)}
                ref={menuButtonRef}
                type="button"
              >
                {/* Three bars that morph into a cross. Transform-only, so it stays
                    on the compositor. */}
                <span aria-hidden="true" className="relative block h-4 w-4">
                  <span
                    className={`absolute left-0 h-0.5 w-4 rounded-full bg-current transition-all duration-300 ${
                      isMenuOpen ? 'top-1/2 -translate-y-1/2 rotate-45' : 'top-0.5'
                    }`}
                  />
                  <span
                    className={`absolute left-0 top-1/2 h-0.5 w-4 -translate-y-1/2 rounded-full bg-current transition-opacity duration-200 ${
                      isMenuOpen ? 'opacity-0' : 'opacity-100'
                    }`}
                  />
                  <span
                    className={`absolute left-0 h-0.5 w-4 rounded-full bg-current transition-all duration-300 ${
                      isMenuOpen ? 'top-1/2 -translate-y-1/2 -rotate-45' : 'bottom-0.5'
                    }`}
                  />
                </span>
              </button>
            </div>
          </div>

          {/* Desktop navigation. Scrolls horizontally rather than wrapping, so the
              header height never changes between pages. */}
          <nav
            aria-label="Primary"
            className="hidden gap-0.5 overflow-x-auto pb-2 [scrollbar-width:none] lg:flex [&::-webkit-scrollbar]:hidden"
          >
            {NAV_ITEMS.map((item) => (
              <DesktopNavItem end={item.end} key={item.to} label={t(item.labelKey)} to={item.to} />
            ))}
          </nav>
        </div>

        {/* Mobile navigation panel */}
        <div
          className="grid overflow-hidden border-t border-line-soft transition-[grid-template-rows,visibility] duration-300 lg:hidden"
          id="mobile-nav"
          style={{
            gridTemplateRows: isMenuOpen ? '1fr' : '0fr',
            visibility: isMenuOpen ? 'visible' : 'hidden',
            transitionTimingFunction: 'var(--ease-out-soft)',
          }}
        >
          <nav aria-label="Primary" className="min-h-0">
            <div className="mx-auto flex max-w-7xl flex-col gap-1 px-4 py-3 sm:px-6">
              {NAV_ITEMS.map((item) => (
                <MobileNavItem end={item.end} key={item.to} label={t(item.labelKey)} to={item.to} />
              ))}
              {/* The header has no room for this below sm, so it lives here. */}
              <div className="mt-2 flex flex-wrap items-center gap-2 border-t border-line-soft pt-3 sm:hidden">
                <InterfaceLanguageSelector />
              </div>
            </div>
          </nav>
        </div>
      </header>

      <main className="mx-auto w-full max-w-7xl flex-1 px-4 py-6 sm:px-6 lg:px-8 lg:py-10" id="main">
        {/* Keyed on the path so each page fades in: a cheap, layout-safe page
            transition that needs no router animation library. */}
        <div className="animate-fade-in" key={location.pathname}>
          <Outlet />
        </div>
      </main>

      <footer className="mt-10 border-t border-line bg-surface">
        <div className="mx-auto max-w-7xl px-4 py-8 sm:px-6 lg:px-8">
          {/*
            Present on every page but visually quiet: a border and a tinted panel
            rather than a full-bleed warning block. Safety-critical text should be
            findable, not shouted.
          */}
          <div className="rounded-xl border border-warn-line bg-warn-tint p-4">
            <div className="flex items-start gap-3">
              <svg
                aria-hidden="true"
                className="mt-0.5 h-4 w-4 shrink-0 text-warn-ink"
                fill="none"
                stroke="currentColor"
                strokeLinecap="round"
                strokeWidth="2"
                viewBox="0 0 24 24"
              >
                <circle cx="12" cy="12" r="9" />
                <path d="M12 8v5M12 16.5v.01" />
              </svg>
              <div className="min-w-0">
                <h2 className="text-sm font-semibold text-warn-ink">
                  {t('disclaimerHeading')}
                </h2>
                {meta ? (
                  <>
                    <p className="mt-1 text-sm leading-relaxed text-warn-ink">
                      {meta.disclaimer_en}
                    </p>
                    {meta.disclaimer_hi ? (
                      <p className="mt-2 text-sm leading-relaxed text-warn-ink" lang="hi">
                        {meta.disclaimer_hi}
                      </p>
                    ) : null}
                  </>
                ) : (
                  <p className="mt-1 text-sm leading-relaxed text-warn-ink">
                    This tool is a research prototype for clinical decision support. It does not
                    provide a diagnosis and does not replace assessment by a qualified clinician.
                  </p>
                )}
              </div>
            </div>
          </div>

          <div className="mt-5 flex flex-wrap items-center justify-between gap-3">
            <p className="text-xs leading-relaxed text-muted">
              {appName}
              {meta?.app_version ? ` \u00b7 version ${meta.app_version}` : ''} \u00b7 M.Tech research
              project. Knowledge base items carry their original source and citation; nothing shown
              is generated medical content.
            </p>
          </div>
        </div>
      </footer>
    </div>
  );
}
