/**
 * Diabetic foot health: structured follow-up on what the description left out.
 *
 * Where the questions come from
 * ----------------------------
 * Not from a list written here. They are the screening instrument's own items that
 * the free-text analysis reported as ``not_addressed`` - i.e. the questionnaire
 * questions the patient's description did not answer either way. That has three
 * consequences worth stating:
 *
 * * no clinical question is hardcoded in the frontend; change the ruleset in
 *   `knowledge/rules/decision_rules.yaml` and these questions change with it;
 * * the questions are always relevant, because an item already supported or
 *   explicitly denied by the text is never asked again;
 * * each answer maps to a real instrument item, so the effect of answering is
 *   explainable rather than a black box.
 *
 * Four answer states, not two
 * --------------------------
 * ``yes`` / ``no`` / ``unsure`` / unanswered are distinct, and collapsing them
 * would be a clinical error. "Not sure" is not "no": a patient who cannot tell
 * whether sensation is reduced has given real information, and it must not be
 * scored as absence. Unanswered stays unanswered.
 *
 * What this is NOT
 * ---------------
 * It is not a clinical examination and does not claim to be. Reduced sensation is
 * established with a monofilament or tuning fork by a clinician; this only records
 * what the patient reports about themselves, and the copy says so.
 *
 * Persistence, stated plainly
 * --------------------------
 * Answers live in component state and are NOT saved with the assessment. Storing
 * them would need a schema change and would make the stored assessment a mixture
 * of extracted and self-reported data, which the current API contract does not
 * model. Rather than persist it quietly and blur that line, the panel tells the
 * user the answers are exploratory and disappear on reload.
 */

import { useMemo, useState } from 'react';

import type { Decision, Indicator } from '@/lib/types';

type Answer = 'yes' | 'no' | 'unsure';

const ANSWER_LABELS: Array<{ value: Answer; label: string }> = [
  { value: 'yes', label: 'Yes' },
  { value: 'no', label: 'No' },
  { value: 'unsure', label: 'Not sure' },
];

/**
 * Turn an instrument item into a question a patient can answer.
 *
 * The ruleset stores items as statements ("Numbness in the legs and/or feet"), so
 * they are framed as a question without rewording the clinical content itself.
 */
function questionFor(indicator: Indicator): string {
  const label = indicator.label_en.trim();
  const lowered = label.charAt(0).toLowerCase() + label.slice(1);
  return `Do you have ${lowered}?`;
}

/**
 * Count answers that would add screening evidence.
 *
 * Only `yes` on a positively-scored item counts, and only for items the text left
 * unaddressed. `unsure` deliberately contributes nothing: treating uncertainty as
 * presence would inflate the count, and treating it as absence would discard it.
 *
 * Exported for testing, because this is the one place a scoring mistake could
 * misrepresent the result.
 */
export function countSupportingAnswers(
  indicators: Indicator[],
  answers: Record<string, Answer>,
): { supporting: number; denied: number; unsure: number } {
  let supporting = 0;
  let denied = 0;
  let unsure = 0;
  for (const indicator of indicators) {
    const answer = answers[indicator.key];
    if (!answer) continue;
    if (answer === 'unsure') {
      unsure += 1;
      continue;
    }
    // `reverse`-polarity items score when the answer is "no" (e.g. an item
    // phrased as an ability that is expected to be present).
    const scores = indicator.polarity === 'reverse' ? answer === 'no' : answer === 'yes';
    if (scores) supporting += 1;
    else denied += 1;
  }
  return { supporting, denied, unsure };
}

