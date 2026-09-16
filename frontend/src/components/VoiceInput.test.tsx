/**
 * Tests for the voice input controls, using a stub recognition engine.
 *
 * A stub is the right tool here: the assertions are about the *contract* between
 * the UI and the Web Speech API — which language tag is set, that continuous and
 * interim modes are enabled, that each error class produces distinct advice, and
 * critically that nothing is ever fabricated. None of that needs a microphone.
 *
 * Real dictation accuracy per browser is recorded in `docs/VOICE_INPUT.md` from
 * manual testing, because it cannot be honestly asserted in a unit test.
 */
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { VoiceInput } from '@/components/VoiceInput';
import { I18nProvider } from '@/lib/i18n';

/** Minimal stand-in for the browser engine, with hooks to drive its callbacks. */
class StubRecognition {
  static last: StubRecognition | null = null;
  static startThrows = false;

  lang = '';
  continuous = false;
  interimResults = false;
  maxAlternatives = 0;
  onresult: ((event: unknown) => void) | null = null;
  onerror: ((event: { error?: string }) => void) | null = null;
  onend: (() => void) | null = null;
  onstart: (() => void) | null = null;
  onspeechend: (() => void) | null = null;
  started = false;
  stopped = false;
  aborted = false;

  constructor() {
    StubRecognition.last = this;
  }

  start() {
    if (StubRecognition.startThrows) throw new Error('blocked');
    this.started = true;
    this.onstart?.();
  }

  stop() {
    this.stopped = true;
    this.onend?.();
  }

  abort() {
    this.aborted = true;
  }

  /** Emit a settled result, as the engine does once it stops revising. */
  emitFinal(transcript: string) {
    this.onresult?.({
      resultIndex: 0,
      results: Object.assign([Object.assign([{ transcript }], { isFinal: true })], {
        length: 1,
      }),
    });
  }

  /** Emit unstable text, which must never reach the symptom field. */
  emitInterim(transcript: string) {
    this.onresult?.({
      resultIndex: 0,
      results: Object.assign([Object.assign([{ transcript }], { isFinal: false })], {
        length: 1,
      }),
    });
  }

  fail(error: string) {
    this.onerror?.({ error });
  }
}

function renderVoice(overrides: Partial<Parameters<typeof VoiceInput>[0]> = {}) {
  const onTranscript = overrides.onTranscript ?? vi.fn();
  const onLanguageChange = overrides.onLanguageChange ?? vi.fn();
  const utils = render(
    <I18nProvider>
      <VoiceInput
        language={overrides.language ?? 'hindi'}
        onLanguageChange={onLanguageChange}
        onTranscript={onTranscript}
      />
    </I18nProvider>,
  );
  return { ...utils, onTranscript, onLanguageChange };
}

