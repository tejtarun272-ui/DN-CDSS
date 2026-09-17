/**
 * API client.
 *
 * Responsibilities kept in one place so no component talks to `fetch` directly:
 *
 * - resolve URLs through `apiUrl()` (no hardcoded hosts anywhere);
 * - enforce a timeout via `AbortSignal`, because a cold transformer load can take
 *   tens of seconds and a hung request must surface as an error, not a spinner
 *   that never resolves;
 * - translate the backend's error envelope into a typed `ApiError` carrying the
 *   stable `code`, so the UI can branch on `model_unavailable` vs
 *   `knowledge_base_unavailable` and show a useful message rather than "failed".
 */

import { getAuthToken } from './authToken';
import { apiUrl, config } from './config';
import type {
  AuthCapabilities,
  CurrentSession,
  PhoneCodeChallenge,
  SessionGrant,
  CareCapabilities,
  CareSearchResponse,
  CareSpecialty,
  ConceptGraph,
  CohortModelResponse,
  CohortResponse,
  LanguageSupportResponse,
  ApiErrorBody,
  Assessment,
  AssessmentSummary,
  EvaluationIndex,
  Health,
  KnowledgeDocumentDetail,
  KnowledgeDocumentSummary,
  KnowledgeStatus,
  Meta,
  ModelInfo,
  Page,
  RulesetDetail,
  Statistics,
  TerminologyConcept,
} from './types';

/** Error thrown for any non-2xx response or transport failure. */
export class ApiError extends Error {
  readonly code: string;
  readonly status: number;
  readonly technicalMessage?: string;
  readonly detail?: Record<string, unknown>;

  constructor(
    message: string,
    options: {
      code?: string;
      status?: number;
      technicalMessage?: string;
      detail?: Record<string, unknown>;
    } = {},
  ) {
    super(message);
    this.name = 'ApiError';
    this.code = options.code ?? 'network_error';
    this.status = options.status ?? 0;
    this.technicalMessage = options.technicalMessage;
    this.detail = options.detail;
  }

  /** True when the failure is a dependency being down rather than bad input. */
  get isDependencyFailure(): boolean {
    return [
      'model_unavailable',
      'knowledge_base_unavailable',
      'decision_rules_unavailable',
      'database_unavailable',
    ].includes(this.code);
  }
}

function isErrorBody(value: unknown): value is ApiErrorBody {
  return (
    typeof value === 'object' &&
    value !== null &&
    'error' in value &&
    typeof (value as { error: unknown }).error === 'object'
  );
}

interface RequestOptions {
  method?: 'GET' | 'POST' | 'DELETE';
  body?: unknown;
  /** Overrides the default timeout; assessment uses a longer one. */
  timeoutMs?: number;
  signal?: AbortSignal;
}

async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const { method = 'GET', body, timeoutMs = config.requestTimeoutMs, signal } = options;

  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(new Error('timeout')), timeoutMs);
  // Allow a caller (React Query cancellation, component unmount) to abort too.
  if (signal) {
    if (signal.aborted) controller.abort();
    else signal.addEventListener('abort', () => controller.abort(), { once: true });
  }

  // Attached here rather than at each call site, so a new endpoint cannot forget
  // it. Read per request, not captured once: signing out mid-session must take
  // effect on the very next call.
  const token = getAuthToken();

  let response: Response;
  try {
    response = await fetch(apiUrl(path), {
      method,
      headers: {
        Accept: 'application/json',
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
        ...(body !== undefined ? { 'Content-Type': 'application/json' } : {}),
      },
      body: body !== undefined ? JSON.stringify(body) : undefined,
      signal: controller.signal,
    });
  } catch (cause) {
    clearTimeout(timeout);
    const aborted = cause instanceof Error && cause.name === 'AbortError';
    throw new ApiError(
      aborted
        ? 'The request took too long and was cancelled. The model may still be loading; please try again.'
        : 'Could not reach the analysis server. Check that the backend is running.',
      {
        code: aborted ? 'timeout' : 'network_error',
        technicalMessage: cause instanceof Error ? cause.message : String(cause),
      },
    );
  } finally {
    clearTimeout(timeout);
  }

  if (response.status === 204) {
    return undefined as T;
  }

  let payload: unknown = null;
  const text = await response.text();
  if (text.length > 0) {
    try {
      payload = JSON.parse(text);
    } catch {
      payload = null;
    }
  }

  if (!response.ok) {
    if (isErrorBody(payload)) {
      throw new ApiError(payload.error.message, {
        code: payload.error.code,
        status: response.status,
        technicalMessage: payload.error.technical_message,
        detail: payload.error.detail,
      });
    }
    throw new ApiError(`Request failed with status ${response.status}.`, {
      code: 'http_error',
      status: response.status,
    });
  }

  return payload as T;
}

