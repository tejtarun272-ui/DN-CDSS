/**
 * Analysis page: the full result for one assessment.
 *
 * Layout follows the reading order the brief specifies: what was detected, the
 * assessment, the evidence, the explanation, then provenance. Tabs are used so a
 * patient can stop after the assessment while a researcher can go deeper, without
 * either view hiding information from the other.
 *
 * Everything on this page is rendered from the API response. Nothing is computed
 * client-side except formatting.
 */

import { useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';

import { DecisionPanel } from '@/components/DecisionPanel';
import { EvidenceCard } from '@/components/EvidenceCard';
import { ExplanationTimeline } from '@/components/ExplanationTimeline';
import { EntityLegend, HighlightedText } from '@/components/HighlightedText';
import { EmptyState, ErrorState, LoadingState } from '@/components/States';
import { api, queryKeys } from '@/lib/api';
import {
  entityTypeClasses,
  formatDateTime,
  formatDuration,
  formatMs,
  humaniseEntityType,
  humaniseKey,
} from '@/lib/format';
import type { Assessment } from '@/lib/types';

const TABS = [
  { id: 'assessment', label: 'Assessment' },
  { id: 'detected', label: 'What was detected' },
  { id: 'evidence', label: 'Evidence' },
  { id: 'explanation', label: 'How it was produced' },
  { id: 'technical', label: 'Technical detail' },
] as const;

type TabId = (typeof TABS)[number]['id'];

export function AnalysisPage() {
  const { id = '' } = useParams();
  const [tab, setTab] = useState<TabId>('assessment');

  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: queryKeys.assessment(id),
    queryFn: () => api.getAssessment(id),
    enabled: id.length > 0,
    staleTime: Infinity,
  });

  if (isLoading) {
    return <LoadingState title="Loading assessment" />;
  }
  if (isError) {
    return (
      <div className="space-y-4">
        <ErrorState error={error} onRetry={() => refetch()} />
        <Link to="/assessment" className="btn-secondary">
          Start a new assessment
        </Link>
      </div>
    );
  }
  if (!data) {
    return <EmptyState title="Assessment not found" />;
  }

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0">
          <h1 className="text-2xl font-bold text-slate-900">Assessment result</h1>
          <p className="mt-1 text-sm text-slate-600">
            {formatDateTime(data.created_at)} &middot;{' '}
            <span className="font-mono text-xs">{data.id}</span>
          </p>
        </div>
        <Link to="/assessment" className="btn-secondary">
          New assessment
        </Link>
      </header>

      <SubmittedText assessment={data} />

      <div className="border-b border-slate-200">
        <nav aria-label="Result sections" className="-mb-px flex flex-wrap gap-1">
          {TABS.map((item) => {
            const active = tab === item.id;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => setTab(item.id)}
                aria-current={active ? 'page' : undefined}
                className={`rounded-t-lg border-b-2 px-4 py-2.5 text-sm font-medium transition-colors ${
                  active
                    ? 'border-brand-700 text-brand-800'
                    : 'border-transparent text-slate-500 hover:border-slate-300 hover:text-slate-700'
                }`}
              >
                {item.label}
                {item.id === 'evidence' ? (
                  <span className="ml-1.5 text-xs text-slate-400">{data.evidence.length}</span>
                ) : null}
              </button>
            );
          })}
        </nav>
      </div>

      {tab === 'assessment' ? (
        data.decision ? (
          <DecisionPanel decision={data.decision} />
        ) : (
          <EmptyState
            title="No decision was produced"
            description="The pipeline completed but no decision record was stored for this assessment."
          />
        )
      ) : null}

      {tab === 'detected' ? <DetectedTab assessment={data} /> : null}

      {tab === 'evidence' ? (
        data.evidence.length > 0 ? (
          <div className="space-y-4">
            <p className="text-sm text-slate-600">
              Retrieved from the knowledge base by embedding similarity, then fused across queries.
              Each passage keeps its original source and citation.
            </p>
            {data.evidence.map((item) => (
              <EvidenceCard key={`${item.doc_key}-${item.chunk_id}-${item.rank}`} evidence={item} />
            ))}
          </div>
        ) : (
          <EmptyState
            title="No supporting evidence reached the relevance threshold"
            description="No knowledge passage scored above the configured minimum similarity for this description, so none is shown rather than displaying weak matches."
          />
        )
      ) : null}

      {tab === 'explanation' ? <ExplanationTimeline steps={data.explanation} /> : null}

      {tab === 'technical' ? <TechnicalTab assessment={data} /> : null}
    </div>
  );
}

