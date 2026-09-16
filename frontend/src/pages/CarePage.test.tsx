/**
 * Care navigation page tests.
 *
 * The interesting risk on this page is not layout, it is fabrication. A facility
 * card renders nine optional fields, and the easy mistake is to fill a gap with a
 * dash, a zero or "N/A" - which a reader cannot distinguish from real data. Most of
 * these tests exist to catch that.
 *
 * The rest cover the permission flow, where the failure modes need different
 * remedies: a denial cannot be fixed by retrying, so it must offer manual entry.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

import { CarePage } from './CarePage';
import { buildMeta, renderWithProviders } from '@/test/utils';
import type { CareCapabilities, CareFacility, CareSearchResponse } from '@/lib/types';

function buildCapabilities(overrides: Partial<CareCapabilities> = {}): CareCapabilities {
  return {
    enabled: true,
    provider: 'openstreetmap',
    configured: true,
    radius_default_m: 10_000,
    radius_max_m: 25_000,
    max_results: 20,
    specialties: ['any', 'diabetology', 'hospital'],
    attribution: 'Facility data \u00a9 OpenStreetMap contributors, ODbL',
    privacy_note: 'Your location is used only to run this search and is never stored.',
    ...overrides,
  };
}

/** A facility with nothing optional supplied - the OSM common case. */
function bareFacility(overrides: Partial<CareFacility> = {}): CareFacility {
  return {
    provider_id: 'node/1',
    name: 'Bare Clinic',
    latitude: 13.0,
    longitude: 80.0,
    distance_m: 850,
    categories: [],
    address: null,
    phone: null,
    website: null,
    rating: null,
    rating_count: null,
    rating_scale: null,
    is_open_now: null,
    opening_hours: null,
    specialties: [],
    match_reasons: [],
    ...overrides,
  };
}

function buildSearch(overrides: Partial<CareSearchResponse> = {}): CareSearchResponse {
  return {
    facilities: [bareFacility()],
    provider: 'openstreetmap',
    attribution: 'Facility data \u00a9 OpenStreetMap contributors, ODbL',
    radius_m: 10_000,
    specialty: 'any',
    searched_at: '2026-09-17T00:00:00Z',
    result_count: 1,
    notes: [],
    ...overrides,
  };
}

/** Stub `navigator.geolocation` with a fixed outcome. */
function stubGeolocation(outcome: 'granted' | 'denied' | 'timeout') {
  const getCurrentPosition = vi.fn(
    (
      onSuccess: PositionCallback,
      onError?: PositionErrorCallback | null,
    ) => {
      if (outcome === 'granted') {
        onSuccess({
          coords: { latitude: 13.0827, longitude: 80.2707, accuracy: 40 },
        } as GeolocationPosition);
        return;
      }
      onError?.({
        code: outcome === 'denied' ? 1 : 3,
        PERMISSION_DENIED: 1,
        POSITION_UNAVAILABLE: 2,
        TIMEOUT: 3,
        message: 'stub',
      } as GeolocationPositionError);
    },
  );
  vi.stubGlobal('navigator', { ...navigator, geolocation: { getCurrentPosition } });
  return getCurrentPosition;
}

function renderCare(options: { capabilities?: CareCapabilities; search?: CareSearchResponse } = {}) {
  return renderWithProviders(<CarePage />, {
    responses: [
      { match: '/api/meta', body: buildMeta() },
      { match: '/api/care/capabilities', body: options.capabilities ?? buildCapabilities() },
      { match: '/api/care/nearby', body: options.search ?? buildSearch() },
    ],
  });
}

