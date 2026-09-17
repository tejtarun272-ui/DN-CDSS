/**
 * Test helpers: render with providers, and a small route-based fetch mock.
 *
 * The mock matches on URL substring so tests declare intent ("/api/meta returns
 * this") without restating the full base URL, which lives in configuration.
 */

import type { ReactElement, ReactNode } from 'react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { render, type RenderResult } from '@testing-library/react';
import { vi } from 'vitest';

import { MetaProvider } from '@/components/MetaProvider';
import { AuthProvider } from '@/lib/auth';
import { I18nProvider } from '@/lib/i18n';
import { ThemeProvider } from '@/lib/theme';
import { ViewModeProvider } from '@/lib/viewMode';

import type { Assessment, Meta } from '@/lib/types';

export interface MockResponse {
  /** Substring matched against the request URL. */
  match: string;
  status?: number;
  body: unknown;
}

/** Installs a `fetch` stub that resolves the first matching route. */
export function mockFetch(responses: MockResponse[]): ReturnType<typeof vi.fn> {
  const handler = vi.fn(async (input: RequestInfo | URL) => {
    const url = typeof input === 'string' ? input : input.toString();
    const route = responses.find((candidate) => url.includes(candidate.match));
    if (!route) {
      return new Response(JSON.stringify({ error: { code: 'not_found', message: 'No mock' } }), {
        status: 404,
        headers: { 'Content-Type': 'application/json' },
      });
    }
    return new Response(JSON.stringify(route.body), {
      status: route.status ?? 200,
      headers: { 'Content-Type': 'application/json' },
    });
  });
  vi.stubGlobal('fetch', handler);
  return handler;
}

/**
 * Mirrors the real provider stack.
 *
 * `MetaProvider` matters: components read the application name, disclaimer and
 * input limits from it, and without it they silently fall back to configured
 * defaults - which would make a test asserting on a configured limit pass or fail
 * for the wrong reason.
 *
 * `I18nProvider` matters for a harder reason: `useI18n` throws when it is absent,
 * so omitting it does not degrade a test, it breaks it. Any component rendering
 * translated chrome needs it.
 *
 * `ViewModeProvider` is here for the same reason - `useViewMode` throws without it.
 * It defaults to patient mode, which means a test that wants researcher-only
 * sections has to opt in, mirroring what a real reader has to do.
 *
 * `ThemeProvider` likewise: `useTheme` throws without it, so anything rendering the
 * application chrome needs it. The nesting order here mirrors `src/main.tsx` and
 * `src/App.tsx`; if either changes, change this one too, or tests will pass against
 * a provider stack the application does not actually have.
 *
 * `AuthProvider` sits outermost, inside the query client, because that is where
 * `App.tsx` puts it. It probes `/auth/capabilities` on mount, so a test whose fetch
 * mock does not answer that route gets `enabled: false` - which is the real
 * behaviour of a server with sign-in switched off, and means existing tests need no
 * change.
 */
function TestProviders({ children, route }: { children: ReactNode; route: string }) {
  const client = new QueryClient({
    defaultOptions: {
      queries: { retry: false, staleTime: Infinity, gcTime: 0 },
      mutations: { retry: false },
    },
  });
  return (
    <QueryClientProvider client={client}>
      <AuthProvider>
        <MetaProvider>
          <ThemeProvider>
            <ViewModeProvider>
              <I18nProvider>
                <MemoryRouter initialEntries={[route]}>{children}</MemoryRouter>
              </I18nProvider>
            </ViewModeProvider>
          </ThemeProvider>
        </MetaProvider>
      </AuthProvider>
    </QueryClientProvider>
  );
}

export function renderWithProviders(
  ui: ReactElement,
  options: { route?: string; responses?: MockResponse[] } = {},
): RenderResult {
  if (options.responses) mockFetch(options.responses);
  return render(<TestProviders route={options.route ?? '/'}>{ui}</TestProviders>);
}

/** Minimal valid `/api/meta` payload. */
export function buildMeta(overrides: Partial<Meta> = {}): Meta {
  return {
    app_name: 'Test DN CDSS',
    app_short_name: 'Test DN',
    app_version: '0.0.1-test',
    app_env: 'test',
    api_prefix: '/api',
    disclaimer_en: 'Research prototype. Does not provide a diagnosis.',
    disclaimer_hi: 'यह शोध प्रोटोटाइप है। यह निदान नहीं देता।',
    input_min_chars: 3,
    input_max_chars: 2000,
    supported_languages: [{ code: 'hindi', label: 'Hindi (Devanagari)', example: 'मेरे पैरों में जलन है' }],
    example_inputs: [
      { label: 'Hindi example', language: 'hindi', text: 'मेरे पैरों में जलन और सुन्नपन है' },
    ],
    entity_types: ['SYMPTOM', 'BODY_LOCATION'],
    knowledge_categories: ['symptom', 'red_flag'],
    ...overrides,
  };
}