function SubmittedText({ assessment }: { assessment: Assessment }) {
  return (
    <section aria-labelledby="submitted-heading" className="card">
      <div className="card-header">
        <div>
          <h2 id="submitted-heading" className="text-base font-bold text-slate-900">
            Your description, with detected mentions highlighted
          </h2>
          <p className="mt-0.5 text-xs text-slate-500">
            Highlights use character offsets returned by the backend, so they mark the exact text the
            model reacted to.
          </p>
        </div>
        <div className="shrink-0 text-right">
          {/*
            display_name comes from the API and reads "Hindi + English" for
            code-mixed input. Never render `language` directly: that is an
            internal value and would surface "mixed" to a user.
          */}
          <span className="badge bg-slate-100 text-slate-700">
            {assessment.language.display_name}
          </span>
          <p className="mt-1 text-xs text-slate-500">
            {assessment.language.is_uncertain ? (
              <span className="text-amber-700">
                {assessment.language.confidence.toFixed(2)} &middot; uncertain
              </span>
            ) : (
              <>confidence {assessment.language.confidence.toFixed(2)}</>
            )}
          </p>
          {assessment.language.requested_language ? (
            <p className="mt-0.5 text-xs text-slate-400">
              output set manually
            </p>
          ) : null}
        </div>
      </div>
      <div className="card-body">
        <HighlightedText text={assessment.input_text} entities={assessment.entities} />
        <EntityLegend entities={assessment.entities} />
        <p className="mt-3 border-t border-slate-100 pt-3 text-xs text-slate-500">
          {assessment.language.reason}
        </p>
      </div>
    </section>
  );
}

/**
 * The assessment as the user should read it, in their own language.
 *
 * Everything here comes from `localized_output`, which the server assembled from
 * canonical concepts. Nothing is translated in the browser, and the structured
 * sections elsewhere on this page remain the authoritative record.
 *
 * Two honesty signals are surfaced rather than hidden:
 * - a label with `is_fallback` is shown in English because no validated term
 *   exists in this language yet, and is marked as such;
 * - an unreviewed interface translation says so.
 */
