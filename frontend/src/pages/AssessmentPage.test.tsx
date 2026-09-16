/**
 * Assessment form tests.
 *
 * Covers the behaviour the brief calls out: form validation, API error handling,
 * and that submitting actually calls the analysis endpoint (rather than resolving
 * from anything client-side).
 */

import { describe, expect, it, vi } from 'vitest';
import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

import { AssessmentPage } from './AssessmentPage';
import { buildAssessment, buildMeta, mockFetch, renderWithProviders } from '@/test/utils';

describe('AssessmentPage', () => {
  it('disables submission until the minimum length is reached', async () => {
    const user = userEvent.setup();
    renderWithProviders(<AssessmentPage />, {
      responses: [{ match: '/api/meta', body: buildMeta() }],
    });

    const submit = await screen.findByRole('button', { name: /analyse symptoms/i });
    expect(submit).toBeDisabled();

    const textarea = screen.getByLabelText(/symptom description/i);
    await user.type(textarea, 'ab');
    expect(submit).toBeDisabled();
    expect(await screen.findByText(/at least 3 characters/i)).toBeInTheDocument();

    await user.type(textarea, 'c');
    await waitFor(() => expect(submit).toBeEnabled());
  });

  it('rejects input longer than the configured maximum', async () => {
    const user = userEvent.setup();
    renderWithProviders(<AssessmentPage />, {
      responses: [{ match: '/api/meta', body: buildMeta({ input_max_chars: 10 }) }],
    });

    // The counter renders as separate text nodes, so match the element text.
    await screen.findByText((_content, element) =>
      (element?.getAttribute('id') ?? '') === 'symptom-count' &&
      (element?.textContent ?? '').includes('/ 10'),
    );
    const textarea = screen.getByLabelText(/symptom description/i);
    await user.type(textarea, 'this is definitely longer than ten');

    expect(await screen.findByText(/shorten the description to 10/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /analyse symptoms/i })).toBeDisabled();
  });

  it('posts the text to the assessment endpoint on submit', async () => {
    const user = userEvent.setup();
    const handler = mockFetch([
      { match: '/api/meta', body: buildMeta() },
      { match: '/api/assessment', status: 201, body: buildAssessment() },
    ]);
    renderWithProviders(<AssessmentPage />);

    await screen.findByRole('button', { name: /analyse symptoms/i });
    await user.type(screen.getByLabelText(/symptom description/i), 'मेरे पैरों में जलन है');
    await user.click(screen.getByRole('button', { name: /analyse symptoms/i }));

    await waitFor(() => {
      const posted = handler.mock.calls.find(
        (call) => (call[1] as RequestInit | undefined)?.method === 'POST',
      );
      expect(posted).toBeDefined();
      const [url, init] = posted as [string, RequestInit];
      expect(url).toContain('/api/assessment');
      // Devanagari must survive the JSON body unaltered, and provenance must be
      // sent explicitly. `speech_language` is absent for typed input: including a
      // dictation tag would imply a recognition step that never happened.
      expect(JSON.parse(String(init.body))).toEqual({
        text: 'मेरे पैरों में जलन है',
        input_method: 'text',
      });
    });
  });

  it('shows an actionable message when the model is unavailable', async () => {
    const user = userEvent.setup();
    mockFetch([
      { match: '/api/meta', body: buildMeta() },
      {
        match: '/api/assessment',
        status: 503,
        body: {
          error: {
            code: 'model_unavailable',
            message: 'The language model is currently unavailable.',
          },
        },
      },
    ]);
    renderWithProviders(<AssessmentPage />);

    await screen.findByRole('button', { name: /analyse symptoms/i });
    await user.type(screen.getByLabelText(/symptom description/i), 'मेरे पैरों में जलन है');
    await user.click(screen.getByRole('button', { name: /analyse symptoms/i }));

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent(/language model unavailable/i);
    // The remediation command must be surfaced, not just the failure.
    expect(alert).toHaveTextContent(/download_models/i);
  });

  it('fills the textarea from an example without bypassing analysis', async () => {
    const user = userEvent.setup();
    const meta = buildMeta();
    const handler = mockFetch([{ match: '/api/meta', body: meta }]);
    renderWithProviders(<AssessmentPage />);

    const example = meta.example_inputs[0];
    if (!example) throw new Error('fixture must contain an example');

    // Wait for the examples section, which only renders after /api/meta resolves.
    await screen.findByRole('heading', { name: /example descriptions/i });
    const button = screen.getByRole('button', { name: new RegExp(example.label, 'i') });
    await user.click(button);

    expect(screen.getByLabelText(/symptom description/i)).toHaveValue(example.text);
    // Clicking an example must not have triggered an assessment request.
    expect(
      handler.mock.calls.some((call) => (call[1] as RequestInit | undefined)?.method === 'POST'),
    ).toBe(false);
  });

  it('hides voice input when the browser does not support it', async () => {
    vi.stubGlobal('SpeechRecognition', undefined);
    vi.stubGlobal('webkitSpeechRecognition', undefined);
    renderWithProviders(<AssessmentPage />, {
      responses: [{ match: '/api/meta', body: buildMeta() }],
    });

    await screen.findByRole('button', { name: /analyse symptoms/i });
    expect(screen.queryByRole('button', { name: /speak instead of typing/i })).not.toBeInTheDocument();
    // Text input remains fully usable - voice is never a dependency.
    expect(screen.getByLabelText(/symptom description/i)).toBeEnabled();
  });

  it('defaults dictation to auto-detect, so no language must be chosen first', async () => {
    // Requirement: the normal flow is speak -> detect. This used to default to
    // Hindi, which forced every non-Hindi speaker to reclassify themselves before
    // they could talk. The typed path already defaults to automatic.
    //
    // jsdom has no Web Speech API, and the voice control hides itself when the
    // browser lacks one, so a minimal constructor stub is needed to render it.
    vi.stubGlobal(
      'SpeechRecognition',
      class {
        lang = '';
        continuous = false;
        interimResults = false;
        start() {}
        stop() {}
        abort() {}
      },
    );
    const user = userEvent.setup();
    renderWithProviders(<AssessmentPage />, {
      responses: [{ match: '/api/meta', body: buildMeta() }],
    });

    await screen.findByRole('button', { name: /analyse symptoms/i });
    await user.click(screen.getByRole('button', { name: /speaking/i }));

    expect(screen.getByLabelText(/dictation language/i)).toHaveValue('auto');
  });
});
