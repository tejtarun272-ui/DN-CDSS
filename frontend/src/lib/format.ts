/**
 * Presentation helpers.
 *
 * Everything here is pure formatting of values that came from the API. No
 * clinical thresholds and no scoring logic live in the frontend: the backend
 * decides, the frontend renders.
 */

/** Human-readable duration from a day count returned by the API. */
export function formatDuration(days: number | null | undefined): string {
  if (days === null || days === undefined || !Number.isFinite(days)) return '\u2014';
  if (days < 1) return 'less than a day';
  if (days < 14) return `${Math.round(days)} day${Math.round(days) === 1 ? '' : 's'}`;
  if (days < 60) {
    const weeks = Math.round(days / 7);
    return `${weeks} week${weeks === 1 ? '' : 's'}`;
  }
  if (days < 365) {
    const months = Math.round(days / 30.4375);
    return `${months} month${months === 1 ? '' : 's'}`;
  }
  const years = days / 365.25;
  const rounded = years >= 10 ? Math.round(years) : Math.round(years * 10) / 10;
  return `${rounded} year${rounded === 1 ? '' : 's'}`;
}

export function formatMs(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return '\u2014';
  if (value < 1) return '<1 ms';
  if (value < 1000) return `${Math.round(value)} ms`;
  return `${(value / 1000).toFixed(value < 10_000 ? 2 : 1)} s`;
}

export function formatPercent(value: number | null | undefined, digits = 0): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return '\u2014';
  return `${(value * 100).toFixed(digits)}%`;
}

