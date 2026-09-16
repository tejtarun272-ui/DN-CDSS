/**
 * Presentation mode: who is reading the result.
 *
 * Why this exists
 * --------------
 * One assessment serves two readers with incompatible needs. A patient wants to
 * know what was understood, what it might mean and what to do. A researcher needs
 * grounding scores, evidence spans, retrieval ranks and stage timings. Showing
 * everything to everyone means the patient wades through cosine similarities to
 * reach the recommendation, and hiding the detail permanently would gut the
 * research value of the project.
 *
 * What this is NOT
 * ---------------
 * It is not authorisation, and it is not a filter on the API. Both modes receive
 * exactly the same response; the mode decides how much of it is *disclosed*. There
 * is nothing here that could hide a safety message: the disclaimer, red flags and
 * care guidance render in both modes, because they are not technical detail.
 *
 * Persistence
 * ----------
 * Stored under its own key so it survives navigation and reload. A researcher
 * demonstrating the project should not have to re-select their mode on every page.
 * Patient mode is the default: it is the safer failure, since a patient shown
 * researcher detail is confused while a researcher shown patient detail simply
 * flips a switch.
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

export type ViewMode = 'patient' | 'researcher';

const STORAGE_KEY = 'dncdss.viewMode';

function isViewMode(value: unknown): value is ViewMode {
  return value === 'patient' || value === 'researcher';
}

function readStoredMode(): ViewMode {
  if (typeof window === 'undefined') return 'patient';
  try {
    const saved = window.localStorage.getItem(STORAGE_KEY);
    return isViewMode(saved) ? saved : 'patient';
  } catch {
    // Private browsing can throw on localStorage access; the default still works.
    return 'patient';
  }
}

interface ViewModeValue {
  mode: ViewMode;
  setMode: (mode: ViewMode) => void;
  toggle: () => void;
  isResearcher: boolean;
}

const ViewModeContext = createContext<ViewModeValue | null>(null);

export function ViewModeProvider({ children }: { children: ReactNode }) {
  const [mode, setModeState] = useState<ViewMode>(readStoredMode);

  const setMode = useCallback((next: ViewMode) => {
    setModeState(next);
    try {
      window.localStorage.setItem(STORAGE_KEY, next);
    } catch {
      // Preference will not persist; the session still honours it.
    }
  }, []);

  const toggle = useCallback(() => {
    setMode(mode === 'researcher' ? 'patient' : 'researcher');
  }, [mode, setMode]);

  // Exposed on the document so a CSS rule or an end-to-end test can observe the
  // mode without reaching into React state.
  useEffect(() => {
    if (typeof document !== 'undefined') {
      document.documentElement.dataset.viewMode = mode;
    }
  }, [mode]);

  const value = useMemo<ViewModeValue>(
    () => ({ mode, setMode, toggle, isResearcher: mode === 'researcher' }),
    [mode, setMode, toggle],
  );

  return <ViewModeContext.Provider value={value}>{children}</ViewModeContext.Provider>;
}

export function useViewMode(): ViewModeValue {
  const value = useContext(ViewModeContext);
  if (!value) {
    throw new Error('useViewMode must be used inside ViewModeProvider');
  }
  return value;
}
