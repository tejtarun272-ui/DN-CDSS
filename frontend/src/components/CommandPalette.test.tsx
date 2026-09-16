/**
 * Command palette tests.
 *
 * The palette is a keyboard surface first, so most of these assert keyboard and
 * ARIA behaviour rather than appearance: a palette that looks right but strands a
 * screen reader or a keyboard user is not working.
 *
 * Two guards exist specifically to keep it honest:
 * - opening with an empty query must not call the network and must not show a
 *   "recent" or "suggested" list, because there is no such data;
 * - a query with no matches must say so rather than showing near-misses.
 */

import { beforeEach, describe, expect, it } from 'vitest';
import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Route, Routes, useLocation } from 'react-router-dom';

import { CommandPalette } from './CommandPalette';
import { buildMeta, mockFetch, renderWithProviders, type MockResponse } from '@/test/utils';

/** Echoes the current URL so navigation can be asserted exactly. */
function LocationEcho() {
  const location = useLocation();
  return <p data-testid="location">{`${location.pathname}${location.search}`}</p>;
}

function Harness() {
  return (
    <>
      <CommandPalette />
      <LocationEcho />
      <Routes>
        <Route path="/" element={<p>home body</p>} />
        <Route path="/assessment" element={<p>assessment body</p>} />
        <Route path="/history" element={<p>history body</p>} />
        <Route path="/evidence" element={<p>evidence body</p>} />
        <Route path="/analysis/:id" element={<p>analysis body</p>} />
      </Routes>
    </>
  );
}

const DOCUMENT = {
  id: 1,
  doc_key: 'mnsi_scoring',
  title: 'Michigan Neuropathy Screening Instrument scoring',
  category: 'instrument',
  summary: null,
  language: 'en',
  source: {
    organization: 'University of Michigan',
    title: 'MNSI scoring instructions',
    url: 'https://example.org/mnsi',
    type: 'instrument_documentation',
    citation: null,
    identifier: null,
    publication_year: null,
    retrieved_at: null,
    license_note: null,
  },
  corpus_version: '2026.09.1',
  chunk_count: 3,
  related_concepts: ['symptom.burning'],
};

const CONCEPT = {
  concept_key: 'symptom.burning',
  entity_type: 'SYMPTOM',
  label_en: 'Burning sensation',
  label_hi: 'जलन',
  semantic_group: 'sensory_positive',
  description: null,
  is_matchable: true,
  variant_count: 7,
  variants_by_language: { hindi: 4, english: 3 },
};

const ASSESSMENT_ROW = {
  id: 'aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee',
  created_at: '2026-09-15T10:00:00Z',
  status: 'completed',
  detected_language: 'hindi',
  input_char_count: 21,
  input_preview: 'मेरे पैरों में जलन है',
  symptom_count: 1,
  evidence_count: 1,
  indicator_score: 1,
  max_assessable_score: 13,
  evidence_strength: 'limited',
  category_label: 'Few indicators',
  red_flag_count: 0,
  processing_ms: 30,
  input_method: 'text',
};

/**
 * Route order matters: the mock matches on substring, so `/knowledge/concepts`
 * has to come before `/knowledge` or the concept request would be answered with a
 * page of documents.
 */
function responses(
  options: { documents?: unknown[]; concepts?: unknown[]; assessments?: unknown[] } = {},
): MockResponse[] {
  return [
    { match: '/meta', body: buildMeta() },
    { match: '/knowledge/concepts', body: options.concepts ?? [CONCEPT] },
    {
      match: '/knowledge',
      body: { items: options.documents ?? [DOCUMENT], total: 1, limit: 5, offset: 0 },
    },
    {
      match: '/assessment',
      body: { items: options.assessments ?? [ASSESSMENT_ROW], total: 1, limit: 5, offset: 0 },
    },
  ];
}

/** Renders the harness and hands back the fetch stub so calls can be inspected. */
function setup(options: Parameters<typeof responses>[0] = {}) {
  const fetchMock = mockFetch(responses(options));
  renderWithProviders(<Harness />);
  return { fetchMock, user: userEvent.setup() };
}