export function formatNumber(value: number | null | undefined, digits = 0): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return '\u2014';
  return value.toLocaleString(undefined, {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
}

export function formatParameters(count: number | null | undefined): string {
  if (!count || !Number.isFinite(count)) return '\u2014';
  if (count >= 1e9) return `${(count / 1e9).toFixed(2)}B`;
  if (count >= 1e6) return `${(count / 1e6).toFixed(1)}M`;
  if (count >= 1e3) return `${(count / 1e3).toFixed(1)}K`;
  return String(count);
}

export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return '\u2014';
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return '\u2014';
  return date.toLocaleString(undefined, {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
}

export function formatRelative(iso: string | null | undefined): string {
  if (!iso) return '\u2014';
  const then = new Date(iso).getTime();
  if (Number.isNaN(then)) return '\u2014';
  const seconds = Math.round((Date.now() - then) / 1000);
  if (seconds < 60) return 'just now';
  if (seconds < 3600) return `${Math.floor(seconds / 60)} min ago`;
  if (seconds < 86_400) return `${Math.floor(seconds / 3600)} h ago`;
  if (seconds < 604_800) return `${Math.floor(seconds / 86_400)} d ago`;
  return formatDateTime(iso);
}

/** `symptom.burning` -> `Burning`, used only as a fallback when no label exists. */
export function humaniseKey(key: string | null | undefined): string {
  if (!key) return '\u2014';
  const tail = key.includes('.') ? key.split('.').slice(1).join('.') : key;
  const spaced = tail.replace(/[._-]+/g, ' ').trim();
  return spaced.charAt(0).toUpperCase() + spaced.slice(1);
}

/** `BODY_LOCATION` -> `Body location`. */
export function humaniseEntityType(value: string): string {
  const spaced = value.replace(/_/g, ' ').toLowerCase();
  return spaced.charAt(0).toUpperCase() + spaced.slice(1);
}

/**
 * Tailwind classes per evidence-strength band.
 *
 * Deliberately a single-hue progression rather than a red/amber/green traffic
 * light: the score is an indicator count, not a severity or danger rating, and a
 * red badge would assert a judgement the methodology does not make.
 */
export function evidenceStrengthClasses(band: string | null | undefined): string {
  switch (band) {
    case 'extensive':
      return 'bg-sky-900 text-white';
    case 'substantial':
      return 'bg-sky-700 text-white';
    case 'moderate':
      return 'bg-sky-100 text-sky-900 ring-1 ring-sky-300';
    case 'limited':
      return 'bg-sky-50 text-sky-800 ring-1 ring-sky-200';
    case 'insufficient_information':
      return 'bg-slate-100 text-slate-700 ring-1 ring-slate-300';
    default:
      return 'bg-slate-100 text-slate-700 ring-1 ring-slate-300';
  }
}

/** Distinct tint per entity type for mention highlighting and badges. */
export function entityTypeClasses(entityType: string): string {
  switch (entityType) {
    case 'SYMPTOM':
      return 'bg-teal-100 text-teal-900 ring-1 ring-teal-300';
    case 'RED_FLAG':
      return 'bg-alert-50 text-alert-700 ring-1 ring-alert-200';
    case 'BODY_LOCATION':
      return 'bg-indigo-100 text-indigo-900 ring-1 ring-indigo-300';
    case 'DURATION':
      return 'bg-amber-100 text-amber-900 ring-1 ring-amber-300';
    case 'SEVERITY':
      return 'bg-fuchsia-100 text-fuchsia-900 ring-1 ring-fuchsia-300';
    case 'FREQUENCY':
    case 'TEMPORAL_PATTERN':
      return 'bg-cyan-100 text-cyan-900 ring-1 ring-cyan-300';
    case 'RISK_FACTOR':
    case 'MEDICAL_HISTORY':
      return 'bg-violet-100 text-violet-900 ring-1 ring-violet-300';
    case 'ONSET':
      return 'bg-lime-100 text-lime-900 ring-1 ring-lime-300';
    default:
      return 'bg-slate-100 text-slate-700 ring-1 ring-slate-300';
  }
}

/** Background tint used for the inline highlight underline. */
export function entityTypeTint(entityType: string): string {
  switch (entityType) {
    case 'SYMPTOM':
      return '#99f6e4';
    case 'RED_FLAG':
      return '#fecaca';
    case 'BODY_LOCATION':
      return '#c7d2fe';
    case 'DURATION':
      return '#fde68a';
    case 'SEVERITY':
      return '#f5d0fe';
    case 'FREQUENCY':
    case 'TEMPORAL_PATTERN':
      return '#a5f3fc';
    case 'RISK_FACTOR':
    case 'MEDICAL_HISTORY':
      return '#ddd6fe';
    case 'ONSET':
      return '#d9f99d';
    default:
      return '#e2e8f0';
  }
}

/**
 * True when a string contains any supported Indic script, so an Indic-capable
 * font stack can be applied.
 *
 * Covers Devanagari, Tamil, Telugu, Kannada and Malayalam. Checking only
 * Devanagari - as the Hindi-only version did - would leave the four Dravidian
 * scripts rendering in the Latin font stack.
 */
export function hasIndicScript(text: string): boolean {
  return /[\u0900-\u097F\u0B80-\u0BFF\u0C00-\u0C7F\u0C80-\u0CFF\u0D00-\u0D7F]/.test(text);
}

/** @deprecated Use {@link hasIndicScript}; kept so existing callers compile. */
export function hasDevanagari(text: string): boolean {
  return hasIndicScript(text);
}

/**
 * Fallback display name for a language value.
 *
 * Prefer the API's `display_name` / `LanguageInfo.display_name`, which is built
 * from the localisation bundles and renders code-mixed input as "Hindi + English".
 * This exists only for places that hold a bare value, such as a history row
 * filter, and it must never be used to override a `display_name` the API sent.
 */
export function languageLabel(value: string): string {
  if (value === 'mixed') return 'Code-mixed';
  return humaniseKey(value);
}

/** Unicode blocks for the scripts this project supports, in table order. */
const SCRIPT_RANGES: ReadonlyArray<{ script: string; pattern: RegExp }> = [
  { script: 'Devanagari', pattern: /[\u0900-\u097F]/g },
  { script: 'Telugu', pattern: /[\u0C00-\u0C7F]/g },
  { script: 'Kannada', pattern: /[\u0C80-\u0CFF]/g },
  { script: 'Malayalam', pattern: /[\u0D00-\u0D7F]/g },
  { script: 'Tamil', pattern: /[\u0B80-\u0BFF]/g },
  { script: 'Latin', pattern: /[A-Za-z]/g },
];

export interface ScriptReading {
  /** Dominant script name, or null when there are no letters yet. */
  script: string | null;
  /** Share of letters written in it, 0..1. */
  share: number;
  /** True when a second script holds a meaningful share, i.e. code-mixed input. */
  isMixed: boolean;
}

/**
 * Which script the user is typing in, computed locally.
 *
 * Deliberately reports the SCRIPT and never guesses the language. Script is a
 * property of the characters and can be determined exactly with a regex; language
 * is an inference, and for Latin text it is genuinely ambiguous - "mere pair mein
 * jalan hai" is romanised Hindi, not English. The backend owns that decision and
 * reports its reasoning, so the input box shows only what can be known for certain
 * and lets the server fill in the rest after analysis.
 *
 * This is also why no network call is made per keystroke: counting characters is
 * free, and asking a server to classify a half-typed sentence would be both slow
 * and misleading.
 */
export function detectScript(text: string): ScriptReading {
  if (!text) return { script: null, share: 0, isMixed: false };

  const counts = SCRIPT_RANGES.map(({ script, pattern }) => ({
    script,
    count: (text.match(pattern) ?? []).length,
  })).filter((entry) => entry.count > 0);

  const total = counts.reduce((sum, entry) => sum + entry.count, 0);
  if (total === 0) return { script: null, share: 0, isMixed: false };

  counts.sort((a, b) => b.count - a.count);
  const dominant = counts[0];
  if (!dominant) return { script: null, share: 0, isMixed: false };

  const second = counts[1];
  return {
    script: dominant.script,
    share: dominant.count / total,
    // A tenth of the letters is enough to call it mixed: English clinical terms
    // inside an Indic sentence are usually a small minority of the characters.
    isMixed: Boolean(second && second.count / total >= 0.1),
  };
}
