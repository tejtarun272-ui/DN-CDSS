/**
 * Shared presentational primitives.
 *
 * These exist to stop the same twelve utility classes being retyped in nine
 * pages, not to build a component library. Anything here is purely visual: no
 * component in this file fetches, derives or interprets clinical data.
 *
 * One rule worth stating, because it is the difference between an honest and a
 * dishonest interface: `StatusPill` renders the tone it is *given*. It has no
 * default of "ok" and no fallback that turns an unknown state green. A caller
 * that cannot determine a status must pass `unknown` and the pill will say so.
 */

import type { ReactNode } from 'react';

/* ------------------------------------------------------------------ status */

export type StatusTone = 'ok' | 'warn' | 'danger' | 'info' | 'unknown';

const TONE_CLASSES: Record<StatusTone, string> = {
  ok: 'bg-ok-tint text-ok-ink',
  warn: 'bg-warn-tint text-warn-ink',
  danger: 'bg-danger-tint text-danger-ink',
  info: 'bg-info-tint text-info-ink',
  unknown: 'bg-subtle text-muted',
};

const DOT_CLASSES: Record<StatusTone, string> = {
  ok: 'bg-ok-ink',
  warn: 'bg-warn-ink',
  danger: 'bg-danger-ink',
  info: 'bg-info-ink',
  unknown: 'bg-faint',
};

/**
 * Map a backend status string onto a visual tone.
 *
 * Deliberately conservative: only the values the API actually documents as
 * healthy map to `ok`. Anything unrecognised becomes `unknown` rather than
 * optimistically green, so a new backend state can never be misreported as fine.
 */
export function toneForStatus(status: string | null | undefined): StatusTone {
  switch ((status ?? '').toLowerCase()) {
    case 'ok':
    case 'ready':
    case 'healthy':
    case 'available':
      return 'ok';
    case 'degraded':
    case 'loading':
    case 'pending':
    case 'unavailable':
      return 'warn';
    case 'error':
    case 'failed':
    case 'down':
      return 'danger';
    case '':
      return 'unknown';
    default:
      return 'unknown';
  }
}

export function StatusPill({
  tone,
  children,
  pulse = false,
}: {
  tone: StatusTone;
  children: ReactNode;
  /** Show a live halo. Only for states that are genuinely being polled. */
  pulse?: boolean;
}) {
  return (
    <span className={`badge ${TONE_CLASSES[tone]}`}>
      <span className="relative grid h-2 w-2 shrink-0 place-items-center">
        {pulse ? (
          <span
            aria-hidden="true"
            className={`motion-decorative absolute h-2 w-2 rounded-full ${DOT_CLASSES[tone]} animate-pulse-ring`}
          />
        ) : null}
        <span aria-hidden="true" className={`h-2 w-2 rounded-full ${DOT_CLASSES[tone]}`} />
      </span>
      {children}
    </span>
  );
}

/* ----------------------------------------------------------------- headings */

export function SectionHeader({
  eyebrow,
  title,
  description,
  action,
  id,
}: {
  eyebrow?: string;
  title: string;
  description?: string;
  action?: ReactNode;
  id?: string;
}) {
  return (
    <div className="mb-4 flex flex-wrap items-end justify-between gap-3">
      <div className="min-w-0">
        {eyebrow ? <p className="eyebrow mb-1">{eyebrow}</p> : null}
        <h2 id={id} className="text-lg font-bold tracking-tight text-ink sm:text-xl">
          {title}
        </h2>
        {description ? (
          <p className="mt-1 max-w-2xl text-sm leading-relaxed text-muted">{description}</p>
        ) : null}
      </div>
      {action ? <div className="shrink-0">{action}</div> : null}
    </div>
  );
}

/* ----------------------------------------------------------------- skeleton */

export function Skeleton({ className = '' }: { className?: string }) {
  return <span aria-hidden="true" className={`skeleton block ${className}`} />;
}

