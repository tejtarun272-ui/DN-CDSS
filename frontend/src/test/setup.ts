/**
 * Vitest global setup.
 *
 * `fetch` is stubbed by default so that no test can accidentally hit a real
 * server: a test suite that silently depends on a running backend is worse than
 * no suite at all. Individual tests install their own mock via
 * `src/test/utils.tsx`.
 */

import '@testing-library/jest-dom/vitest';
import { afterEach, beforeEach, vi } from 'vitest';
import { cleanup } from '@testing-library/react';

beforeEach(() => {
  vi.stubGlobal(
    'fetch',
    vi.fn(() =>
      Promise.reject(
        new Error(
          'Unmocked fetch call in a test. Use renderWithProviders({ responses }) from src/test/utils.tsx.',
        ),
      ),
    ),
  );
  // jsdom has no matchMedia; recharts and the reduced-motion query need it.
  if (!window.matchMedia) {
    vi.stubGlobal(
      'matchMedia',
      vi.fn().mockImplementation((query: string) => ({
        matches: false,
        media: query,
        onchange: null,
        addListener: vi.fn(),
        removeListener: vi.fn(),
        addEventListener: vi.fn(),
        removeEventListener: vi.fn(),
        dispatchEvent: vi.fn(),
      })),
    );
  }
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.clearAllMocks();
});
