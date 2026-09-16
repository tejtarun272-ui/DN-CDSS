/**
 * Global command palette (Ctrl/Cmd-K).
 *
 * What it searches
 * ---------------
 * Four sources, and the split matters for responsiveness:
 *
 * * **Pages** are matched locally against the same nav table the header uses, so
 *   navigation is instant and works with the API down.
 * * **Assessments**, **knowledge documents** and **clinical concepts** come from
 *   the existing list endpoints. Nothing new was added server-side; this is a
 *   different way into data the app already serves.
 *
 * Remote queries are debounced and only run from two characters, because a request
 * per keystroke would put a dozen queries on the wire to answer one question.
 *
 * Accessibility
 * ------------
 * Implements the ARIA combobox-with-listbox pattern rather than approximating it:
 * the input owns `role="combobox"`, `aria-expanded`, `aria-controls` and
 * `aria-activedescendant`, and the results are a `listbox` of `option`s. That is
 * what lets a screen reader announce the highlighted result as the arrow keys move
 * through it, which a div-with-onKeyDown does not.
 *
 * Focus is captured on open and restored to whatever was focused before on close,
 * so dismissing the palette returns the user exactly where they were.
 *
 * Honesty
 * -------
 * Results are only what the endpoints returned. An empty query shows pages and a
 * hint, never a fabricated "recent" list, and a query with no matches says so
 * rather than padding with near-misses.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';

import { api, queryKeys } from '@/lib/api';
import { formatRelative, humaniseEntityType, humaniseKey } from '@/lib/format';
import { useI18n } from '@/lib/i18n';

/** Same destinations as the header nav, matched locally. */
const PAGES: Array<{ to: string; labelKey: string; keywords: string }> = [
  { to: '/', labelKey: 'nav.home', keywords: 'home start overview status' },
  { to: '/assessment', labelKey: 'nav.assessment', keywords: 'assess symptoms describe speak type new' },
  { to: '/history', labelKey: 'nav.history', keywords: 'history past previous records journey' },
  { to: '/evidence', labelKey: 'nav.evidence', keywords: 'knowledge base sources documents graph terminology' },
  { to: '/dashboard', labelKey: 'nav.dashboard', keywords: 'research dashboard metrics statistics charts' },
  { to: '/model', labelKey: 'nav.model', keywords: 'model transformer pipeline configuration thresholds' },
  { to: '/languages', labelKey: 'nav.languages', keywords: 'languages support coverage hindi telugu tamil kannada malayalam' },
  { to: '/cohort', labelKey: 'nav.cohort', keywords: 'cohort dataset clinical data subjects' },
  { to: '/care', labelKey: 'nav.care', keywords: 'care nearby hospital clinic find location' },
  { to: '/about', labelKey: 'nav.about', keywords: 'about disclaimer limitations privacy' },
];

interface Result {
  id: string;
  /** i18n key for the group heading, so the palette follows the interface language. */
  groupKey: string;
  title: string;
  subtitle?: string;
  to: string;
}

/** Debounce a value, so remote search runs once the typing settles. */
function useDebounced<T>(value: T, delayMs: number): T {
  const [settled, setSettled] = useState(value);
  useEffect(() => {
    const timer = window.setTimeout(() => setSettled(value), delayMs);
    return () => window.clearTimeout(timer);
  }, [value, delayMs]);
  return settled;
}

