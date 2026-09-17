/**
 * TypeScript mirrors of the backend Pydantic schemas.
 *
 * These are hand-written rather than generated so the file can carry the notes
 * that matter clinically. Field names match `backend/app/schemas/*` exactly; if
 * the API changes, `npm run typecheck` plus the API tests catch the drift.
 */

// ---------------------------------------------------------------------------
// Errors
// ---------------------------------------------------------------------------
export interface ApiErrorBody {
  error: {
    code: string;
    message: string;
    technical_message?: string;
    detail?: Record<string, unknown>;
  };
}

// ---------------------------------------------------------------------------
// Meta
// ---------------------------------------------------------------------------
export interface SupportedLanguage {
  code: string;
  label: string;
  example: string;
}

export interface ExampleInput {
  label: string;
  language: string;
  text: string;
}

export interface Meta {
  app_name: string;
  app_short_name: string;
  app_version: string;
  app_env: string;
  api_prefix: string;
  disclaimer_en: string;
  disclaimer_hi: string | null;
  input_min_chars: number;
  input_max_chars: number;
  supported_languages: SupportedLanguage[];
  example_inputs: ExampleInput[];
  entity_types: string[];
  knowledge_categories: string[];
}

// ---------------------------------------------------------------------------
// Health
// ---------------------------------------------------------------------------
export interface ComponentHealth {
  name: string;
  status: 'ok' | 'degraded' | 'unavailable';
  detail: string | null;
  metrics: Record<string, unknown> | null;
}

export interface Health {
  status: 'ok' | 'degraded';
  app_name: string;
  app_version: string;
  app_env: string;
  timestamp: string;
  uptime_seconds: number;
  components: ComponentHealth[];
}

// ---------------------------------------------------------------------------
// Assessment
// ---------------------------------------------------------------------------
export interface LanguageComponent {
  language: string;
  display_name: string;
  share: number;
}

export interface LanguageInfo {
  language: string;
  /** Human-readable, supplied by the API. Never render `language` directly. */
  display_name: string;
  /** Language whose bundle rendered the result; the dominant one when mixed. */
  primary_language: string;
  confidence: number;
  /** True when detection is not reliable, e.g. a single romanised word. */
  is_uncertain: boolean;
  is_mixed: boolean;
  components: LanguageComponent[];
  requested_language: string | null;
  reason: string;
  script_profile: Record<string, unknown>;
  hinglish_marker_count: number;
  hinglish_marker_ratio: number;
  method: string;
}

export interface LocalizedLabel {
  text: string;
  label_language: string;
  /** True when the English label is shown because no validated one exists. */
  is_fallback: boolean;
}

export interface LocalizedItem {
  concept_key: string;
  label: LocalizedLabel;
  mention: string | null;
  confidence: number;
  is_negated: boolean;
  is_uncertain: boolean;
  entity_type: string;
}

/**
 * The assessment rendered in the user's language, assembled server-side from
 * canonical concepts. The structured fields on AssessmentResponse remain
 * authoritative; this is presentation.
 */
export interface LocalizedOutput {
  language: string;
  locale: string;
  language_display: string;
  translation_status: string;
  is_reviewed_translation: boolean;
  text_direction: string;
  headings: Record<string, string>;
  sections: Record<string, LocalizedItem[]>;
  summary: {
    language_display?: string;
    language_confidence?: number;
    language_is_uncertain?: boolean;
    duration?: string | null;
    duration_days?: number | null;
    symptom_count?: number;
    denied_count?: number;
    no_symptoms_message?: string;
    category_label?: string;
    category_key?: string;
    category_label_language?: string;
    score_summary?: string;
    indicator_score?: number;
    max_assessable_score?: number;
    recommendation?: string;
    recommendation_language?: string;
  };
  disclaimer: string;
  disclaimer_en: string | null;
  notes: string[];
  /**
   * A question to put back to the patient when the input described a complaint
   * but no symptom could be resolved from it. Null when the input was clear, so
   * the UI asks nothing unnecessary.
   */
  clarification: Clarification | null;
}

/** One symptom offered as an answer to a clarifying question. */
export interface ClarificationOption {
  concept_key: string;
  label: LocalizedLabel;
}