function query(params: Record<string, string | number | boolean | undefined | null>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null && value !== '') {
      search.set(key, String(value));
    }
  }
  const rendered = search.toString();
  return rendered ? `?${rendered}` : '';
}

export const api = {
  meta: () => request<Meta>('/meta'),
  languages: () => request<LanguageSupportResponse>('/languages'),
  cohort: () => request<CohortResponse>('/research/cohort'),
  cohortModel: () => request<CohortModelResponse>('/research/cohort/model'),
  health: () => request<Health>('/health'),

  /**
   * Submit text for analysis.
   *
   * `language` overrides the OUTPUT language only. Detection still runs and is
   * still reported, and the extracted concepts, evidence and decision are
   * identical either way. Pass `null` for automatic detection.
   *
   * `inputMethod` and `speechLanguage` are provenance: they record how the text
   * reached the system so typed and spoken input can be compared. Neither
   * affects the analysis - a transcript travels exactly the same pipeline as
   * typed text.
   */
  createAssessment: (
    text: string,
    options: {
      language?: string | null;
      inputMethod?: 'text' | 'voice';
      speechLanguage?: string | null;
      signal?: AbortSignal;
    } = {},
  ) =>
    request<Assessment>('/assessment', {
      method: 'POST',
      body: {
        text,
        ...(options.language ? { language: options.language } : {}),
        ...(options.inputMethod ? { input_method: options.inputMethod } : {}),
        ...(options.speechLanguage ? { speech_language: options.speechLanguage } : {}),
      },
      // Generous: the first request of a cold process pays for model loading.
      timeoutMs: config.requestTimeoutMs,
      signal: options.signal,
    }),

  getAssessment: (id: string) => request<Assessment>(`/assessment/${encodeURIComponent(id)}`),

  listAssessments: (params: {
    limit?: number;
    offset?: number;
    language?: string;
    evidence_strength?: string;
  }) => request<Page<AssessmentSummary>>(`/assessment${query(params)}`),

  deleteAssessment: (id: string) =>
    request<void>(`/assessment/${encodeURIComponent(id)}`, { method: 'DELETE' }),

  listKnowledge: (params: {
    limit?: number;
    offset?: number;
    category?: string;
    search?: string;
    concept_key?: string;
  }) => request<Page<KnowledgeDocumentSummary>>(`/knowledge${query(params)}`),

  getKnowledgeDocument: (identifier: string) =>
    request<KnowledgeDocumentDetail>(`/knowledge/${encodeURIComponent(identifier)}`),

  knowledgeStatus: () => request<KnowledgeStatus>('/knowledge/status'),

  listConcepts: (params: { entity_type?: string; include_reference_only?: boolean }) =>
    request<TerminologyConcept[]>(`/knowledge/concepts${query(params)}`),

  ruleset: () => request<RulesetDetail>('/knowledge/ruleset'),
  /**
   * The clinical vocabulary as a graph.
   *
   * Every edge carries the resource it came from, so the visualisation can show
   * why two concepts are connected instead of asserting it.
   */
  conceptGraph: (params: { entity_type?: string } = {}) =>
    request<ConceptGraph>(`/knowledge/graph${query(params)}`),

  modelInfo: () => request<ModelInfo>('/model/info'),
  statistics: () => request<Statistics>('/statistics'),
  evaluation: () => request<EvaluationIndex>('/evaluation'),

  /**
   * Whether nearby-care search is available on this server, and how.
   *
   * Queried before the feature is offered, so a server with the provider disabled
   * or missing a credential never shows a search box that is guaranteed to fail.
   */
  careCapabilities: () => request<CareCapabilities>('/care/capabilities'),

  /**
   * Search for diabetes care around a coordinate.
   *
   * POST rather than GET on purpose: a query string lands in access logs, browser
   * history and referrer headers, and these coordinates are a person's location.
   * The backend proxies the provider so the API key stays server-side, and it does
   * not store what is sent here.
   *
   * An empty `facilities` array is a SUCCESS meaning "nothing matched within the
   * radius" - only a genuine fault throws.
   */
  /**
   * Which sign-in methods this server can actually complete.
   *
   * Called before the login screen renders anything. A method whose configuration
   * is missing arrives as `available: false` with a reason, so the UI can say why
   * instead of offering a button that fails on click.
   */
  authCapabilities: () => request<AuthCapabilities>('/auth/capabilities'),

  /** Send a one-time code. Never returns the code. */
  requestPhoneCode: (phone: string) =>
    request<PhoneCodeChallenge>('/auth/phone/request-code', {
      method: 'POST',
      body: { phone },
    }),

  verifyPhoneCode: (phone: string, code: string) =>
    request<SessionGrant>('/auth/phone/verify', { method: 'POST', body: { phone, code } }),

  /** Exchange a Google ID token for a session. The token is verified server-side. */
  googleSignIn: (credential: string) =>
    request<SessionGrant>('/auth/google', { method: 'POST', body: { credential } }),

  /**
   * Who the caller currently is.
   *
   * Returns `authenticated: false` with 200 rather than 401 for a missing or stale
   * token, because this runs on every load and an anonymous visitor is normal.
   */
  currentSession: () => request<CurrentSession>('/auth/session'),

  /** Revoke the current session. Always succeeds, so sign-out cannot get stuck. */
  logout: () => request<void>('/auth/logout', { method: 'POST' }),

  careNearby: (params: {
    latitude: number;
    longitude: number;
    radiusM?: number;
    specialty?: CareSpecialty;
    signal?: AbortSignal;
  }) =>
    request<CareSearchResponse>('/care/nearby', {
      method: 'POST',
      body: {
        latitude: params.latitude,
        longitude: params.longitude,
        ...(params.radiusM ? { radius_m: params.radiusM } : {}),
        ...(params.specialty ? { specialty: params.specialty } : {}),
      },
      signal: params.signal,
    }),
};

