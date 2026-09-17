# Authentication

Optional sign-in by phone one-time code or Google account, and the reasoning behind
how narrowly it is scoped.

## 1. Read this first

**It is off by default.** `AUTH_ENABLED=false`. With it off the identity tables stay
empty, every endpoint behaves exactly as it did before sign-in existed, and
`GET /api/auth/capabilities` reports the feature as disabled so the interface shows no
account control at all.

**This reverses an earlier decision, deliberately.** The project previously had no
`users` table, and that absence was documented as a design choice in `SECURITY.md` and
`DATABASE.md`: no accounts meant no personal data to protect. Sign-in was required, so
identity now exists. What follows is how the property that decision was protecting was
kept anyway.

**Assessments are not linked to accounts.** `assessments` has no `user_id` column.
Signing in decides who may use the application; it does not attach a person to their
symptom description. Two tests enforce this — one scans the table's columns, one scans
the auth package's imports — because it is the kind of property that erodes one
convenient join at a time.

**There are no passwords.** Nothing to store, leak, reuse or reset. Both methods
delegate the proof of identity elsewhere: to control of a phone number, or to Google.

---

## 2. What is stored

Four tables, all inert while the feature is off.

| Table | Holds | Notes |
|---|---|---|
| `users` | id, optional display name, active flag, last seen | No address, no date of birth, no medical record number. The display name is only ever populated from what a provider supplied; it is never prompted for |
| `user_identities` | `(provider, subject)` unique, optional email | `subject` is an E.164 phone number or Google's opaque `sub` claim. One person can hold both without a duplicate account |
| `auth_sessions` | `sha256(token)`, issue method, expiry, revocation | The token itself is never stored |
| `otp_challenges` | PBKDF2 hash of the code, salt, iterations, attempts, expiry | Consumed on success, burned after the attempt limit |

An email is recorded **only** when the provider reported it verified. An unverified
address is not an identity claim, and treating it as one would let anyone register
somebody else's email.

What is **not** stored anywhere: a password, a password hash, a plaintext one-time
code, a session token, a Twilio credential, or any link between an account and a
clinical row.

---

## 3. The two methods

### Phone, by one-time code

```
POST /api/auth/phone/request-code   { "phone": "9876543210" }
POST /api/auth/phone/verify         { "phone": "9876543210", "code": "324398" }
   -> { token, expires_at, issued_via, user }
```

Numbers are normalised to E.164 before anything else, so `+91 98765 43210`,
`+919876543210` and `09876543210` cannot hold three concurrent challenges. A local
number needs `AUTH_DEFAULT_COUNTRY_CODE`; without it the request is refused with an
explanation rather than a country being assumed on the user's behalf.

The response never contains the code, and it is identical whether or not the number
already has an account — a different answer for a known number would make this
endpoint a way to test whether a given person uses the service.

**Why the code is hashed slowly.** A six-digit code has a million possible values. An
unsalted SHA-256 of one is reversible in well under a second, so hashing it with a fast
digest would be security theatre. PBKDF2-HMAC-SHA256 at 210,000 iterations over a
per-row salt makes an exhaustive search cost hours per row while a single legitimate
verification stays imperceptible. The iteration count is stored per row so it can be
raised later without invalidating live challenges.

**Limits, and what each is for.** Wrong guesses are counted and the challenge is burned
at `AUTH_OTP_MAX_ATTEMPTS`, because a six-digit secret with unlimited attempts is not a
secret. `AUTH_OTP_MAX_PER_HOUR` caps codes per number, which protects the operator's
SMS spend and stops the endpoint being used to repeatedly message someone else's phone.
`AUTH_OTP_RESEND_SECONDS` stops a held-down button sending a burst. Requesting a new
code retires the previous one, so exactly one code is live at a time. An undeliverable
code deletes its challenge, so a user is not charged an attempt for a code that never
arrived.

### Google

```
POST /api/auth/google   { "credential": "<ID token from Google Identity Services>" }
```

The token is verified against Google's `tokeninfo` endpoint, and then every claim that
matters is checked locally: the audience must equal our client id, the issuer must be
Google, and expiry is re-checked. Missing the audience check is the classic ID-token
bug — it accepts a token minted for any other Google client and replayed here.

Expiry is re-verified on our side even though `tokeninfo` already rejects expired
tokens, because relying on a remote service to enforce it means a change in its
behaviour becomes a silent authentication bypass.

The token's payload is never decoded and trusted client-side. Decoding a JWT is not
validating it; an unverified ID token is a string the caller chose.

---

## 4. Sessions

Rows, not self-contained tokens.

A JWT cannot be revoked before it expires without a server-side blocklist, and a
blocklist is this table anyway. Rows mean logout takes effect immediately. Only
`sha256(token)` is stored, so a database dump does not hand out sessions — and a single
fast digest is correct here, unlike for one-time codes, because the input is 256 bits of
randomness with no candidate space to search.

`GET /api/auth/session` returns `authenticated: false` with **200**, not 401, for a
missing or stale token. It runs on every page load and an anonymous visitor is a
completely normal condition; a 401 would be noise in the console and the logs.

`POST /api/auth/logout` is idempotent and always returns 204. A logout that can fail
leaves a user holding a token they believe is dead, which is the worse outcome.

---

## 5. Two tradeoffs stated plainly

### The token is readable by script

It travels as `Authorization: Bearer` and lives in `localStorage`. An `HttpOnly` cookie
would be safer against XSS because script could not read it.