export interface Clarification {
  question: string;
  /** Why the question is being asked. Currently always "no_symptom_resolved". */
  reason: string;
  options: ClarificationOption[];
}

/** One language's support status, from GET /api/languages. */
export interface LanguageSupport {
  language: string;
  code: string;
  display_name: string;
  endonym: string;
  selectable: boolean;
  speech_locale: string | null;
  interface: {
    has_bundle: boolean;
    translation_status: string | null;
    is_reviewed: boolean;
    translation_source: string | null;
  };
  terminology: {
    variant_count: number;
    concepts_covered: number;
    matchable_concepts_total: number;
    concept_coverage_ratio: number | null;
    by_verification: Record<string, number>;
    attributed_variant_count: number;
  };
  encoder_separation_margin: number | null;
  assessments: {
    detected_as: number;
    rendered_in: number;
  };
}

export interface LanguageSupportResponse {
  languages: LanguageSupport[];
  detection: {
    method: string;
    mixed_status_counts: Record<string, number>;
    uncertain_below: number;
  };
  encoder: {
    model: string;
    revision: string | null;
    note: string;
  };
  coverage_caveat: string;
}

/** One extracted mention. Offsets index into `AssessmentResponse.input_text`. */
export interface Entity {
  entity_type: string;
  mention_text: string;
  char_start: number;
  char_end: number;
  /** Fused grounding score. A similarity, not a calibrated probability. */
  confidence: number;
  extraction_method: string;
  concept_key: string | null;
  concept_label_en: string | null;
  concept_label_hi: string | null;
  semantic_group: string | null;
  normalized_value: Record<string, unknown> | null;
  score_components: Record<string, unknown> | null;
  is_negated: boolean;
  negation_cue: string | null;
  is_uncertain: boolean;
}

export interface Symptom {
  concept_key: string;
  label_en: string;
  label_hi: string | null;
  semantic_group: string | null;
  confidence: number;
  mention_count: number;
  mentions: string[];
  is_negated: boolean;
  body_locations: string[];
  severity_concept_key: string | null;
  duration_days: number | null;
  temporal_pattern_keys: string[];
}

export interface RiskFactor {
  concept_key: string;
  label_en: string;
  label_hi: string | null;
  entity_type: string;
  confidence: number;
  is_negated: boolean;
  evidence_mention: string | null;
}

export interface Duration {
  mention: string;
  value: number;
  unit: string;
  duration_days: number;
  approximate: boolean;
}

export interface EvidenceSource {
  organization: string;
  title: string;
  url: string;
  type: string;
  citation: string | null;
  publication_year: number | null;
}

export interface Evidence {
  chunk_id: number | null;
  document_id: number | null;
  doc_key: string;
  title: string;
  category: string;
  content: string;
  summary: string | null;
  chunk_index: number | null;
  source: EvidenceSource;
  rank: number;
  similarity: number;
  fused_score: number | null;
  query_key: string;
  query_text: string;
  contributing_queries: Array<Record<string, unknown>>;
}

export interface Indicator {
  key: string;
  instrument_item: number | null;
  label_en: string;
  label_hi: string | null;
  points: number;
  awarded_points: number;
  polarity: string;
  fired: boolean;
  /** supported | explicitly_denied | not_addressed | blocked */
  status: string;
  matched_concepts: Array<Record<string, unknown>>;
  blocked_reason: string | null;
  rationale: string | null;
}

export interface Modifier {
  key: string;
  label_en: string;
  label_hi: string | null;
  note_en: string;
  escalates_recommendation: boolean;
}

export interface RedFlag {
  key: string;
  label_en: string;
  label_hi: string | null;
  detail_en: string;
  source_url: string | null;
  matched_concepts: string[];
  matched_mentions: string[];
}

export interface Decision {
  ruleset_key: string;
  ruleset_version: string;
  /** Count of screening indicators the text positively supported. */
  indicator_score: number;
  /** Full instrument maximum - the honest denominator. */
  max_assessable_score: number;
  assessed_item_count: number;
  /** Items the text said nothing about. NOT negative answers. */
  unassessed_item_count: number;
  evidence_strength: string;
  evidence_strength_label: string;
  evidence_strength_detail: string;
  category_key: string;
  category_label: string;
  category_label_hi: string | null;
  recommendation_key: string;
  recommendation_label: string;
  recommendation_text: string;
  recommendation_text_hi: string | null;
  indicators: Indicator[];
  modifiers: Modifier[];
  red_flags: RedFlag[];
  context_notes: DecisionContextNote[];
  limitations: string[];
}

