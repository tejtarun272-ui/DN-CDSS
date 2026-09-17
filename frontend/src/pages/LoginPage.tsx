/**
 * Sign-in.
 *
 * Capability-driven, not optimistic
 * --------------------------------
 * Nothing here is rendered on faith. The page asks the server which methods it can
 * actually complete and renders from that answer, so a method missing its
 * configuration appears as a disabled panel carrying the server's own explanation
 * rather than a button that fails when pressed. If the whole feature is off, the
 * page says so instead of showing a form.
 *
 * The same applies to the development transport: when the server reports
 * `delivers_to_handset: false` the code went to its log, and this page says that
 * plainly rather than telling someone to check a phone that will never ring.
 *
 * Two steps, one screen
 * --------------------
 * Phone sign-in is a number step then a code step, and the transition is a
 * cross-fade rather than a route change: it is one task, and a second URL would put
 * a half-finished verification in the browser's history.
 *
 * Accessibility notes that are easy to get wrong here
 * --------------------------------------------------
 * The code field is one input with `inputMode="numeric"` and `autoComplete="one-time-code"`,
 * not six boxes. Six boxes look better in a screenshot and are hostile to paste, to
 * screen readers and to the platform's own SMS autofill.
 *
 * Errors are announced through a live region, because a sighted user sees red text
 * appear and a screen-reader user otherwise gets nothing at all.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';

import { GridTexture } from '@/components/NeuralBackground';
import { EmptyState, LoadingState } from '@/components/States';
import { ApiError, api, queryKeys } from '@/lib/api';
import { useAuth } from '@/lib/auth';
import { useI18n } from '@/lib/i18n';
import type { AuthMethod, PhoneCodeChallenge } from '@/lib/types';

/** Google Identity Services, loaded on demand and only when configured. */
const GSI_SRC = 'https://accounts.google.com/gsi/client';

interface GoogleCredentialResponse {
  credential?: string;
}

/**
 * Load the Google script once.
 *
 * Deliberately not a static `<script>` in index.html: it would run for every
 * visitor of every deployment, including the ones with Google sign-in switched off,
 * which is a third-party request nobody asked for.
 */
function loadGoogleScript(): Promise<void> {
  if (typeof document === 'undefined') return Promise.reject(new Error('no document'));
  const existing = document.querySelector<HTMLScriptElement>(`script[src="${GSI_SRC}"]`);
  if (existing?.dataset.loaded === 'true') return Promise.resolve();

  return new Promise((resolve, reject) => {
    const script = existing ?? document.createElement('script');
    script.src = GSI_SRC;
    script.async = true;
    script.defer = true;
    script.addEventListener('load', () => {
      script.dataset.loaded = 'true';
      resolve();
    });
    script.addEventListener('error', () => reject(new Error('Google sign-in script failed to load')));
    if (!existing) document.head.appendChild(script);
  });
}

