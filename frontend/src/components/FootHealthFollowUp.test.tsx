/**
 * Foot-health follow-up and next-steps pathway tests.
 *
 * The clinically important assertion in this file is that "Not sure" scores as
 * neither present nor absent. Treating uncertainty as presence inflates the
 * evidence count; treating it as absence discards real information. Both are
 * plausible one-line mistakes, so both are pinned.
 *
 * The rest guard the honesty framing: questions must come from the ruleset rather
 * than from this component, the panel must not claim to examine anyone, and the
 * pathway must not invent advice or promote itself above a red flag.
 */

import { describe, expect, it } from 'vitest';
import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

import { countSupportingAnswers, FootHealthFollowUp } from './FootHealthFollowUp';
import { buildPathway, NextSteps } from './NextSteps';
import { buildAssessment, renderWithProviders } from '@/test/utils';
import type { Decision, Indicator, RedFlag } from '@/lib/types';

function indicator(overrides: Partial<Indicator> = {}): Indicator {
  return {
    key: 'numbness_legs_feet',
    instrument_item: 1,
    label_en: 'Numbness in the legs and/or feet',
    label_hi: null,
    points: 1,
    awarded_points: 0,
    polarity: 'positive',
    fired: false,
    status: 'not_addressed',
    matched_concepts: [],
    blocked_reason: null,
    rationale: null,
    ...overrides,
  };
}

function redFlag(overrides: Partial<RedFlag> = {}): RedFlag {
  return {
    key: 'foot_wound',
    label_en: 'Open wound on the foot',
    label_hi: null,
    detail_en: 'An open foot wound is usually assessed without delay.',
    source_url: null,
    matched_concepts: [],
    matched_mentions: [],
    ...overrides,
  };
}

/** A decision built from the shared fixture, with fields overridden. */
function decision(overrides: Partial<Decision> = {}): Decision {
  const base = buildAssessment().decision;
  if (!base) throw new Error('fixture must contain a decision');
  return { ...base, ...overrides };
}

describe('countSupportingAnswers', () => {
  it('counts a yes on a positive item as supporting evidence', () => {
    const result = countSupportingAnswers([indicator()], { numbness_legs_feet: 'yes' });
    expect(result).toEqual({ supporting: 1, denied: 0, unsure: 0 });
  });

  it('counts a no as answered but not supporting', () => {
    const result = countSupportingAnswers([indicator()], { numbness_legs_feet: 'no' });
    expect(result).toEqual({ supporting: 0, denied: 1, unsure: 0 });
  });

  it('treats "not sure" as neither present nor absent', () => {
    // The clinical crux. Uncertainty must not inflate the count, and must not be
    // silently folded into "no" either.
    const result = countSupportingAnswers([indicator()], { numbness_legs_feet: 'unsure' });
    expect(result).toEqual({ supporting: 0, denied: 0, unsure: 1 });
  });

  it('ignores items with no answer at all', () => {
    expect(countSupportingAnswers([indicator()], {})).toEqual({
      supporting: 0,
      denied: 0,
      unsure: 0,
    });
  });

  it('scores a reverse-polarity item on "no"', () => {
    // A reverse item is phrased as something expected to be present, so its
    // absence is the finding.
    const reverse = indicator({ key: 'can_feel_feet', polarity: 'reverse' });
    expect(countSupportingAnswers([reverse], { can_feel_feet: 'no' }).supporting).toBe(1);
    expect(countSupportingAnswers([reverse], { can_feel_feet: 'yes' }).denied).toBe(1);
  });
});