/** The shortcut is registered on `window`, so it is dispatched there. */
function pressShortcut() {
  fireEvent.keyDown(window, { key: 'k', ctrlKey: true });
}

function openPalette() {
  return screen.findByRole('dialog', { name: /command palette/i });
}

function requestedUrls(fetchMock: { mock: { calls: unknown[][] } }): string[] {
  return fetchMock.mock.calls.map((call) => String(call[0]));
}

describe('CommandPalette', () => {
  beforeEach(() => {
    window.localStorage.clear();
  });

  it('opens on Ctrl-K and closes on Escape', async () => {
    setup();

    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();

    pressShortcut();
    expect(await openPalette()).toBeInTheDocument();

    fireEvent.keyDown(window, { key: 'Escape' });
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
  });

  it('returns focus to the trigger when dismissed', async () => {
    const { user } = setup();

    const trigger = screen.getByRole('button', { name: /open the command palette/i });
    await user.click(trigger);
    await openPalette();

    // Focus moves into the search field on open.
    expect(screen.getByRole('combobox')).toHaveFocus();

    fireEvent.keyDown(window, { key: 'Escape' });
    await waitFor(() => expect(trigger).toHaveFocus());
  });

  it('shows pages with an empty query and requests nothing to do it', async () => {
    const { fetchMock } = setup();

    pressShortcut();
    await openPalette();

    expect(screen.getAllByRole('option').length).toBeGreaterThan(0);
    expect(screen.getByRole('option', { name: /history/i })).toBeInTheDocument();

    // No invented "recent items": with nothing typed, only pages are offered.
    expect(screen.queryByText('Your assessments')).not.toBeInTheDocument();
    expect(screen.queryByText('Knowledge base')).not.toBeInTheDocument();

    // `/meta` belongs to the provider stack. Nothing else should have been asked
    // for, because an empty palette has no query to answer.
    const urls = requestedUrls(fetchMock);
    expect(urls.some((url) => url.includes('/knowledge'))).toBe(false);
    expect(urls.some((url) => url.includes('/assessment'))).toBe(false);
  });

  it('moves the highlight with the arrow keys and reports it via aria-activedescendant', async () => {
    setup();

    pressShortcut();
    await openPalette();

    const input = screen.getByRole('combobox');

    // The first option starts selected, so a screen reader is never told "nothing".
    expect(screen.getAllByRole('option')[0]).toHaveAttribute('aria-selected', 'true');
    expect(input).toHaveAttribute('aria-activedescendant', screen.getAllByRole('option')[0]?.id);

    fireEvent.keyDown(input, { key: 'ArrowDown' });
    await waitFor(() =>
      expect(screen.getAllByRole('option')[1]).toHaveAttribute('aria-selected', 'true'),
    );
    expect(input).toHaveAttribute('aria-activedescendant', screen.getAllByRole('option')[1]?.id);

    fireEvent.keyDown(input, { key: 'ArrowUp' });
    await waitFor(() =>
      expect(screen.getAllByRole('option')[0]).toHaveAttribute('aria-selected', 'true'),
    );

    // Wraps to the end rather than sticking, so the last item is one key away.
    fireEvent.keyDown(input, { key: 'ArrowUp' });
    await waitFor(() => {
      const all = screen.getAllByRole('option');
      expect(all[all.length - 1]).toHaveAttribute('aria-selected', 'true');
    });
  });

  it('navigates to the highlighted page on Enter and closes', async () => {
    const { user } = setup({ documents: [], concepts: [], assessments: [] });

    pressShortcut();
    await openPalette();

    const input = screen.getByRole('combobox');
    await user.type(input, 'history');

    await waitFor(() => expect(screen.getAllByRole('option')).toHaveLength(1));
    fireEvent.keyDown(input, { key: 'Enter' });

    await waitFor(() => expect(screen.getByTestId('location')).toHaveTextContent('/history'));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(screen.getByText('history body')).toBeInTheDocument();
  });

  it('matches a page on its keywords, not only its label', async () => {
    const { user } = setup({ documents: [], concepts: [], assessments: [] });

    pressShortcut();
    await openPalette();

    // "symptoms" is not in the nav label; it is a keyword for the assessment page.
    await user.type(screen.getByRole('combobox'), 'symptoms');
    await waitFor(() => {
      const options = screen.getAllByRole('option');
      expect(options.some((option) => /assess/i.test(option.textContent ?? ''))).toBe(true);
    });
  });

  it('lists documents and concepts returned by the API, with their attribution', async () => {
    const { user } = setup();

    pressShortcut();
    await openPalette();
    await user.type(screen.getByRole('combobox'), 'burning');

    const documentOption = await screen.findByRole('option', {
      name: /michigan neuropathy screening instrument scoring/i,
    });
    // The publishing organisation travels with the result: a clinical document is
    // only meaningful alongside who issued it.
    expect(documentOption).toHaveTextContent('University of Michigan');

    const conceptOption = await screen.findByRole('option', { name: /burning sensation/i });
    expect(conceptOption).toHaveTextContent('7 recognised terms');
  });

  it('deep-links a document with both its key and its title', async () => {
    const { user } = setup({ concepts: [], assessments: [] });

    pressShortcut();
    await openPalette();
    await user.type(screen.getByRole('combobox'), 'michigan');

    await user.click(
      await screen.findByRole('option', {
        name: /michigan neuropathy screening instrument scoring/i,
      }),
    );

    // The title is carried because the list endpoint cannot be filtered by
    // doc_key; without it the target could sit on a later page of results.
    await waitFor(() => {
      const location = screen.getByTestId('location').textContent ?? '';
      expect(location).toContain('/evidence');
      expect(location).toContain('doc=mnsi_scoring');
      expect(location).toContain(encodeURIComponent('Michigan Neuropathy Screening Instrument'));
    });
  });

  it('deep-links a concept by its key', async () => {
    const { user } = setup({ documents: [], assessments: [] });

    pressShortcut();
    await openPalette();
    await user.type(screen.getByRole('combobox'), 'burning');

    await user.click(await screen.findByRole('option', { name: /burning sensation/i }));

    await waitFor(() =>
      expect(screen.getByTestId('location')).toHaveTextContent(
        `/evidence?concept=${encodeURIComponent('symptom.burning')}`,
      ),
    );
  });

  it('opens a saved assessment from its preview text', async () => {
    const { user } = setup({ documents: [], concepts: [] });

    pressShortcut();
    await openPalette();
    await user.type(screen.getByRole('combobox'), 'जलन');

    await user.click(await screen.findByRole('option', { name: /जलन/ }));

    await waitFor(() =>
      expect(screen.getByTestId('location')).toHaveTextContent(`/analysis/${ASSESSMENT_ROW.id}`),
    );
  });

  it('says nothing matched instead of showing near-misses', async () => {
    const { user } = setup({ documents: [], concepts: [], assessments: [] });

    pressShortcut();
    await openPalette();
    await user.type(screen.getByRole('combobox'), 'zzzzqqq');

    expect(await screen.findByText(/nothing matched that search/i)).toBeInTheDocument();
    expect(screen.queryAllByRole('option')).toHaveLength(0);
    // States what is searchable rather than implying data is missing.
    expect(screen.getByText(/only pages, your saved assessments/i)).toBeInTheDocument();
  });

  it('does not query the API for a single character', async () => {
    const { user, fetchMock } = setup();

    pressShortcut();
    await openPalette();
    await user.type(screen.getByRole('combobox'), 'b');

    // Comfortably past the 220 ms debounce, so a request would have gone out had
    // the minimum-length guard not held.
    await new Promise((resolve) => setTimeout(resolve, 400));

    expect(requestedUrls(fetchMock).some((url) => url.includes('/knowledge'))).toBe(false);
  });

  it('groups results under headings that name where they came from', async () => {
    const { user } = setup();

    pressShortcut();
    await openPalette();
    await user.type(screen.getByRole('combobox'), 'burning');

    const listbox = await screen.findByRole('listbox');
    await waitFor(() => {
      expect(within(listbox).getByText('Knowledge base')).toBeInTheDocument();
      expect(within(listbox).getByText('Clinical concepts')).toBeInTheDocument();
    });
  });
});