export function LoginPage() {
  const navigate = useNavigate();
  const { t } = useI18n();
  const { adoptSession, isAuthenticated, status } = useAuth();

  const [step, setStep] = useState<'phone' | 'code'>('phone');
  const [phone, setPhone] = useState('');
  const [code, setCode] = useState('');
  const [challenge, setChallenge] = useState<PhoneCodeChallenge | null>(null);
  const [busy, setBusy] = useState<'none' | 'sending' | 'verifying' | 'google'>('none');
  const [error, setError] = useState<string | null>(null);
  const [resendIn, setResendIn] = useState(0);
  const codeInput = useRef<HTMLInputElement>(null);
  const googleTarget = useRef<HTMLDivElement>(null);

  const capabilities = useQuery({
    queryKey: queryKeys.authCapabilities,
    queryFn: () => api.authCapabilities(),
    staleTime: 300_000,
  });

  const methods = useMemo(() => {
    const map = new Map<string, AuthMethod>();
    for (const entry of capabilities.data?.methods ?? []) map.set(entry.method, entry);
    return map;
  }, [capabilities.data]);

  const phoneMethod = methods.get('phone');
  const googleMethod = methods.get('google');

  // Already signed in: this page has nothing to offer.
  useEffect(() => {
    if (isAuthenticated) navigate('/', { replace: true });
  }, [isAuthenticated, navigate]);

  // Focus the code field when it appears, so the flow continues without a reach
  // for the mouse.
  useEffect(() => {
    if (step === 'code') codeInput.current?.focus();
  }, [step]);

  // Resend countdown. Interval rather than a timeout chain so the displayed number
  // and the enabled state can never disagree.
  useEffect(() => {
    if (resendIn <= 0) return;
    const timer = window.setInterval(() => {
      setResendIn((seconds) => (seconds <= 1 ? 0 : seconds - 1));
    }, 1000);
    return () => window.clearInterval(timer);
  }, [resendIn]);

  const describe = useCallback((thrown: unknown): string => {
    if (thrown instanceof ApiError) return thrown.message;
    return t('auth.unexpectedError');
  }, [t]);

  async function sendCode(event?: React.FormEvent) {
    event?.preventDefault();
    setError(null);
    setBusy('sending');
    try {
      const result = await api.requestPhoneCode(phone);
      setChallenge(result);
      setStep('code');
      setCode('');
      setResendIn(result.resend_after_seconds);
    } catch (thrown) {
      setError(describe(thrown));
    } finally {
      setBusy('none');
    }
  }

  async function verifyCode(event: React.FormEvent) {
    event.preventDefault();
    setError(null);
    setBusy('verifying');
    try {
      const grant = await api.verifyPhoneCode(phone, code);
      adoptSession(grant);
      navigate('/', { replace: true });
    } catch (thrown) {
      setError(describe(thrown));
      // Clear the field: the next attempt is a fresh entry, and leaving a rejected
      // code in place invites pressing submit again unchanged.
      setCode('');
      codeInput.current?.focus();
    } finally {
      setBusy('none');
    }
  }

  const startGoogle = useCallback(async () => {
    const clientId = googleMethod?.parameters?.client_id;
    if (typeof clientId !== 'string' || !clientId) return;
    setError(null);
    setBusy('google');
    try {
      await loadGoogleScript();
      const google = (window as unknown as { google?: any }).google;
      if (!google?.accounts?.id) throw new Error('Google sign-in is unavailable');

      google.accounts.id.initialize({
        client_id: clientId,
        callback: async (response: GoogleCredentialResponse) => {
          if (!response.credential) {
            setError(t('auth.googleNoCredential'));
            setBusy('none');
            return;
          }
          try {
            // The credential is verified by the backend against Google. It is not
            // trusted here, and its payload is never decoded client-side.
            const grant = await api.googleSignIn(response.credential);
            adoptSession(grant);
            navigate('/', { replace: true });
          } catch (thrown) {
            setError(describe(thrown));
          } finally {
            setBusy('none');
          }
        },
      });

      // Rendering Google's own button rather than calling `prompt()` from our
      // button: One Tap is suppressed in several common configurations, and a
      // control that silently does nothing is the worst possible outcome here.
      if (googleTarget.current) {
        googleTarget.current.innerHTML = '';
        google.accounts.id.renderButton(googleTarget.current, {
          type: 'standard',
          theme: 'outline',
          size: 'large',
          text: 'continue_with',
          width: 280,
        });
      }
      setBusy('none');
    } catch {
      setError(t('auth.googleScriptFailed'));
      setBusy('none');
    }
  }, [adoptSession, describe, googleMethod, navigate, t]);

  // Prepare Google's button as soon as we know it is configured, so the user's
  // click opens the account chooser rather than starting a script download.
  useEffect(() => {
    if (googleMethod?.available) void startGoogle();
  }, [googleMethod?.available, startGoogle]);

  if (capabilities.isLoading || status === 'loading') {
    return <LoadingState title={t('auth.checking')} />;
  }

  if (!capabilities.data?.enabled) {
    return (
      <div className="mx-auto max-w-xl">
        <EmptyState
          title={t('auth.disabledTitle')}
          description={t('auth.disabledBody')}
        />
      </div>
    );
  }

  const sending = busy === 'sending';
  const verifying = busy === 'verifying';

  return (
    <div className="mx-auto max-w-5xl">
      <div className="grid gap-6 lg:grid-cols-[1.05fr_1fr] lg:items-stretch">
        {/* ------------------------------------------------ branding panel */}
        <section className="relative isolate hidden overflow-hidden rounded-2xl border border-line bg-surface p-8 lg:flex lg:flex-col lg:justify-between">
          <GridTexture />
          <div className="relative">
            <span
              aria-hidden="true"
              className="grid h-12 w-12 place-items-center rounded-xl bg-accent text-base font-bold text-on-accent shadow-sm"
            >
              DN
            </span>
            <h1 className="mt-6 text-2xl font-bold tracking-tight text-ink">
              {t('auth.heroTitle')}
            </h1>
            <p className="mt-3 max-w-sm text-sm leading-relaxed text-muted">
              {t('auth.heroBody')}
            </p>
          </div>
          <div className="relative mt-8 rounded-xl border border-line-soft bg-elevated/60 p-4">
            <p className="text-xs leading-relaxed text-muted">
              {capabilities.data.privacy_note}
            </p>
          </div>
        </section>

        {/* ------------------------------------------------------ the form */}
        <section className="card">
          <div className="card-body">
            <h2 className="text-lg font-bold text-ink">{t('auth.title')}</h2>
            <p className="mt-1 text-sm text-muted">{t('auth.subtitle')}</p>

            {/* One live region for every outcome, so an assistive technology hears
                the same thing a sighted user reads. */}
            <div aria-live="polite" className="mt-4 empty:mt-0">
              {error ? (
                <p
                  className="rounded-lg border border-danger-line bg-danger-tint px-3 py-2 text-sm text-danger-ink"
                  role="alert"
                >
                  {error}
                </p>
              ) : null}
            </div>

            {/* -------------------------------------------------- phone */}
            {phoneMethod?.available ? (
              <div className="mt-5">
                {step === 'phone' ? (
                  <form className="animate-fade-in space-y-3" onSubmit={sendCode}>
                    <div>
                      <label className="label" htmlFor="auth-phone">
                        {t('auth.phoneLabel')}
                      </label>
                      <input
                        autoComplete="tel"
                        className="input mt-1"
                        id="auth-phone"
                        inputMode="tel"
                        onChange={(event) => setPhone(event.target.value)}
                        placeholder={
                          typeof phoneMethod.parameters?.default_country_code === 'string'
                            ? `${phoneMethod.parameters.default_country_code} 98765 43210`
                            : '+91 98765 43210'
                        }
                        required
                        type="tel"
                        value={phone}
                      />
                      <p className="mt-1.5 text-xs text-muted">{t('auth.phoneHint')}</p>
                    </div>
                    <button
                      className="btn-primary w-full"
                      disabled={sending || phone.trim().length < 4}
                      type="submit"
                    >
                      {sending ? t('auth.sending') : t('auth.sendCode')}
                    </button>
                  </form>
                ) : (
                  <form className="animate-fade-up space-y-3" onSubmit={verifyCode}>
                    <div>
                      <label className="label" htmlFor="auth-code">
                        {t('auth.codeLabel')}
                      </label>
                      <input
                        // One field, not six boxes: six are hostile to paste, to
                        // screen readers and to platform SMS autofill.
                        autoComplete="one-time-code"
                        className="input mt-1 text-center font-mono text-lg tracking-[0.4em]"
                        id="auth-code"
                        inputMode="numeric"
                        maxLength={challenge?.otp_length ?? 6}
                        onChange={(event) =>
                          setCode(event.target.value.replace(/\D/g, ''))
                        }
                        ref={codeInput}
                        required
                        value={code}
                      />
                      <p className="mt-1.5 text-xs text-muted">
                        {t('auth.codeSentTo', { phone: challenge?.phone_masked ?? '' })}
                      </p>
                      {challenge && !challenge.delivers_to_handset ? (
                        // The server told us it did not send an SMS. Saying "check
                        // your phone" here would be a lie.
                        <p className="mt-2 rounded-lg border border-warn-line bg-warn-tint px-3 py-2 text-xs text-warn-ink">
                          {t('auth.developmentTransport')}
                        </p>
                      ) : null}
                    </div>
                    <button
                      className="btn-primary w-full"
                      disabled={verifying || code.length < 4}
                      type="submit"
                    >
                      {verifying ? t('auth.verifying') : t('auth.verify')}
                    </button>
                    <div className="flex items-center justify-between gap-2">
                      <button
                        className="text-xs font-medium text-muted underline-offset-2 hover:text-ink hover:underline"
                        onClick={() => {
                          setStep('phone');
                          setError(null);
                        }}
                        type="button"
                      >
                        {t('auth.changeNumber')}
                      </button>
                      <button
                        className="text-xs font-medium text-accent-ink disabled:text-faint"
                        disabled={resendIn > 0 || sending}
                        onClick={() => void sendCode()}
                        type="button"
                      >
                        {resendIn > 0
                          ? t('auth.resendIn', { seconds: resendIn })
                          : t('auth.resend')}
                      </button>
                    </div>
                  </form>
                )}
              </div>
            ) : (
              <UnavailableMethod
                heading={t('auth.phoneLabel')}
                note={phoneMethod?.note ?? t('auth.methodUnavailable')}
              />
            )}

            {/* ------------------------------------------------- google */}
            <div className="mt-6 flex items-center gap-3">
              <span aria-hidden="true" className="h-px flex-1 bg-line" />
              <span className="text-xs font-medium uppercase tracking-wide text-faint">
                {t('auth.or')}
              </span>
              <span aria-hidden="true" className="h-px flex-1 bg-line" />
            </div>

            {googleMethod?.available ? (
              <div className="mt-5">
                {/* Google renders its own button here. Ours would be a
                    non-compliant imitation of a branded control. */}
                <div className="flex justify-center" ref={googleTarget} />
                {busy === 'google' ? (
                  <p className="mt-2 text-center text-xs text-muted">{t('auth.googleLoading')}</p>
                ) : null}
              </div>
            ) : (
              <UnavailableMethod
                heading={t('auth.googleHeading')}
                note={googleMethod?.note ?? t('auth.methodUnavailable')}
              />
            )}
          </div>
        </section>
      </div>
    </div>
  );
}

/**
 * A method this server cannot complete.
 *
 * Shows the server's own sentence. Inventing a friendlier message would hide the
 * one piece of information an operator needs to fix it.
 */
function UnavailableMethod({ heading, note }: { heading: string; note: string }) {
  return (
    <div className="mt-5 rounded-xl border border-line bg-subtle px-4 py-3">
      <p className="text-sm font-medium text-ink-soft">{heading}</p>
      <p className="mt-1 text-xs leading-relaxed text-muted">{note}</p>
    </div>
  );
}
