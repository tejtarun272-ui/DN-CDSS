/**
 * Theme-aware chart configuration for recharts.
 *
 * Why the colours live here as literals
 * ------------------------------------
 * recharts renders SVG and needs concrete colour strings for `stroke`, `fill` and
 * inline tooltip styles - a `var(--chart-grid)` reference works for CSS but not for
 * every prop recharts forwards, and reading computed custom properties per render
 * would mean a layout read on every paint (and returns nothing under jsdom, so the
 * tests would silently exercise a different code path).
 *
 * So the two palettes are declared explicitly and selected by the resolved theme.
 * These are UI configuration mirroring the CSS tokens, not data: no number, label
 * or series in any chart comes from this file.
 *
 * Contrast, not inversion
 * -----------------------
 * The dark series palette is not the light one lightened. Saturated mid-tones that
 * read well on white turn muddy on a dark canvas, so the dark set is shifted toward
 * higher lightness and lower saturation, and the grid drops to a near-invisible
 * hairline - on dark backgrounds a grid at the same contrast as its light
 * counterpart dominates the data.
 */

import type { ReactNode } from 'react';

import { useTheme, type ResolvedTheme } from '@/lib/theme';

export interface ChartTheme {
  grid: string;
  axis: string;
  tick: { fill: string; fontSize: number };
  /** Spread onto `<Tooltip />`. */
  tooltip: {
    contentStyle: React.CSSProperties;
    itemStyle: React.CSSProperties;
    labelStyle: React.CSSProperties;
    cursor: { fill: string };
  };
  /** Categorical series colours, used in order. */
  series: readonly string[];
  /** Single-series default. */
  primary: string;
}

const LIGHT: ChartTheme = {
  grid: '#e6ecee',
  axis: '#7b8b95',
  tick: { fill: '#5b6b75', fontSize: 11 },
  tooltip: {
    contentStyle: {
      background: '#ffffff',
      border: '1px solid #e2e8ea',
      borderRadius: '0.625rem',
      boxShadow: '0 16px 40px -12px rgb(15 31 42 / 0.22)',
      fontSize: '0.75rem',
      color: '#0f1f2a',
    },
    itemStyle: { color: '#33454f' },
    labelStyle: { color: '#0f1f2a', fontWeight: 600 },
    cursor: { fill: 'rgb(15 31 42 / 0.04)' },
  },
  series: ['#0f766e', '#0284c7', '#7c3aed', '#c026d3', '#ea580c', '#65a30d'],
  primary: '#0f766e',
};

const DARK: ChartTheme = {
  grid: '#1e3038',
  axis: '#7f959e',
  tick: { fill: '#9aaeb6', fontSize: 11 },
  tooltip: {
    contentStyle: {
      background: '#16242c',
      border: '1px solid #2e444e',
      borderRadius: '0.625rem',
      boxShadow: '0 20px 48px -16px rgb(0 0 0 / 0.75)',
      fontSize: '0.75rem',
      color: '#eaf2f4',
    },
    itemStyle: { color: '#c6d5da' },
    labelStyle: { color: '#eaf2f4', fontWeight: 600 },
    cursor: { fill: 'rgb(255 255 255 / 0.05)' },
  },
  series: ['#2dd4bf', '#38bdf8', '#a78bfa', '#e879f9', '#fb923c', '#a3e635'],
  primary: '#2dd4bf',
};

export function chartThemeFor(theme: ResolvedTheme): ChartTheme {
  return theme === 'dark' ? DARK : LIGHT;
}

export function useChartTheme(): ChartTheme {
  const { theme } = useTheme();
  return chartThemeFor(theme);
}

/**
 * Card wrapper for a chart, with an explicit empty state.
 *
 * `isEmpty` is the caller's decision, and when it is true the chart is not
 * rendered at all. A chart with no series draws empty axes, which reads as "zero"
 * rather than "no data" - a meaningful difference in a research dashboard, and the
 * reason this wrapper exists instead of each page inventing its own placeholder.
 */
export function ChartFrame({
  title,
  description,
  isEmpty,
  emptyMessage = 'No data available yet.',
  children,
  action,
  height = 260,
}: {
  title: string;
  description?: string;
  isEmpty: boolean;
  emptyMessage?: string;
  children: ReactNode;
  action?: ReactNode;
  height?: number;
}) {
  return (
    <section className="card">
      <div className="card-header">
        <div className="min-w-0">
          <h3 className="text-sm font-bold text-ink">{title}</h3>
          {description ? <p className="mt-0.5 text-xs text-muted">{description}</p> : null}
        </div>
        {action ? <div className="shrink-0">{action}</div> : null}
      </div>
      <div className="card-body">
        {isEmpty ? (
          <div
            className="flex flex-col items-center justify-center gap-1.5 rounded-lg border border-dashed border-line text-center"
            style={{ height }}
          >
            <svg
              aria-hidden="true"
              className="h-6 w-6 text-faint"
              fill="none"
              stroke="currentColor"
              strokeLinecap="round"
              strokeWidth="1.6"
              viewBox="0 0 24 24"
            >
              <path d="M4 19h16M6 16V9M11 16V6M16 16v-4" />
            </svg>
            <p className="text-sm font-medium text-muted">{emptyMessage}</p>
          </div>
        ) : (
          <div style={{ height }}>{children}</div>
        )}
      </div>
    </section>
  );
}
