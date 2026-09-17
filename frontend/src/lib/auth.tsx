/**
 * Session state for the whole application.
 *
 * Three states, not two
 * --------------------
 * `status` distinguishes `loading` from `anonymous`. That matters more than it
 * looks: on a reload there is a token in storage but nobody has confirmed it yet,
 * and if "not yet known" collapsed into "signed out" the account button would flash
 * "Sign in" for every returning user, and a guarded route would bounce them to the
 * login screen before the check finished.
 *
 * What this provider does not do
 * -----------------------------
 * It does not gate anything by itself. Sign-in is optional in this application -
 * `AUTH_ENABLED` defaults to false on the server - so the provider reports state and
 * the components decide. When the feature is off, `isEnabled` is false and the UI
 * shows no account control at all rather than a disabled one.
 *
 * It also holds no personal data. The user object carries an id, a display name if
 * a provider supplied one, and which methods the account uses. Not the phone
 * number, not the Google subject, and nothing clinical - there is no link between
 * an account and an assessment to surface.
 */

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from 'react';

import { useQuery } from '@tanstack/react-query';

import { ApiError, api, queryKeys } from './api';
import { getAuthToken, setAuthToken } from './authToken';
import type { AuthCapabilities, AuthUser, SessionGrant } from './types';

export type AuthStatus = 'loading' | 'anonymous' | 'authenticated';

interface AuthValue {
  status: AuthStatus;
  user: AuthUser | null;
  /** True once the server has confirmed a session. */
  isAuthenticated: boolean;
  /** False when the server has authentication switched off entirely. */
  isEnabled: boolean;
  capabilities: AuthCapabilities | null;
  /** Adopt a freshly minted session. Called by the login screen. */
  adoptSession: (grant: SessionGrant) => void;
  /** Revoke server-side, then forget locally. Never throws. */
  signOut: () => Promise<void>;
  /** Re-check the stored token, e.g. after a 401 elsewhere. */
  refresh: () => Promise<void>;
}

const AuthContext = createContext<AuthValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<AuthStatus>(() =>
    // No stored token means there is nothing to verify, so skip the loading state
    // entirely rather than rendering a spinner for a visitor who is plainly
    // anonymous.
    getAuthToken() ? 'loading' : 'anonymous',
  );
  const [user, setUser] = useState<AuthUser | null>(null);
  // Guards against a state update after unmount, which React warns about and which
  // happens routinely in tests that render and tear down quickly.
  const mounted = useRef(true);

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  const refresh = useCallback(async () => {
    if (!getAuthToken()) {
      if (mounted.current) {
        setUser(null);
        setStatus('anonymous');
      }
      return;
    }
    try {
      const result = await api.currentSession();
      if (!mounted.current) return;
      if (result.authenticated && result.user) {
        setUser(result.user);
        setStatus('authenticated');
      } else {
        // The server has rejected it, so holding on to it would mean sending a dead
        // token with every subsequent request.
        setAuthToken(null);
        setUser(null);
        setStatus('anonymous');
      }
    } catch (error) {
      if (!mounted.current) return;
      // A network failure is not proof the session is invalid, so the token is
      // kept and only a definite rejection clears it. Otherwise a brief outage
      // would silently sign everybody out.
      if (error instanceof ApiError && error.status === 401) {
        setAuthToken(null);
        setUser(null);
      }
      setStatus('anonymous');
    }
  }, []);

  // Capabilities decide whether any sign-in UI exists at all. Through React Query
  // so the login page shares this one answer rather than asking again.
  const capabilityQuery = useQuery({
    queryKey: queryKeys.authCapabilities,
    queryFn: () => api.authCapabilities(),
    staleTime: 300_000,
  });

  // A failed probe is treated as "feature off", which is the safe direction: better
  // to hide a control than to offer one that cannot work.
  const capabilities: AuthCapabilities | null = capabilityQuery.data ?? null;

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const adoptSession = useCallback((grant: SessionGrant) => {
    setAuthToken(grant.token);
    setUser(grant.user);
    setStatus('authenticated');
  }, []);

  const signOut = useCallback(async () => {
    try {
      // Server-side first, so the session row is genuinely revoked rather than
      // merely forgotten by this browser.
      await api.logout();
    } catch {
      // The endpoint is idempotent and always succeeds when reachable; if it is
      // not, local sign-out still has to happen or the user is stuck signed in.
    }
    setAuthToken(null);
    if (mounted.current) {
      setUser(null);
      setStatus('anonymous');
    }
  }, []);

  const value = useMemo<AuthValue>(
    () => ({
      status,
      user,
      isAuthenticated: status === 'authenticated',
      isEnabled: capabilities?.enabled ?? false,
      capabilities,
      adoptSession,
      signOut,
      refresh,
    }),
    [status, user, capabilities, adoptSession, signOut, refresh],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthValue {
  const value = useContext(AuthContext);
  if (!value) {
    throw new Error('useAuth must be used inside AuthProvider');
  }
  return value;
}
