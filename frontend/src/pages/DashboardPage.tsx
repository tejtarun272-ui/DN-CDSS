/**
 * Research dashboard.
 *
 * Hard rule: every figure comes from `GET /api/statistics`, which aggregates
 * stored rows. When `has_data` is false the page says "No assessment data
 * available yet" and renders no charts at all. There are no seeded series, no
 * sample data and no placeholder numbers anywhere in this file.
 *
 * Evaluation metrics are read from `GET /api/evaluation`, which reports
 * "Not evaluated yet" for any report that has not been generated, together with
 * the command that produces it.
 */

import { Link } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';

import { useChartTheme } from '@/components/charts';
import { GridTexture } from '@/components/NeuralBackground';
import { EmptyState, ErrorState, LoadingState } from '@/components/States';
import { api, queryKeys } from '@/lib/api';
import { formatMs, formatNumber, formatPercent, humaniseKey } from '@/lib/format';
import type { CountedItem } from '@/lib/types';


export function DashboardPage() {
  // Chart colours follow the active theme; see components/charts.tsx.
  const chart = useChartTheme();
  const stats = useQuery({
    queryKey: queryKeys.statistics,
    queryFn: () => api.statistics(),
    refetchInterval: 30_000,
  });
  const evaluation = useQuery({
    queryKey: queryKeys.evaluation,
    queryFn: () => api.evaluation(),
  });

  if (stats.isLoading) return <LoadingState title="Loading research statistics" />;
  if (stats.isError) return <ErrorState error={stats.error} onRetry={() => stats.refetch()} />;
  if (!stats.data) return <EmptyState title="No statistics available" />;

  const data = stats.data;
  const knowledge = data.knowledge as Record<string, unknown>;
  const terminology = (knowledge.terminology ?? {}) as Record<string, number>;
  const ruleset = knowledge.active_ruleset as Record<string, unknown> | null;

  return (
    <div className="space-y-6">
      <header className="relative isolate overflow-hidden rounded-2xl border border-line bg-surface px-5 py-6 sm:px-7">
        <GridTexture />
        <div className="relative max-w-3xl">
          <p className="eyebrow">Analytics</p>
          <h1 className="mt-1.5 text-2xl font-bold tracking-tight text-ink sm:text-3xl">
            Research dashboard
          </h1>
          <p className="mt-2 text-sm leading-relaxed text-muted">
            Aggregates computed from stored assessments. Nothing on this page is simulated: if a
            figure is absent, the underlying data does not exist yet.
          </p>
          {/*
            The clinical cohort is a sub-view of this page rather than a top-level
            destination, so it is reached from here instead of from the header.
          */}
          <Link className="btn-secondary mt-4 inline-flex" to="/cohort">
            Clinical cohort reference
            <span aria-hidden="true">&rarr;</span>
          </Link>
        </div>
      </header>

      {/* ------------------------------------------- corpus / model state */}
      <section aria-labelledby="corpus-heading">
        <h2 id="corpus-heading" className="text-base font-bold text-ink">
          Knowledge and model configuration
        </h2>
        <div className="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <Stat label="Knowledge documents" value={formatNumber(Number(knowledge.documents ?? 0))} />
          <Stat
            label="Embedded passages"
            value={formatNumber(Number(knowledge.embedded_chunks ?? 0))}
          />
          <Stat
            label="Clinical concepts"
            value={formatNumber(Number(terminology.matchable_concepts ?? 0))}
          />
          <Stat
            label="Recognised terms"
            value={formatNumber(Number(terminology.variants ?? 0))}
          />
        </div>
        {ruleset ? (
          <p className="mt-3 text-xs text-muted">
            Active ruleset{' '}
            <span className="font-mono">
              {String(ruleset.ruleset_key)} v{String(ruleset.version)}
            </span>{' '}
            &middot; {String(ruleset.scored_indicator_count)} scored indicators of{' '}
            {String(ruleset.indicator_count)} &middot; maximum score {String(ruleset.max_score)}
          </p>
        ) : null}
      </section>

      {/* ----------------------------------------------- no data yet path */}
      {!data.has_data ? (
        <EmptyState
          title="No assessment data available yet"
          description="Statistics, symptom frequencies and confidence distributions appear here once assessments have been run. No placeholder figures are shown."
          action={
            <a href="/assessment" className="btn-primary">
              Run the first assessment
            </a>
          }
        />
      ) : (
        <>
          {/* ------------------------------------------------- headline */}
          <section aria-labelledby="volume-heading">
            <h2 id="volume-heading" className="text-base font-bold text-ink">
              Assessment volume
            </h2>
            <div className="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
              <Stat label="Total assessments" value={formatNumber(data.total_assessments)} />
              <Stat label="Completed" value={formatNumber(data.completed_assessments)} />
              <Stat
                label="With red flags"
                value={formatNumber(data.red_flag_assessment_count)}
                emphasis={data.red_flag_assessment_count > 0}
              />
              <Stat
                label="Negated mention rate"
                value={formatPercent(data.negation_rate, 1)}
                hint="share of extracted mentions the system detected as denied"
              />
            </div>
          </section>

          {/* ---------------------------------------------- distributions */}
          <div className="grid gap-4 lg:grid-cols-2">
            {/*
              Two language charts, deliberately. "Detected" shows what users
              typed, including the code-mixing rate; "Output" shows which
              language each result was actually read in. Collapsing them into one
              chart would hide whichever fact was dropped.
            */}
            <ChartCard
              title="Detected input language"
              subtitle="Language class identified per assessment"
              items={data.assessments_by_language}
            >
              <ResponsiveContainer width="100%" height={240}>
                <PieChart>
                  <Pie
                    data={data.assessments_by_language.map((item) => ({
                      name: humaniseKey(item.key),
                      value: item.count,
                    }))}
                    dataKey="value"
                    nameKey="name"
                    innerRadius={50}
                    outerRadius={85}
                    paddingAngle={2}
                  >
                    {data.assessments_by_language.map((item, index) => (
                      <Cell key={item.key} fill={chart.series[index % chart.series.length]} />
                    ))}
                  </Pie>
                  <Tooltip {...chart.tooltip} />
                  <Legend />
                </PieChart>
              </ResponsiveContainer>
            </ChartCard>

            {/*
              Input method, and language crossed with it. The cross-tab is the
              slice that answers "does spoken Telugu behave like typed Telugu?" -
              neither marginal alone can show that. Empty until real assessments
              exist; no placeholder figures.
            */}
            <ChartCard
              title="Input method"
              subtitle="Typed vs dictated submissions"
              items={data.assessments_by_input_method}
            >
              <ResponsiveContainer width="100%" height={240}>
                <PieChart>
                  <Pie
                    data={data.assessments_by_input_method.map((item) => ({
                      name: humaniseKey(item.key),
                      value: item.count,
                    }))}
                    dataKey="value"
                    nameKey="name"
                    innerRadius={50}
                    outerRadius={85}
                    paddingAngle={2}
                  >
                    {data.assessments_by_input_method.map((item, index) => (
                      <Cell key={item.key} fill={chart.series[index % chart.series.length]} />
                    ))}
                  </Pie>
                  <Tooltip {...chart.tooltip} />
                  <Legend />
                </PieChart>
              </ResponsiveContainer>
            </ChartCard>

            <ChartCard
              title="Language by input method"
              subtitle="Detected language crossed with how it was entered"
              items={data.assessments_by_language_and_method}
            >
              <ResponsiveContainer width="100%" height={240}>
                <BarChart
                  data={data.assessments_by_language_and_method.map((item) => ({
                    name: item.key,
                    value: item.count,
                  }))}
                  layout="vertical"
                  margin={{ left: 92, right: 12, top: 4, bottom: 4 }}
                >
                  <CartesianGrid stroke={chart.grid} horizontal={false} strokeDasharray="3 3" />
                  <XAxis stroke={chart.axis} allowDecimals={false} type="number" />
                  <YAxis stroke={chart.axis} dataKey="name" tick={chart.tick} type="category" width={90} />
                  <Tooltip {...chart.tooltip} />
                  <Bar dataKey="value" fill={chart.series[0]} radius={[0, 4, 4, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </ChartCard>

            <ChartCard
              title="Output language"
              subtitle="Language each result was rendered in"
              items={data.assessments_by_output_language}
            >
              <ResponsiveContainer width="100%" height={240}>
                <PieChart>
                  <Pie
                    data={data.assessments_by_output_language.map((item) => ({
                      name: humaniseKey(item.key),
                      value: item.count,
                    }))}
                    dataKey="value"
                    nameKey="name"
                    innerRadius={50}
                    outerRadius={85}
                    paddingAngle={2}
                  >
                    {data.assessments_by_output_language.map((item, index) => (
                      <Cell key={item.key} fill={chart.series[index % chart.series.length]} />
                    ))}
                  </Pie>
                  <Tooltip {...chart.tooltip} />
                  <Legend />
                </PieChart>
              </ResponsiveContainer>
            </ChartCard>

            <ChartCard
              title="Evidence strength distribution"
              subtitle="Band assigned by the decision ruleset"
              items={data.assessments_by_evidence_strength}
            >
              <ResponsiveContainer width="100%" height={240}>
                <BarChart
                  data={data.assessments_by_evidence_strength.map((item) => ({
                    name: humaniseKey(item.key),
                    count: item.count,
                  }))}
                  margin={{ top: 8, right: 8, bottom: 40, left: 0 }}
                >
                  <CartesianGrid stroke={chart.grid} strokeDasharray="3 3" vertical={false} />
                  <XAxis
                    dataKey="name"
                    angle={-25}
                    textAnchor="end"
                    height={60}
                    tick={chart.tick}
                  />
                  <YAxis stroke={chart.axis} allowDecimals={false} tick={chart.tick} />
                  <Tooltip {...chart.tooltip} />
                  <Bar dataKey="count" fill={chart.series[1]} radius={[4, 4, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </ChartCard>

            <ChartCard
              title="Symptom frequencies"
              subtitle="Distinct symptom concepts extracted (negated mentions excluded)"
              items={data.symptom_frequencies}
            >
              <ResponsiveContainer width="100%" height={Math.max(240, data.symptom_frequencies.length * 32)}>
                <BarChart
                  layout="vertical"
                  data={data.symptom_frequencies.map((item) => ({
                    name: item.label ?? humaniseKey(item.key),
                    count: item.count,
                  }))}
                  margin={{ top: 8, right: 16, bottom: 8, left: 8 }}
                >
                  <CartesianGrid stroke={chart.grid} strokeDasharray="3 3" horizontal={false} />
                  <XAxis stroke={chart.axis} type="number" allowDecimals={false} tick={chart.tick} />
                  <YAxis stroke={chart.axis} type="category" dataKey="name" width={150} tick={chart.tick} />
                  <Tooltip {...chart.tooltip} />
                  <Bar dataKey="count" fill={chart.series[0]} radius={[0, 4, 4, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </ChartCard>

            <ChartCard
              title="Screening indicators fired"
              subtitle="How often each instrument item was supported by text"
              items={data.indicator_fire_counts}
            >
              <ResponsiveContainer
                width="100%"
                height={Math.max(240, data.indicator_fire_counts.length * 32)}
              >
                <BarChart
                  layout="vertical"
                  data={data.indicator_fire_counts.map((item) => ({
                    name: item.label ?? humaniseKey(item.key),
                    count: item.count,
                  }))}
                  margin={{ top: 8, right: 16, bottom: 8, left: 8 }}
                >
                  <CartesianGrid stroke={chart.grid} strokeDasharray="3 3" horizontal={false} />
                  <XAxis stroke={chart.axis} type="number" allowDecimals={false} tick={chart.tick} />
                  <YAxis stroke={chart.axis} type="category" dataKey="name" width={180} tick={chart.tick} />
                  <Tooltip {...chart.tooltip} />
                  <Bar dataKey="count" fill={chart.series[2]} radius={[0, 4, 4, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </ChartCard>
          </div>

          {/* -------------------------------------------------- numerics */}
          <section aria-labelledby="numeric-heading">
            <h2 id="numeric-heading" className="text-base font-bold text-ink">
              Measured distributions
            </h2>
            <div className="mt-3 grid gap-4 lg:grid-cols-2">
              <StatTable
                title="Grounding score of extracted mentions"
                caption="Fused embedding + orthographic similarity. A similarity, not a calibrated probability."
                stats={data.confidence_statistics}
              />
              <StatTable
                title="Indicator score"
                caption="Count of supported screening items per assessment."
                stats={data.indicator_score_statistics}
              />
              <StatTable
                title="Retrieval similarity"
                caption="Cosine similarity of retrieved knowledge passages."
                stats={data.retrieval_statistics}
              />
              <StatTable
                title="End-to-end latency (ms)"
                caption="Wall-clock time for the full pipeline."
                stats={data.latency_statistics}
                formatter={formatMs}
              />
            </div>
          </section>

          {/* ------------------------------------------- risk + entities */}
          {data.risk_factor_frequencies.length > 0 || data.entity_type_frequencies.length > 0 ? (
            <div className="grid gap-4 lg:grid-cols-2">
              {data.risk_factor_frequencies.length > 0 ? (
                <CountList
                  title="Risk factors and history detected"
                  items={data.risk_factor_frequencies}
                />
              ) : null}
              {data.entity_type_frequencies.length > 0 ? (
                <CountList
                  title="Extracted entities by type"
                  items={data.entity_type_frequencies}
                />
              ) : null}
            </div>
          ) : null}

          {/* ------------------------------------------- model versions */}
          {data.model_versions.length > 0 ? (
            <section aria-labelledby="models-heading" className="card">
              <div className="card-header">
                <div>
                  <h2 id="models-heading" className="text-base font-bold text-ink">
                    Model versions used
                  </h2>
                  <p className="mt-0.5 text-xs text-muted">
                    One row per unique model plus configuration fingerprint, so results stay
                    attributable.
                  </p>
                </div>
              </div>
              <div className="card-body overflow-x-auto">
                <table className="table-clean">
                  <thead>
                    <tr>
                      <th scope="col">Role</th>
                      <th scope="col">Model</th>
                      <th scope="col">Params</th>
                      <th scope="col">Device</th>
                      <th scope="col">Fingerprint</th>
                      <th scope="col" className="text-right">
                        Assessments
                      </th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.model_versions.map((version) => (
                      <tr key={String(version.id)}>
                        <td className="text-ink-soft">{String(version.role)}</td>
                        <td className="font-mono text-xs text-ink-soft">
                          {String(version.model_name)}
                        </td>
                        <td className="text-ink-soft">
                          {version.num_parameters
                            ? `${(Number(version.num_parameters) / 1e6).toFixed(1)}M`
                            : '\u2014'}
                        </td>
                        <td className="text-ink-soft">{String(version.device ?? '\u2014')}</td>
                        <td className="font-mono text-xs text-muted">
                          {String(version.config_fingerprint)}
                        </td>
                        <td className="text-right font-mono text-ink-soft">
                          {String(version.assessment_count)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          ) : null}
        </>
      )}

      {/* ----------------------------------------------- evaluation */}
      <section aria-labelledby="evaluation-heading" className="card">
        <div className="card-header">
          <div>
            <h2 id="evaluation-heading" className="text-base font-bold text-ink">
              Model evaluation
            </h2>
            <p className="mt-0.5 text-xs text-muted">
              Read from generated report files. A report that has not been run reports itself as such
              rather than showing invented metrics.
            </p>
          </div>
        </div>
        <div className="card-body">
          {evaluation.isLoading ? <LoadingState title="Loading evaluation reports" /> : null}
          {evaluation.isError ? <ErrorState error={evaluation.error} compact /> : null}
          {evaluation.data ? (
            <ul className="space-y-3">
              {evaluation.data.reports.map((report) => (
                <li key={report.name} className="rounded-lg border border-line p-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <p className="text-sm font-semibold text-ink">
                      {humaniseKey(report.name)}
                    </p>
                    <span
                      className={`badge ${
                        report.available
                          ? 'bg-ok-tint text-ok-ink'
                          : 'bg-subtle text-muted'
                      }`}
                    >
                      {report.available ? 'available' : (report.message ?? 'not available')}
                    </span>
                  </div>
                  {report.available && report.payload ? (
                    <EvaluationSummary payload={report.payload} generatedAt={report.generated_at} />
                  ) : report.command ? (
                    <pre className="mt-2 overflow-x-auto rounded bg-inset px-3 py-2 text-xs text-on-inset">
                      <code>{report.command}</code>
                    </pre>
                  ) : null}
                </li>
              ))}
            </ul>
          ) : null}
        </div>
      </section>
    </div>
  );
}

/** Renders whichever headline metrics a report happens to contain. */
function EvaluationSummary({
  payload,
  generatedAt,
}: {
  payload: Record<string, unknown>;
  generatedAt: string | null;
}) {
  const metrics = (payload.metrics ?? payload.overall ?? {}) as Record<string, unknown>;
  const numeric = Object.entries(metrics).filter(
    (entry): entry is [string, number] => typeof entry[1] === 'number',
  );

  return (
    <div className="mt-2">
      {generatedAt ? (
        <p className="text-xs text-muted">Generated {generatedAt}</p>
      ) : null}
      {numeric.length > 0 ? (
        <dl className="mt-2 flex flex-wrap gap-2">
          {numeric.map(([key, value]) => (
            <div key={key} className="rounded-lg bg-subtle px-2.5 py-1">
              <dt className="text-xs text-muted">{humaniseKey(key)}</dt>
              <dd className="font-mono text-sm font-semibold text-ink">
                {value.toFixed(4)}
              </dd>
            </div>
          ))}
        </dl>
      ) : null}
      <details className="mt-2">
        <summary className="cursor-pointer text-xs font-medium text-muted">
          Full report
        </summary>
        <pre className="mt-1 max-h-72 overflow-auto rounded bg-inset p-3 text-xs text-on-inset">
          {JSON.stringify(payload, null, 2)}
        </pre>
      </details>
    </div>
  );
}

function Stat({
  label,
  value,
  hint,
  emphasis = false,
}: {
  label: string;
  value: string;
  hint?: string;
  emphasis?: boolean;
}) {
  return (
    <div className={`card ${emphasis ? 'border-danger-line' : ''}`}>
      <div className="card-body">
        <p className="text-xs font-medium uppercase tracking-wide text-muted">{label}</p>
        <p className={`mt-1 text-xl font-bold ${emphasis ? 'text-danger-ink' : 'text-ink'}`}>
          {value}
        </p>
        {hint ? <p className="mt-1 text-xs text-muted">{hint}</p> : null}
      </div>
    </div>
  );
}

function ChartCard({
  title,
  subtitle,
  items,
  children,
}: {
  title: string;
  subtitle: string;
  items: CountedItem[];
  children: React.ReactNode;
}) {
  return (
    <section className="card">
      <div className="card-header">
        <div>
          <h3 className="text-sm font-bold text-ink">{title}</h3>
          <p className="mt-0.5 text-xs text-muted">{subtitle}</p>
        </div>
      </div>
      <div className="card-body">
        {items.length === 0 ? (
          <p className="py-8 text-center text-sm text-muted">No data recorded yet.</p>
        ) : (
          children
        )}
      </div>
    </section>
  );
}

function StatTable({
  title,
  caption,
  stats,
  formatter,
}: {
  title: string;
  caption: string;
  stats: Record<string, number> | null;
  formatter?: (value: number) => string;
}) {
  const render = (value: number) => (formatter ? formatter(value) : value.toFixed(4));
  return (
    <div className="card">
      <div className="card-header">
        <div>
          <h3 className="text-sm font-bold text-ink">{title}</h3>
          <p className="mt-0.5 text-xs text-muted">{caption}</p>
        </div>
      </div>
      <div className="card-body">
        {!stats ? (
          <p className="text-sm text-muted">Not measured yet.</p>
        ) : (
          <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            {(['count', 'min', 'mean', 'max'] as const).map((key) =>
              typeof stats[key] === 'number' ? (
                <div key={key}>
                  <dt className="text-xs uppercase tracking-wide text-muted">{key}</dt>
                  <dd className="mt-0.5 font-mono text-sm font-semibold text-ink">
                    {key === 'count' ? formatNumber(stats[key]) : render(stats[key] as number)}
                  </dd>
                </div>
              ) : null,
            )}
            {typeof stats.distinct_chunks_retrieved === 'number' ? (
              <div>
                <dt className="text-xs uppercase tracking-wide text-muted">distinct chunks</dt>
                <dd className="mt-0.5 font-mono text-sm font-semibold text-ink">
                  {formatNumber(stats.distinct_chunks_retrieved)}
                </dd>
              </div>
            ) : null}
          </dl>
        )}
      </div>
    </div>
  );
}

function CountList({ title, items }: { title: string; items: CountedItem[] }) {
  const max = Math.max(...items.map((item) => item.count), 1);
  return (
    <section className="card">
      <div className="card-header">
        <h3 className="text-sm font-bold text-ink">{title}</h3>
      </div>
      <div className="card-body">
        <ul className="space-y-2">
          {items.map((item) => (
            <li key={item.key}>
              <div className="flex items-baseline justify-between gap-2 text-sm">
                <span className="text-ink-soft">{item.label ?? humaniseKey(item.key)}</span>
                <span className="font-mono text-muted">{item.count}</span>
              </div>
              <div className="mt-1 h-1.5 overflow-hidden rounded bg-subtle">
                <div
                  className="h-full rounded bg-brand-500"
                  style={{ width: `${(item.count / max) * 100}%` }}
                />
              </div>
            </li>
          ))}
        </ul>
      </div>
    </section>
  );
}
