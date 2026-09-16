/**
 * Theme state: light, dark, or follow the operating system.
 *
 * Three stored states rather than two
 * ----------------------------------
 * `system` is a real, persisted choice - not merely the absence of one. A user who
 * has their OS on a light/dark schedule expects the app to follow it, and if we
 * only stored "light" or "dark" we would silently freeze whichever value they
 * happened to be on at first visit. So the preference is a tri-state and the
 * resolved theme is derived from it.
 *
 * Avoiding the flash of wrong theme
 * ---------------------------------
 * React renders after first paint, so applying the class in an effect shows a
 * white flash to dark-mode users on every reload. `applyStoredTheme()` is exported
 * for `main.tsx` to call synchronously before `createRoot`, which sets the class
 * during the initial parse. The provider then adopts whatever is already on the
 * element instead of re-deciding it.
 *
 * Where the transition lives
 * ------------------------
 * Colour transitions are declared in CSS on the properties that actually change,
 * not on `*`. A global `transition: all` would animate layout during the switch
 * and make it feel slow. During an explicit toggle a short-lived class suppresses
 * transitions on children so the change reads as one deliberate sweep rather than
 * hundreds of independently easing elements.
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

export type ThemePreference = 'light' | 'dark' | 'system';
export type ResolvedTheme = 'light' | 'dark';

const STORAGE_KEY = 'dncdss.theme';
const DARK_QUERY = '(prefers-color-scheme: dark)';

function isPreference(value: unknown): value is ThemePreference {
  return value === 'light' || value === 'dark' || value === 'system';
}

function readStoredPreference(): ThemePreference {
  if (typeof window === 'undefined') return 'system';
  try {
    const saved = window.localStorage.getItem(STORAGE_KEY);
    return isPreference(saved) ? saved : 'system';
  } catch {
    // Private browsing can throw on localStorage access. Falling back to the
    // system preference is strictly better than failing to render.
    return 'system';
  }
}

function systemTheme(): ResolvedTheme {
  if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return 'light';
  return window.matchMedia(DARK_QUERY).matches ? 'dark' : 'light';
}

export function resolveTheme(preference: ThemePreference): ResolvedTheme {
  return preference === 'system' ? systemTheme() : preference;
}

/** Put the resolved theme on <html>. The single place the DOM is touched. */
function applyTheme(theme: ResolvedTheme): void {
  if (typeof document === 'undefined') return;
  const root = document.documentElement;
  root.classList.toggle('dark', theme === 'dark');
  // Native form controls, scrollbars and caret colour follow this, not the class.
  root.style.colorScheme = theme;
}

/**
 * Apply the stored theme immediately, before React mounts.
 *
 * Called from `main.tsx`. Returns the theme it applied so a caller can log or
 * assert on it.
 */
export function applyStoredTheme(): ResolvedTheme {
  const theme = resolveTheme(readStoredPreference());
  applyTheme(theme);
  return theme;
}

interface ThemeValue {
  /** What the user chose, including "system". */
  preference: ThemePreference;
  /** What that currently resolves to. */
  theme: ResolvedTheme;
  setPreference: (preference: ThemePreference) => void;
  /** Flip light <-> dark. Leaves "system" by design: an explicit toggle is an
   *  explicit choice, so it stops following the OS from that point on. */
  toggle: () => void;
}

const ThemeContext = createContext<ThemeValue | null>(null);

export function ThemeProvider({ children }: { children: ReactNode }) {
  const [preference, setPreferenceState] = useState<ThemePreference>(readStoredPreference);
  const [theme, setTheme] = useState<ResolvedTheme>(() => resolveTheme(readStoredPreference()));

  const setPreference = useCallback((next: ThemePreference) => {
    setPreferenceState(next);
    try {
      window.localStorage.setItem(STORAGE_KEY, next);
    } catch {
      // Preference simply will not persist; the session still honours it.
    }
    const resolved = resolveTheme(next);
    setTheme(resolved);

    // Suppress child transitions for one frame so the switch lands as a single
    // sweep. Without this, every card, border and label eases independently and
    // the toggle feels sluggish even though nothing is slow.
    const root = document.documentElement;
    root.setAttribute('data-theme-switching', '');
    applyTheme(resolved);
    window.setTimeout(() => root.removeAttribute('data-theme-switching'), 220);
  }, []);

  const toggle = useCallback(() => {
    setPreference(resolveTheme(preference) === 'dark' ? 'light' : 'dark');
  }, [preference, setPreference]);

  // Follow the OS while the preference is "system".
  useEffect(() => {
    if (preference !== 'system') return;
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return;
    const media = window.matchMedia(DARK_QUERY);
    const onChange = () => {
      const resolved = systemTheme();
      setTheme(resolved);
      applyTheme(resolved);
    };
    onChange();
    media.addEventListener('change', onChange);
    return () => media.removeEventListener('change', onChange);
  }, [preference]);

  // Reconcile the DOM with state on mount. `applyStoredTheme()` has normally run
  // already; this covers the case where it has not (tests, embedded use).
  useEffect(() => {
    applyTheme(theme);
  }, [theme]);

  const value = useMemo<ThemeValue>(
    () => ({ preference, theme, setPreference, toggle }),
    [preference, theme, setPreference, toggle],
  );

  return <ThemeContext.Provider value={value}>{children}</ThemeContext.Provider>;
}

export function useTheme(): ThemeValue {
  const value = useContext(ThemeContext);
  if (!value) {
    throw new Error('useTheme must be used inside ThemeProvider');
  }
  return value;
}