It is not used because the frontend and API are separate origins in development, and a
cross-site cookie needs `SameSite=None; Secure`, which browsers refuse over plain HTTP
on localhost. The real choice was a script-readable token or a sign-in that only works
in production.

**Mitigation, done rather than noted:** sessions are revocable server-side, so a stolen
token can be killed immediately. **Hardening step:** on a single-origin deployment
(frontend and API behind one host), switch to an `HttpOnly; Secure; SameSite=Lax`
cookie and drop the localStorage path.

### Google verification costs a network hop

`tokeninfo` makes Google an availability dependency of logging in, and Google documents
local validation as the production-grade path.

It is used because local RS256 validation needs a JWT/JWKS implementation, and
hand-rolling signature verification is a considerably worse risk than a network hop.
**Hardening step:** fetch and cache Google's JWKS and validate the signature locally.

---

## 6. Configuration

```bash
AUTH_ENABLED=false               # the safe default
AUTH_SESSION_TTL_HOURS=336       # 14 days; revocable regardless

# Google -------------------------------------------------------------------
AUTH_GOOGLE_CLIENT_ID=           # OAuth 2.0 *Web application* client id

# Phone --------------------------------------------------------------------
AUTH_OTP_TRANSPORT=log           # log | twilio
AUTH_OTP_LENGTH=6
AUTH_OTP_TTL_SECONDS=300
AUTH_OTP_MAX_ATTEMPTS=5
AUTH_OTP_MAX_PER_HOUR=5
AUTH_OTP_RESEND_SECONDS=30
AUTH_DEFAULT_COUNTRY_CODE=       # e.g. +91; blank means require full E.164
AUTH_TWILIO_ACCOUNT_SID=
AUTH_TWILIO_AUTH_TOKEN=
AUTH_TWILIO_FROM_NUMBER=
```

### Enabling Google

1. Google Cloud Console → APIs & Services → Credentials → Create OAuth client ID →
   **Web application**.
2. Add your frontend origin to *Authorised JavaScript origins*, e.g.
   `http://localhost:5180`.
3. Set `AUTH_GOOGLE_CLIENT_ID` and restart.

The client id is **public by design** — it is embedded in the page that starts the
flow. The client *secret* is a different value and this flow never needs one, so there
is no Google secret to keep out of the frontend.

### Enabling real SMS

Set `AUTH_OTP_TRANSPORT=twilio` with the three Twilio settings. `AUTH_TWILIO_FROM_NUMBER`
accepts a Twilio phone number in E.164 or a Messaging Service SID. No SDK is installed;
the REST API is called with `httpx`, which is already a runtime dependency.

### The `log` transport

The default writes the code to the server log instead of sending an SMS. The code is
genuinely random, genuinely hashed and genuinely verified — only the delivery is local.
That is what makes the phone flow something a reviewer can actually try rather than take
on trust.

It **refuses to start when `APP_ENV=production`**, because a code sitting in a log file
has not been delivered to anybody, and a login screen that appears to work but cannot is
worse than one that says it is unconfigured. The capability endpoint reports
`delivers_to_handset: false`, and the interface says the code went to the log rather than
telling someone to check a phone that will never ring.

Phone numbers are masked in logs (`+91******3210`). The code is not, because that is the
entire purpose of this transport.

---

## 7. Capability reporting

```
GET /api/auth/capabilities
```

Resolved by actually attempting to construct each provider, so a missing credential is
discovered here rather than by a user pressing a button. An unavailable method arrives as
`available: false` with a sentence naming the setting to fix, and the login screen renders
that sentence verbatim. Inventing a friendlier message would hide the one piece of
information an operator needs.

Always 200, even when the whole feature is off: "disabled" is an answer the interface
needs, not an error.

---

## 8. Error codes

Distinct codes, because the correct response differs for each.

| Code | Status | Meaning |
|---|---|---|
| `auth_disabled` | 503 | Sign-in is off. Hide the route |
| `auth_not_configured` | 503 | An operator problem the user cannot fix by retrying |
| `auth_unavailable` | 503 | SMS or Google unreachable. Retry is reasonable |
| `auth_rate_limited` | 429 | Wait. The message states how long |
| `auth_invalid_credential` | 401 | Wrong code, or a rejected Google token |
| `auth_session_invalid` | 401 | Unknown, expired or revoked session |

`auth_invalid_credential` deliberately does not distinguish a wrong code from an expired
challenge: telling them apart tells an attacker which numbers have live challenges.

---

## 9. What this does not do

- **No roles or permissions.** Every signed-in user can do exactly what an anonymous
  visitor can. There is no admin surface, so there is nothing to gate.
- **No account deletion endpoint.** A researcher can delete rows directly; a
  self-service path is not built.
- **No email sign-in, no password reset, no MFA beyond the phone code itself.**
- **It does not protect the rest of the API.** Every other endpoint remains open. This
  adds identity, not authorisation, and the deployment posture in `SECURITY.md` still
  applies: the stack is not built to face a public network.
- **It does not make history per-user.** Because assessments carry no account, the
  history page shows the assessments on that server, exactly as before.

---

## 10. Where to read next

- `SECURITY.md` — the wider privacy and deployment posture
- `DATABASE.md` — the schema, including these four tables
- `API.md` — request and response shapes
- `DATA_FLOW.md` — what a request touches, and what is never persisted
