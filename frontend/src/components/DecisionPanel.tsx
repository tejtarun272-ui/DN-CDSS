/**
 * Renders the decision-support outcome.
 *
 * Presentation choices that carry clinical meaning:
 *
 * - The score is always shown as `n / max` with the number of *unassessed* items
 *   immediately beside it. A bare "3" invites reading it as a severity; "3 of 13,
 *   10 items not addressed" states what was actually measured.
 * - Indicators are grouped by status (supported / explicitly denied / blocked /
 *   not addressed) so a reader can see that silence was treated as silence, not as
 *   a negative answer.
 * - Red flags are visually separated and rendered first, because they override the
 *   score-based recommendation in the ruleset.
 * - Wording throughout is "indicator", "evidence", "recommended next step" - never
 *   "diagnosis" or "you have".
 */

import { useState } from 'react';

import { evidenceStrengthClasses, humaniseKey } from '@/lib/format';
import type { Decision } from '@/lib/types';

function StatusBadge({ status }: { status: string }) {
  const map: Record<string, string> = {
    supported: 'bg-teal-100 text-teal-900 ring-1 ring-teal-300',
    explicitly_denied: 'bg-slate-200 text-slate-700',
    blocked: 'bg-amber-100 text-amber-900 ring-1 ring-amber-300',
    not_addressed: 'bg-slate-100 text-slate-500',
  };
  const labels: Record<string, string> = {
    supported: 'Supported by text',
    explicitly_denied: 'Explicitly denied',
    blocked: 'Not counted',
    not_addressed: 'Not addressed',
  };
  return (
    <span className={`badge ${map[status] ?? map.not_addressed}`}>
      {labels[status] ?? humaniseKey(status)}
    </span>
  );
}