/**
 * Whether the description established an interpretive context.
 *
 * The important one is `diabetes_context`. The screening instrument this ruleset
 * derives from was developed for people with diabetes, so the same indicator count
 * means different things depending on whether a diabetes history was stated. When it
 * was not, `note_en` says that what was found is a symptom pattern compatible with
 * neuropathic features rather than evidence of diabetes-associated neuropathy.
 *
 * `satisfied: false` means "the text did not say", never "the person does not have".
 */
export interface DecisionContextNote {
  key: string;
  label_en: string | null;
  satisfied: boolean;
  /** Wording from the versioned ruleset. Rendered verbatim. */
  note_en: string;
  /** Concept keys that established the context, empty when unsatisfied. */
  matched_concepts: string[];
}

export interface ExplanationStep {
  step_index: number;
  stage: string;
  title: string;
  detail: string;
  evidence: Record<string, unknown> | null;
}

export interface Telemetry {
  backend: string;
  model_name: string;
  model_revision: string | null;
  candidate_span_count: number;
  embedded_span_count: number;
  word_token_count: number;
  subword_tokens: string[];
  inference_latency_ms: number;
  retrieval_latency_ms: number;
  retrieval_index_size: number;
  vector_store_backend: string;
  stage_timings_ms: Record<string, number>;
  total_ms: number;
  backend_notes: string[];
}

export interface Provenance {
  corpus_version: string | null;
  terminology_version: string | null;
  ruleset_key: string | null;
  ruleset_version: string | null;
  extraction_backend: string | null;
  config_fingerprint: string | null;
  app_version: string | null;
  model_version_id: number | null;
}

export interface Disclaimer {
  en: string;
  hi: string | null;
}

export interface Assessment {
  id: string;
  created_at: string;
  status: string;
  input_text: string;
  normalized_text: string | null;
  input_char_count: number;
  input_word_count: number;
  language: LanguageInfo;
  entities: Entity[];
  symptoms: Symptom[];
  risk_factors: RiskFactor[];
  durations: Duration[];
  evidence: Evidence[];
  decision: Decision | null;
  explanation: ExplanationStep[];
  telemetry: Telemetry | null;
  provenance: Provenance | null;
  localized_output: LocalizedOutput | null;
  /** How the text reached the system. Provenance only; does not affect analysis. */
  input_method: string;
  /** BCP-47 tag used for dictation, when input_method is "voice". */
  speech_language: string | null;
  /** Real-cohort context. Null when the dataset has not been prepared. */
  cohort_context: CohortContext | null;
  disclaimer: Disclaimer;
}

export interface AssessmentSummary {
  id: string;
  created_at: string;
  status: string;
  detected_language: string;
  input_char_count: number;
  input_preview: string;
  symptom_count: number;
  evidence_count: number;
  indicator_score: number | null;
  max_assessable_score: number | null;
  evidence_strength: string | null;
  category_label: string | null;
  red_flag_count: number;
  processing_ms: number | null;
}

export interface Page<T> {
  items: T[];
  total: number;
  limit: number;
  offset: number;
}

// ---------------------------------------------------------------------------
// Knowledge
// ---------------------------------------------------------------------------
export interface SourceRef {
  organization: string;
  title: string;
  url: string;
  type: string;
  citation: string | null;
  identifier: string | null;
  publication_year: number | null;
  retrieved_at: string | null;
  license_note: string | null;
}

export interface KnowledgeDocumentSummary {
  id: number;
  doc_key: string;
  title: string;
  category: string;
  summary: string | null;
  language: string;
  source: SourceRef;
  corpus_version: string;
  chunk_count: number;
  related_concepts: string[];
}

export interface KnowledgeChunk {
  id: number;
  chunk_index: number;
  content: string;
  char_start: number;
  char_end: number;
  embedding_model: string | null;
  embedding_dim: number | null;
}

export interface KnowledgeDocumentDetail extends KnowledgeDocumentSummary {
  content: string;
  content_sha: string;
  chunks: KnowledgeChunk[];
  created_at: string;
  updated_at: string;
}