describe('VoiceInput', () => {
  beforeEach(() => {
    StubRecognition.last = null;
    StubRecognition.startThrows = false;
    (window as unknown as Record<string, unknown>).SpeechRecognition = StubRecognition;
    window.localStorage.clear();
  });

  afterEach(() => {
    delete (window as unknown as Record<string, unknown>).SpeechRecognition;
  });

  it('offers auto-detect first, because the patient should not have to choose', () => {
    // Requirement: the normal flow is speak -> detect, not select -> speak. The
    // explicit languages remain available as an override, after Auto.
    renderVoice();
    const options = screen.getAllByRole('option').map((node) => node.textContent);
    expect(options[0]).toMatch(/auto/i);
    expect(options).toContain('हिन्दी');
  });

  it('does not label auto-detect as using Hindi', () => {
    // The wording "Auto (uses Hindi)" told the patient their language would be
    // ignored. Auto must not present itself as a Hindi shortcut.
    renderVoice({ language: 'auto' });
    const auto = screen.getAllByRole('option').find((node) => /auto/i.test(node.textContent ?? ''));
    expect(auto?.textContent).not.toMatch(/hindi/i);
  });

  it('sets the engine language from the selected language, not the interface locale', async () => {
    // This is the regression under guard. Dictation language used to follow the
    // UI locale, so a user reading English could not dictate Telugu.
    const user = userEvent.setup();
    renderVoice({ language: 'telugu' });
    await user.click(screen.getByRole('button', { name: /speak instead of typing/i }));
    expect(StubRecognition.last?.lang).toBe('te-IN');
  });

  it('enables continuous and interim recognition', async () => {
    const user = userEvent.setup();
    renderVoice();
    await user.click(screen.getByRole('button', { name: /speak instead of typing/i }));
    // Continuous so a pause to think does not end the session; interim so the
    // user can see recognition is working.
    expect(StubRecognition.last?.continuous).toBe(true);
    expect(StubRecognition.last?.interimResults).toBe(true);
  });

  it('announces the listening state to assistive technology', async () => {
    const user = userEvent.setup();
    renderVoice();
    await user.click(screen.getByRole('button', { name: /speak instead of typing/i }));
    const status = await screen.findByRole('status');
    expect(status.textContent).toMatch(/Listening/i);
    // State is also exposed on the button, not conveyed by colour alone.
    expect(screen.getByRole('button', { name: /stop recording/i })).toHaveAttribute(
      'aria-pressed',
      'true',
    );
  });

  it('passes settled transcripts up but never interim text', async () => {
    const user = userEvent.setup();
    const { onTranscript } = renderVoice();
    await user.click(screen.getByRole('button', { name: /speak instead of typing/i }));

    StubRecognition.last?.emitInterim('मेरे पैरों');
    // Interim text is displayed for feedback but must not reach the symptom field,
    // because the engine is still revising it.
    await screen.findByText('मेरे पैरों');
    expect(onTranscript).not.toHaveBeenCalled();

    StubRecognition.last?.emitFinal('मेरे पैरों में जलन है');
    expect(onTranscript).toHaveBeenCalledWith('मेरे पैरों में जलन है');
  });

  it('preserves the script of the transcript exactly', async () => {
    const user = userEvent.setup();
    const { onTranscript } = renderVoice({ language: 'tamil' });
    await user.click(screen.getByRole('button', { name: /speak instead of typing/i }));
    const tamil = 'என் கால்களில் எரிச்சல் உள்ளது';
    StubRecognition.last?.emitFinal(tamil);
    expect(onTranscript).toHaveBeenCalledWith(tamil);
  });

  it('gives distinct, actionable advice per error class', async () => {
    const expectations: Array<[string, RegExp]> = [
      ['not-allowed', /Microphone access is required/i],
      ['audio-capture', /No microphone was found/i],
      ['no-speech', /No speech was detected/i],
      ['network', /network connection/i],
      ['language-not-supported', /cannot transcribe the selected language/i],
    ];
    for (const [raw, pattern] of expectations) {
      const user = userEvent.setup();
      const view = renderVoice({ language: 'malayalam' });
      await user.click(screen.getByRole('button', { name: /speak instead of typing/i }));
      StubRecognition.last?.fail(raw);
      const alert = await screen.findByRole('alert');
      expect(alert.textContent, `error ${raw}`).toMatch(pattern);
      view.unmount();
    }
  });

  it('names the language and browser when dictation is unsupported', async () => {
    const user = userEvent.setup();
    renderVoice({ language: 'malayalam' });
    await user.click(screen.getByRole('button', { name: /speak instead of typing/i }));
    StubRecognition.last?.fail('language-not-supported');
    const alert = await screen.findByRole('alert');
    // A bare "failed" leaves the user stuck; naming the language and suggesting
    // Chrome turns it into a next step.
    expect(alert.textContent).toMatch(/Malayalam/);
  });

  it('does not report an error when the user deliberately stops', async () => {
    const user = userEvent.setup();
    renderVoice();
    await user.click(screen.getByRole('button', { name: /speak instead of typing/i }));
    await user.click(screen.getByRole('button', { name: /stop recording/i }));
    StubRecognition.last?.fail('aborted');
    // `aborted` is what a deliberate stop produces; surfacing it would show an
    // error every time the user pressed Stop.
    await waitFor(() => {
      expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    });
  });

  it('never fabricates a transcript on any failure path', async () => {
    const user = userEvent.setup();
    const { onTranscript } = renderVoice();
    await user.click(screen.getByRole('button', { name: /speak instead of typing/i }));
    for (const raw of ['not-allowed', 'no-speech', 'network', 'language-not-supported']) {
      StubRecognition.last?.fail(raw);
    }
    // The guarantee: no example text, no placeholder, nothing invented. A
    // plausible-looking fake symptom description would be worse than a failure.
    expect(onTranscript).not.toHaveBeenCalled();
  });

  it('reports unavailability when the browser has no engine', () => {
    delete (window as unknown as Record<string, unknown>).SpeechRecognition;
    renderVoice();
    expect(screen.getByText(/not available in this browser/i)).toBeInTheDocument();
    // No dictation button is offered, and typing is unaffected.
    expect(
      screen.queryByRole('button', { name: /speak instead of typing/i }),
    ).not.toBeInTheDocument();
  });

  it('surfaces a start failure instead of failing silently', async () => {
    StubRecognition.startThrows = true;
    const user = userEvent.setup();
    renderVoice();
    await user.click(screen.getByRole('button', { name: /speak instead of typing/i }));
    expect((await screen.findByRole('alert')).textContent).toMatch(
      /Could not start speech recognition/i,
    );
  });

  it('explains the browser limitation instead of implying engine-level detection', async () => {
    const user = userEvent.setup();
    const { onLanguageChange } = renderVoice();
    await user.selectOptions(screen.getByRole('combobox'), 'auto');
    expect(onLanguageChange).toHaveBeenCalledWith('auto');

    // Re-render as the parent would, with auto selected.
    render(
      <I18nProvider>
        <VoiceInput language="auto" onLanguageChange={vi.fn()} onTranscript={vi.fn()} />
      </I18nProvider>,
    );
    // The Web Speech API takes one language per session and has no detect mode.
    // Auto is still the default, but the notice must say what it actually does
    // rather than claiming a capability the browser does not have.
    expect(screen.getAllByText(/cannot detect it from audio/i).length).toBeGreaterThan(0);
  });

  it('locks the language selector while listening', async () => {
    const user = userEvent.setup();
    renderVoice();
    await user.click(screen.getByRole('button', { name: /speak instead of typing/i }));
    // Changing language mid-session would silently invalidate the transcript.
    expect(screen.getByRole('combobox')).toBeDisabled();
  });
});
