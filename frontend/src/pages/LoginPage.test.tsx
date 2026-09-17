/**
 * Sign-in tests.
 *
 * The theme running through these is honesty about configuration. Most of the
 * failure modes of a login screen are not "the code was wrong" - they are "this
 * server cannot actually do the thing this button implies", and the tests that
 * matter most here assert that the page says so.
 *
 * Note `setAuthToken` rather than writing `localStorage` directly. The token module
 * reads storage once when it is first imported, and vitest reuses a module across
 * the tests in a file, so a later `localStorage.setItem` would not be seen. Going
 * through the setter is both correct and what the application does.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Route, Routes, useLocation } from 'react-router-dom';

import { LoginPage } from './LoginPage';
import { AccountButton } from '@/components/AccountButton';
import { setAuthToken } from '@/lib/authToken';
import { buildMeta, mockFetch, renderWithProviders, type MockResponse } from '@/test/utils';

function LocationEcho() {
  const location = useLocation();
  return <p data-testid="location">{location.pathname}</p>;
}

function Harness({ children }: { children: React.ReactNode }) {
  return (
    <>
      {children}
      <LocationEcho />
      <Routes>
        <Route path="/" element={<p>home body</p>} />
        <Route path="/login" element={<p>login route</p>} />
      </Routes>
    </>
  );
}

const PHONE_AVAILABLE = {
  method: 'phone',
  available: true,
  note: null,
  parameters: {
    otp_length: 6,
    otp_ttl_seconds: 300,
    resend_after_seconds: 30,
    delivers_to_handset: true,
    default_country_code: '+91',
  },
};

const GOOGLE_UNCONFIGURED = {
  method: 'google',
  available: false,
  note: 'Google sign-in needs AUTH_GOOGLE_CLIENT_ID. Create an OAuth 2.0 Web client in Google Cloud Console and set it.',
  parameters: {},
};

function capabilities(overrides: Record<string, unknown> = {}) {
  return {
    enabled: true,
    methods: [PHONE_AVAILABLE, GOOGLE_UNCONFIGURED],
    session_ttl_hours: 336,
    privacy_note: 'Signing in is not attached to your symptom descriptions.',
    ...overrides,
  };
}

const GRANT = {
  token: 'session-token-abc',
  expires_at: '2026-10-01T00:00:00Z',
  issued_via: 'phone',
  user: {
    id: 'user-1',
    display_name: null,
    methods: ['phone'],
    created_at: '2026-09-17T10:00:00Z',
    last_seen_at: '2026-09-17T10:00:00Z',
  },
};

function responses(extra: MockResponse[] = [], caps = capabilities()): MockResponse[] {
  return [
    { match: '/meta', body: buildMeta() },
    { match: '/auth/capabilities', body: caps },
    { match: '/auth/session', body: { authenticated: false, user: null } },
    ...extra,
  ];
}

function renderLogin(list: MockResponse[]) {
  mockFetch(list);
  return renderWithProviders(
    <Harness>
      <LoginPage />
    </Harness>,
    { route: '/login' },
  );
}

describe('LoginPage', () => {
  beforeEach(() => {
    setAuthToken(null);
    window.localStorage.clear();
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('says sign-in is not enabled rather than showing a form', async () => {
    renderLogin(responses([], capabilities({ enabled: false, methods: [] })));

    expect(await screen.findByText(/sign-in is not enabled here/i)).toBeInTheDocument();
    // The application is usable without an account, and the page says so.
    expect(screen.getByText(/available without signing in/i)).toBeInTheDocument();
    expect(screen.queryByLabelText(/phone number/i)).not.toBeInTheDocument();
  });

  it('renders the phone form when the server can send codes', async () => {
    renderLogin(responses());

    expect(await screen.findByLabelText(/phone number/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /send code/i })).toBeInTheDocument();
  });

  it("shows the server's own reason for an unconfigured method", async () => {
    renderLogin(responses());
    // Verbatim, not a friendlier paraphrase: the setting name is the one piece of
    // information an operator needs to fix it.
    expect(await screen.findByText(/AUTH_GOOGLE_CLIENT_ID/)).toBeInTheDocument();
  });

  it('explains an unavailable phone method instead of hiding it', async () => {
    const unavailable = capabilities({
      methods: [
        {
          method: 'phone',
          available: false,
          note: 'Phone sign-in is set to Twilio but these settings are missing: AUTH_TWILIO_ACCOUNT_SID.',
          parameters: {},
        },
        GOOGLE_UNCONFIGURED,
      ],
    });
    renderLogin(responses([], unavailable));

    expect(await screen.findByText(/AUTH_TWILIO_ACCOUNT_SID/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /send code/i })).not.toBeInTheDocument();
  });

  it('moves to the code step and echoes only the masked number', async () => {
    const user = userEvent.setup();
    renderLogin(
      responses([
        {
          match: '/auth/phone/request-code',
          body: {
            phone_masked: '+91******3210',
            expires_at: '2026-09-17T11:00:00Z',
            otp_length: 6,
            resend_after_seconds: 30,
            delivers_to_handset: true,
          },
        },
      ]),
    );

    await user.type(await screen.findByLabelText(/phone number/i), '9876543210');
    await user.click(screen.getByRole('button', { name: /send code/i }));

    expect(await screen.findByLabelText(/verification code/i)).toBeInTheDocument();
    expect(screen.getByText(/\+91\*{6}3210/)).toBeInTheDocument();
    // The full number is not echoed back into the page.
    expect(screen.queryByText(/9876543210/)).not.toBeInTheDocument();
  });

  it('warns when the code went to a log rather than a phone', async () => {
    const user = userEvent.setup();
    renderLogin(
      responses([
        {
          match: '/auth/phone/request-code',
          body: {
            phone_masked: '+91******3210',
            expires_at: '2026-09-17T11:00:00Z',
            otp_length: 6,
            resend_after_seconds: 0,
            delivers_to_handset: false,
          },
        },
      ]),
    );

    await user.type(await screen.findByLabelText(/phone number/i), '9876543210');
    await user.click(screen.getByRole('button', { name: /send code/i }));

    // Telling someone to check a phone that will never ring is the failure this
    // prevents.
    expect(await screen.findByText(/written to the server log/i)).toBeInTheDocument();
  });

  it('does not show the development warning when an SMS was really sent', async () => {
    const user = userEvent.setup();
    renderLogin(
      responses([
        {
          match: '/auth/phone/request-code',
          body: {
            phone_masked: '+91******3210',
            expires_at: '2026-09-17T11:00:00Z',
            otp_length: 6,
            resend_after_seconds: 0,
            delivers_to_handset: true,
          },
        },
      ]),
    );

    await user.type(await screen.findByLabelText(/phone number/i), '9876543210');
    await user.click(screen.getByRole('button', { name: /send code/i }));

    await screen.findByLabelText(/verification code/i);
    expect(screen.queryByText(/written to the server log/i)).not.toBeInTheDocument();
  });

  it('keeps only digits in the code field', async () => {
    const user = userEvent.setup();
    renderLogin(
      responses([
        {
          match: '/auth/phone/request-code',
          body: {
            phone_masked: '+91******3210',
            expires_at: '2026-09-17T11:00:00Z',
            otp_length: 6,
            resend_after_seconds: 0,
            delivers_to_handset: true,
          },
        },
      ]),
    );

    await user.type(await screen.findByLabelText(/phone number/i), '9876543210');
    await user.click(screen.getByRole('button', { name: /send code/i }));

    const field = await screen.findByLabelText(/verification code/i);
    await user.type(field, '12a3b4');
    expect(field).toHaveValue('1234');
  });

  it('announces a rejected code and clears the field', async () => {
    const user = userEvent.setup();
    mockFetch([
      { match: '/meta', body: buildMeta() },
      { match: '/auth/capabilities', body: capabilities() },
      { match: '/auth/session', body: { authenticated: false, user: null } },
      {
        match: '/auth/phone/request-code',
        body: {
          phone_masked: '+91******3210',
          expires_at: '2026-09-17T11:00:00Z',
          otp_length: 6,
          resend_after_seconds: 0,
          delivers_to_handset: true,
        },
      },
      {
        match: '/auth/phone/verify',
        status: 401,
        body: {
          error: {
            code: 'auth_invalid_credential',
            message: 'That code is not correct.',
          },
        },
      },
    ]);
    renderWithProviders(
      <Harness>
        <LoginPage />
      </Harness>,
      { route: '/login' },
    );

    await user.type(await screen.findByLabelText(/phone number/i), '9876543210');
    await user.click(screen.getByRole('button', { name: /send code/i }));
    const field = await screen.findByLabelText(/verification code/i);
    await user.type(field, '000000');
    await user.click(screen.getByRole('button', { name: /verify/i }));

    // role=alert so a screen reader hears what a sighted user sees turn red.
    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent(/not correct/i);
    // Cleared, so submitting again unchanged is not the path of least resistance.
    await waitFor(() => expect(field).toHaveValue(''));
  });

  it('signs in and leaves the login page on a correct code', async () => {
    const user = userEvent.setup();
    renderLogin(
      responses([
        {
          match: '/auth/phone/request-code',
          body: {
            phone_masked: '+91******3210',
            expires_at: '2026-09-17T11:00:00Z',
            otp_length: 6,
            resend_after_seconds: 0,
            delivers_to_handset: true,
          },
        },
        { match: '/auth/phone/verify', body: GRANT },
      ]),
    );

    await user.type(await screen.findByLabelText(/phone number/i), '9876543210');
    await user.click(screen.getByRole('button', { name: /send code/i }));
    await user.type(await screen.findByLabelText(/verification code/i), '123456');
    await user.click(screen.getByRole('button', { name: /verify/i }));

    await waitFor(() => expect(screen.getByTestId('location')).toHaveTextContent('/'));
  });

  it('allows going back to change the number', async () => {
    const user = userEvent.setup();
    renderLogin(
      responses([
        {
          match: '/auth/phone/request-code',
          body: {
            phone_masked: '+91******3210',
            expires_at: '2026-09-17T11:00:00Z',
            otp_length: 6,
            resend_after_seconds: 0,
            delivers_to_handset: true,
          },
        },
      ]),
    );

    await user.type(await screen.findByLabelText(/phone number/i), '9876543210');
    await user.click(screen.getByRole('button', { name: /send code/i }));
    await screen.findByLabelText(/verification code/i);

    await user.click(screen.getByRole('button', { name: /change number/i }));
    expect(await screen.findByLabelText(/phone number/i)).toBeInTheDocument();
  });

  it('disables resend until the cooldown has elapsed', async () => {
    const user = userEvent.setup();
    renderLogin(
      responses([
        {
          match: '/auth/phone/request-code',
          body: {
            phone_masked: '+91******3210',
            expires_at: '2026-09-17T11:00:00Z',
            otp_length: 6,
            resend_after_seconds: 30,
            delivers_to_handset: true,
          },
        },
      ]),
    );

    await user.type(await screen.findByLabelText(/phone number/i), '9876543210');
    await user.click(screen.getByRole('button', { name: /send code/i }));
    await screen.findByLabelText(/verification code/i);

    // Mirrors the server's own cooldown, so the UI does not invite a request that
    // is guaranteed to be refused.
    expect(screen.getByRole('button', { name: /resend in/i })).toBeDisabled();
  });

  it('uses a single one-time-code field, not a box per digit', async () => {
    const user = userEvent.setup();
    renderLogin(
      responses([
        {
          match: '/auth/phone/request-code',
          body: {
            phone_masked: '+91******3210',
            expires_at: '2026-09-17T11:00:00Z',
            otp_length: 6,
            resend_after_seconds: 0,
            delivers_to_handset: true,
          },
        },
      ]),
    );

    await user.type(await screen.findByLabelText(/phone number/i), '9876543210');
    await user.click(screen.getByRole('button', { name: /send code/i }));

    const field = await screen.findByLabelText(/verification code/i);
    // Six separate boxes break paste, screen readers and platform SMS autofill.
    expect(field).toHaveAttribute('autocomplete', 'one-time-code');
    expect(field).toHaveAttribute('inputmode', 'numeric');
  });
});

describe('AccountButton', () => {
  beforeEach(() => {
    setAuthToken(null);
    window.localStorage.clear();
  });

  function renderButton(list: MockResponse[]) {
    mockFetch(list);
    return renderWithProviders(
      <Harness>
        <AccountButton />
      </Harness>,
      { route: '/' },
    );
  }

  it('renders nothing when the server has no sign-in', async () => {
    renderButton(responses([], capabilities({ enabled: false, methods: [] })));

    await screen.findByText('home body');
    // Not a disabled control: this deployment has no accounts, so an account
    // button would advertise a feature that does not exist.
    expect(screen.queryByRole('link', { name: /sign in/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /account/i })).not.toBeInTheDocument();
  });

  it('offers sign-in to an anonymous visitor when the feature is on', async () => {
    renderButton(responses());
    expect(await screen.findByRole('link', { name: /sign in/i })).toBeInTheDocument();
  });

  it('shows the account menu and signs out', async () => {
    const user = userEvent.setup();
    setAuthToken('existing-token');
    renderButton([
      { match: '/meta', body: buildMeta() },
      { match: '/auth/capabilities', body: capabilities() },
      {
        match: '/auth/session',
        body: { authenticated: true, user: { ...GRANT.user, display_name: 'A Person' } },
      },
      { match: '/auth/logout', status: 204, body: null },
    ]);

    const trigger = await screen.findByRole('button', { name: /account menu/i });
    await user.click(trigger);

    const menu = screen.getByRole('menu');
    expect(within(menu).getByText('A Person')).toBeInTheDocument();
    // Which methods, never the phone number or Google subject behind them.
    expect(within(menu).getByText(/phone/i)).toBeInTheDocument();

    await user.click(within(menu).getByRole('menuitem', { name: /sign out/i }));
    expect(await screen.findByRole('link', { name: /sign in/i })).toBeInTheDocument();
  });

  it('closes the menu on Escape and restores focus', async () => {
    const user = userEvent.setup();
    setAuthToken('existing-token');
    renderButton([
      { match: '/meta', body: buildMeta() },
      { match: '/auth/capabilities', body: capabilities() },
      { match: '/auth/session', body: { authenticated: true, user: GRANT.user } },
    ]);

    const trigger = await screen.findByRole('button', { name: /account menu/i });
    await user.click(trigger);
    expect(screen.getByRole('menu')).toBeInTheDocument();

    await user.keyboard('{Escape}');
    await waitFor(() => expect(screen.queryByRole('menu')).not.toBeInTheDocument());
    expect(trigger).toHaveFocus();
  });
});

describe('request authorisation', () => {
  beforeEach(() => {
    setAuthToken(null);
  });

  it('attaches the session token to every request, and stops once signed out', async () => {
    const fetchMock = mockFetch([{ match: '/meta', body: buildMeta() }]);
    const { api } = await import('@/lib/api');

    await api.meta();
    const anonymous = (fetchMock.mock.calls[0]?.[1] ?? {}) as RequestInit;
    expect((anonymous.headers as Record<string, string>).Authorization).toBeUndefined();

    setAuthToken('token-xyz');
    await api.meta();
    const signedIn = (fetchMock.mock.calls[1]?.[1] ?? {}) as RequestInit;
    // Attached centrally, so a newly added endpoint cannot forget it.
    expect((signedIn.headers as Record<string, string>).Authorization).toBe('Bearer token-xyz');

    setAuthToken(null);
    await api.meta();
    const afterSignOut = (fetchMock.mock.calls[2]?.[1] ?? {}) as RequestInit;
    // Read per request rather than captured once, so signing out takes effect on
    // the very next call.
    expect((afterSignOut.headers as Record<string, string>).Authorization).toBeUndefined();
  });
});