/**
 * Minimal valid assessment payload.
 *
 * Note this lives strictly in test code: production paths never construct an
 * assessment client-side.
 */
export function buildAssessment(overrides: Partial<Assessment> = {}): Assessment {
  const inputText = 'मेरे पैरों में जलन है';
  return {
    id: '11111111-2222-3333-4444-555555555555',
    created_at: '2026-09-15T10:00:00Z',
    status: 'completed',
    input_text: inputText,
    normalized_text: inputText,
    input_char_count: inputText.length,
    input_word_count: 5,
    language: {
      language: 'hindi',
      display_name: 'Hindi',
      primary_language: 'hindi',
      confidence: 1,
      is_uncertain: false,
      is_mixed: false,
      components: [{ language: 'hindi', display_name: 'Hindi', share: 1 }],
      requested_language: null,
      reason: '100% of letters are Devanagari.',
      script_profile: { devanagari_characters: 17, latin_characters: 0 },
      hinglish_marker_count: 0,
      hinglish_marker_ratio: 0,
      method: 'script-ratio and function-word lexicon classifier',
    },
    entities: [
      {
        entity_type: 'BODY_LOCATION',
        mention_text: 'पैरों',
        char_start: 5,
        char_end: 10,
        confidence: 1,
        extraction_method: 'embedding_similarity',
        concept_key: 'body_location.foot',
        concept_label_en: 'Foot / feet',
        concept_label_hi: 'पैर',
        semantic_group: 'lower_limb_distal',
        normalized_value: null,
        score_components: null,
        is_negated: false,
        negation_cue: null,
        is_uncertain: false,
      },
      {
        entity_type: 'SYMPTOM',
        mention_text: 'जलन',
        char_start: 15,
        char_end: 18,
        confidence: 1,
        extraction_method: 'embedding_similarity',
        concept_key: 'symptom.burning',
        concept_label_en: 'Burning sensation',
        concept_label_hi: 'जलन',
        semantic_group: 'sensory_positive',
        normalized_value: null,
        score_components: null,
        is_negated: false,
        negation_cue: null,
        is_uncertain: false,
      },
    ],
    symptoms: [
      {
        concept_key: 'symptom.burning',
        label_en: 'Burning sensation',
        label_hi: 'जलन',
        semantic_group: 'sensory_positive',
        confidence: 1,
        mention_count: 1,
        mentions: ['जलन'],
        is_negated: false,
        body_locations: ['body_location.foot'],
        severity_concept_key: null,
        duration_days: null,
        temporal_pattern_keys: [],
      },
    ],
    risk_factors: [],
    durations: [],
    evidence: [
      {
        chunk_id: 1,
        document_id: 1,
        doc_key: 'symptom_burning_pain',
        title: 'Burning pain in the legs and feet as a screening indicator',
        category: 'symptom',
        content: 'The MNSI questionnaire asks about burning pain in the legs and/or feet.',
        summary: null,
        chunk_index: 0,
        source: {
          organization: 'University of Michigan, Michigan Medicine',
          title: 'MNSI scoring instructions',
          url: 'https://medresearch.umich.edu/example',
          type: 'instrument_documentation',
          citation: 'University of Michigan. MNSI scoring instructions.',
          publication_year: null,
        },
        rank: 1,
        similarity: 0.604,
        fused_score: 0.0164,
        query_key: 'symptom.burning',
        query_text: 'Burning sensation',
        contributing_queries: [],
      },
    ],
    decision: {
      ruleset_key: 'mnsi_derived_free_text',
      ruleset_version: '1.0.0',
      indicator_score: 1,
      max_assessable_score: 13,
      assessed_item_count: 1,
      unassessed_item_count: 12,
      evidence_strength: 'limited',
      evidence_strength_label: 'Limited evidence',
      evidence_strength_detail: 'A single screening indicator was supported by the text.',
      category_key: 'few_indicators',
      category_label: 'Few neuropathy symptom indicators identified',
      category_label_hi: null,
      recommendation_key: 'discuss_at_next_review',
      recommendation_label: 'Discuss these symptoms at the next diabetes review',
      recommendation_text: 'Raise these symptoms at the next diabetes review.',
      recommendation_text_hi: null,
      indicators: [
        {
          key: 'burning_pain_legs_feet',
          instrument_item: 2,
          label_en: 'Burning pain in the legs and/or feet',
          label_hi: null,
          points: 1,
          awarded_points: 1,
          polarity: 'positive',
          fired: true,
          status: 'supported',
          matched_concepts: [
            { concept_key: 'symptom.burning', label_en: 'Burning sensation', mentions: ['जलन'] },
          ],
          blocked_reason: null,
          rationale: 'MNSI questionnaire item 2.',
        },
      ],
      modifiers: [],
      red_flags: [],
      // The fixture text mentions no diabetes, so this mirrors what the real
      // engine returns for it: the instrument was applied, and the description did
      // not establish that it applies.
      context_notes: [
        {
          key: 'diabetes_context',
          label_en: 'Diabetes history stated',
          satisfied: false,
          note_en:
            'No diabetes history was stated in the text. What was identified is a symptom pattern compatible with neuropathic features - it is not evidence of diabetes-associated neuropathy, which this description does not establish.',
          matched_concepts: [],
        },
      ],
      limitations: ['This is a research prototype and does not diagnose diabetic neuropathy.'],
    },
    explanation: [
      {
        step_index: 0,
        stage: 'language_identification',
        title: 'Input classified as hindi',
        detail: '100% of letters are Devanagari.',
        evidence: { confidence: 1 },
      },
    ],
    telemetry: {
      backend: 'embedding_similarity',
      model_name: 'sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2',
      model_revision: null,
      candidate_span_count: 4,
      embedded_span_count: 4,
      word_token_count: 5,
      subword_tokens: ['▁मेरे', '▁पैर', 'ों'],
      inference_latency_ms: 12.5,
      retrieval_latency_ms: 8.2,
      retrieval_index_size: 36,
      vector_store_backend: 'numpy',
      stage_timings_ms: { extraction: 12.5, retrieval: 8.2 },
      total_ms: 30.1,
      backend_notes: [],
    },
    provenance: {
      corpus_version: '2026.09.1',
      terminology_version: '2026.09.1',
      ruleset_key: 'mnsi_derived_free_text',
      ruleset_version: '1.0.0',
      extraction_backend: 'embedding_similarity',
      config_fingerprint: 'abc123def456',
      app_version: '0.0.1-test',
      model_version_id: 1,
    },
    // Mirrors the shape the API returns so components that read the localised
    // view are exercised by the tests rather than silently skipped.
    localized_output: {
      language: 'hindi',
      locale: 'hi',
      language_display: 'Hindi',
      translation_status: 'project_authored',
      is_reviewed_translation: false,
      text_direction: 'ltr',
      headings: {
        symptoms_detected: 'विश्लेषण में निम्न लक्षण पाए गए',
        symptoms_denied: 'जिन लक्षणों से स्पष्ट रूप से इनकार किया गया',
        body_locations: 'शरीर के उल्लिखित हिस्से',
        duration: 'बताई गई अवधि',
        risk_factors: 'संबंधित जोखिम कारक',
        assessment: 'निर्णय-सहायता आकलन',
        disclaimer_heading: 'महत्वपूर्ण',
      },
      sections: {
        symptoms: [
          {
            concept_key: 'symptom.burning',
            label: { text: 'जलन', label_language: 'hindi', is_fallback: false },
            mention: 'जलन',
            confidence: 1,
            is_negated: false,
            is_uncertain: false,
            entity_type: 'SYMPTOM',
          },
        ],
      },
      summary: {
        language_display: 'Hindi',
        language_confidence: 1,
        duration: '3 महीने',
        symptom_count: 1,
        category_label: 'न्यूरोपैथी के कई लक्षण संकेतक मिले',
        score_summary: '13 में से 3 स्क्रीनिंग संकेतक पाए गए',
      },
      disclaimer: 'यह शोध प्रोटोटाइप है। यह निश्चित निदान नहीं देता।',
      disclaimer_en: 'Research prototype. Does not provide a diagnosis.',
      notes: [],
      // The fixture describes a clear submission, so no question is asked.
      clarification: null,
    },
    // Provenance defaults matching a typed submission.
    input_method: 'text',
    speech_language: null,
    // Absent by default: most tests do not exercise the cohort integration, and
    // a null here is the real shape when the dataset is not prepared.
    cohort_context: null,
    disclaimer: {
      en: 'Research prototype. Does not provide a diagnosis.',
      hi: 'यह शोध प्रोटोटाइप है।',
    },
    ...overrides,
  };
}