/** Query keys, centralised so cache invalidation stays consistent. */
export const queryKeys = {
  meta: ['meta'] as const,
  health: ['health'] as const,
  languages: () => ['languages'] as const,
  cohort: () => ['cohort'] as const,
  cohortModel: () => ['cohort', 'model'] as const,
  assessment: (id: string) => ['assessment', id] as const,
  assessments: (params: Record<string, unknown>) => ['assessments', params] as const,
  knowledge: (params: Record<string, unknown>) => ['knowledge', params] as const,
  knowledgeDocument: (id: string) => ['knowledge', 'document', id] as const,
  knowledgeStatus: ['knowledge', 'status'] as const,
  concepts: (params: Record<string, unknown>) => ['concepts', params] as const,
  ruleset: ['ruleset'] as const,
  modelInfo: ['model-info'] as const,
  statistics: ['statistics'] as const,
  evaluation: ['evaluation'] as const,
  conceptGraph: (params: Record<string, unknown>) => ['knowledge', 'graph', params] as const,
  careCapabilities: ['care', 'capabilities'] as const,
  authCapabilities: ['auth', 'capabilities'] as const,
  authSession: ['auth', 'session'] as const,
  // Coordinates are rounded into the key by the caller, not stored here: a cache
  // key is still a record, and it should not pin a precise location.
  careNearby: (params: Record<string, unknown>) => ['care', 'nearby', params] as const,
};