export interface KnowledgeStatus {
  ready: boolean;
  document_count: number;
  active_document_count: number;
  chunk_count: number;
  embedded_chunk_count: number;
  corpus_versions: string[];
  categories: Record<string, number>;
  source_organizations: Record<string, number>;
  embedding_models: Record<string, number>;
  terminology: Record<string, unknown>;
  active_ruleset: Record<string, unknown> | null;
  message: string | null;
}

export interface TerminologyConcept {
  concept_key: string;
  entity_type: string;
  label_en: string;
  label_hi: string | null;
  semantic_group: string | null;
  description: string | null;
  is_matchable: boolean;
  variant_count: number;
  variants_by_language: Record<string, number>;
}

export interface RulesetDetail {
  ruleset_key: string;
  version: string;
  name: string;
  description: string | null;
  methodology: string | null;
  source_citations: Array<Record<string, string>>;
  content_sha: string;
  indicators: Array<Record<string, unknown>>;
  evidence_strength_bands: Array<Record<string, unknown>>;
  categories: Array<Record<string, unknown>>;
  recommendation_rules: Array<Record<string, unknown>>;
  modifiers: Array<Record<string, unknown>>;
  red_flags: Array<Record<string, unknown>>;
  scoring: Record<string, unknown>;
  standing_limitations: string[];
  safety: Record<string, unknown>;
  created_at: string;
}

// ---------------------------------------------------------------------------
// Model info / statistics / evaluation
// ---------------------------------------------------------------------------
export interface LoadedModel {
  role: string;
  provider: string;
  name: string;
  revision: string | null;
  task: string;
  architecture: string | null;
  num_parameters: number | null;
  embedding_dim: number | null;
  max_sequence_length: number | null;
  pooling: string | null;
  device: string;
  is_fine_tuned: boolean;
  load_seconds: number | null;
  tokenizer_vocab_size: number | null;
}

export interface ExtractionBackendStatus {
  backend: string;
  active: boolean;
  available: boolean;
  configured: boolean;
  artifact_present: boolean | null;
  checkpoint_path: string | null;
  base_model: string | null;
  note: string | null;
  train_command: string | null;
}

export interface ModelInfo {
  app_name: string;
  app_version: string;
  app_env: string;
  device_requested: string;
  loaded_models: LoadedModel[];
  load_errors: Record<string, string>;
  extraction_backends: ExtractionBackendStatus[];
  configuration: Record<string, unknown>;
  resource_versions: Record<string, string>;
  selection_notes: string[];
}

export interface CountedItem {
  key: string;
  label: string | null;
  count: number;
}

export interface Statistics {
  has_data: boolean;
  total_assessments: number;
  completed_assessments: number;
  failed_assessments: number;
  first_assessment_at: string | null;
  last_assessment_at: string | null;
  assessments_by_language: CountedItem[];
  /** Language each result was rendered in, distinct from detected. */
  assessments_by_output_language: CountedItem[];
  /** Typed vs spoken input volumes. */
  assessments_by_input_method: CountedItem[];
  /** Language crossed with input method, e.g. "hindi / voice". */
  assessments_by_language_and_method: CountedItem[];
  assessments_by_evidence_strength: CountedItem[];
  assessments_by_category: CountedItem[];
  assessments_by_recommendation: CountedItem[];
  symptom_frequencies: CountedItem[];
  risk_factor_frequencies: CountedItem[];
  entity_type_frequencies: CountedItem[];
  indicator_fire_counts: CountedItem[];
  confidence_statistics: Record<string, number> | null;
  indicator_score_statistics: Record<string, number> | null;
  retrieval_statistics: Record<string, number> | null;
  latency_statistics: Record<string, number> | null;
  negation_rate: number | null;
  red_flag_assessment_count: number;
  model_versions: Array<Record<string, unknown>>;
  knowledge: Record<string, unknown>;
  daily_counts: Array<{ date: string; count: number }>;
}

export interface EvaluationReport {
  name: string;
  available: boolean;
  message: string | null;
  generated_at: string | null;
  command: string | null;
  payload: Record<string, unknown> | null;
}

export interface EvaluationIndex {
  report_directory: string;
  reports: EvaluationReport[];
}