/**
 * Placeholder matching the shape of a card grid.
 *
 * Announced via `aria-busy` on a live region rather than a spinner, so a screen
 * reader hears "loading" once instead of narrating decorative boxes.
 */
export function SkeletonCards({ count = 4, className = '' }: { count?: number; className?: string }) {
  return (
    <div aria-busy="true" aria-live="polite" className={className}>
      <span className="sr-only">Loading</span>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {Array.from({ length: count }, (_, index) => (
          <div className="card" key={index}>
            <div className="card-body space-y-3">
              <Skeleton className="h-3 w-24" />
              <Skeleton className="h-6 w-16" />
              <Skeleton className="h-3 w-full" />
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

/* -------------------------------------------------------------- metric tile */

export function MetricTile({
  label,
  value,
  hint,
  tone = 'default',
}: {
  label: string;
  /** Pre-formatted by the caller. This component never computes a number. */
  value: ReactNode;
  hint?: ReactNode;
  tone?: 'default' | 'accent';
}) {
  return (
    <div className="card card-interactive">
      <div className="card-body">
        <p className="text-xs font-medium uppercase tracking-wide text-muted">{label}</p>
        <p
          className={`mt-1.5 text-2xl font-bold tabular-nums tracking-tight ${
            tone === 'accent' ? 'text-accent-ink' : 'text-ink'
          }`}
        >
          {value}
        </p>
        {hint ? <p className="mt-1 text-xs leading-relaxed text-muted">{hint}</p> : null}
      </div>
    </div>
  );
}

/* ------------------------------------------------------------ progress ring */

/**
 * Ring gauge for a bounded count, e.g. "3 of 13 screening indicators".
 *
 * Takes `value` and `max` separately and always renders the denominator. A ring
 * showing a bare percentage would read as a probability, which this system does
 * not produce - the number is a count of matched screening items, nothing more.
 */
export function ProgressRing({
  value,
  max,
  label,
  caption,
  size = 128,
}: {
  value: number;
  max: number;
  label?: string;
  caption?: string;
  size?: number;
}) {
  const safeMax = max > 0 ? max : 1;
  const fraction = Math.max(0, Math.min(1, value / safeMax));
  const stroke = 10;
  const radius = (size - stroke) / 2;
  const circumference = 2 * Math.PI * radius;

  return (
    <div className="flex flex-col items-center">
      <div className="relative" style={{ width: size, height: size }}>
        <svg
          height={size}
          width={size}
          viewBox={`0 0 ${size} ${size}`}
          role="img"
          aria-label={
            label ? `${label}: ${value} of ${max}` : `${value} of ${max}`
          }
          className="-rotate-90"
        >
          <circle
            cx={size / 2}
            cy={size / 2}
            r={radius}
            fill="none"
            stroke="var(--line)"
            strokeWidth={stroke}
          />
          <circle
            cx={size / 2}
            cy={size / 2}
            r={radius}
            fill="none"
            stroke="var(--accent)"
            strokeWidth={stroke}
            strokeLinecap="round"
            strokeDasharray={circumference}
            strokeDashoffset={circumference * (1 - fraction)}
            style={{ transition: 'stroke-dashoffset 0.9s var(--ease-out-soft)' }}
          />
        </svg>
        <div className="absolute inset-0 grid place-items-center text-center">
          <div>
            <span className="block text-3xl font-bold tabular-nums leading-none text-ink">
              {value}
            </span>
            <span className="mt-0.5 block text-xs font-medium text-muted">of {max}</span>
          </div>
        </div>
      </div>
      {caption ? (
        <p className="mt-2 max-w-[16rem] text-center text-xs leading-relaxed text-muted">
          {caption}
        </p>
      ) : null}
    </div>
  );
}

/* ---------------------------------------------------------------- meter bar */

export function MeterBar({
  fraction,
  label,
  valueLabel,
}: {
  /** 0..1. Clamped, because a malformed value must not paint outside the track. */
  fraction: number;
  label: string;
  valueLabel: string;
}) {
  const width = `${Math.max(0, Math.min(1, fraction)) * 100}%`;
  return (
    <div>
      <div className="flex items-baseline justify-between gap-2">
        <span className="truncate text-sm text-ink-soft">{label}</span>
        <span className="shrink-0 text-xs font-semibold tabular-nums text-muted">{valueLabel}</span>
      </div>
      <div className="mt-1.5 h-2 overflow-hidden rounded-full bg-subtle">
        <div
          className="h-full rounded-full bg-accent"
          style={{ width, transition: 'width 0.7s var(--ease-out-soft)' }}
        />
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ tab bar */

/** Stable DOM id for a tab, so a panel can point back at it. */
export function tabId(id: string): string {
  return `tab-${id}`;
}

/**
 * Tablist implementing the ARIA tabs pattern.
 *
 * The full pattern, not half of it. A `role="tab"` with no associated panel and no
 * keyboard handling is worse than a plain button, because it promises a structure
 * assistive tech then cannot find. So this provides:
 *
 * - `aria-selected` and `aria-controls` on every tab, pointing at `panelId`;
 * - roving `tabIndex`, so the tablist is one tab stop and arrows move within it;
 * - Left/Right/Home/End handling, which is what a screen-reader user expects once
 *   they hear "tab list".
 *
 * The caller is responsible for rendering the matching
 * `<div role="tabpanel" id={panelId} aria-labelledby={tabId(active)}>`.
 */
export function TabBar<T extends string>({
  tabs,
  active,
  onChange,
  label,
  panelId,
}: {
  tabs: ReadonlyArray<{ id: T; label: string; count?: number }>;
  active: T;
  onChange: (id: T) => void;
  label: string;
  panelId: string;
}) {
  const activeIndex = tabs.findIndex((tab) => tab.id === active);

  function handleKeyDown(event: React.KeyboardEvent<HTMLDivElement>) {
    const lastIndex = tabs.length - 1;
    let nextIndex: number | null = null;
    if (event.key === 'ArrowRight') nextIndex = activeIndex >= lastIndex ? 0 : activeIndex + 1;
    if (event.key === 'ArrowLeft') nextIndex = activeIndex <= 0 ? lastIndex : activeIndex - 1;
    if (event.key === 'Home') nextIndex = 0;
    if (event.key === 'End') nextIndex = lastIndex;
    if (nextIndex === null) return;

    const next = tabs[nextIndex];
    if (!next) return;
    event.preventDefault();
    onChange(next.id);
    // Move focus with selection, which is the expected behaviour for an
    // automatically-activated tablist.
    document.getElementById(tabId(next.id))?.focus();
  }

  return (
    <div
      aria-label={label}
      className="flex gap-1 overflow-x-auto rounded-xl border border-line bg-surface p-1 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden"
      onKeyDown={handleKeyDown}
      role="tablist"
    >
      {tabs.map((tab) => {
        const isActive = tab.id === active;
        return (
          <button
            aria-controls={panelId}
            aria-selected={isActive}
            className={`relative shrink-0 rounded-lg px-3 py-2 text-sm font-semibold transition-colors ${
              isActive
                ? 'bg-accent-tint text-accent-ink'
                : 'text-muted hover:bg-subtle hover:text-ink'
            }`}
            id={tabId(tab.id)}
            key={tab.id}
            onClick={() => onChange(tab.id)}
            role="tab"
            tabIndex={isActive ? 0 : -1}
            type="button"
          >
            {tab.label}
            {typeof tab.count === 'number' ? (
              <span className="ml-1.5 text-xs font-medium tabular-nums opacity-70">
                {tab.count}
              </span>
            ) : null}
          </button>
        );
      })}
    </div>
  );
}
