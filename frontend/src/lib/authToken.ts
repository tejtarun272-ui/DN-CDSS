/**
 * Where the session token lives.
 *
 * Its own module for a structural reason: `api.ts` needs to read the token to
 * attach it to requests, and `auth.tsx` needs to write it after signing in. If
 * either imported the other they would form a cycle, so both depend on this
 * instead.
 *
 * On the storage choice
 * --------------------
 * The token sits in `localStorage`, which means script on the page can read it.
 * An `HttpOnly` cookie would be safer, and it is not used because the frontend and
 * API are separate origins in development: a cross-site cookie needs
 * `SameSite=None; Secure`, which browsers refuse over plain HTTP on localhost. The
 * choice was a script-readable token or a sign-in that only works in production.
 *
 * What follows from that, and is done rather than merely noted: sessions are
 * server-side rows the backend can revoke, so a stolen token can be killed
 * immediately instead of staying valid until it expires. `docs/AUTHENTICATION.md`
 * records the cookie migration as the hardening step for a single-origin deploy.
 *
 * The in-memory copy is the source of truth during a session. `localStorage` is
 * only the persistence layer, so a browser that refuses storage (private mode,
 * cleared permissions) still gets a working sign-in for the current tab rather than
 * an exception.
 */

const STORAGE_KEY = 'dncdss.authToken';

let current: string | null = readStored();

function readStored(): string | null {
  if (typeof window === 'undefined') return null;
  try {
    const saved = window.localStorage.getItem(STORAGE_KEY);
    return saved && saved.trim() ? saved : null;
  } catch {
    return null;
  }
}

/** The token to send with requests, or null when signed out. */
export function getAuthToken(): string | null {
  return current;
}

/** Store a token, or clear it by passing null. */
export function setAuthToken(token: string | null): void {
  current = token && token.trim() ? token : null;
  if (typeof window === 'undefined') return;
  try {
    if (current) window.localStorage.setItem(STORAGE_KEY, current);
    else window.localStorage.removeItem(STORAGE_KEY);
  } catch {
    // Storage unavailable. The in-memory copy still works for this tab, which is
    // a better outcome than refusing to sign in.
  }
}

export { STORAGE_KEY as AUTH_TOKEN_STORAGE_KEY };
