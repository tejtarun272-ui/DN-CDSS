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

import { ProgressRing } from '@/components/ui';
import { evidenceStrengthClasses, humaniseKey } from '@/lib/format';
import type { Decision } from '@/lib/types';

function StatusBadge({ status }: { status: string }) {
  const map: Record<string, string> = {
    supported: 'bg-ok-tint text-ok-ink ring-1 ring-ok-ink/30',
    explicitly_denied: 'bg-subtle text-ink-soft',
    blocked: 'bg-warn-tint text-warn-ink ring-1 ring-warn-ink/30',
    not_addressed: 'bg-subtle text-muted',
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

  // Unsatisfied contexts first: an unstated diabetes history changes how the score
  // should be read, so it should not sit below a note confirming something that was
  // stated. Assessments created before this was persisted have none, and the section
  // is then absent rather than empty.
  const contextNotes = [...(decision.context_notes ?? [])].sort(
    (first, second) => Number(first.satisfied) - Number(second.satisfied),
  );

  const visible = showAllIndicators
    ? [...supported, ...denied, ...blocked, ...notAddressed]
    : [...supported, ...denied, ...blocked];

  return (
    <div className="space-y-4">
      {/* -------------------------------------------------- red flags first */}
      {decision.red_flags.length > 0 ? (
        <section
          aria-labelledby="red-flags-heading"
          className="rounded-xl border-2 border-danger-line bg-danger-tint p-5"
        >
          <h2 id="red-flags-heading" className="flex items-center gap-2 text-base font-bold text-danger-ink">
            <span aria-hidden="true">&#9888;</span>
            Findings needing prompt attention
          </h2>
          <p className="mt-1 text-sm text-ink-soft">
            These findings take priority over the indicator count below.
          </p>
          <ul className="mt-3 space-y-3">
            {decision.red_flags.map((flag) => (
              <li key={flag.key} className="rounded-lg bg-surface p-3 ring-1 ring-danger-line">
                <p className="text-sm font-semibold text-ink">{flag.label_en}</p>
                {flag.label_hi ? (
                  <p lang="hi" className="text-sm font-semibold text-ink-soft">
                    {flag.label_hi}
                  </p>
                ) : null}
                <p className="mt-1 text-sm text-ink-soft">{flag.detail_en}</p>
                {flag.matched_mentions.length > 0 ? (
                  <p className="mt-2 text-xs text-muted">
                    Detected from:{' '}
                    {flag.matched_mentions.map((mention, index) => (
                      <span key={`${mention}-${index}`}>
                        {index > 0 ? ', ' : ''}
                        <span lang="hi" className="font-medium text-ink-soft">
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
                    className="mt-1 inline-block text-xs text-accent-ink underline"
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
            <h2 id="assessment-heading" className="text-base font-bold text-ink">
              Decision support assessment
            </h2>
            <p className="mt-0.5 text-xs text-muted">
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
          {/*
            The ring is a COUNT, not a probability, and is drawn that way: the
            denominator is always rendered inside it and the caption names what is
            being counted. A bare percentage here would read as "chance of
            neuropathy", which this system does not compute and must never imply.
          */}
          <div className="grid gap-5 sm:grid-cols-[auto_minmax(0,1fr)] sm:items-center">
            <div className="flex justify-center sm:justify-start">
              <ProgressRing
                caption="Screening indicators supported by your description"
                label="Screening indicators supported"
                max={decision.max_assessable_score}
                value={decision.indicator_score}
              />
            </div>

            <div className="grid gap-3 sm:grid-cols-2">
              <div className="rounded-xl border border-line-soft bg-subtle p-4">
                <p className="text-xs font-medium uppercase tracking-wide text-muted">
                  Items addressed by your text
                </p>
                <p className="mt-1 text-2xl font-bold tabular-nums text-ink">
                  {decision.assessed_item_count}
                </p>
                <p className="mt-1 text-xs leading-relaxed text-muted">
                  positively supported or explicitly denied
                </p>
              </div>
              <div className="rounded-xl border border-warn-line bg-warn-tint p-4">
                <p className="text-xs font-medium uppercase tracking-wide text-warn-ink">
                  Items not addressed
                </p>
                <p className="mt-1 text-2xl font-bold tabular-nums text-warn-ink">
                  {decision.unassessed_item_count}
                </p>
                <p className="mt-1 text-xs leading-relaxed text-warn-ink">
                  these are <strong>not</strong> counted as &ldquo;no&rdquo;
                </p>
              </div>
            </div>
          </div>

          <div className="mt-4 rounded-lg border border-line p-4">
            <p className="text-sm font-semibold text-ink">{decision.category_label}</p>
            {decision.category_label_hi ? (
              <p lang="hi" className="text-sm font-semibold text-ink-soft">
                {decision.category_label_hi}
              </p>
            ) : null}
            {decision.evidence_strength_detail ? (
              <p className="mt-2 text-sm text-muted">{decision.evidence_strength_detail}</p>
            ) : null}
          </div>
        </div>
      </section>

      {/* -------------------------------------------------- recommendation */}
      <section aria-labelledby="recommendation-heading" className="card border-line">
        <div className="card-header bg-accent-tint">
          <h2 id="recommendation-heading" className="text-base font-bold text-accent-ink">
            Recommended next step
          </h2>
        </div>
        <div className="card-body">
          <p className="text-sm font-semibold text-ink">{decision.recommendation_label}</p>
          <p className="mt-2 text-sm leading-relaxed text-ink-soft">
            {decision.recommendation_text}
          </p>
          {decision.recommendation_text_hi ? (
            <p lang="hi" className="mt-3 border-t border-line-soft pt-3 text-sm leading-relaxed text-ink-soft">
              {decision.recommendation_text_hi}
            </p>
          ) : null}
        </div>
      </section>

      {/* -------------------------------------------------- indicator table */}
      <section aria-labelledby="indicators-heading" className="card">
        <div className="card-header">
          <div>
            <h2 id="indicators-heading" className="text-base font-bold text-ink">
              Screening indicators
            </h2>
            <p className="mt-0.5 text-xs text-muted">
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
                <tr key={indicator.key} className={indicator.fired ? 'bg-ok-tint/40' : ''}>
                  <td className="font-mono text-xs text-muted">
                    {indicator.instrument_item ?? '\u2014'}
                  </td>
                  <td>
                    <p className="font-medium text-ink">{indicator.label_en}</p>
                    {indicator.polarity === 'reverse' ? (
                      <p className="text-xs text-muted">reverse scored</p>
                    ) : null}
                    {indicator.blocked_reason ? (
                      <p className="mt-1 text-xs text-warn-ink">{indicator.blocked_reason}</p>
                    ) : null}
                  </td>
                  <td>
                    <StatusBadge status={indicator.status} />
                  </td>
                  <td className="text-right font-mono text-ink-soft">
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
                              <span className="text-ink-soft">
                                {String(match.label_en ?? match.concept_key ?? '')}
                              </span>
                              {mentions.length > 0 ? (
                                <span lang="hi" className="text-muted">
                                  {' '}
                                  &ldquo;{mentions.join('", "')}&rdquo;
                                </span>
                              ) : null}
                            </li>
                          );
                        })}
                      </ul>
                    ) : (
                      <span className="text-xs text-faint">&mdash;</span>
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
              <h2 id="modifiers-heading" className="text-base font-bold text-ink">
                Additional context
              </h2>
              <p className="mt-0.5 text-xs text-muted">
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
                    <p className="text-sm font-medium text-ink">
                      {modifier.label_en}
                      {modifier.escalates_recommendation ? (
                        <span className="badge ml-2 bg-warn-tint text-warn-ink">
                          raises urgency
                        </span>
                      ) : null}
                    </p>
                    <p className="text-sm text-muted">{modifier.note_en}</p>
                  </div>
                </li>
              ))}
            </ul>
          </div>
        </section>
      ) : null}

      {/* ------------------------------------------------ what this frames
          Placed above the limitations because it changes how the score should be
          read, rather than merely qualifying it. The instrument this ruleset
          derives from was built for people with diabetes, so the same indicator
          count means different things depending on whether the description
          established a diabetes history. Every sentence here comes from the
          versioned ruleset. */}
      {contextNotes.length > 0 ? (
        <section aria-labelledby="context-heading" className="card">
          <div className="card-header">
            <div>
              <h2 className="text-base font-bold text-ink" id="context-heading">
                How to read this result
              </h2>
              <p className="mt-0.5 text-xs text-muted">
                What the description did and did not establish.
              </p>
            </div>
          </div>
          <div className="card-body space-y-3">
            {contextNotes.map((note) => (
              <div
                className={`rounded-xl border px-4 py-3 ${
                  note.satisfied
                    ? 'border-line bg-subtle'
                    : 'border-warn-line bg-warn-tint'
                }`}
                key={note.key}
              >
                <div className="flex flex-wrap items-center gap-2">
                  <p
                    className={`text-sm font-semibold ${
                      note.satisfied ? 'text-ink' : 'text-warn-ink'
                    }`}
                  >
                    {note.label_en}
                  </p>
                  {/* Stated as a fact about the text, not as a judgement about the
                      person. "Not stated" is not "absent". */}
                  <span
                    className={`badge ${
                      note.satisfied
                        ? 'bg-surface text-ink-soft'
                        : 'bg-surface text-warn-ink'
                    }`}
                  >
                    {note.satisfied ? 'stated' : 'not stated'}
                  </span>
                </div>
                <p
                  className={`mt-1.5 text-sm leading-relaxed ${
                    note.satisfied ? 'text-ink-soft' : 'text-warn-ink'
                  }`}
                >
                  {note.note_en}
                </p>
              </div>
            ))}
          </div>
        </section>
      ) : null}

      {/* -------------------------------------------------- limitations */}
      {decision.limitations.length > 0 ? (
        <section aria-labelledby="limitations-heading" className="card border-warn-line">
          <div className="card-header bg-warn-tint">
            <h2 id="limitations-heading" className="text-base font-bold text-warn-ink">
              Limitations of this assessment
            </h2>
          </div>
          <div className="card-body">
            <ul className="space-y-2">
              {decision.limitations.map((limitation, index) => (
                <li key={index} className="flex gap-2 text-sm text-ink-soft">
                  <span aria-hidden="true" className="text-warn-ink">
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
