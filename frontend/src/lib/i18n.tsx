/**
 * Centralised interface localisation.
 *
 * Scope
 * -----
 * This handles UI **chrome** only: navigation, buttons, form labels, page
 * headings. Clinical content is deliberately out of scope - symptom names,
 * decision categories, evidence and the disclaimer arrive already localised in
 * the API response's `localized_output`, derived from canonical concepts and the
 * terminology resource on the server.
 *
 * That split is the point. Translating clinical text in the browser would create
 * a second copy of the medical vocabulary, free to drift from the one the
 * extractor actually matches against, with no provenance attached.
 *
 * Adding a language
 * -----------------
 * Drop in `src/locales/<code>/ui.json` and add one entry to `BUNDLES`. No
 * component changes, because nothing imports strings directly.
 */
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from 'react';

import en from '../locales/en/ui.json';
import hi from '../locales/hi/ui.json';
import kn from '../locales/kn/ui.json';
import ml from '../locales/ml/ui.json';
import ta from '../locales/ta/ui.json';
import te from '../locales/te/ui.json';

/** Interface locale codes. `auto` is a *selection* state, not a bundle. */
export type UiLocale = 'en' | 'hi' | 'te' | 'kn' | 'ml' | 'ta';

type Bundle = typeof en;

const BUNDLES: Record<UiLocale, Bundle> = {
  en: en as Bundle,
  hi: hi as Bundle,
  te: te as Bundle,
  kn: kn as Bundle,
  ml: ml as Bundle,
  ta: ta as Bundle,
};

/**
 * Endonyms, so a speaker recognises their own language without reading English.
 * Kept here rather than fetched because the selector must render before any
 * network call completes.
 */
export const LOCALE_ENDONYMS: Record<UiLocale, string> = {
  en: 'English',
  hi: 'हिन्दी',
  te: 'తెలుగు',
  kn: 'ಕನ್ನಡ',
  ml: 'മലയാളം',
  ta: 'தமிழ்',
};

/** Backend language name -> interface locale, for following a detected language. */
const LOCALE_FOR_LANGUAGE: Record<string, UiLocale> = {
  english: 'en',
  hindi: 'hi',
  telugu: 'te',
  kannada: 'kn',
  malayalam: 'ml',
  tamil: 'ta',
  // Romanised Hindi readers are served by the Hindi interface; the clinical
  // content still comes back in Hinglish from the server bundle.
  hinglish: 'hi',
};

export const UI_LOCALES = Object.keys(BUNDLES) as UiLocale[];

const STORAGE_KEY = 'dncdss.uiLocale';

export function localeForLanguage(language: string | null | undefined): UiLocale | null {
  if (!language) return null;
  return LOCALE_FOR_LANGUAGE[language] ?? null;
}

/** Read a dotted path out of a bundle. */
function lookup(bundle: Bundle, path: string): string | undefined {
  const value = path
    .split('.')
    .reduce<unknown>((node, key) => (node as Record<string, unknown> | undefined)?.[key], bundle);
  return typeof value === 'string' ? value : undefined;
}

interface I18nValue {
  locale: UiLocale;
  setLocale: (locale: UiLocale) => void;
  /** True until the user picks a locale, so detection may still steer the UI. */
  isAuto: boolean;
  t: (path: string, vars?: Record<string, string | number>) => string;
  /** Adopt a detected language, but never override an explicit user choice. */
  followDetectedLanguage: (language: string | null | undefined) => void;
}

const I18nContext = createContext<I18nValue | null>(null);

function initialLocale(): { locale: UiLocale; isAuto: boolean } {
  if (typeof window !== 'undefined') {
    const saved = window.localStorage.getItem(STORAGE_KEY);
    if (saved && saved in BUNDLES) {
      return { locale: saved as UiLocale, isAuto: false };
    }
    // Fall back to the browser's preference before defaulting to English, so an
    // Indian-language browser starts in that language.
    for (const tag of navigator.languages ?? []) {
      const base = tag.split('-')[0] as UiLocale;
      if (base in BUNDLES) return { locale: base, isAuto: true };
    }
  }
  return { locale: 'en', isAuto: true };
}

export function I18nProvider({ children }: { children: ReactNode }) {
  const [{ locale, isAuto }, setState] = useState(initialLocale);

  const setLocale = useCallback((next: UiLocale) => {
    setState({ locale: next, isAuto: false });
    if (typeof window !== 'undefined') {
      window.localStorage.setItem(STORAGE_KEY, next);
    }
  }, []);

  const followDetectedLanguage = useCallback((language: string | null | undefined) => {
    const target = localeForLanguage(language);
    if (!target) return;
    setState((current) => (current.isAuto ? { locale: target, isAuto: true } : current));
  }, []);

  // Keep the document language in sync for screen readers and font selection.
  useEffect(() => {
    if (typeof document !== 'undefined') {
      document.documentElement.lang = locale;
    }
  }, [locale]);

  const t = useCallback(
    (path: string, vars?: Record<string, string | number>) => {
      // Fall back to English for a key missing in a translation rather than
      // rendering a raw path in the interface.
      const template = lookup(BUNDLES[locale], path) ?? lookup(BUNDLES.en, path);
      if (template === undefined) {
        if (import.meta.env.DEV) {
          console.warn(`[i18n] missing key: ${path}`);
        }
        return path;
      }
      if (!vars) return template;
      return template.replace(/\{(\w+)\}/g, (match, key) =>
        key in vars ? String(vars[key]) : match,
      );
    },
    [locale],
  );

  const value = useMemo<I18nValue>(
    () => ({ locale, setLocale, isAuto, t, followDetectedLanguage }),
    [locale, setLocale, isAuto, t, followDetectedLanguage],
  );

  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>;
}

export function useI18n(): I18nValue {
  const value = useContext(I18nContext);
  if (!value) {
    throw new Error('useI18n must be used inside I18nProvider');
  }
  return value;
}

/** Convenience hook for the common case of only needing the translate function. */
export function useT(): I18nValue['t'] {
  return useI18n().t;
}
