/**
 * "What should I do next?" - the assessment turned into an ordered pathway.
 *
 * Where the content comes from
 * ---------------------------
 * Every step is derived from the decision payload the ruleset produced. The
 * headline action is `recommendation_label` / `recommendation_text`, authored in
 * `knowledge/rules/decision_rules.yaml` and reviewed as clinical guidance. This
 * component sequences and frames that guidance; it does not write any of its own.
 *
 * The one thing it decides is ORDER, and it does so on a single rule: when the
 * engine reported red flags, care-seeking is promoted to step 1 and everything
 * else follows. That ordering is presentational, and the red-flag panel above it
 * still carries the authoritative wording.
 *
 * What it deliberately does not do
 * -------------------------------
 * * It never invents advice. There is no hardcoded "drink water, exercise more"
 *   list, because none of that came from the knowledge base.
 * * It never names a medication, a dose, or a test to request.
 * * It never states or implies a diagnosis. The language is about evaluation and
 *   monitoring, which is what a screening instrument can support.
 */

import { Link } from 'react-router-dom';

import type { Decision } from '@/lib/types';

interface Step {
  title: string;
  body: string;
  /** Optional in-app destination for this step. */
  to?: string;
  toLabel?: string;
  tone: 'urgent' | 'primary' | 'neutral';
}

/**
 * Build the pathway from the decision.
 *
 * Exported for testing: the ordering rule is the only logic here, and it is worth
 * asserting directly rather than through the DOM.
 */
export function buildPathway(decision: Decision): Step[] {
  const steps: Step[] = [];
  const hasRedFlags = decision.red_flags.length > 0;

  // Red flags outrank the indicator count, so they lead.
  if (hasRedFlags) {
    steps.push({
      title: 'Seek medical attention promptly',
      body:
        'Your description mentions findings that are usually assessed without delay: ' +
        `${decision.red_flags.map((flag) => flag.label_en).join(', ')}. ` +
        'Contact a clinician or attend a facility rather than waiting for a routine appointment.',
      to: '/care',
      toLabel: 'Find care nearby',
      tone: 'urgent',
    });
  }

  // The ruleset's own recommendation, verbatim.
  steps.push({
    title: decision.recommendation_label,
    body: decision.recommendation_text,
    ...(hasRedFlags ? {} : { to: '/care', toLabel: 'Find care nearby' }),
    tone: hasRedFlags ? 'neutral' : 'primary',
  });

  // Only offered when the text genuinely left instrument items unanswered, and
  // phrased as "describe more", never as "the system needs data".
  if (decision.unassessed_item_count > 0) {
    steps.push({
      title: 'Describe anything that was not covered',
      body:
        `${decision.unassessed_item_count} of the screening questionnaire's items were not ` +
        'addressed by your description. They are not counted as "no" - they are simply ' +
        'unknown. Mentioning them, if they apply, gives a clinician more to work with.',
      tone: 'neutral',
    });
  }

  steps.push({
    title: 'Keep track of how symptoms change',
    body:
      'Note when symptoms occur, whether they are spreading, and whether anything makes them ' +
      'better or worse. A record of change over time is more useful to a clinician than a ' +
      'single description.',
    to: '/history',
    toLabel: 'View your assessment history',
    tone: 'neutral',
  });

  steps.push({
    title: 'Reassess if anything worsens',
    body:
      'Return and describe your symptoms again if they intensify, spread, or if a wound, ' +
      'colour change or swelling appears. A new description produces a fresh assessment.',
    to: '/assessment',
    toLabel: 'Start a new assessment',
    tone: 'neutral',
  });

  return steps;
}

const TONE_STYLES: Record<Step['tone'], { ring: string; index: string }> = {
  urgent: {
    ring: 'border-danger-line bg-danger-tint',
    index: 'bg-danger-ink text-surface',
  },
  primary: {
    ring: 'border-line bg-accent-tint',
    index: 'bg-accent text-on-accent',
  },
  neutral: {
    ring: 'border-line-soft bg-surface',
    index: 'bg-subtle text-ink-soft',
  },
};

export function NextSteps({ decision }: { decision: Decision }) {
  const steps = buildPathway(decision);

  return (
    <section aria-labelledby="next-steps-heading" className="card">
      <div className="card-header">
        <div>
          <h2 className="text-base font-bold text-ink" id="next-steps-heading">
            What to do next
          </h2>
          <p className="mt-0.5 text-xs leading-relaxed text-muted">
            Sequenced from the decision-support result. The recommended action is the one authored
            in the active ruleset, not advice generated here.
          </p>
        </div>
      </div>
      <div className="card-body">
        <ol className="space-y-3">
          {steps.map((step, index) => {
            const styles = TONE_STYLES[step.tone];
            return (
              <li
                className={`animate-enter relative rounded-xl border p-4 ${styles.ring}`}
                key={step.title}
                style={{ '--delay': `${index * 70}ms` } as React.CSSProperties}
              >
                <div className="flex gap-3.5">
                  <span
                    aria-hidden="true"
                    className={`grid h-7 w-7 shrink-0 place-items-center rounded-lg text-xs font-bold tabular-nums ${styles.index}`}
                  >
                    {String(index + 1).padStart(2, '0')}
                  </span>
                  <div className="min-w-0">
                    <h3
                      className={`text-sm font-semibold ${
                        step.tone === 'urgent' ? 'text-danger-ink' : 'text-ink'
                      }`}
                    >
                      {step.title}
                    </h3>
                    <p
                      className={`mt-1 text-sm leading-relaxed ${
                        step.tone === 'urgent' ? 'text-danger-ink' : 'text-muted'
                      }`}
                    >
                      {step.body}
                    </p>
                    {step.to && step.toLabel ? (
                      <Link
                        className="mt-2.5 inline-flex items-center gap-1.5 text-sm font-semibold text-accent-ink hover:underline"
                        to={step.to}
                      >
                        {step.toLabel}
                        <svg
                          aria-hidden="true"
                          className="h-3.5 w-3.5"
                          fill="none"
                          stroke="currentColor"
                          strokeLinecap="round"
                          strokeLinejoin="round"
                          strokeWidth="2"
                          viewBox="0 0 24 24"
                        >
                          <path d="M5 12h14M13 6l6 6-6 6" />
                        </svg>
                      </Link>
                    ) : null}
                  </div>
                </div>
              </li>
            );
          })}
        </ol>

        <p className="mt-4 border-t border-line-soft pt-3 text-xs leading-relaxed text-muted">
          These steps are about seeking and tracking assessment. This prototype does not diagnose
          any condition and does not recommend or adjust any medication.
        </p>
      </div>
    </section>
  );
}
