/**
 * Nearby diabetes care.
 *
 * What this page is for
 * --------------------
 * An assessment that ends in "this may warrant clinical evaluation" is not much use
 * if the reader has no idea where to go. This turns that sentence into an actionable
 * next step using real facility data.
 *
 * Honesty rules it follows
 * -----------------------
 * * Facilities come from a places provider through the backend. Nothing is
 *   hardcoded, and the provider and its licence attribution are always displayed.
 * * A field the provider did not supply is omitted entirely. No "N/A", no 0-star
 *   rating, no invented phone number. That is why almost every field here is
 *   rendered behind a null check.
 * * Distance is straight-line, and says so - it is not driving time.
 * * No facility is called "best" or ranked by a score this project invented. Each
 *   card shows the factual reasons it matched, and the ordering is distance.
 * * Zero results is a normal outcome with its own message, distinct from a failure.
 *
 * Location handling
 * ----------------
 * Permission is requested only after the purpose is on screen, and only from a
 * button press. The coordinates are held in component memory, sent once to the
 * backend, and never stored - the backend has no table for them.
 */

import { useCallback, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { useMutation, useQuery } from '@tanstack/react-query';

import { GridTexture } from '@/components/NeuralBackground';
import { EmptyState, ErrorState } from '@/components/States';
import { SectionHeader, Skeleton, StatusPill } from '@/components/ui';
import { api, ApiError, queryKeys } from '@/lib/api';
import { humaniseKey } from '@/lib/format';
import { useGeolocation } from '@/lib/useGeolocation';
import type { CareFacility, CareSearchResponse, CareSpecialty } from '@/lib/types';

/** Radius choices, in metres. Filtered against the server maximum. */
const RADIUS_CHOICES = [5_000, 10_000, 25_000] as const;

function formatDistance(metres: number): string {
  // Sub-kilometre distances are more useful in metres, rounded to 10 m: a facility
  // "at 12 m" is a mapping artefact, and false precision invites distrust.
  if (metres < 1_000) return `${Math.round(metres / 10) * 10} m`;
  return `${(metres / 1_000).toFixed(metres < 10_000 ? 1 : 0)} km`;
}

/** External map link. Uses the geo: URI's web equivalent, with no API key. */
function directionsUrl(facility: CareFacility): string {
  const query = encodeURIComponent(`${facility.name}`);
  return `https://www.openstreetmap.org/directions?to=${facility.latitude}%2C${facility.longitude}#map=16/${facility.latitude}/${facility.longitude}&q=${query}`;
}

function FacilityCard({ facility, index }: { facility: CareFacility; index: number }) {
  const [showReasons, setShowReasons] = useState(false);

  return (
    <li
      className="card card-interactive animate-enter"
      style={{ '--delay': `${Math.min(index, 8) * 45}ms` } as React.CSSProperties}
    >
      <div className="card-body">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0">
            <h3 className="text-sm font-bold text-ink">{facility.name}</h3>
            {facility.address ? (
              <p className="mt-1 text-xs leading-relaxed text-muted">{facility.address}</p>
            ) : null}
          </div>
          <span className="badge shrink-0 bg-accent-tint text-accent-ink">
            {formatDistance(facility.distance_m)}
          </span>
        </div>

        {/* Category and speciality chips, only for values the provider supplied. */}
        {facility.categories.length > 0 || facility.specialties.length > 0 ? (
          <ul className="mt-2.5 flex flex-wrap gap-1.5">
            {facility.categories.map((category) => (
              <li className="badge bg-subtle text-muted" key={`c-${category}`}>
                {humaniseKey(category)}
              </li>
            ))}
            {facility.specialties.map((specialty) => (
              <li className="badge bg-info-tint text-info-ink" key={`s-${specialty}`}>
                {humaniseKey(specialty)}
              </li>
            ))}
          </ul>
        ) : null}

        {/* Provider-supplied facts. Each is behind a null check because each is
            genuinely absent for many facilities. */}
        <dl className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-1.5 text-xs">
          {facility.rating !== null && facility.rating_scale !== null ? (
            <div className="flex items-center gap-1.5">
              <dt className="text-muted">Rating</dt>
              <dd className="font-semibold tabular-nums text-ink-soft">
                {facility.rating.toFixed(1)} / {facility.rating_scale}
                {facility.rating_count !== null ? (
                  <span className="ml-1 font-normal text-muted">
                    ({facility.rating_count})
                  </span>
                ) : null}
              </dd>
            </div>
          ) : null}
          {facility.is_open_now !== null ? (
            <div className="flex items-center gap-1.5">
              <dt className="sr-only">Open now</dt>
              <dd>
                <StatusPill tone={facility.is_open_now ? 'ok' : 'warn'}>
                  {facility.is_open_now ? 'Open now' : 'Closed now'}
                </StatusPill>
              </dd>
            </div>
          ) : null}
          {facility.opening_hours ? (
            <div className="flex items-center gap-1.5">
              <dt className="text-muted">Hours</dt>
              <dd className="text-ink-soft">{facility.opening_hours}</dd>
            </div>
          ) : null}
        </dl>

        <div className="mt-3.5 flex flex-wrap items-center gap-2 border-t border-line-soft pt-3">
          {facility.phone ? (
            <a className="btn-secondary text-xs" href={`tel:${facility.phone}`}>
              <svg
                aria-hidden="true"
                className="h-3.5 w-3.5"
                fill="none"
                stroke="currentColor"
                strokeLinecap="round"
                strokeWidth="2"
                viewBox="0 0 24 24"
              >
                <path d="M4 5.5A1.5 1.5 0 0 1 5.5 4h2A1.5 1.5 0 0 1 9 5.3l.4 2a1.5 1.5 0 0 1-.8 1.6l-1 .5a11 11 0 0 0 5 5l.5-1a1.5 1.5 0 0 1 1.6-.8l2 .4A1.5 1.5 0 0 1 20 16.5v2A1.5 1.5 0 0 1 18.5 20C10.5 20 4 13.5 4 5.5Z" />
              </svg>
              Call
            </a>
          ) : null}
          <a
            className="btn-secondary text-xs"
            href={directionsUrl(facility)}
            rel="noopener noreferrer"
            target="_blank"
          >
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
              <path d="M12 21s7-6.3 7-11a7 7 0 1 0-14 0c0 4.7 7 11 7 11Z" />
              <circle cx="12" cy="10" r="2.4" />
            </svg>
            Directions
          </a>
          {facility.website ? (
            <a
              className="btn-ghost text-xs"
              href={facility.website}
              rel="noopener noreferrer"
              target="_blank"
            >
              Website
            </a>
          ) : null}

          {/* Transparency, not a ranking. Explains why the row is here at all. */}
          {facility.match_reasons.length > 0 ? (
            <button
              aria-expanded={showReasons}
              className="btn-ghost ml-auto text-xs"
              onClick={() => setShowReasons((open) => !open)}
              type="button"
            >
              Why this place?
            </button>
          ) : null}
        </div>

        {showReasons && facility.match_reasons.length > 0 ? (
          <ul className="mt-2.5 space-y-1 rounded-lg bg-subtle p-3">
            {facility.match_reasons.map((reason) => (
              <li className="flex gap-2 text-xs leading-relaxed text-muted" key={reason}>
                <span aria-hidden="true" className="mt-1.5 h-1 w-1 shrink-0 rounded-full bg-accent" />
                {reason}
              </li>
            ))}
            <li className="border-t border-line pt-2 text-xs leading-relaxed text-muted">
              Listed by straight-line distance from your location. This is not a ranking of
              clinical quality.
            </li>
          </ul>
        ) : null}
      </div>
    </li>
  );
}

export function CarePage() {
  const location = useGeolocation();
  const [specialty, setSpecialty] = useState<CareSpecialty>('any');
  const [radiusM, setRadiusM] = useState<number>(10_000);
  const [manualLat, setManualLat] = useState('');
  const [manualLon, setManualLon] = useState('');
  const [manualError, setManualError] = useState<string | null>(null);

  const capabilities = useQuery({
    queryKey: queryKeys.careCapabilities,
    queryFn: () => api.careCapabilities(),
    staleTime: 300_000,
    retry: 1,
  });

  const search = useMutation<CareSearchResponse, unknown, void>({
    mutationFn: () => {
      const coordinates = location.coordinates;
      if (!coordinates) throw new Error('A location is required before searching.');
      return api.careNearby({
        latitude: coordinates.latitude,
        longitude: coordinates.longitude,
        radiusM,
        specialty,
      });
    },
  });

  const radiusChoices = useMemo(() => {
    const maximum = capabilities.data?.radius_max_m ?? 25_000;
    return RADIUS_CHOICES.filter((value) => value <= maximum);
  }, [capabilities.data?.radius_max_m]);

  const handleManualSubmit = useCallback(
    (event: React.FormEvent) => {
      event.preventDefault();
      const latitude = Number.parseFloat(manualLat);
      const longitude = Number.parseFloat(manualLon);
      // Validated here as well as server-side, so the user gets an immediate,
      // specific message instead of a 422.
      if (!Number.isFinite(latitude) || latitude < -90 || latitude > 90) {
        setManualError('Latitude must be a number between -90 and 90.');
        return;
      }
      if (!Number.isFinite(longitude) || longitude < -180 || longitude > 180) {
        setManualError('Longitude must be a number between -180 and 180.');
        return;
      }
      setManualError(null);
      location.setManual(latitude, longitude);
      search.reset();
    },
    [manualLat, manualLon, location, search],
  );

  const isUnavailable =
    capabilities.data && (!capabilities.data.enabled || !capabilities.data.configured);

  return (
    <div className="space-y-6">
      <header className="relative isolate overflow-hidden rounded-2xl border border-line bg-surface px-5 py-6 sm:px-7">
        <GridTexture />
        <div className="relative max-w-3xl">
          <p className="eyebrow">Care navigation</p>
          <h1 className="mt-1.5 text-2xl font-bold tracking-tight text-ink sm:text-3xl">
            Find diabetes care near you
          </h1>
          <p className="mt-2 text-sm leading-relaxed text-muted">
            Search for hospitals and clinics that provide diabetes, endocrinology, neurology or
            diabetic foot care. Results come from a public facility database, not from a list held
            by this project.
          </p>
        </div>
      </header>

      {/* Server cannot serve this feature: say so once, and stop. */}
      {isUnavailable ? (
        <EmptyState
          description={
            capabilities.data && !capabilities.data.enabled
              ? 'Facility search is switched off on this server.'
              : 'Facility search is not configured on this server. The selected provider needs an API key. See docs/SETUP.md.'
          }
          title="Nearby care search is unavailable"
        />
      ) : (
        <>
          {/* ------------------------------------------------ location step */}
          <section aria-labelledby="location-heading" className="card">
            <div className="card-header">
              <div>
                <h2 className="text-sm font-bold text-ink" id="location-heading">
                  1. Choose a location
                </h2>
                <p className="mt-0.5 text-xs leading-relaxed text-muted">
                  {capabilities.data?.privacy_note ??
                    'Your location is used only to run this search and is never stored.'}
                </p>
              </div>
            </div>
            <div className="card-body space-y-4">
              {location.coordinates ? (
                <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-line-soft bg-subtle p-3.5">
                  <div className="min-w-0">
                    <p className="text-xs font-semibold text-ink">Searching around</p>
                    <p className="mt-0.5 font-mono text-xs text-muted">
                      {location.coordinates.latitude.toFixed(5)},{' '}
                      {location.coordinates.longitude.toFixed(5)}
                      {location.coordinates.accuracyM !== null ? (
                        <span className="ml-2 font-sans">
                          &plusmn;{Math.round(location.coordinates.accuracyM)} m
                        </span>
                      ) : null}
                    </p>
                  </div>
                  <button
                    className="btn-ghost text-xs"
                    onClick={() => {
                      location.clear();
                      search.reset();
                    }}
                    type="button"
                  >
                    Change location
                  </button>
                </div>
              ) : (
                <div className="space-y-4">
                  <button
                    className="btn-primary"
                    disabled={location.status === 'prompting'}
                    onClick={location.request}
                    type="button"
                  >
                    {location.status === 'prompting' ? (
                      <>
                        <span
                          aria-hidden="true"
                          className="h-4 w-4 animate-spin rounded-full border-2 border-current border-t-transparent"
                        />
                        Finding your location
                        {'\u2026'}
                      </>
                    ) : (
                      <>
                        <svg
                          aria-hidden="true"
                          className="h-4 w-4"
                          fill="none"
                          stroke="currentColor"
                          strokeLinecap="round"
                          strokeLinejoin="round"
                          strokeWidth="2"
                          viewBox="0 0 24 24"
                        >
                          <path d="M12 21s7-6.3 7-11a7 7 0 1 0-14 0c0 4.7 7 11 7 11Z" />
                          <circle cx="12" cy="10" r="2.4" />
                        </svg>
                        Use my current location
                      </>
                    )}
                  </button>

                  {/* Every failure mode gets its own message, because the remedies
                      differ - a denial cannot be fixed by retrying. */}
                  {location.message ? (
                    <p
                      className="rounded-lg border border-warn-line bg-warn-tint px-3 py-2 text-xs leading-relaxed text-warn-ink"
                      role="status"
                    >
                      {location.message}
                    </p>
                  ) : null}

                  {/* Manual fallback, always available - not only after a denial. */}
                  <form className="border-t border-line-soft pt-4" onSubmit={handleManualSubmit}>
                    <p className="text-xs font-semibold text-ink">
                      Or enter a location manually
                    </p>
                    <div className="mt-2 flex flex-wrap items-end gap-2">
                      <label className="min-w-0 flex-1">
                        <span className="mb-1 block text-xs text-muted">Latitude</span>
                        <input
                          className="input"
                          inputMode="decimal"
                          onChange={(event) => setManualLat(event.target.value)}
                          placeholder="13.0827"
                          value={manualLat}
                        />
                      </label>
                      <label className="min-w-0 flex-1">
                        <span className="mb-1 block text-xs text-muted">Longitude</span>
                        <input
                          className="input"
                          inputMode="decimal"
                          onChange={(event) => setManualLon(event.target.value)}
                          placeholder="80.2707"
                          value={manualLon}
                        />
                      </label>
                      <button className="btn-secondary" type="submit">
                        Use these
                      </button>
                    </div>
                    {manualError ? (
                      <p className="mt-1.5 text-xs text-danger-ink" role="alert">
                        {manualError}
                      </p>
                    ) : null}
                  </form>
                </div>
              )}
            </div>
          </section>

          {/* ------------------------------------------------- filters + run */}
          {location.coordinates ? (
            <section aria-labelledby="filters-heading" className="card">
              <div className="card-header">
                <h2 className="text-sm font-bold text-ink" id="filters-heading">
                  2. What are you looking for?
                </h2>
              </div>
              <div className="card-body space-y-4">
                <div className="grid gap-4 sm:grid-cols-2">
                  <label>
                    <span className="label mb-1.5">Type of care</span>
                    <select
                      className="select"
                      onChange={(event) => setSpecialty(event.target.value as CareSpecialty)}
                      value={specialty}
                    >
                      {(capabilities.data?.specialties ?? ['any']).map((value) => (
                        <option key={value} value={value}>
                          {value === 'any' ? 'Any diabetes-related care' : humaniseKey(value)}
                        </option>
                      ))}
                    </select>
                  </label>

                  <div>
                    <span className="label mb-1.5">Within</span>
                    <div
                      className="flex gap-1 rounded-xl border border-line bg-subtle p-1"
                      role="group"
                      aria-label="Search radius"
                    >
                      {radiusChoices.map((value) => (
                        <button
                          aria-pressed={radiusM === value}
                          className={`flex-1 rounded-lg px-3 py-1.5 text-sm font-semibold transition-colors ${
                            radiusM === value
                              ? 'bg-surface text-accent-ink shadow-sm'
                              : 'text-muted hover:text-ink'
                          }`}
                          key={value}
                          onClick={() => setRadiusM(value)}
                          type="button"
                        >
                          {value / 1_000} km
                        </button>
                      ))}
                    </div>
                  </div>
                </div>

                <button
                  className="btn-primary"
                  disabled={search.isPending}
                  onClick={() => search.mutate()}
                  type="button"
                >
                  {search.isPending ? (
                    <>
                      <span
                        aria-hidden="true"
                        className="h-4 w-4 animate-spin rounded-full border-2 border-current border-t-transparent"
                      />
                      Searching
                      {'\u2026'}
                    </>
                  ) : (
                    'Search nearby care'
                  )}
                </button>
              </div>
            </section>
          ) : null}

          {/* ---------------------------------------------------- results */}
          {search.isPending ? (
            <div aria-busy="true" className="space-y-3">
              <span className="sr-only">Searching for nearby facilities</span>
              {Array.from({ length: 3 }, (_, index) => (
                <div className="card" key={index}>
                  <div className="card-body space-y-3">
                    <Skeleton className="h-4 w-52" />
                    <Skeleton className="h-3 w-full" />
                    <Skeleton className="h-3 w-2/3" />
                  </div>
                </div>
              ))}
            </div>
          ) : null}

          {search.isError ? (
            <ErrorState
              error={search.error}
              onRetry={
                // A 503 from the provider is worth retrying. A configuration
                // problem is not, so no retry is offered for it.
                search.error instanceof ApiError &&
                search.error.code === 'care_search_not_configured'
                  ? undefined
                  : () => search.mutate()
              }
            />
          ) : null}

          {search.isSuccess ? (
            <section aria-labelledby="results-heading">
              <SectionHeader
                description={`${search.data.result_count} within ${
                  search.data.radius_m / 1_000
                } km, nearest first. Distances are straight-line, not travel distance.`}
                eyebrow="Results"
                id="results-heading"
                title="Nearby diabetes care"
              />

              {search.data.facilities.length === 0 ? (
                <EmptyState
                  action={
                    <button className="btn-secondary" onClick={() => search.mutate()} type="button">
                      Search again
                    </button>
                  }
                  description="No facility in the public database matched this type of care within the chosen radius. Try a larger radius or a broader type of care."
                  title="No facilities found nearby"
                />
              ) : (
                <ul className="space-y-3">
                  {search.data.facilities.map((facility, index) => (
                    <FacilityCard facility={facility} index={index} key={facility.provider_id} />
                  ))}
                </ul>
              )}

              {/* Caveats the provider gave us, plus its licence attribution. */}
              {search.data.notes.length > 0 ? (
                <ul className="mt-4 space-y-1.5 rounded-xl border border-line-soft bg-subtle p-3.5">
                  {search.data.notes.map((note) => (
                    <li className="text-xs leading-relaxed text-muted" key={note}>
                      {note}
                    </li>
                  ))}
                </ul>
              ) : null}
              <p className="mt-3 text-xs text-faint">{search.data.attribution}</p>
            </section>
          ) : null}
        </>
      )}

      {/* Safety framing. This page suggests where to go, never what is wrong. */}
      <section className="rounded-2xl border border-warn-line bg-warn-tint p-5">
        <h2 className="text-sm font-bold text-warn-ink">Before you travel</h2>
        <p className="mt-1.5 text-sm leading-relaxed text-warn-ink">
          Facility details come from a public database and may be out of date. Call ahead to confirm
          that a place offers the care you need and is open. If your symptoms are severe or worsening
          quickly, seek urgent medical attention rather than waiting for an appointment.
        </p>
        <p className="mt-2 text-sm leading-relaxed text-warn-ink">
          This page helps you find care. It does not diagnose any condition, and no facility here is
          endorsed by this project.{' '}
          <Link className="underline" to="/about">
            About this prototype
          </Link>
          .
        </p>
      </section>
    </div>
  );
}