describe('CarePage', () => {
  beforeEach(() => {
    window.localStorage.clear();
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('does not request location until the user asks', async () => {
    const getCurrentPosition = stubGeolocation('granted');
    renderCare();

    await screen.findByRole('heading', { name: /find diabetes care near you/i });
    // The permission prompt must follow the explanation, not precede it.
    expect(getCurrentPosition).not.toHaveBeenCalled();
    expect(screen.getByText(/never stored/i)).toBeInTheDocument();
  });

  it('searches only after a location is chosen', async () => {
    const user = userEvent.setup();
    stubGeolocation('granted');
    renderCare();

    // The filter step does not exist until there is somewhere to search around.
    await screen.findByRole('button', { name: /use my current location/i });
    expect(screen.queryByRole('button', { name: /search nearby care/i })).not.toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /use my current location/i }));
    expect(await screen.findByRole('button', { name: /search nearby care/i })).toBeInTheDocument();
  });

  it('offers manual entry when permission is denied, not a pointless retry', async () => {
    const user = userEvent.setup();
    stubGeolocation('denied');
    renderCare();

    await user.click(await screen.findByRole('button', { name: /use my current location/i }));

    expect(await screen.findByRole('status')).toHaveTextContent(/permission was declined/i);
    // Retrying cannot change a denial, so manual entry must be present.
    expect(screen.getByPlaceholderText('13.0827')).toBeInTheDocument();
  });

  it('rejects out-of-range manual coordinates before calling the API', async () => {
    const user = userEvent.setup();
    stubGeolocation('denied');
    renderCare();

    await user.type(await screen.findByPlaceholderText('13.0827'), '99');
    await user.type(screen.getByPlaceholderText('80.2707'), '80');
    await user.click(screen.getByRole('button', { name: /use these/i }));

    expect(await screen.findByRole('alert')).toHaveTextContent(/between -90 and 90/i);
  });

  it('omits every field the provider did not supply', async () => {
    const user = userEvent.setup();
    stubGeolocation('granted');
    renderCare({ search: buildSearch({ facilities: [bareFacility()] }) });

    await user.click(await screen.findByRole('button', { name: /use my current location/i }));
    await user.click(await screen.findByRole('button', { name: /search nearby care/i }));

    expect(await screen.findByText('Bare Clinic')).toBeInTheDocument();
    // None of these may appear as a placeholder, a dash or a zero.
    expect(screen.queryByText(/rating/i)).not.toBeInTheDocument();
    expect(screen.queryByRole('link', { name: /^call$/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('link', { name: /website/i })).not.toBeInTheDocument();
    expect(screen.queryByText(/open now|closed now/i)).not.toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/N\/A/);
  });

  it('renders provider-supplied fields with their scale', async () => {
    const user = userEvent.setup();
    stubGeolocation('granted');
    renderCare({
      search: buildSearch({
        facilities: [
          bareFacility({
            name: 'Rated Hospital',
            rating: 4.2,
            rating_scale: 5,
            rating_count: 318,
            phone: '+914412345678',
            is_open_now: true,
          }),
        ],
      }),
    });

    await user.click(await screen.findByRole('button', { name: /use my current location/i }));
    await user.click(await screen.findByRole('button', { name: /search nearby care/i }));

    await screen.findByText('Rated Hospital');
    // The scale is rendered, so 4.2 can never be read as 4.2%.
    expect(screen.getByText(/4\.2 \/ 5/)).toBeInTheDocument();
    expect(screen.getByText('(318)')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /call/i })).toHaveAttribute(
      'href',
      'tel:+914412345678',
    );
  });

  it('treats zero results as a normal outcome, not an error', async () => {
    const user = userEvent.setup();
    stubGeolocation('granted');
    renderCare({ search: buildSearch({ facilities: [], result_count: 0 }) });

    await user.click(await screen.findByRole('button', { name: /use my current location/i }));
    await user.click(await screen.findByRole('button', { name: /search nearby care/i }));

    expect(await screen.findByText(/no facilities found nearby/i)).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('never ranks or endorses a facility', async () => {
    const user = userEvent.setup();
    stubGeolocation('granted');
    renderCare({
      search: buildSearch({
        facilities: [
          bareFacility({ match_reasons: ['Tagged in OpenStreetMap as hospital'] }),
        ],
      }),
    });

    await user.click(await screen.findByRole('button', { name: /use my current location/i }));
    await user.click(await screen.findByRole('button', { name: /search nearby care/i }));
    await screen.findByText('Bare Clinic');

    const text = document.body.textContent ?? '';
    expect(text.toLowerCase()).not.toContain('best hospital');
    expect(text.toLowerCase()).not.toContain('top rated');
    // And it says plainly what the ordering means.
    await user.click(screen.getByRole('button', { name: /why this place/i }));
    expect(await screen.findByText(/not a ranking of clinical quality/i)).toBeInTheDocument();
  });

  it('always displays the provider attribution', async () => {
    const user = userEvent.setup();
    stubGeolocation('granted');
    renderCare();

    await user.click(await screen.findByRole('button', { name: /use my current location/i }));
    await user.click(await screen.findByRole('button', { name: /search nearby care/i }));

    // Required by the ODbL licence, and it tells the reader where data came from.
    expect(await screen.findByText(/OpenStreetMap contributors/i)).toBeInTheDocument();
  });

  it('surfaces provider caveats rather than hiding a thin result set', async () => {
    const user = userEvent.setup();
    stubGeolocation('granted');
    renderCare({
      search: buildSearch({
        notes: ['OpenStreetMap does not publish facility ratings, so none are shown.'],
      }),
    });

    await user.click(await screen.findByRole('button', { name: /use my current location/i }));
    await user.click(await screen.findByRole('button', { name: /search nearby care/i }));

    expect(await screen.findByText(/does not publish facility ratings/i)).toBeInTheDocument();
  });

  it('hides the search entirely when the server cannot provide it', async () => {
    renderCare({ capabilities: buildCapabilities({ configured: false }) });

    // Offering a control that is guaranteed to fail is worse than saying so.
    expect(await screen.findByText(/nearby care search is unavailable/i)).toBeInTheDocument();
    await waitFor(() =>
      expect(
        screen.queryByRole('button', { name: /use my current location/i }),
      ).not.toBeInTheDocument(),
    );
  });

  it('warns that listings may be stale and urgent symptoms need urgent care', async () => {
    renderCare();
    expect(await screen.findByText(/call ahead to confirm/i)).toBeInTheDocument();
    expect(screen.getByText(/seek urgent medical attention/i)).toBeInTheDocument();
  });
});
