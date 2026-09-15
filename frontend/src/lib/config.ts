/**
 * Runtime configuration for the frontend.
 *
 * Rule enforced here: no host, port or URL literal appears anywhere else in the
 * application. Everything is read from Vite environment variables, which are
 * loaded from the repository-root `.env` (see `vite.config.ts` -> `envDir`).
 *
 * Human-readable identity (application name, disclaimer, input limits, example
 * prompts) is deliberately *not* configured here. It comes from `GET /api/meta`
 * so the backend's `APP_NAME` and the active decision ruleset's disclaimer remain
 * the single source of truth. The values below are only a pre-load fallback for
 * the first paint.
 */

interface AppConfig {
  /** Base URL of the API, without a trailing slash. */
  apiBaseUrl: string;
  /** Prefix under which the API is mounted, e.g. `/api`. */
  apiPrefix: string;
  /** Abort an in-flight request after this many milliseconds. */
  requestTimeoutMs: number;
  /** Placeholder title used only until `/api/meta` resolves. */
  fallbackAppName: string;
  /** True in `vite dev`; used to decide whether to surface technical detail. */
  isDev: boolean;
}

function readString(value: unknown, fallback: string): string {
  if (typeof value === 'string' && value.trim().length > 0) {
    return value.trim();
  }
  return fallback;
}

function readNumber(value: unknown, fallback: number): number {
  const parsed = Number(value);
  return Number.isFinite(parsed) && parsed > 0 ? parsed : fallback;
}

const env = import.meta.env;

export const config: AppConfig = {
  // Trailing slashes are stripped so URL joining is unambiguous.
  apiBaseUrl: readString(env.VITE_API_BASE_URL, 'http://localhost:8010').replace(/\/+$/, ''),
  apiPrefix: `/${readString(env.VITE_API_PREFIX, 'api').replace(/^\/+|\/+$/g, '')}`,
  requestTimeoutMs: readNumber(env.VITE_REQUEST_TIMEOUT_MS, 180_000),
  fallbackAppName: readString(env.VITE_APP_NAME, 'Diabetic Neuropathy Decision Support'),
  isDev: Boolean(env.DEV),
};

/** Build a full API URL from a path relative to the API prefix. */
export function apiUrl(path: string): string {
  const normalised = path.startsWith('/') ? path : `/${path}`;
  return `${config.apiBaseUrl}${config.apiPrefix}${normalised}`;
}
