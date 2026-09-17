# Security and data handling

## 1. Sign-in exists, but nothing is authorised

**Optional sign-in was added, and it does not change this section's conclusion.**
Phone and Google sign-in can be switched on with `AUTH_ENABLED=true`
(`AUTHENTICATION.md`). It adds *identity* only.

**Every other endpoint remains unauthenticated.** Anyone who can reach the port can
submit an assessment, read all stored assessments, and delete them, signed in or not.
There are no roles, no permissions, and no ownership of records — a signed-in user can
do exactly what an anonymous visitor can.

An earlier version of this document said the system had no accounts at all and treated
that as a privacy feature. That is no longer true, so the claim has been replaced rather
than left standing. What survives is the property the old claim was protecting:
`assessments` has no `user_id` column, so signing in does not attach a person to their
symptom text, and enabling sign-in does not convert the clinical corpus into identified
health data. Two tests enforce that.

The deployment consequence is unchanged, and it is hard:

> **Do not expose this stack to a public network or the internet.** Bind to
> `127.0.0.1`, or keep it behind a firewall or VPN.

The default `API_HOST` in `.env.example` is `0.0.0.0` so that Docker port mapping works.
For a non-containerised local run, prefer:

```bash
uvicorn app.main:app --host 127.0.0.1 --port 8010
```

### What deployment beyond a single machine would require

| Missing | Needed |
|---|---|
| Authentication on the API | sign-in exists, but no endpoint requires it. Every route would need to demand a session |
| Authorisation | who may read or delete which assessments. Currently: anyone |
| Rate limiting | inference is expensive; an open endpoint is a DoS target |
| Audit logging | who accessed which clinical record, when |
| Transport security | TLS termination |
| CSP | a real Content-Security-Policy for the frontend |
| Data retention policy | how long assessments are kept, and disposal |

## 2. Personal data

**What is stored:** the symptom description, its normalised form, a SHA-256 of it,
detected language, timings, extracted concepts, retrieved evidence references, the
decision, and the explanation trace.

**What is never requested or stored:** name, contact details, date of birth, address,
medical record number, IP address, device identifier, or any account.

The symptom text is retained because it is the primary research datum and is required to
reproduce a result. Assessments are therefore **pseudonymous**: clinical free text with
timestamps and no linkage to a person.

Two caveats stated honestly:

- Free text is user-controlled. A user *could* type their name. There is no PII scrubber;
  the UI instructs users not to include personal details, which is mitigation by design,
  not a technical guarantee.
- Clinical free text is sensitive data in most jurisdictions even without identifiers. A
  real study would need an ethics/IRB determination on storage, retention and disposal.

**Deletion.** `DELETE /api/assessment/{id}` removes the assessment and, via
`ON DELETE CASCADE`, all of its analysis rows. Exposed in the UI on the History page.

## 3. Logging

Patient text is **not logged by default**.

`safe_text_meta` (in `backend/app/core/logging.py`) records only:

```json
{ "text_chars": 105, "text_words": 19, "text_sha": "a3f9c2e1b874" }
```

The hash is a non-reversible SHA-256 prefix, enough to answer "was this the same input as
an earlier request?" without persisting the text.

`LOG_INCLUDE_USER_TEXT=true` adds the raw text. **Keep it false** outside local
debugging.

The request middleware never logs the request body, for the same reason.

## 4. Secrets

**Never committed.** `.gitignore` excludes `.env`, `.env.*` (except `.env.example`),
`*.pem`, `*.key` and `secrets/`. `.env.example` contains only placeholders.

**Never echoed.** `Settings.redacted_database_url()` replaces the password with `***`,
and that is what `/api/health` and the startup log emit. `Settings.public_config()`,
used by `/api/model/info`, whitelists non-sensitive fields rather than blacklisting
sensitive ones — a whitelist cannot leak a field added later.

`test_no_credentials_leak_in_responses` asserts no configuration-echoing endpoint
contains the database password or a `postgresql://` URL.

## 5. Input validation

All input is validated twice: Pydantic schemas at the HTTP boundary
(`extra="forbid"`, so an unexpected field is an error rather than silently ignored), then
against configured limits inside the pipeline before any model work.

