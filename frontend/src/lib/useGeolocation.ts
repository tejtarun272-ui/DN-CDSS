/**
 * Browser geolocation, requested only on an explicit user action.
 *
 * Consent before capability
 * ------------------------
 * This hook never asks for a position on mount. `request()` must be called from a
 * user gesture, which means the browser's permission prompt only ever appears
 * after the interface has explained why the location is needed. Asking on mount is
 * the common shortcut and it trains people to dismiss the prompt.
 *
 * Why the status is a union rather than a pair of booleans
 * ------------------------------------------------------
 * `denied`, `unsupported` and `error` need different interfaces: a denial is
 * permanent until the user changes a browser setting, so retrying is pointless and
 * the UI should offer manual entry instead; a timeout is worth retrying. Collapsing
 * these into `hasError` produces a "Try again" button that cannot work.
 *
 * What this hook does NOT do
 * -------------------------
 * No watching, no caching to storage, no sending anywhere. It resolves a position
 * once and holds it in memory for the lifetime of the component. Persisting a
 * location would outlive the consent that produced it.
 */

import { useCallback, useMemo, useState } from 'react';

export type GeolocationStatus =
  | 'idle'
  | 'unsupported'
  | 'prompting'
  | 'granted'
  | 'denied'
  | 'unavailable'
  | 'timeout';

export interface Coordinates {
  latitude: number;
  longitude: number;
  /** Reported accuracy radius in metres, when the browser supplies one. */
  accuracyM: number | null;
}

interface GeolocationState {
  status: GeolocationStatus;
  coordinates: Coordinates | null;
  /** Set for the failure statuses; null otherwise. */
  message: string | null;
}

const MESSAGES: Partial<Record<GeolocationStatus, string>> = {
  unsupported:
    'This browser does not provide location access. You can enter coordinates manually instead.',
  denied:
    'Location permission was declined. You can enter a location manually, or allow access in your browser settings and try again.',
  unavailable:
    'Your device could not determine a location. You can enter one manually instead.',
  timeout: 'Finding your location took too long. You can try again or enter a location manually.',
};

export interface UseGeolocation extends GeolocationState {
  /** Ask the browser for a position. Call from a user gesture. */
  request: () => void;
  /** Use a location the user typed, bypassing the browser entirely. */
  setManual: (latitude: number, longitude: number) => void;
  /** Forget the position held in memory. */
  clear: () => void;
  isSupported: boolean;
}

export function useGeolocation(): UseGeolocation {
  const isSupported = useMemo(
    () => typeof navigator !== 'undefined' && 'geolocation' in navigator,
    [],
  );
  const [state, setState] = useState<GeolocationState>({
    status: 'idle',
    coordinates: null,
    message: null,
  });

  const request = useCallback(() => {
    if (!isSupported) {
      setState({ status: 'unsupported', coordinates: null, message: MESSAGES.unsupported! });
      return;
    }
    setState({ status: 'prompting', coordinates: null, message: null });

    navigator.geolocation.getCurrentPosition(
      (position) => {
        setState({
          status: 'granted',
          coordinates: {
            latitude: position.coords.latitude,
            longitude: position.coords.longitude,
            accuracyM:
              typeof position.coords.accuracy === 'number' ? position.coords.accuracy : null,
          },
          message: null,
        });
      },
      (error) => {
        // Mapped individually because the remedies differ.
        const status: GeolocationStatus =
          error.code === error.PERMISSION_DENIED
            ? 'denied'
            : error.code === error.TIMEOUT
              ? 'timeout'
              : 'unavailable';
        setState({ status, coordinates: null, message: MESSAGES[status] ?? error.message });
      },
      {
        // High accuracy is not needed to find a hospital a few kilometres away, and
        // asking for it costs battery and time (it can engage GPS outdoors).
        enableHighAccuracy: false,
        timeout: 12_000,
        // A position from the last five minutes is fine for this purpose and avoids
        // a second hardware fix.
        maximumAge: 300_000,
      },
    );
  }, [isSupported]);

  const setManual = useCallback((latitude: number, longitude: number) => {
    setState({
      status: 'granted',
      coordinates: { latitude, longitude, accuracyM: null },
      message: null,
    });
  }, []);

  const clear = useCallback(() => {
    setState({ status: 'idle', coordinates: null, message: null });
  }, []);

  return { ...state, request, setManual, clear, isSupported };
}