export function DecisionPanel({ decision }: { decision: Decision }) {
  const [showAllIndicators, setShowAllIndicators] = useState(false);

  const supported = decision.indicators.filter((item) => item.status === 'supported');
  const denied = decision.indicators.filter((item) => item.status === 'explicitly_denied');
  const blocked = decision.indicators.filter((item) => item.status === 'blocked');
  const notAddressed = decision.indicators.filter((item) => item.status === 'not_addressed');

  const visible = showAllIndicators
    ? [...supported, ...denied, ...blocked, ...notAddressed]
    : [...supported, ...denied, ...blocked];

  return (
    <div className="space-y-4">
      {/* -------------------------------------------------- red flags first */}
      {decision.red_flags.length > 0 ? (
        <section
          aria-labelledby="red-flags-heading"
          className="rounded-xl border-2 border-alert-200 bg-alert-50 p-5"
        >
          <h2 id="red-flags-heading" className="flex items-center gap-2 text-base font-bold text-alert-700">
            <span aria-hidden="true">&#9888;</span>
            Findings needing prompt attention
          </h2>
          <p className="mt-1 text-sm text-slate-700">
            These findings take priority over the indicator count below.
          </p>
          <ul className="mt-3 space-y-3">
            {decision.red_flags.map((flag) => (
              <li key={flag.key} className="rounded-lg bg-white p-3 ring-1 ring-alert-200">
                <p className="text-sm font-semibold text-slate-900">{flag.label_en}</p>
                {flag.label_hi ? (
                  <p lang="hi" className="text-sm font-semibold text-slate-700">
                    {flag.label_hi}
                  </p>
                ) : null}
                <p className="mt-1 text-sm text-slate-700">{flag.detail_en}</p>
                {flag.matched_mentions.length > 0 ? (
                  <p className="mt-2 text-xs text-slate-500">
                    Detected from:{' '}
                    {flag.matched_mentions.map((mention, index) => (
                      <span key={`${mention}-${index}`}>
                        {index > 0 ? ', ' : ''}
                        <span lang="hi" className="font-medium text-slate-700">
                          &ldquo;{mention}&rdquo;
                        </span>
                      </span>
                    ))}
                  </p>
                ) : null}
                {flag.source_url ? (
                  <a
                    href={flag.source_url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="mt-1 inline-block text-xs text-brand-700 underline"
                  >
                    Source guidance
                  </a>
                ) : null}
              </li>
            ))}
          </ul>
        </section>
      ) : null}

      {/* -------------------------------------------------- score summary */}
      <section aria-labelledby="assessment-heading" className="card">
        <div className="card-header">
          <div>
            <h2 id="assessment-heading" className="text-base font-bold text-slate-900">
              Decision support assessment
            </h2>
            <p className="mt-0.5 text-xs text-slate-500">
              Ruleset{' '}
              <span className="font-mono">
                {decision.ruleset_key} v{decision.ruleset_version}
              </span>
            </p>
          </div>
          <span className={`badge ${evidenceStrengthClasses(decision.evidence_strength)}`}>
            {decision.evidence_strength_label}
          </span>
        </div>

        <div className="card-body">
          <div className="grid gap-4 sm:grid-cols-3">
            <div className="rounded-lg bg-slate-50 p-4">
              <p className="text-xs font-medium uppercase tracking-wide text-slate-500">
                Symptom indicators supported
              </p>
              <p className="mt-1 text-2xl font-bold text-slate-900">
                {decision.indicator_score}
                <span className="text-base font-medium text-slate-500">
                  {' '}
                  / {decision.max_assessable_score}
                </span>
              </p>
              <p className="mt-1 text-xs text-slate-500">
                of the screening instrument&rsquo;s scored items
              </p>
            </div>
            <div className="rounded-lg bg-slate-50 p-4">
              <p className="text-xs font-medium uppercase tracking-wide text-slate-500">
                Items addressed by your text
              </p>
              <p className="mt-1 text-2xl font-bold text-slate-900">
                {decision.assessed_item_count}
              </p>
              <p className="mt-1 text-xs text-slate-500">
                positively supported or explicitly denied
              </p>
            </div>
            <div className="rounded-lg border border-amber-200 bg-amber-50 p-4">
              <p className="text-xs font-medium uppercase tracking-wide text-amber-800">
                Items not addressed
              </p>
              <p className="mt-1 text-2xl font-bold text-amber-900">
                {decision.unassessed_item_count}
              </p>
              <p className="mt-1 text-xs text-amber-800">
                these are <strong>not</strong> counted as &ldquo;no&rdquo;
              </p>
            </div>
          </div>

          <div className="mt-4 rounded-lg border border-slate-200 p-4">
            <p className="text-sm font-semibold text-slate-900">{decision.category_label}</p>
            {decision.category_label_hi ? (
              <p lang="hi" className="text-sm font-semibold text-slate-700">
                {decision.category_label_hi}
              </p>
            ) : null}
            {decision.evidence_strength_detail ? (
              <p className="mt-2 text-sm text-slate-600">{decision.evidence_strength_detail}</p>
            ) : null}
          </div>
        </div>
      </section>

      {/* -------------------------------------------------- recommendation */}
      <section aria-labelledby="recommendation-heading" className="card border-brand-200">
        <div className="card-header bg-brand-50">
          <h2 id="recommendation-heading" className="text-base font-bold text-brand-900">
            Recommended next step
          </h2>
        </div>
        <div className="card-body">
          <p className="text-sm font-semibold text-slate-900">{decision.recommendation_label}</p>
          <p className="mt-2 text-sm leading-relaxed text-slate-700">
            {decision.recommendation_text}
          </p>
          {decision.recommendation_text_hi ? (
            <p lang="hi" className="mt-3 border-t border-slate-100 pt-3 text-sm leading-relaxed text-slate-700">
              {decision.recommendation_text_hi}
            </p>
          ) : null}
        </div>
      </section>

      {/* -------------------------------------------------- indicator table */}
      <section aria-labelledby="indicators-heading" className="card">
        <div className="card-header">
          <div>
            <h2 id="indicators-heading" className="text-base font-bold text-slate-900">
              Screening indicators
            </h2>
            <p className="mt-0.5 text-xs text-slate-500">
              How each item of the instrument was resolved from your description.
            </p>
          </div>
          {notAddressed.length > 0 ? (
            <button
              type="button"
              onClick={() => setShowAllIndicators((value) => !value)}
              className="btn-secondary"
              aria-expanded={showAllIndicators}
            >
              {showAllIndicators
                ? 'Hide unaddressed items'
                : `Show ${notAddressed.length} unaddressed item${notAddressed.length === 1 ? '' : 's'}`}
            </button>
          ) : null}
        </div>
        <div className="card-body overflow-x-auto">
          <table className="table-clean">
            <caption className="sr-only">
              Screening indicators with their status, points and matched concepts
            </caption>
            <thead>
              <tr>
                <th scope="col">Item</th>
                <th scope="col">Indicator</th>
                <th scope="col">Status</th>
                <th scope="col" className="text-right">
                  Points
                </th>
                <th scope="col">Detected from</th>
              </tr>
            </thead>
            <tbody>
              {visible.map((indicator) => (
                <tr key={indicator.key} className={indicator.fired ? 'bg-teal-50/40' : ''}>
                  <td className="font-mono text-xs text-slate-500">
                    {indicator.instrument_item ?? '\u2014'}
                  </td>
                  <td>
                    <p className="font-medium text-slate-800">{indicator.label_en}</p>
                    {indicator.polarity === 'reverse' ? (
                      <p className="text-xs text-slate-500">reverse scored</p>
                    ) : null}
                    {indicator.blocked_reason ? (
                      <p className="mt-1 text-xs text-amber-800">{indicator.blocked_reason}</p>
                    ) : null}
                  </td>
                  <td>
                    <StatusBadge status={indicator.status} />
                  </td>
                  <td className="text-right font-mono text-slate-700">
                    {indicator.awarded_points} / {indicator.points}
                  </td>
                  <td>
                    {indicator.matched_concepts.length > 0 ? (
                      <ul className="space-y-0.5">
                        {indicator.matched_concepts.map((match, index) => {
                          const mentions = Array.isArray(match.mentions)
                            ? (match.mentions as string[])
                            : [];
                          return (
                            <li key={index} className="text-xs">
                              <span className="text-slate-700">
                                {String(match.label_en ?? match.concept_key ?? '')}
                              </span>
                              {mentions.length > 0 ? (
                                <span lang="hi" className="text-slate-500">
                                  {' '}
                                  &ldquo;{mentions.join('", "')}&rdquo;
                                </span>
                              ) : null}
                            </li>
                          );
                        })}
                      </ul>
                    ) : (
                      <span className="text-xs text-slate-400">&mdash;</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      {/* -------------------------------------------------- context notes */}
      {decision.modifiers.length > 0 ? (
        <section aria-labelledby="modifiers-heading" className="card">
          <div className="card-header">
            <div>
              <h2 id="modifiers-heading" className="text-base font-bold text-slate-900">
                Additional context
              </h2>
              <p className="mt-0.5 text-xs text-slate-500">
                These notes do not change the indicator count.
              </p>
            </div>
          </div>
          <div className="card-body">
            <ul className="space-y-3">
              {decision.modifiers.map((modifier) => (
                <li key={modifier.key} className="flex gap-3">
                  <span
                    aria-hidden="true"
                    className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-brand-500"
                  />
                  <div>
                    <p className="text-sm font-medium text-slate-800">
                      {modifier.label_en}
                      {modifier.escalates_recommendation ? (
                        <span className="badge ml-2 bg-amber-100 text-amber-900">
                          raises urgency
                        </span>
                      ) : null}
                    </p>
                    <p className="text-sm text-slate-600">{modifier.note_en}</p>
                  </div>
                </li>
              ))}
            </ul>
          </div>
        </section>
      ) : null}

      {/* -------------------------------------------------- limitations */}
      {decision.limitations.length > 0 ? (
        <section aria-labelledby="limitations-heading" className="card border-amber-200">
          <div className="card-header bg-amber-50">
            <h2 id="limitations-heading" className="text-base font-bold text-amber-900">
              Limitations of this assessment
            </h2>
          </div>
          <div className="card-body">
            <ul className="space-y-2">
              {decision.limitations.map((limitation, index) => (
                <li key={index} className="flex gap-2 text-sm text-slate-700">
                  <span aria-hidden="true" className="text-amber-600">
                    &bull;
                  </span>
                  <span>{limitation}</span>
                </li>
              ))}
            </ul>
          </div>
        </section>
      ) : null}
    </div>
  );
}
