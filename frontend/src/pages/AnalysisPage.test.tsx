/**
 * Analysis page rendering tests.
 *
 * The assertions target the properties that carry clinical meaning: the score is
 * shown with its denominator, unaddressed items are visible and labelled as not
 * being negative answers, negated findings are marked, evidence keeps its source,
 * and no diagnostic language appears anywhere.
 */

import { describe, expect, it } from 'vitest';
import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Route, Routes } from 'react-router-dom';

import { AnalysisPage } from './AnalysisPage';
import { buildAssessment, renderWithProviders } from '@/test/utils';

const ASSESSMENT_ID = '11111111-2222-3333-4444-555555555555';

/**
 * The page reads its id from `useParams`, so it must be mounted inside a matching
 * `<Route>` - rendering it bare would leave the id empty and disable the query.
 */
function renderAnalysis(body: unknown, status = 200) {
  return renderWithProviders(
    <Routes>
      <Route path="analysis/:id" element={<AnalysisPage />} />
    </Routes>,
    {
      route: `/analysis/${ASSESSMENT_ID}`,
      responses: [
        { match: '/api/meta', body: { app_name: 'Test', app_short_name: 'T' } },
        { match: `/api/assessment/${ASSESSMENT_ID}`, status, body },
      ],
    },
  );
}

describe('AnalysisPage', () => {
  it('renders the indicator score with its denominator and unaddressed count', async () => {
    renderAnalysis(buildAssessment());

    expect(await screen.findByText(/decision support assessment/i)).toBeInTheDocument();
    // 1 of 13, never a bare "1". The score is now drawn as a ring gauge, which
    // renders the denominator inside it as "of 13" - the guarantee under test is
    // that the denominator is present at all, so a count can never be mistaken
    // for a probability.
    expect(screen.getByText('of 13')).toBeInTheDocument();
    // The ring also exposes the pair to assistive tech as a single label.
    expect(
      screen.getByRole('img', { name: /screening indicators supported: 1 of 13/i }),
    ).toBeInTheDocument();
    expect(screen.getByText(/items not addressed/i)).toBeInTheDocument();
    expect(screen.getByText('12')).toBeInTheDocument();
    // The phrase is split by a <strong>, so assert on the rendered document text.
    expect(document.body.textContent).toContain('not');
    expect(document.body.textContent).toContain('counted as');
  });

  it('never uses diagnostic language', async () => {
    renderAnalysis(buildAssessment());
    await screen.findByText(/decision support assessment/i);

    const text = document.body.textContent?.toLowerCase() ?? '';
    for (const forbidden of [
      'you have diabetic neuropathy',
      'you definitely have',
      'diagnosis is',
      'confirmed neuropathy',
    ]) {
      expect(text).not.toContain(forbidden);
    }
  });

  it('highlights extracted mentions in the original text', async () => {
    renderAnalysis(buildAssessment());
    await screen.findByText(/your description, with detected mentions/i);

    const marks = document.querySelectorAll('mark');
    expect(marks.length).toBe(2);
    expect([...marks].map((mark) => mark.textContent)).toEqual(['पैरों', 'जलन']);
  });

  it('marks a negated symptom as denied rather than dropping it', async () => {
    const assessment = buildAssessment();
    const [location, burning] = assessment.entities;
    if (!location || !burning) throw new Error('fixture entities missing');

    renderAnalysis({
      ...assessment,
      entities: [location, { ...burning, is_negated: true, negation_cue: 'नहीं है' }],
      symptoms: [{ ...assessment.symptoms[0]!, is_negated: true }],
    });

    await screen.findByText(/your description, with detected mentions/i);
    const user = userEvent.setup();
    await user.click(screen.getByRole('tab', { name: /what was detected/i }));

    expect(await screen.findByText(/detected as denied in your text/i)).toBeInTheDocument();
    expect(screen.getByText(/deliberately excluded from scoring/i)).toBeInTheDocument();
  });

  it('shows evidence with its source organisation and link', async () => {
    renderAnalysis(buildAssessment());
    await screen.findByText(/decision support assessment/i);

    const user = userEvent.setup();
    await user.click(screen.getByRole('tab', { name: /evidence/i }));

    expect(
      await screen.findByText(/burning pain in the legs and feet as a screening indicator/i),
    ).toBeInTheDocument();
    // The organisation appears both as the source name and inside its citation.
    expect((await screen.findAllByText(/university of michigan/i)).length).toBeGreaterThan(0);
    const links = screen.getAllByRole('link', { name: /medresearch\.umich\.edu/i });
    expect(links.length).toBeGreaterThan(0);
    expect(links[0]).toHaveAttribute('target', '_blank');
    expect(links[0]).toHaveAttribute('rel', expect.stringContaining('noopener'));
  });

  it('states plainly when no evidence passed the relevance threshold', async () => {
    renderAnalysis({ ...buildAssessment(), evidence: [] });
    await screen.findByText(/decision support assessment/i);

    const user = userEvent.setup();
    await user.click(screen.getByRole('tab', { name: /evidence/i }));

    expect(await screen.findByText(/no supporting evidence reached/i)).toBeInTheDocument();
  });

  it('renders an error state with a retry action when the fetch fails', async () => {
    renderAnalysis(
      { error: { code: 'not_found', message: 'The requested record was not found.' } },
      404,
    );

    await waitFor(() =>
      expect(screen.getByRole('alert')).toHaveTextContent(/not found/i),
    );
    expect(screen.getByRole('link', { name: /start a new assessment/i })).toBeInTheDocument();
  });

  it('exposes the reproducibility record in the technical tab', async () => {
    renderAnalysis(buildAssessment());
    await screen.findByText(/decision support assessment/i);

    const user = userEvent.setup();
    await user.click(screen.getByRole('tab', { name: /technical detail/i }));

    expect(await screen.findByText(/reproducibility record/i)).toBeInTheDocument();
    expect(screen.getByText('abc123def456')).toBeInTheDocument();
    expect(screen.getByText(/pipeline telemetry/i)).toBeInTheDocument();
  });
});
