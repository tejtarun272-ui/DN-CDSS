/**
 * Theme system tests.
 *
 * The behaviours under guard are the ones a user would notice and a refactor
 * would plausibly break:
 *
 * - the choice survives a reload (it is written to localStorage);
 * - a first-time visitor follows the operating system rather than a hardcoded
 *   default;
 * - `applyStoredTheme()` decides the class before React mounts, which is what
 *   prevents a white flash on every reload for dark-mode users;
 * - the toggle's accessible name describes the action, and `aria-pressed`
 *   reflects the state.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

import { ThemeToggle } from '@/components/ThemeToggle';
import { I18nProvider } from '@/lib/i18n';
import { ThemeProvider, applyStoredTheme, resolveTheme, useTheme } from '@/lib/theme';

const STORAGE_KEY = 'dncdss.theme';

/**
 * Install a `matchMedia` stub reporting a given OS preference.
 *
 * jsdom does not implement `matchMedia` at all, so without this the provider
 * cannot read a system preference and every test would exercise the fallback.
 */
function stubSystemPreference(prefersDark: boolean) {
  const listeners = new Set<() => void>();
  vi.stubGlobal(
    'matchMedia',
    (query: string) => ({
      matches: query.includes('prefers-color-scheme: dark') ? prefersDark : false,
      media: query,
      addEventListener: (_: string, listener: () => void) => listeners.add(listener),
      removeEventListener: (_: string, listener: () => void) => listeners.delete(listener),
      dispatchEvent: () => false,
      onchange: null,
      addListener: () => {},
      removeListener: () => {},
    }),
  );
  return listeners;
}

function renderToggle() {
  return render(
    <ThemeProvider>
      <I18nProvider>
        <ThemeToggle />
      </I18nProvider>
    </ThemeProvider>,
  );
}

/** Reads the resolved theme out of context, to assert on state not just the DOM. */
function ThemeProbe() {
  const { theme, preference } = useTheme();
  return <span data-testid="probe">{`${preference}:${theme}`}</span>;
}

describe('theme', () => {
  beforeEach(() => {
    window.localStorage.clear();
    document.documentElement.classList.remove('dark');
    document.documentElement.style.colorScheme = '';
    stubSystemPreference(false);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('follows the system preference on a first visit', () => {
    stubSystemPreference(true);
    render(
      <ThemeProvider>
        <ThemeProbe />
      </ThemeProvider>,
    );
    // Nothing stored, so the preference stays "system" and resolves to dark.
    expect(screen.getByTestId('probe')).toHaveTextContent('system:dark');
    expect(document.documentElement.classList.contains('dark')).toBe(true);
  });

  it('does not invent a preference when the system prefers light', () => {
    render(
      <ThemeProvider>
        <ThemeProbe />
      </ThemeProvider>,
    );
    expect(screen.getByTestId('probe')).toHaveTextContent('system:light');
    expect(document.documentElement.classList.contains('dark')).toBe(false);
  });

  it('persists an explicit choice so it survives a reload', async () => {
    const user = userEvent.setup();
    renderToggle();

    await user.click(screen.getByRole('button', { name: /switch to dark theme/i }));

    // Written through, which is what makes it survive a reload.
    expect(window.localStorage.getItem(STORAGE_KEY)).toBe('dark');
    expect(document.documentElement.classList.contains('dark')).toBe(true);
  });

  it('restores a stored choice over the system preference', () => {
    // OS says dark, the user has chosen light: the user wins.
    stubSystemPreference(true);
    window.localStorage.setItem(STORAGE_KEY, 'light');

    render(
      <ThemeProvider>
        <ThemeProbe />
      </ThemeProvider>,
    );
    expect(screen.getByTestId('probe')).toHaveTextContent('light:light');
    expect(document.documentElement.classList.contains('dark')).toBe(false);
  });

  it('applies the stored theme before React mounts', () => {
    // This is the anti-flash guarantee: main.tsx calls applyStoredTheme() ahead of
    // createRoot, so the class is present during the first paint rather than
    // arriving in an effect afterwards.
    window.localStorage.setItem(STORAGE_KEY, 'dark');
    expect(document.documentElement.classList.contains('dark')).toBe(false);

    const applied = applyStoredTheme();

    expect(applied).toBe('dark');
    expect(document.documentElement.classList.contains('dark')).toBe(true);
    expect(document.documentElement.style.colorScheme).toBe('dark');
  });

  it('can return to following the system after an explicit choice', async () => {
    const user = userEvent.setup();
    stubSystemPreference(true);
    render(
      <ThemeProvider>
        <I18nProvider>
          <ThemeToggle />
          <ThemeProbe />
        </I18nProvider>
      </ThemeProvider>,
    );

    // Override to light, against a dark OS.
    await user.click(screen.getByRole('button', { name: /switch to light theme/i }));
    expect(screen.getByTestId('probe')).toHaveTextContent('light:light');

    // The escape hatch only appears once there is something to escape from.
    await user.click(screen.getByRole('button', { name: /follow system theme/i }));
    expect(screen.getByTestId('probe')).toHaveTextContent('system:dark');
  });

  it('hides the system escape hatch while already following the system', () => {
    renderToggle();
    expect(screen.queryByRole('button', { name: /follow system theme/i })).not.toBeInTheDocument();
  });

  it('exposes the toggle state to assistive technology', async () => {
    const user = userEvent.setup();
    renderToggle();

    const toggle = screen.getByRole('button', { name: /switch to dark theme/i });
    // The label names the ACTION, and aria-pressed carries the current state, so a
    // screen reader announces more than just "button".
    expect(toggle).toHaveAttribute('aria-pressed', 'false');

    await user.click(toggle);

    expect(
      screen.getByRole('button', { name: /switch to light theme/i }),
    ).toHaveAttribute('aria-pressed', 'true');
  });

  it('resolveTheme passes explicit values through untouched', () => {
    expect(resolveTheme('light')).toBe('light');
    expect(resolveTheme('dark')).toBe('dark');
  });
});
