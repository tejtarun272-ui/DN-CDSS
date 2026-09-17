/**
 * Application chrome tests.
 *
 * These exist mainly as a contract on the header. The Patient/Researcher control
 * used to live there and was removed because it only ever changed one page; a test
 * is the only thing that stops it drifting back during a later redesign.
 *
 * The rest guard the accessibility behaviour that is easy to break by accident:
 * the skip link, `aria-current` on the active destination, and the mobile menu
 * returning focus to its trigger.
 */

import { describe, expect, it } from 'vitest';
import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Route, Routes } from 'react-router-dom';

import { AppShell } from './AppShell';
import { buildMeta, renderWithProviders } from '@/test/utils';

/** The nine destinations the header is meant to offer, in order. */
const PRIMARY_NAV = [
  'Home',
  'Symptom Assessment',
  'History',
  'Knowledge Base',
  'Research Dashboard',
  'Model Information',
  'Language Support',
  'Nearby Care',
  'About',
];

function renderShell(route = '/') {
  return renderWithProviders(
    <Routes>
      <Route element={<AppShell />}>
        <Route index element={<p>home body</p>} />
        <Route path="history" element={<p>history body</p>} />
      </Route>
    </Routes>,
    { route, responses: [{ match: '/meta', body: buildMeta() }] },
  );
}

/** The desktop navigation. Both navs carry the same label, so index, not name. */
function primaryNav() {
  return screen.getAllByRole('navigation', { name: 'Primary' })[0] as HTMLElement;
}

describe('AppShell header', () => {
  it('offers the nine primary destinations, in order', () => {
    renderShell();

    const links = within(primaryNav())
      .getAllByRole('link')
      .map((link) => link.textContent?.trim());

    expect(links).toEqual(PRIMARY_NAV);
  });

  it('does not put the Patient/Researcher control in the header', () => {
    renderShell();
    const header = screen.getByRole('banner');

    // The control itself...
    expect(
      within(header).queryByRole('group', { name: /presentation mode/i }),
    ).not.toBeInTheDocument();
    // ...and either of its options, in case the wrapper changes. Substring matches,
    // because the control renders a full and a short label and both are present in
    // the accessible name under jsdom - an exact string would never match and the
    // assertion would pass even if the control came back.
    expect(within(header).queryByRole('button', { name: /patient/i })).not.toBeInTheDocument();
    expect(within(header).queryByRole('button', { name: /researcher/i })).not.toBeInTheDocument();
  });

  it('keeps the clinical cohort out of the primary navigation', () => {
    renderShell();
    // Reachable from the research dashboard instead; ten items crowded the header.
    expect(
      within(primaryNav()).queryByRole('link', { name: /cohort/i }),
    ).not.toBeInTheDocument();
  });

  it('keeps search, theme and language controls in the header', () => {
    renderShell();
    const header = screen.getByRole('banner');

    expect(within(header).getByRole('button', { name: /open the command palette/i })).toBeInTheDocument();
    expect(within(header).getByRole('button', { name: /theme/i })).toBeInTheDocument();
    expect(within(header).getByRole('combobox', { name: /language/i })).toBeInTheDocument();
  });

  it('states that this is a research prototype without requiring a scroll', () => {
    renderShell();
    expect(
      within(screen.getByRole('banner')).getByText(/research prototype/i),
    ).toBeInTheDocument();
  });

  it('spells out the acronym in the wordmark', () => {
    renderShell();
    expect(
      screen.getByText('Diabetic Neuropathy Clinical Decision Support'),
    ).toBeInTheDocument();
  });

  it('marks the current page with aria-current, not colour alone', () => {
    renderShell('/history');
    const current = within(primaryNav()).getByRole('link', { name: 'History' });
    expect(current).toHaveAttribute('aria-current', 'page');
  });

  it('puts a skip link first so the navigation can be bypassed', async () => {
    const user = userEvent.setup();
    renderShell();

    await user.tab();
    expect(screen.getByRole('link', { name: /skip to/i })).toHaveFocus();
  });

  it('closes the mobile menu on Escape and returns focus to its trigger', async () => {
    const user = userEvent.setup();
    renderShell();

    const trigger = screen.getByRole('button', { name: /open menu/i });
    await user.click(trigger);
    expect(trigger).toHaveAttribute('aria-expanded', 'true');

    await user.keyboard('{Escape}');
    await waitFor(() => expect(trigger).toHaveAttribute('aria-expanded', 'false'));
    expect(trigger).toHaveFocus();
  });

  it('renders the routed page inside the shell', () => {
    renderShell();
    expect(screen.getByText('home body')).toBeInTheDocument();
  });
});