function LocalizedResult({ assessment }: { assessment: Assessment }) {
  const localized = assessment.localized_output;
  if (!localized) return null;

  const symptoms = localized.sections.symptoms ?? [];
  const denied = localized.sections.symptoms_denied ?? [];
  const locations = localized.sections.body_locations ?? [];
  const risks = localized.sections.risk_factors ?? [];

  const renderItems = (items: typeof symptoms) => (
    <ul className="mt-1 flex flex-wrap gap-2">
      {items.map((item) => (
        <li
          className="inline-flex items-baseline gap-1 rounded-md bg-slate-100 px-2 py-1 text-sm text-slate-800"
          key={`${item.concept_key}-${item.mention ?? ''}`}
        >
          <span lang={item.label.label_language}>{item.label.text}</span>
          {item.label.is_fallback ? (
            <span className="text-[10px] uppercase tracking-wide text-slate-500">en</span>
          ) : null}
        </li>
      ))}
    </ul>
  );

  return (
    <section aria-labelledby="localized-heading" className="card" dir={localized.text_direction}>
      <div className="card-header flex items-start justify-between gap-3">
        <h2 className="text-base font-bold text-slate-900" id="localized-heading">
          {localized.headings.symptoms_detected}
        </h2>
        <span className="badge shrink-0 bg-brand-50 text-brand-800">
          {localized.language_display}
        </span>
      </div>
      <div className="card-body space-y-3" lang={localized.locale}>
        {symptoms.length > 0 ? (
          renderItems(symptoms)
        ) : (
          <p className="text-sm text-slate-600">
            {localized.summary.no_symptoms_message ?? localized.headings.symptoms_detected}
          </p>
        )}

        {/*
          Asked instead of guessing. When someone writes "there is a problem in my
          foot", assuming burning or numbness would fabricate a finding, so the
          server returns a question and the options come back as canonical
          concepts. Rendered as plain text rather than buttons because submitting
          an answer would be a new assessment, which is outside this view.
        */}
        {localized.clarification ? (
          <div className="rounded-md border border-brand-200 bg-brand-50 p-3">
            <p className="text-sm font-medium text-brand-900">
              {localized.clarification.question}
            </p>
            <p className="mt-1 text-xs text-brand-800">
              {localized.clarification.options.some((option) => option.label.is_fallback)
                ? 'Some option names are shown in English where no validated term exists in this language yet.'
                : null}
            </p>
          </div>
        ) : null}

        {denied.length > 0 ? (
          <div>
            <h3 className="text-sm font-semibold text-slate-700">
              {localized.headings.symptoms_denied}
            </h3>
            {renderItems(denied)}
          </div>
        ) : null}

        {locations.length > 0 ? (
          <div>
            <h3 className="text-sm font-semibold text-slate-700">
              {localized.headings.body_locations}
            </h3>
            {renderItems(locations)}
          </div>
        ) : null}

        {localized.summary.duration ? (
          <p className="text-sm text-slate-800">
            <span className="font-semibold">{localized.headings.duration}: </span>
            {localized.summary.duration}
          </p>
        ) : null}

        {risks.length > 0 ? (
          <div>
            <h3 className="text-sm font-semibold text-slate-700">
              {localized.headings.risk_factors}
            </h3>
            {renderItems(risks)}
          </div>
        ) : null}

        {localized.summary.category_label ? (
          <div className="rounded-md border border-slate-200 bg-slate-50 p-3">
            <h3 className="text-sm font-semibold text-slate-700">
              {localized.headings.assessment}
            </h3>
            <p className="mt-0.5 text-sm text-slate-900">{localized.summary.category_label}</p>
            {localized.summary.score_summary ? (
              <p className="mt-1 text-xs text-slate-600">{localized.summary.score_summary}</p>
            ) : null}
          </div>
        ) : null}

        {localized.notes.length > 0 ? (
          <ul className="space-y-1 border-t border-slate-100 pt-2">
            {localized.notes.map((note) => (
              <li className="text-xs text-slate-500" key={note}>
                {note}
              </li>
            ))}
          </ul>
        ) : null}

        <div className="rounded-md border border-amber-200 bg-amber-50 p-3">
          <h3 className="text-xs font-bold uppercase tracking-wide text-amber-900">
            {localized.headings.disclaimer_heading}
          </h3>
          <p className="mt-1 text-xs leading-relaxed text-amber-900">{localized.disclaimer}</p>
          {/*
            The English disclaimer travels with unreviewed translations. This text
            is safety-critical, so the reader keeps the wording that was reviewed.
          */}
          {localized.disclaimer_en && !localized.is_reviewed_translation ? (
            <p className="mt-2 border-t border-amber-200 pt-2 text-xs leading-relaxed text-amber-800" lang="en">
              {localized.disclaimer_en}
            </p>
          ) : null}
        </div>
      </div>
    </section>
  );
}