// ---------------------------------------------------------------------------
// Real clinical cohort (aggregate only)
// ---------------------------------------------------------------------------
/** One measure's distribution across the cohort. Aggregate, never subject-level. */
export interface CohortMeasure {
  n: number;
  missing: number;
  min: number;
  p25: number;
  median: number;
  p75: number;
  max: number;
  mean: number;
  std: number;
}

export interface CohortGroup {
  n: number;
  label: string;
  measures: Record<string, { n: number; median: number | null; mean: number | null }>;
}

export interface SymptomPathologyAssociation {
  objective_measure: string;
  n: number;
  spearman_rho: number;
  p_value: number;
}

export interface CohortResponse {
  available: boolean;
  reason?: string | null;
  note?: string | null;
  generated_at?: string;
  privacy?: string;
  provenance_caveat?: string;
  reference?: {
    cohort_title_in_source: string;
    subjects: number;
    age_range: [number, number];
    groups: Record<string, CohortGroup>;
    unlabelled_subjects: number;
    measures: Record<string, CohortMeasure | null>;
    symptom_score_histogram: {
      measure: string;
      instrument_note: string;
      bins: Array<{ score: number; count: number }>;
    };
    privacy: string;
  };
  symptom_pathology_association?: {
    symptom_measure: string;
    associations: SymptomPathologyAssociation[];
    asymptomatic_subjects: number;
    subjects_with_nss_recorded?: number;
    interpretation: string;
  };
  model_summary?: {
    best_model: string;
    target: string;
    is_neuropathy_model: boolean;
    key_metric: string;
    key_metric_value: { mean: number; std: number };
    majority_baseline_accuracy: { mean: number; std: number };
    features_used: string[];
  };
}

export interface CohortModelResponse {
  available: boolean;
  reason?: string;
  /** Always false. The dataset has no recorded neuropathy diagnosis. */
  predicts_neuropathy?: boolean;
  used_in_symptom_assessment?: boolean;
  why_not_used_in_assessment?: string;
  target?: { column: string; kind: string; class_distribution: Record<string, number>; note: string };
  dataset?: { subjects_total: number; subjects_modelled: number; excluded_unlabelled: number };
  features_used?: string[];
  features_excluded?: Record<string, string>;
  best_model?: string;
  evaluations?: Array<{
    model: string;
    cv: string;
    metrics: Record<string, { mean: number; std: number; p2_5: number; p97_5: number }>;
  }>;
  permutation_importance?: Array<{ feature: string; importance_mean: number; importance_std: number }>;
  limitations?: string[];
}

/** Symptom burden placed against the real cohort. Context, never a prediction. */
export interface CohortContext {
  available: boolean;
  reason: string | null;
  cohort_size: number | null;
  symptom_count: number | null;
  percentile: number | null;
  subjects_at_or_below: number | null;
  interpretation_is_limited: boolean;
  percentile_note: string | null;
  symptom_pathology_caveat: {
    cohort_size: number | null;
    asymptomatic_subjects: number;
    subjects_with_symptom_score: number;
    strongest_association: SymptomPathologyAssociation;
    all_associations: SymptomPathologyAssociation[];
    interpretation: string;
  } | null;
  provenance_caveat: string | null;
}

// ---------------------------------------------------------------------------
// Care navigation
// ---------------------------------------------------------------------------

/** Coarse facility category. Mirrors the backend `CareSpecialty` enum. */
export type CareSpecialty =
  | 'any'
  | 'diabetology'
  | 'endocrinology'
  | 'neurology'
  | 'diabetic_foot'
  | 'hospital'
  | 'emergency';

/**
 * One facility returned by the places provider.
 *
 * Every nullable field is nullable because providers genuinely differ in what they
 * publish: OpenStreetMap rarely has a phone number and never has a rating, Google
 * Places usually has both. A `null` means "the provider did not supply this" and the
 * UI must omit the field rather than render a placeholder, a zero or a dash that
 * could be read as data.
 */
export interface CareFacility {
  provider_id: string;
  name: string;
  latitude: number;
  longitude: number;
  /** Straight-line metres from the search origin, computed server-side. Not a
   *  routed travel distance. */
  distance_m: number;
  categories: string[];
  address: string | null;
  phone: string | null;
  website: string | null;
  rating: number | null;
  rating_count: number | null;
  /** The scale `rating` is on, e.g. 5. Present only when `rating` is, so 4.2 can
   *  never be rendered as a percentage. */
  rating_scale: number | null;
  is_open_now: boolean | null;
  opening_hours: string | null;
  specialties: string[];
  /** Factual reasons this facility is in the list. Never a computed score. */
  match_reasons: string[];
}