| Guard | Purpose |
|---|---|
| `INPUT_MIN_CHARS` / `INPUT_MAX_CHARS` | reject before spending inference on a 50 KB paste |
| `max_length=20000` on the schema | bound body parsing |
| UUID path parameters | typed, so a malformed id is 422 not a database error |
| `limit` bounded 1–200 | prevent unbounded result sets |
| `search` minimum length 2 | avoid pathological `ILIKE '%%'` scans |

Rejecting oversized input *before* the model runs is a deliberate DoS mitigation.

## 6. SQL injection

All database access goes through SQLAlchemy ORM constructs with bound parameters. The
only raw SQL in the application is `SELECT 1` in the health probe, which takes no input.
Search uses `Column.ilike(pattern)` with the pattern as a bound parameter — never string
interpolation.

## 7. Error disclosure

Normal users never see a stack trace. Unexpected exceptions are logged with a traceback
server-side and returned as a generic message. `technical_message` and `detail` are
included **only** when `APP_DEBUG=true` *and* the environment is not production.

Validation errors return field names and constraint types but **not the submitted
values**, because those may contain clinical text.

Interactive API docs (`/api/docs`) and the OpenAPI schema are disabled when
`APP_ENV=production`.

## 8. Frontend

| Control | Implementation |
|---|---|
| XSS | React escapes by default; no `dangerouslySetInnerHTML` anywhere |
| External links | `rel="noopener noreferrer"` on every source link, asserted by a test |
| Clickjacking | `X-Frame-Options: DENY` in `docker/nginx.conf` |
| MIME sniffing | `X-Content-Type-Options: nosniff` |
| Referrer leakage | `Referrer-Policy: strict-origin-when-cross-origin` |
| Version disclosure | `server_tokens off` |
| No CSP | deliberate and documented: the app loads a Google Fonts webfont and calls a configurable API origin, so a correct CSP is deployment-specific |

The frontend stores nothing in `localStorage` or cookies, so there is no client-side
session to steal.

## 9. CORS

Restricted to `CORS_ALLOW_ORIGINS`. `allow_credentials=False` (no cookies are used), and
methods are limited to `GET`, `POST`, `DELETE`, `OPTIONS`.

Never set this to `*` on a network-reachable deployment. A test asserts an unlisted
origin is not echoed back.

## 10. Container posture

- Two-stage builds: compilers and pip caches never reach the runtime image.
- Runs as **non-root** (`appuser`, uid 10001).
- Only `curl` and `libgomp1` added to the runtime layer.
- The database is not exposed outside the compose network except via the mapped port,
  which you can remove for a non-development deployment.
- `knowledge/` and `ml/reports/` are mounted **read-only**.
- Healthchecks use the liveness endpoint, which touches no dependency, so a database
  outage does not cause pointless container restarts.

## 11. Supply chain

Dependencies are **pinned exactly** in `backend/requirements.txt`, with the reason stated
in the file. Reproducibility and supply-chain integrity are the same concern: an
unpinned range can silently change model behaviour between runs.

Model weights are downloaded from Hugging Face. `*_REVISION` settings exist so a run can
pin an exact commit SHA rather than tracking a moving branch — recommended for anything
you intend to cite.

## 12. Third-party data flow

The system makes **no outbound requests with user data**. Patient text never leaves the
machine: inference is local, retrieval is local, the database is local. The only outbound
traffic is model weight download from Hugging Face at setup time, and the webfont request
from the browser.

This is a substantive privacy property and a direct consequence of not using a hosted
LLM API.

## 13. Known risks, unmitigated

Listed rather than hidden.

| Risk | Status |
|---|---|
| No authentication | by design; documented; blocks any non-local deployment |
| No rate limiting | an open endpoint can be used to exhaust CPU |
| Free text may contain PII the user typed | instructed against, not enforced |
| No encryption at rest | relies on host/volume encryption |
| No audit trail of reads | request ids are logged, but not per-record access |
| Model weights not integrity-verified beyond Hugging Face's own hashing | pin revisions to reduce exposure |
| No retention limit | assessments persist until deleted manually |

## 14. Reporting

This is an academic project with no security response process. If you find an issue,
raise it with the project author.
