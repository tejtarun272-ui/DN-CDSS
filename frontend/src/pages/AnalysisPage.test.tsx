/**
 * Analysis page rendering tests.
 *
 * The assertions target the properties that carry clinical meaning: the score is
 * shown with its denominator, unaddressed items are visible and labelled as not
 * being negative answers, negated findings are marked, evidence keeps its source,
 * and no diagnostic language appears anywhere.
 */

import { beforeEach, describe, expect, it } from 'vitest';
import { screen, waitFor, within } from '@testing-library/react';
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
  // The presentation mode persists in localStorage, so it has to be reset between
  // tests or one test's researcher mode leaks into the next one's expectations.
  beforeEach(() => {
    window.localStorage.clear();
  });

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
    // Technical detail is researcher-only, and patient mode is the default, so the
    // test opts in the same way a reader would. ViewModeProvider reads this key on
    // init, so it must be set before the render.
    window.localStorage.setItem('dncdss.viewMode', 'researcher');
    renderAnalysis(buildAssessment());
    await screen.findByText(/decision support assessment/i);

    const user = userEvent.setup();
    await user.click(screen.getByRole('tab', { name: /technical detail/i }));

    expect(await screen.findByText(/reproducibility record/i)).toBeInTheDocument();
    expect(screen.getByText('abc123def456')).toBeInTheDocument();
    expect(screen.getByText(/pipeline telemetry/i)).toBeInTheDocument();
  });

  it('hides technical sections from a patient, and says so', async () => {
    window.localStorage.setItem('dncdss.viewMode', 'patient');
    renderAnalysis(buildAssessment());
    await screen.findByText(/decision support assessment/i);

    // Researcher-only sections are absent...
    expect(screen.queryByRole('tab', { name: /technical detail/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('tab', { name: /how it was produced/i })).not.toBeInTheDocument();
    // ...but the assessment and its evidence remain, and the omission is explained
    // rather than left as a mystery.
    expect(screen.getByRole('tab', { name: /assessment/i })).toBeInTheDocument();
    expect(screen.getByRole('tab', { name: /evidence/i })).toBeInTheDocument();
    expect(screen.getByText(/switch to researcher mode/i)).toBeInTheDocument();
  });

  it('never hides safety information behind a presentation mode', async () => {
    window.localStorage.setItem('dncdss.viewMode', 'patient');
    renderAnalysis(buildAssessment());
    await screen.findByText(/decision support assessment/i);

    // The care pathway and the non-diagnostic statement are not technical detail
    // and must survive in the most restricted mode.
    expect(await screen.findByText(/what to do next/i)).toBeInTheDocument();
    expect(screen.getByText(/does not diagnose any condition/i)).toBeInTheDocument();
  });

  it('separates neuropathic features from a diabetes-associated cause', async () => {
    // The instrument this ruleset derives from was built for people with diabetes,
    // so an unstated diabetes history changes how the score should be read. The
    // engine has always computed this; it used to be discarded before rendering.
    renderAnalysis(buildAssessment());
    await screen.findByText(/decision support assessment/i);

    expect(await screen.findByText(/how to read this result/i)).toBeInTheDocument();
    expect(
      screen.getByText(/compatible with neuropathic features/i),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/not evidence of diabetes-associated neuropathy/i),
    ).toBeInTheDocument();
    // "not stated" is a fact about the text, never a claim about the person.
    expect(screen.getByText('not stated')).toBeInTheDocument();
  });

  it('omits the framing section for assessments that predate it', async () => {
    // Rows created before context notes were persisted genuinely have none, and
    // inventing one retrospectively would attribute today's ruleset to an older run.
    const legacy = buildAssessment();
    renderAnalysis({
      ...legacy,
      decision: { ...legacy.decision!, context_notes: [] },
    });
    await screen.findByText(/decision support assessment/i);
    expect(screen.queryByText(/how to read this result/i)).not.toBeInTheDocument();
  });

  it('offers the depth control here, where it actually applies', async () => {
    // It was removed from the application header, which implied a global scope it
    // never had. Removing it outright would have stranded the researcher-only
    // sections, so it has to be reachable from this page.
    renderAnalysis(buildAssessment());
    await screen.findByText(/decision support assessment/i);

    const control = screen.getByRole('group', { name: /presentation mode/i });
    expect(control).toBeInTheDocument();

    // The accessible name carries both the full and short label, because jsdom
    // applies no CSS and the responsive spans are therefore both present.
    const user = userEvent.setup();
    await user.click(within(control).getByRole('button', { name: /researcher/i }));
    expect(await screen.findByRole('tab', { name: /technical detail/i })).toBeInTheDocument();
  });
});
