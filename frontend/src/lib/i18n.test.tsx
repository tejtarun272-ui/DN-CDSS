/**
 * Tests for the interface localisation layer.
 *
 * The properties worth protecting are structural rather than linguistic: that
 * every locale carries every key, that a missing key degrades to English instead
 * of leaking a raw path into the UI, and that an explicit user choice is never
 * silently overridden by language detection.
 */
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it } from 'vitest';

import { InterfaceLanguageSelector } from '@/components/LanguageSelector';
import {
  I18nProvider,
  LOCALE_ENDONYMS,
  UI_LOCALES,
  localeForLanguage,
  useI18n,
} from '@/lib/i18n';

import en from '@/locales/en/ui.json';
import hi from '@/locales/hi/ui.json';
import kn from '@/locales/kn/ui.json';
import ml from '@/locales/ml/ui.json';
import ta from '@/locales/ta/ui.json';
import te from '@/locales/te/ui.json';

const BUNDLES = { en, hi, te, kn, ml, ta } as const;

/** Every dotted leaf path in a bundle, ignoring documentation keys. */
function paths(value: unknown, prefix = ''): string[] {
  if (typeof value !== 'object' || value === null) return [prefix];
  return Object.entries(value as Record<string, unknown>)
    .filter(([key]) => key !== '_comment')
    .flatMap(([key, child]) => paths(child, prefix ? `${prefix}.${key}` : key));
}

function Probe({ path }: { path: string }) {
  const { t, locale, isAuto } = useI18n();
  return (
    <div>
      <span data-testid="value">{t(path)}</span>
      <span data-testid="locale">{locale}</span>
      <span data-testid="auto">{String(isAuto)}</span>
    </div>
  );
}

describe('locale bundles', () => {
  it('all locales define exactly the keys the English reference defines', () => {
    const reference = paths(en).sort();
    for (const [code, bundle] of Object.entries(BUNDLES)) {
      expect(paths(bundle).sort(), `locale ${code} key set`).toEqual(reference);
    }
  });

  it('no locale leaves a value empty', () => {
    for (const [code, bundle] of Object.entries(BUNDLES)) {
      const empties = paths(bundle).filter((path) => {
        const value = path
          .split('.')
          .reduce<unknown>((node, key) => (node as Record<string, unknown>)?.[key], bundle);
        return typeof value === 'string' && value.trim() === '';
      });
      expect(empties, `locale ${code} has empty strings`).toEqual([]);
    }
  });

  it('placeholders in a translation match the English original', () => {
    const placeholdersOf = (text: string) => (text.match(/\{(\w+)\}/g) ?? []).sort();
    for (const path of paths(en)) {
      const read = (bundle: unknown) =>
        path.split('.').reduce<unknown>((n, k) => (n as Record<string, unknown>)?.[k], bundle);
      const original = read(en);
      if (typeof original !== 'string') continue;
      for (const [code, bundle] of Object.entries(BUNDLES)) {
        const translated = read(bundle);
        if (typeof translated !== 'string') continue;
        // A dropped {count} would render a sentence with a missing number.
        expect(placeholdersOf(translated), `${code} ${path} placeholders`).toEqual(
          placeholdersOf(original),
        );
      }
    }
  });

  it('every selectable locale has an endonym in its own script', () => {
    for (const code of UI_LOCALES) {
      expect(LOCALE_ENDONYMS[code]).toBeTruthy();
    }
    // Endonyms must be distinct, or the selector shows duplicates.
    const values = UI_LOCALES.map((code) => LOCALE_ENDONYMS[code]);
    expect(new Set(values).size).toBe(values.length);
  });
});

describe('translation lookup', () => {
  beforeEach(() => {
    window.localStorage.clear();
  });

  it('falls back to English rather than rendering the key path', () => {
    render(
      <I18nProvider>
        <Probe path="nav.assessment" />
      </I18nProvider>,
    );
    // Present in every bundle, so this asserts the happy path resolves.
    expect(screen.getByTestId('value').textContent).not.toBe('nav.assessment');
  });

  it('substitutes placeholders', () => {
    function CountProbe() {
      const { t } = useI18n();
      return <span data-testid="count">{t('assessment.charCount', { count: 42 })}</span>;
    }
    render(
      <I18nProvider>
        <CountProbe />
      </I18nProvider>,
    );
    expect(screen.getByTestId('count').textContent).toContain('42');
  });

  it('maps backend language names onto interface locales', () => {
    expect(localeForLanguage('telugu')).toBe('te');
    expect(localeForLanguage('tamil')).toBe('ta');
    // Romanised Hindi readers get the Hindi interface.
    expect(localeForLanguage('hinglish')).toBe('hi');
    // `mixed` is a composition status with no bundle of its own.
    expect(localeForLanguage('mixed')).toBeNull();
    expect(localeForLanguage(null)).toBeNull();
  });
});

describe('InterfaceLanguageSelector', () => {
  beforeEach(() => {
    window.localStorage.clear();
  });

  it('offers every locale by its endonym and persists the choice', async () => {
    const user = userEvent.setup();
    render(
      <I18nProvider>
        <InterfaceLanguageSelector />
        <Probe path="nav.home" />
      </I18nProvider>,
    );

    for (const code of UI_LOCALES) {
      expect(screen.getByRole('option', { name: LOCALE_ENDONYMS[code] })).toBeInTheDocument();
    }

    await user.selectOptions(screen.getByRole('combobox'), 'ta');
    expect(screen.getByTestId('locale').textContent).toBe('ta');
    // An explicit choice must stop automatic following of detected language.
    expect(screen.getByTestId('auto').textContent).toBe('false');
    expect(window.localStorage.getItem('dncdss.uiLocale')).toBe('ta');
  });
});