describe('FootHealthFollowUp', () => {
  it('asks only the items the description left unaddressed', () => {
    renderWithProviders(
      <FootHealthFollowUp
        decision={decision({
          indicators: [
            indicator({ key: 'open', status: 'not_addressed', label_en: 'Open item' }),
            indicator({ key: 'done', status: 'supported', label_en: 'Already supported item' }),
            indicator({ key: 'denied', status: 'explicitly_denied', label_en: 'Denied item' }),
          ],
        })}
      />,
    );
    // Re-asking something the text already settled would be noise, and would
    // invite a contradiction between the description and the answers.
    expect(screen.getByText(/open item\?/i)).toBeInTheDocument();
    expect(screen.queryByText(/already supported item/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/denied item/i)).not.toBeInTheDocument();
  });

  it('renders nothing when every item was already addressed', () => {
    const { container } = renderWithProviders(
      <FootHealthFollowUp
        decision={decision({ indicators: [indicator({ status: 'supported' })] })}
      />,
    );
    expect(container).toBeEmptyDOMElement();
  });

  it('states that it is not a clinical examination', () => {
    renderWithProviders(<FootHealthFollowUp decision={decision({ indicators: [indicator()] })} />);
    expect(screen.getByText(/not a clinical examination/i)).toBeInTheDocument();
    expect(screen.getByText(/monofilament or tuning fork/i)).toBeInTheDocument();
  });

  it('discloses that answers are not saved', () => {
    renderWithProviders(<FootHealthFollowUp decision={decision({ indicators: [indicator()] })} />);
    expect(screen.getByText(/not saved with this assessment/i)).toBeInTheDocument();
  });

  it('traces each question back to its questionnaire item', () => {
    renderWithProviders(
      <FootHealthFollowUp decision={decision({ indicators: [indicator({ instrument_item: 4 })] })} />,
    );
    expect(screen.getByText(/questionnaire item 4/i)).toBeInTheDocument();
  });

  it('keeps the tally separate from the stored assessment score', async () => {
    const user = userEvent.setup();
    renderWithProviders(<FootHealthFollowUp decision={decision({ indicators: [indicator()] })} />);

    await user.click(screen.getByRole('button', { name: 'Yes' }));

    const status = await screen.findByRole('status');
    // Conditional wording, and an explicit statement that the result above stands.
    expect(status).toHaveTextContent(/would add 1 further indicator/i);
    expect(status).toHaveTextContent(/stored assessment above is unchanged/i);
  });

  it('lets a mis-tapped answer be cleared back to unanswered', async () => {
    const user = userEvent.setup();
    renderWithProviders(<FootHealthFollowUp decision={decision({ indicators: [indicator()] })} />);

    const yes = screen.getByRole('button', { name: 'Yes' });
    await user.click(yes);
    expect(yes).toHaveAttribute('aria-pressed', 'true');

    await user.click(yes);
    expect(yes).toHaveAttribute('aria-pressed', 'false');
    // With nothing answered, the tally panel disappears entirely.
    expect(screen.queryByRole('status')).not.toBeInTheDocument();
  });
});

describe('buildPathway', () => {
  it('promotes care-seeking to the first step when red flags are present', () => {
    const steps = buildPathway(decision({ red_flags: [redFlag()] }));
    expect(steps[0]?.tone).toBe('urgent');
    expect(steps[0]?.title).toMatch(/seek medical attention promptly/i);
    expect(steps[0]?.body).toContain('Open wound on the foot');
  });

  it('leads with the ruleset recommendation when there are no red flags', () => {
    const steps = buildPathway(
      decision({ red_flags: [], recommendation_label: 'Arrange a clinical review' }),
    );
    expect(steps[0]?.title).toBe('Arrange a clinical review');
    expect(steps.every((step) => step.tone !== 'urgent')).toBe(true);
  });

  it('uses the ruleset wording verbatim rather than inventing advice', () => {
    const steps = buildPathway(
      decision({
        red_flags: [],
        recommendation_label: 'Custom label',
        recommendation_text: 'Custom guidance authored in the ruleset.',
      }),
    );
    expect(steps[0]?.body).toBe('Custom guidance authored in the ruleset.');
  });

  it('mentions unaddressed items only when there are some', () => {
    const withGaps = buildPathway(decision({ red_flags: [], unassessed_item_count: 3 }));
    expect(withGaps.some((step) => /not covered/i.test(step.title))).toBe(true);

    const complete = buildPathway(decision({ red_flags: [], unassessed_item_count: 0 }));
    expect(complete.some((step) => /not covered/i.test(step.title))).toBe(false);
  });
});

describe('NextSteps', () => {
  it('never names a medication or a dose', () => {
    renderWithProviders(<NextSteps decision={decision({ red_flags: [redFlag()] })} />);
    const text = (document.body.textContent ?? '').toLowerCase();
    for (const forbidden of ['mg', 'dose', 'tablet', 'prescribe', 'medication for']) {
      expect(text).not.toContain(forbidden);
    }
  });

  it('states that it does not diagnose', () => {
    renderWithProviders(<NextSteps decision={decision()} />);
    expect(screen.getByText(/does not diagnose any condition/i)).toBeInTheDocument();
  });

  it('numbers the steps so the order is unambiguous', () => {
    renderWithProviders(<NextSteps decision={decision({ red_flags: [] })} />);
    expect(screen.getByText('01')).toBeInTheDocument();
    expect(screen.getByText('02')).toBeInTheDocument();
  });
});