export function CommandPalette() {
  const [isOpen, setOpen] = useState(false);
  const [query, setQuery] = useState('');
  const [activeIndex, setActiveIndex] = useState(0);
  const inputRef = useRef<HTMLInputElement>(null);
  const listRef = useRef<HTMLUListElement>(null);
  const restoreFocusTo = useRef<HTMLElement | null>(null);
  const navigate = useNavigate();
  const { t } = useI18n();

  const debouncedQuery = useDebounced(query.trim(), 220);
  // Two characters: one letter matches most of the corpus and answers nothing.
  const shouldSearchRemote = isOpen && debouncedQuery.length >= 2;

  const close = useCallback(() => {
    setOpen(false);
    setQuery('');
    setActiveIndex(0);
    // Return the user to whatever they were on before the palette opened. The
    // containment check matters when the palette was opened from a control that
    // has since unmounted: focusing a detached node silently sends focus to the
    // body, so it is better to leave it where the browser put it.
    const previous = restoreFocusTo.current;
    if (previous && document.body.contains(previous)) previous.focus();
  }, []);

  // Global shortcut. Registered once on window so it works from any page.
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      const isShortcut = (event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k';
      if (isShortcut) {
        event.preventDefault();
        restoreFocusTo.current = document.activeElement as HTMLElement | null;
        setOpen((open) => !open);
        return;
      }
      if (event.key === 'Escape' && isOpen) {
        event.preventDefault();
        close();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [isOpen, close]);

  // Focus the input once the dialog exists.
  useEffect(() => {
    if (isOpen) inputRef.current?.focus();
  }, [isOpen]);

  const assessments = useQuery({
    queryKey: queryKeys.assessments({ limit: 5, palette: debouncedQuery }),
    queryFn: () => api.listAssessments({ limit: 5 }),
    enabled: shouldSearchRemote,
    staleTime: 30_000,
  });
  const documents = useQuery({
    queryKey: queryKeys.knowledge({ limit: 5, search: debouncedQuery }),
    queryFn: () => api.listKnowledge({ limit: 5, search: debouncedQuery }),
    enabled: shouldSearchRemote,
    staleTime: 60_000,
  });
  const concepts = useQuery({
    queryKey: queryKeys.concepts({ palette: true }),
    queryFn: () => api.listConcepts({}),
    enabled: shouldSearchRemote,
    staleTime: 300_000,
  });

  const results = useMemo<Result[]>(() => {
    const needle = debouncedQuery.toLowerCase();
    const out: Result[] = [];

    // Pages: local, instant, and shown even with an empty query so the palette is
    // useful the moment it opens.
    for (const page of PAGES) {
      const label = t(page.labelKey);
      const haystack = `${label} ${page.keywords}`.toLowerCase();
      if (!needle || haystack.includes(needle)) {
        out.push({
          id: `page:${page.to}`,
          groupKey: 'palette.groupPages',
          title: label,
          to: page.to,
        });
      }
    }

    if (needle.length >= 2) {
      // Assessment previews are filtered client-side: the list endpoint has no
      // free-text search, so this narrows the most recent page rather than
      // pretending to search the whole history.
      for (const item of assessments.data?.items ?? []) {
        if (!item.input_preview.toLowerCase().includes(needle)) continue;
        out.push({
          id: `assessment:${item.id}`,
          groupKey: 'palette.groupAssessments',
          title: item.input_preview,
          subtitle: `${humaniseKey(item.detected_language)} \u00b7 ${formatRelative(item.created_at)}`,
          to: `/analysis/${item.id}`,
        });
      }

      // Documents are searched server-side, so no client filter is applied.
      //
      // The title travels in `q` as well as the key in `doc`, because the list
      // endpoint matches title/summary/content but not `doc_key`: without it the
      // target could sit on a later page of results and the link would land on the
      // right screen showing the wrong thing.
      for (const document of documents.data?.items ?? []) {
        out.push({
          id: `document:${document.doc_key}`,
          groupKey: 'palette.groupDocuments',
          title: document.title,
          subtitle: `${document.source.organization} \u00b7 ${humaniseKey(document.category)}`,
          to:
            `/evidence?doc=${encodeURIComponent(document.doc_key)}` +
            `&q=${encodeURIComponent(document.title)}`,
        });
      }

      for (const concept of concepts.data ?? []) {
        const haystack =
          `${concept.label_en} ${concept.concept_key} ${concept.label_hi ?? ''}`.toLowerCase();
        if (!haystack.includes(needle)) continue;
        out.push({
          id: `concept:${concept.concept_key}`,
          groupKey: 'palette.groupConcepts',
          title: concept.label_en,
          subtitle: `${humaniseEntityType(concept.entity_type)} \u00b7 ${t('palette.terms', {
            count: concept.variant_count,
          })}`,
          to: `/evidence?concept=${encodeURIComponent(concept.concept_key)}`,
        });
      }
    }

    return out.slice(0, 24);
  }, [debouncedQuery, assessments.data, documents.data, concepts.data, t]);

  // Keep the highlight in range as results change under the cursor.
  useEffect(() => {
    setActiveIndex((current) => (current >= results.length ? 0 : current));
  }, [results.length]);

  const runResult = useCallback(
    (result: Result | undefined) => {
      if (!result) return;
      close();
      navigate(result.to);
    },
    [close, navigate],
  );

  function onInputKeyDown(event: React.KeyboardEvent<HTMLInputElement>) {
    if (event.key === 'ArrowDown') {
      event.preventDefault();
      setActiveIndex((current) => (results.length === 0 ? 0 : (current + 1) % results.length));
    } else if (event.key === 'ArrowUp') {
      event.preventDefault();
      setActiveIndex((current) =>
        results.length === 0 ? 0 : (current - 1 + results.length) % results.length,
      );
    } else if (event.key === 'Home') {
      event.preventDefault();
      setActiveIndex(0);
    } else if (event.key === 'End') {
      event.preventDefault();
      setActiveIndex(Math.max(0, results.length - 1));
    } else if (event.key === 'Enter') {
      event.preventDefault();
      runResult(results[activeIndex]);
    }
  }

  // Keep the highlighted option scrolled into view during keyboard traversal.
  useEffect(() => {
    if (!isOpen) return;
    const active = listRef.current?.querySelector('[aria-selected="true"]');
    // Guarded because jsdom does not implement scrollIntoView, and a test
    // environment should not be able to break keyboard navigation.
    if (active instanceof HTMLElement && typeof active.scrollIntoView === 'function') {
      active.scrollIntoView({ block: 'nearest' });
    }
  }, [activeIndex, isOpen]);

  const isSearching =
    shouldSearchRemote && (assessments.isFetching || documents.isFetching || concepts.isFetching);

  // Grouped for rendering, but the flat `results` array drives keyboard order so
  // the two can never disagree.
  const groups = results.reduce<Record<string, Result[]>>((accumulator, result) => {
    (accumulator[result.groupKey] ??= []).push(result);
    return accumulator;
  }, {});

  // The trigger stays mounted while the dialog is open. It is what focus returns
  // to on dismissal, and unmounting it would leave that reference pointing at a
  // node no longer in the document.
  const trigger = (
    <button
      aria-keyshortcuts="Meta+K Control+K"
      aria-label={t('palette.open')}
      className="hidden items-center gap-2 rounded-lg border border-line bg-surface px-2.5 py-1.5
                 text-xs text-muted transition-colors hover:border-line-strong hover:text-ink lg:inline-flex"
      onClick={() => {
        restoreFocusTo.current = document.activeElement as HTMLElement | null;
        setOpen(true);
      }}
      // Removed from the tab order while the dialog is open, so Tab cannot land
      // on a control the modal is covering.
      tabIndex={isOpen ? -1 : undefined}
      type="button"
    >
      <svg
        aria-hidden="true"
        className="h-3.5 w-3.5"
        fill="none"
        stroke="currentColor"
        strokeLinecap="round"
        strokeWidth="2"
        viewBox="0 0 24 24"
      >
        <circle cx="11" cy="11" r="7" />
        <path d="m20 20-3.5-3.5" />
      </svg>
      <span>{t('palette.search')}</span>
      <kbd className="rounded border border-line bg-subtle px-1.5 font-sans text-[10px] font-semibold">
        {'\u2318'}K
      </kbd>
    </button>
  );

  if (!isOpen) return trigger;

  return (
    <>
      {trigger}
      <div className="fixed inset-0 z-50 flex items-start justify-center p-4 pt-[10vh] sm:p-6 sm:pt-[12vh]">
        {/* Backdrop. Clicking it dismisses, matching the Escape key. */}
        <div
          aria-hidden="true"
          className="absolute inset-0 bg-inset/60 backdrop-blur-sm"
          onClick={close}
        />

        <div
          aria-label={t('palette.label')}
          aria-modal="true"
          className="animate-fade-up relative w-full max-w-xl overflow-hidden rounded-2xl border border-line bg-elevated shadow-2xl"
          role="dialog"
        >
          <div className="flex items-center gap-2.5 border-b border-line-soft px-4">
            <svg
              aria-hidden="true"
              className="h-4 w-4 shrink-0 text-faint"
              fill="none"
              stroke="currentColor"
              strokeLinecap="round"
              strokeWidth="2"
              viewBox="0 0 24 24"
            >
              <circle cx="11" cy="11" r="7" />
              <path d="m20 20-3.5-3.5" />
            </svg>
            <input
              aria-activedescendant={results[activeIndex] ? `palette-${results[activeIndex].id}` : undefined}
              aria-autocomplete="list"
              aria-controls="palette-results"
              aria-expanded="true"
              className="w-full bg-transparent py-3.5 text-sm text-ink outline-none placeholder:text-faint"
              onChange={(event) => setQuery(event.target.value)}
              onKeyDown={onInputKeyDown}
              placeholder={t('palette.placeholder')}
              ref={inputRef}
              role="combobox"
              value={query}
            />
            {isSearching ? (
              <span
                aria-hidden="true"
                className="h-3.5 w-3.5 shrink-0 animate-spin rounded-full border-2 border-line-strong border-t-accent"
              />
            ) : null}
            <kbd className="hidden shrink-0 rounded border border-line bg-subtle px-1.5 py-0.5 font-sans text-[10px] font-semibold text-muted sm:block">
              esc
            </kbd>
          </div>

          <ul
            aria-label={t('palette.results')}
            className="max-h-[min(60vh,26rem)] overflow-y-auto p-2"
            id="palette-results"
            ref={listRef}
            role="listbox"
          >
            {results.length === 0 ? (
              <li className="px-3 py-8 text-center" role="presentation">
                <p className="text-sm font-medium text-ink-soft">{t('palette.noResults')}</p>
                <p className="mt-1 text-xs text-muted">{t('palette.noResultsHint')}</p>
              </li>
            ) : (
              Object.entries(groups).map(([groupKey, items]) => (
                <li key={groupKey} role="presentation">
                  <p className="eyebrow px-3 pb-1 pt-2">{t(groupKey)}</p>
                  <ul role="presentation">
                    {items.map((result) => {
                      const index = results.indexOf(result);
                      const isActive = index === activeIndex;
                      return (
                        <li
                          aria-selected={isActive}
                          className={`cursor-pointer rounded-lg px-3 py-2 transition-colors ${
                            isActive ? 'bg-accent-tint' : 'hover:bg-subtle'
                          }`}
                          id={`palette-${result.id}`}
                          key={result.id}
                          onClick={() => runResult(result)}
                          onMouseEnter={() => setActiveIndex(index)}
                          role="option"
                        >
                          <p
                            className={`truncate text-sm font-medium ${
                              isActive ? 'text-accent-ink' : 'text-ink'
                            }`}
                          >
                            {result.title}
                          </p>
                          {result.subtitle ? (
                            <p className="mt-0.5 truncate text-xs text-muted">{result.subtitle}</p>
                          ) : null}
                        </li>
                      );
                    })}
                  </ul>
                </li>
              ))
            )}
          </ul>

          <div className="flex items-center justify-between gap-3 border-t border-line-soft px-4 py-2.5">
            <p className="text-[11px] text-muted">{t('palette.hint')}</p>
            <p className="text-[11px] tabular-nums text-faint">
              {results.length > 0 ? `${activeIndex + 1} / ${results.length}` : null}
            </p>
          </div>
        </div>
      </div>
    </>
  );
}