function DetectedTab({ assessment }: { assessment: Assessment }) {
  const positiveSymptoms = assessment.symptoms.filter((item) => !item.is_negated);
  const negatedSymptoms = assessment.symptoms.filter((item) => item.is_negated);

  return (
    <div className="space-y-4">
      <LocalizedResult assessment={assessment} />
      <section aria-labelledby="symptoms-heading" className="card">
        <div className="card-header">
          <h2 id="symptoms-heading" className="text-base font-bold text-slate-900">
            Symptom indicators
          </h2>
        </div>
        <div className="card-body">
          {positiveSymptoms.length === 0 ? (
            <p className="text-sm text-slate-500">
              No symptom concept was grounded above the configured threshold.
            </p>
          ) : (
            <ul className="space-y-3">
              {positiveSymptoms.map((symptom) => (
                <li key={symptom.concept_key} className="rounded-lg border border-slate-200 p-3">
                  <div className="flex flex-wrap items-baseline justify-between gap-2">
                    <p className="text-sm font-semibold text-slate-900">
                      {symptom.label_en}
                      {symptom.label_hi ? (
                        <span lang="hi" className="ml-2 font-normal text-slate-600">
                          {symptom.label_hi}
                        </span>
                      ) : null}
                    </p>
                    <span className="font-mono text-xs text-slate-500">
                      score {symptom.confidence.toFixed(3)}
                    </span>
                  </div>
                  <p className="mt-1 text-xs text-slate-500">
                    from{' '}
                    <span lang="hi" className="font-medium text-slate-700">
                      &ldquo;{symptom.mentions.join('", "')}&rdquo;
                    </span>
                    {symptom.mention_count > 1 ? ` (${symptom.mention_count} mentions)` : ''}
                  </p>
                  <dl className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs">
                    {symptom.body_locations.length > 0 ? (
                      <div className="flex gap-1.5">
                        <dt className="text-slate-500">Location</dt>
                        <dd className="text-slate-700">
                          {symptom.body_locations.map((key) => humaniseKey(key)).join(', ')}
                        </dd>
                      </div>
                    ) : null}
                    {symptom.duration_days !== null ? (
                      <div className="flex gap-1.5">
                        <dt className="text-slate-500">Duration</dt>
                        <dd className="text-slate-700">{formatDuration(symptom.duration_days)}</dd>
                      </div>
                    ) : null}
                    {symptom.severity_concept_key ? (
                      <div className="flex gap-1.5">
                        <dt className="text-slate-500">Severity</dt>
                        <dd className="text-slate-700">
                          {humaniseKey(symptom.severity_concept_key)}
                        </dd>
                      </div>
                    ) : null}
                    {symptom.temporal_pattern_keys.length > 0 ? (
                      <div className="flex gap-1.5">
                        <dt className="text-slate-500">Pattern</dt>
                        <dd className="text-slate-700">
                          {symptom.temporal_pattern_keys.map((key) => humaniseKey(key)).join(', ')}
                        </dd>
                      </div>
                    ) : null}
                  </dl>
                </li>
              ))}
            </ul>
          )}

          {negatedSymptoms.length > 0 ? (
            <div className="mt-4 rounded-lg bg-slate-50 p-3">
              <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                Detected as denied in your text
              </p>
              <p className="mt-1 text-sm text-slate-600">
                These were recognised and deliberately excluded from scoring.
              </p>
              <ul className="mt-2 space-y-1">
                {negatedSymptoms.map((symptom) => (
                  <li key={symptom.concept_key} className="text-sm text-slate-700">
                    <span className="line-through decoration-slate-400">{symptom.label_en}</span>
                    <span lang="hi" className="ml-2 text-xs text-slate-500">
                      &ldquo;{symptom.mentions.join('", "')}&rdquo;
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          ) : null}
        </div>
      </section>

      {assessment.risk_factors.length > 0 ? (
        <section aria-labelledby="risk-heading" className="card">
          <div className="card-header">
            <h2 id="risk-heading" className="text-base font-bold text-slate-900">
              Relevant factors and history
            </h2>
          </div>
          <div className="card-body">
            <ul className="space-y-2">
              {assessment.risk_factors.map((factor) => (
                <li key={factor.concept_key} className="flex flex-wrap items-baseline gap-2">
                  <span className={`badge ${entityTypeClasses(factor.entity_type)}`}>
                    {humaniseEntityType(factor.entity_type)}
                  </span>
                  <span className="text-sm font-medium text-slate-800">{factor.label_en}</span>
                  {factor.evidence_mention ? (
                    <span lang="hi" className="text-xs text-slate-500">
                      &ldquo;{factor.evidence_mention}&rdquo;
                    </span>
                  ) : null}
                  {factor.is_negated ? (
                    <span className="badge bg-slate-200 text-slate-600">denied</span>
                  ) : null}
                </li>
              ))}
            </ul>
          </div>
        </section>
      ) : null}

      {assessment.durations.length > 0 ? (
        <section aria-labelledby="duration-heading" className="card">
          <div className="card-header">
            <div>
              <h2 id="duration-heading" className="text-base font-bold text-slate-900">
                Duration expressions
              </h2>
              <p className="mt-0.5 text-xs text-slate-500">
                Parsed compositionally into a number of days, so they can be compared.
              </p>
            </div>
          </div>
          <div className="card-body overflow-x-auto">
            <table className="table-clean">
              <thead>
                <tr>
                  <th scope="col">Text</th>
                  <th scope="col">Parsed value</th>
                  <th scope="col">Normalised</th>
                  <th scope="col">Exact?</th>
                </tr>
              </thead>
              <tbody>
                {assessment.durations.map((duration, index) => (
                  <tr key={`${duration.mention}-${index}`}>
                    <td lang="hi" className="font-medium text-slate-800">
                      {duration.mention}
                    </td>
                    <td className="text-slate-700">
                      {duration.value} {duration.unit}
                      {duration.value === 1 ? '' : 's'}
                    </td>
                    <td className="text-slate-700">
                      {duration.duration_days.toFixed(1)} days &middot;{' '}
                      {formatDuration(duration.duration_days)}
                    </td>
                    <td className="text-slate-600">
                      {duration.approximate ? 'approximate' : 'exact'}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      ) : null}

      <section aria-labelledby="entities-heading" className="card">
        <div className="card-header">
          <div>
            <h2 id="entities-heading" className="text-base font-bold text-slate-900">
              All extracted mentions
            </h2>
            <p className="mt-0.5 text-xs text-slate-500">
              Raw extraction output with grounding scores and character offsets.
            </p>
          </div>
        </div>
        <div className="card-body overflow-x-auto">
          <table className="table-clean">
            <thead>
              <tr>
                <th scope="col">Type</th>
                <th scope="col">Mention</th>
                <th scope="col">Concept</th>
                <th scope="col" className="text-right">
                  Score
                </th>
                <th scope="col">Offsets</th>
                <th scope="col">Method</th>
              </tr>
            </thead>
            <tbody>
              {assessment.entities.map((entity, index) => (
                <tr key={`${entity.entity_type}-${entity.char_start}-${index}`}>
                  <td>
                    <span className={`badge ${entityTypeClasses(entity.entity_type)}`}>
                      {humaniseEntityType(entity.entity_type)}
                    </span>
                  </td>
                  <td lang="hi" className="font-medium text-slate-800">
                    {entity.mention_text}
                    {entity.is_negated ? (
                      <span className="ml-2 badge bg-slate-200 text-slate-600">
                        negated{entity.negation_cue ? `: ${entity.negation_cue}` : ''}
                      </span>
                    ) : null}
                    {entity.is_uncertain ? (
                      <span className="ml-2 badge bg-amber-100 text-amber-900">hedged</span>
                    ) : null}
                  </td>
                  <td className="font-mono text-xs text-slate-600">
                    {entity.concept_key ?? '\u2014'}
                  </td>
                  <td className="text-right font-mono text-slate-700">
                    {entity.confidence.toFixed(3)}
                  </td>
                  <td className="font-mono text-xs text-slate-500">
                    {entity.char_start}&ndash;{entity.char_end}
                  </td>
                  <td className="text-xs text-slate-600">{humaniseKey(entity.extraction_method)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}

function TechnicalTab({ assessment }: { assessment: Assessment }) {
  const { telemetry, provenance } = assessment;
  return (
    <div className="space-y-4">
      {telemetry ? (
        <section aria-labelledby="telemetry-heading" className="card">
          <div className="card-header">
            <h2 id="telemetry-heading" className="text-base font-bold text-slate-900">
              Pipeline telemetry
            </h2>
          </div>
          <div className="card-body space-y-4">
            <dl className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
              <Metric label="Extraction backend" value={humaniseKey(telemetry.backend)} />
              <Metric label="Encoder" value={telemetry.model_name.split('/').pop() ?? ''} />
              <Metric label="Vector store" value={telemetry.vector_store_backend} />
              <Metric label="Candidate spans" value={String(telemetry.candidate_span_count)} />
              <Metric label="Spans embedded" value={String(telemetry.embedded_span_count)} />
              <Metric label="Word tokens" value={String(telemetry.word_token_count)} />
              <Metric label="Inference latency" value={formatMs(telemetry.inference_latency_ms)} />
              <Metric label="Retrieval latency" value={formatMs(telemetry.retrieval_latency_ms)} />
              <Metric label="Total" value={formatMs(telemetry.total_ms)} />
              <Metric
                label="Indexed passages"
                value={String(telemetry.retrieval_index_size)}
              />
            </dl>

            {Object.keys(telemetry.stage_timings_ms).length > 0 ? (
              <div>
                <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                  Stage timings
                </p>
                <ul className="mt-2 space-y-1.5">
                  {Object.entries(telemetry.stage_timings_ms)
                    .sort((a, b) => b[1] - a[1])
                    .map(([stage, ms]) => {
                      const share = telemetry.total_ms > 0 ? (ms / telemetry.total_ms) * 100 : 0;
                      return (
                        <li key={stage} className="text-xs">
                          <div className="flex items-baseline justify-between gap-2">
                            <span className="text-slate-600">{humaniseKey(stage)}</span>
                            <span className="font-mono text-slate-700">{formatMs(ms)}</span>
                          </div>
                          <div className="mt-0.5 h-1.5 overflow-hidden rounded bg-slate-100">
                            <div
                              className="h-full rounded bg-brand-500"
                              style={{ width: `${Math.max(1, Math.min(100, share))}%` }}
                            />
                          </div>
                        </li>
                      );
                    })}
                </ul>
              </div>
            ) : null}

            {telemetry.subword_tokens.length > 0 ? (
              <div>
                <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                  Transformer subword tokens
                </p>
                <ul className="mt-2 flex flex-wrap gap-1">
                  {telemetry.subword_tokens.map((token, index) => (
                    <li
                      key={`${token}-${index}`}
                      lang="hi"
                      className="rounded border border-slate-200 bg-slate-50 px-1.5 py-0.5 font-mono text-xs text-slate-700"
                    >
                      {token}
                    </li>
                  ))}
                </ul>
              </div>
            ) : null}

            {telemetry.backend_notes.length > 0 ? (
              <div className="rounded-lg bg-amber-50 p-3">
                <p className="text-xs font-semibold text-amber-900">Backend notes</p>
                <ul className="mt-1 space-y-1">
                  {telemetry.backend_notes.map((note, index) => (
                    <li key={index} className="text-xs text-amber-900">
                      {note}
                    </li>
                  ))}
                </ul>
              </div>
            ) : null}
          </div>
        </section>
      ) : null}

      {provenance ? (
        <section aria-labelledby="provenance-heading" className="card">
          <div className="card-header">
            <div>
              <h2 id="provenance-heading" className="text-base font-bold text-slate-900">
                Reproducibility record
              </h2>
              <p className="mt-0.5 text-xs text-slate-500">
                These identifiers pin the exact model, knowledge and rule versions behind this result.
              </p>
            </div>
          </div>
          <div className="card-body">
            <dl className="grid gap-3 sm:grid-cols-2">
              <Metric label="Corpus version" value={provenance.corpus_version ?? '\u2014'} mono />
              <Metric
                label="Terminology version"
                value={provenance.terminology_version ?? '\u2014'}
                mono
              />
              <Metric
                label="Ruleset"
                value={`${provenance.ruleset_key ?? '\u2014'} v${provenance.ruleset_version ?? ''}`}
                mono
              />
              <Metric
                label="Extraction backend"
                value={provenance.extraction_backend ?? '\u2014'}
                mono
              />
              <Metric
                label="Config fingerprint"
                value={provenance.config_fingerprint ?? '\u2014'}
                mono
              />
              <Metric label="App version" value={provenance.app_version ?? '\u2014'} mono />
            </dl>
          </div>
        </section>
      ) : null}

      {assessment.normalized_text && assessment.normalized_text !== assessment.input_text ? (
        <section aria-labelledby="normalised-heading" className="card">
          <div className="card-header">
            <h2 id="normalised-heading" className="text-base font-bold text-slate-900">
              Normalised text
            </h2>
          </div>
          <div className="card-body">
            <p lang="hi" className="font-hindi whitespace-pre-wrap text-sm text-slate-700">
              {assessment.normalized_text}
            </p>
          </div>
        </section>
      ) : null}
    </div>
  );
}

function Metric({ label, value, mono = false }: { label: string; value: string; mono?: boolean }) {
  return (
    <div className="rounded-lg bg-slate-50 p-3">
      <dt className="text-xs font-medium uppercase tracking-wide text-slate-500">{label}</dt>
      <dd
        className={`mt-0.5 text-sm font-semibold text-slate-900 ${mono ? 'break-all font-mono text-xs' : ''}`}
      >
        {value}
      </dd>
    </div>
  );
}