export function FootHealthFollowUp({ decision }: { decision: Decision }) {
  const [answers, setAnswers] = useState<Record<string, Answer>>({});

  // Only items the description left genuinely open. An item already supported or
  // denied by the text is not re-asked.
  const openItems = useMemo(
    () => decision.indicators.filter((indicator) => indicator.status === 'not_addressed'),
    [decision.indicators],
  );

  const tally = useMemo(() => countSupportingAnswers(openItems, answers), [openItems, answers]);
  const answeredCount = Object.keys(answers).length;

  if (openItems.length === 0) {
    return null;
  }

  return (
    <section aria-labelledby="foot-health-heading" className="card">
      <div className="card-header">
        <div>
          <h2 className="text-base font-bold text-ink" id="foot-health-heading">
            Diabetic foot health follow-up
          </h2>
          <p className="mt-0.5 text-xs leading-relaxed text-muted">
            {openItems.length} question{openItems.length === 1 ? '' : 's'} from the screening
            questionnaire that your description did not answer. Answering is optional.
          </p>
        </div>
      </div>

      <div className="card-body space-y-4">
        {/*
          Stated before the questions, not after: the reader should know what this
          is before they start answering.
        */}
        <div className="rounded-xl border border-line-soft bg-subtle p-3.5">
          <p className="text-xs leading-relaxed text-muted">
            These record <strong className="text-ink-soft">what you report about yourself</strong>.
            They are not a clinical examination &mdash; reduced sensation is established by a
            clinician using a monofilament or tuning fork, which no app can do. Your answers are
            not saved with this assessment and will disappear if you reload the page.
          </p>
        </div>

        <ul className="space-y-2.5">
          {openItems.map((indicator) => {
            const current = answers[indicator.key];
            return (
              <li
                className="rounded-xl border border-line-soft p-3.5"
                key={indicator.key}
              >
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="min-w-0">
                    <p className="text-sm font-medium text-ink">{questionFor(indicator)}</p>
                    {indicator.label_hi ? (
                      <p className="mt-0.5 text-xs text-muted" lang="hi">
                        {indicator.label_hi}
                      </p>
                    ) : null}
                    {/* Traceability: which instrument item this maps to. */}
                    {indicator.instrument_item !== null ? (
                      <p className="mt-1 text-[11px] text-faint">
                        Questionnaire item {indicator.instrument_item}
                      </p>
                    ) : null}
                  </div>

                  <div
                    aria-label={questionFor(indicator)}
                    className="flex shrink-0 gap-1 rounded-lg border border-line bg-subtle p-1"
                    role="group"
                  >
                    {ANSWER_LABELS.map((option) => {
                      const isActive = current === option.value;
                      return (
                        <button
                          aria-pressed={isActive}
                          className={`rounded-md px-2.5 py-1.5 text-xs font-semibold transition-colors ${
                            isActive
                              ? 'bg-surface text-accent-ink shadow-sm'
                              : 'text-muted hover:text-ink'
                          }`}
                          key={option.value}
                          onClick={() =>
                            setAnswers((current_answers) => {
                              const next = { ...current_answers };
                              // Pressing the active choice clears it, so a
                              // mis-tap can be undone back to "unanswered".
                              if (next[indicator.key] === option.value) {
                                delete next[indicator.key];
                              } else {
                                next[indicator.key] = option.value;
                              }
                              return next;
                            })
                          }
                          type="button"
                        >
                          {option.label}
                        </button>
                      );
                    })}
                  </div>
                </div>
              </li>
            );
          })}
        </ul>

        {/*
          The tally is kept strictly separate from the stored assessment score. It
          says what the answers "would add", in a panel of its own, so nobody reads
          it as the official result.
        */}
        {answeredCount > 0 ? (
          <div className="rounded-xl border border-line bg-accent-tint p-4" role="status">
            <p className="text-sm font-semibold text-accent-ink">
              If reported to a clinician, your answers would add {tally.supporting} further
              indicator{tally.supporting === 1 ? '' : 's'} of screening evidence.
            </p>
            <dl className="mt-2.5 flex flex-wrap gap-x-5 gap-y-1 text-xs text-accent-ink">
              <div className="flex gap-1.5">
                <dt className="opacity-75">Answered yes, scoring</dt>
                <dd className="font-semibold tabular-nums">{tally.supporting}</dd>
              </div>
              <div className="flex gap-1.5">
                <dt className="opacity-75">Answered, not scoring</dt>
                <dd className="font-semibold tabular-nums">{tally.denied}</dd>
              </div>
              <div className="flex gap-1.5">
                <dt className="opacity-75">Not sure</dt>
                <dd className="font-semibold tabular-nums">{tally.unsure}</dd>
              </div>
            </dl>
            <p className="mt-2.5 text-xs leading-relaxed text-accent-ink/85">
              &ldquo;Not sure&rdquo; is counted as neither present nor absent, because it is neither.
              The stored assessment above is unchanged: it reflects only what your description
              supported.
            </p>
          </div>
        ) : null}
      </div>
    </section>
  );
}