export interface CareSearchResponse {
  facilities: CareFacility[];
  provider: string;
  /** Licence attribution that must be displayed. */
  attribution: string;
  /** Radius actually used, after server-side clamping. */
  radius_m: number;
  specialty: string;
  searched_at: string;
  result_count: number;
  /** Honest caveats about this result set, e.g. that the provider publishes no
   *  ratings, or that a specialty filter had to be approximated. */
  notes: string[];
}

/** What the server can do, queried before the feature is offered. */
export interface CareCapabilities {
  enabled: boolean;
  provider: string;
  /** False when the selected provider is missing a required credential. */
  configured: boolean;
  radius_default_m: number;
  radius_max_m: number;
  max_results: number;
  specialties: CareSpecialty[];
  attribution: string;
  privacy_note: string;
}

// ---------------------------------------------------------------------------
// Concept graph
// ---------------------------------------------------------------------------

export interface GraphNode {
  concept_key: string;
  label_en: string;
  label_hi: string | null;
  entity_type: string;
  semantic_group: string | null;
  description: string | null;
  is_matchable: boolean;
  /** Recognised surface forms. Used as a node-weight hint, not a score. */
  variant_count: number;
  languages: string[];
  /** Screening-item nodes only. */
  instrument_item?: number | null;
  /** Sourced documents naming this concept. Present only when there are some. */
  documents?: Array<{ doc_key: string; title: string; organization: string }>;
}

export interface GraphEdge {
  source: string;
  target: string;
  /** co_documented | scores_screening_item | same_semantic_group */
  kind: string;
  weight: number;
  /** Where the edge came from: document keys, a ruleset version, or a group name. */
  evidence: string[];
  label: string;
}

export interface GraphEdgeKind {
  kind: string;
  label: string;
  description: string;
  /** `sourced` edges come from a citable resource; `classification` do not. */
  strength: string;
}

export interface ConceptGraph {
  nodes: GraphNode[];
  edges: GraphEdge[];
  edge_kinds: GraphEdgeKind[];
  notes: string[];
  provenance: string;
}

// ---------------------------------------------------------------------------
// Authentication
//
// Note what is absent from `AuthUser`: no phone number, no Google subject, no
// email. The client is told *which* methods an account signs in with, not the
// identifiers behind them, and there is no link to any assessment to expose.
// ---------------------------------------------------------------------------
export interface AuthMethod {
  /** `phone` or `google`. */
  method: string;
  /** False when this server is missing the configuration the method needs. */
  available: boolean;
  /** Plain-language reason an unavailable method cannot be used. Shown as-is. */
  note: string | null;
  /**
   * Non-secret values the browser legitimately needs: a Google OAuth client id,
   * the expected code length, the resend cooldown. Never a client secret.
   */
  parameters: Record<string, unknown>;
}

export interface AuthCapabilities {
  /** False when AUTH_ENABLED is off; the UI then offers no sign-in at all. */
  enabled: boolean;
  methods: AuthMethod[];
  session_ttl_hours: number;
  privacy_note: string;
}

export interface PhoneCodeChallenge {
  /** e.g. `+91******3210`. The full number never comes back. */
  phone_masked: string;
  expires_at: string;
  otp_length: number;
  resend_after_seconds: number;
  /**
   * False when the server used its development transport, i.e. wrote the code to
   * its log rather than sending an SMS. The UI must say so rather than telling the
   * user to check a phone that will never ring.
   */
  delivers_to_handset: boolean;
}

export interface AuthUser {
  id: string;
  display_name: string | null;
  /** Sign-in methods present on the account, e.g. `["phone"]`. */
  methods: string[];
  created_at: string;
  last_seen_at: string | null;
}

export interface SessionGrant {
  /** Returned exactly once, by the endpoint that mints it. Only its hash is stored. */
  token: string;
  expires_at: string;
  issued_via: string;
  user: AuthUser;
}

export interface CurrentSession {
  authenticated: boolean;
  user: AuthUser | null;
}
