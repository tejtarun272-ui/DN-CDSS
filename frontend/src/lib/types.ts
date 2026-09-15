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
export interface LanguageInfo {
  language: string;
  confidence: number;
  reason: string;
  script_profile: Record<string, number>;
  hinglish_marker_count: number;
  hinglish_marker_ratio: number;
  method: string;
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
  context_notes: Array<Record<string, unknown>>;
  limitations: string[];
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
