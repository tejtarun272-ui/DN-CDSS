/**
 * Real clinical cohort page.
 *
 * Every number here is computed by `ml/scripts/` from the provided spreadsheet and
 * served as **aggregate statistics**. No subject-level record is fetched, rendered
 * or reachable.
 *
 * Two things this page is built to prevent:
 *
 * 1. **Reading the model as a neuropathy classifier.** It is not one — the dataset
 *    has no recorded neuropathy diagnosis — so that is stated before any metric is
 *    shown, not in a footnote.
 * 2. **Reading a percentile as a risk score.** The cohort's own data shows symptom
 *    burden is not significantly associated with objective nerve damage, and that
 *    finding is given more prominence than the metrics.
 *
 * When the dataset has not been prepared locally the page says so and shows the
 * command. It never substitutes placeholder figures.
 */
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
import { humaniseKey } from '@/lib/format';
import type { CohortModelResponse, CohortResponse } from '@/lib/types';


/** Measures worth showing, with the units the source records them in. */
const MEASURE_LABELS: Array<[string, string]> = [
  ['hba1c_mmol_mol', 'HbA1c (mmol/mol, IFCC)'],
  ['hba1c_percent', 'HbA1c (%, DCCT/NGSP)'],
  ['bmi', 'BMI'],
  ['ienfd_baseline', 'IENFD, baseline (skin biopsy)'],
  ['nds_score', 'Neuropathy Disability Score'],
  ['nss_score', 'Neuropathy Symptom Score'],
  ['sural_amplitude_uv', 'Sural amplitude (µV)'],
  ['sural_conduction_velocity_ms', 'Sural conduction velocity (m/s)'],
  ['peroneal_conduction_velocity_ms', 'Peroneal conduction velocity (m/s)'],
];

function NotPrepared({ reason, note }: { reason?: string | null; note?: string | null }) {
  return (
    <section className="card">
      <div className="card-body space-y-2">
        <h2 className="text-base font-bold text-ink">Dataset not prepared</h2>
        <p className="text-sm text-ink-soft">{reason}</p>
        {note ? <p className="text-xs text-muted">{note}</p> : null}
        <pre className="mt-2 overflow-x-auto rounded-md bg-inset p-3 text-xs text-on-inset">
{`python ml/scripts/prepare_clinical_dataset.py
python ml/scripts/train_clinical_baselines.py`}
        </pre>
        {/* Deliberately no figures at all rather than zeros, which would read as
            measurements of an empty cohort. */}
        <p className="text-xs text-muted">
          No cohort figures are shown because none have been computed.
        </p>
      </div>
    </section>
  );
}

function SymptomPathologyFinding({ data }: { data: CohortResponse }) {
  const association = data.symptom_pathology_association;
  if (!association) return null;
  const asymptomaticShare =
    association.subjects_with_nss_recorded && association.asymptomatic_subjects
      ? Math.round(
          (100 * association.asymptomatic_subjects) / association.subjects_with_nss_recorded,
        )
      : null;

  return (
    <section className="card border-warn-line">
      <div className="card-header bg-warn-tint">
        <h2 className="text-base font-bold text-warn-ink">
          Key finding: symptoms track nerve damage poorly
        </h2>
        <p className="mt-0.5 text-xs text-warn-ink">
          Measured in this cohort. This is the most important result on the page,
          because it bounds what any symptom-reading tool can achieve.
        </p>
      </div>
      <div className="card-body space-y-3">
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="text-left text-xs uppercase tracking-wide text-muted">
                <th className="pb-2 pr-3" scope="col">Symptom score vs</th>
                <th className="pb-2 pr-3 text-right" scope="col">Spearman ρ</th>
                <th className="pb-2 pr-3 text-right" scope="col">p</th>
                <th className="pb-2 text-right" scope="col">n</th>
              </tr>
            </thead>
            <tbody>
              {association.associations.map((entry) => (
                <tr className="border-t border-line-soft" key={entry.objective_measure}>
                  <td className="py-2 pr-3 text-ink">
                    {humaniseKey(entry.objective_measure)}
                  </td>
                  <td className="py-2 pr-3 text-right tabular-nums text-ink">
                    {entry.spearman_rho >= 0 ? '+' : ''}
                    {entry.spearman_rho.toFixed(3)}
                  </td>
                  <td className="py-2 pr-3 text-right tabular-nums">
                    {/* p >= 0.05 is the whole point here, so it is not styled as a
                        failure - it is the result. */}
                    <span className={entry.p_value < 0.05 ? 'text-emerald-700' : 'text-muted'}>
                      {entry.p_value.toFixed(3)}
                    </span>
                  </td>
                  <td className="py-2 text-right tabular-nums text-muted">{entry.n}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        <p className="rounded-md bg-subtle p-3 text-sm text-ink">
          <span className="font-semibold">
            {association.asymptomatic_subjects} of {association.subjects_with_nss_recorded}
          </span>{' '}
          subjects reported no symptoms at all
          {asymptomaticShare !== null ? ` (${asymptomaticShare}%)` : ''}, despite
          measurable reduction in nerve fibre density.
        </p>
        <p className="text-sm leading-relaxed text-ink-soft">{association.interpretation}</p>
      </div>
    </section>
  );
}

function ModelSection({ model }: { model: CohortModelResponse }) {
  if (!model.available) {
    return (
      <section className="card">
        <div className="card-body">
          <h2 className="text-base font-bold text-ink">Baseline model</h2>
          <p className="mt-1 text-sm text-ink-soft">{model.reason}</p>
        </div>
      </section>
    );
  }

  const key = model.evaluations?.[0]
    ? Object.keys(model.evaluations[0].metrics).includes('roc_auc')
      ? 'roc_auc'
      : 'balanced_accuracy'
    : 'balanced_accuracy';

  return (
    <section className="card">
      <div className="card-header">
        <h2 className="text-base font-bold text-ink">Baseline model on this cohort</h2>
      </div>
      <div className="card-body space-y-3">
        {/* Stated before any metric. A reader skimming numbers must not take this
            for a neuropathy classifier. */}
        <div className="rounded-md border border-rose-300 bg-rose-50 p-3 text-sm text-rose-900">
          <p className="font-semibold">This does not predict neuropathy.</p>
          <p className="mt-1 text-xs leading-relaxed">
            The dataset contains no recorded neuropathy diagnosis. The target is{' '}
            <code className="rounded bg-surface/70 px-1">{model.target?.column}</code> —{' '}
            {model.target?.kind}. It is <strong>not used</strong> during a symptom
            assessment: {model.why_not_used_in_assessment}
          </p>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="text-left text-xs uppercase tracking-wide text-muted">
                <th className="pb-2 pr-3" scope="col">Model</th>
                <th className="pb-2 pr-3 text-right" scope="col">Accuracy</th>
                <th className="pb-2 pr-3 text-right" scope="col">Balanced acc.</th>
                <th className="pb-2 text-right" scope="col">{humaniseKey(key)}</th>
              </tr>
            </thead>
            <tbody>
              {model.evaluations?.map((entry) => {
                // Metrics arrive as an index signature, so every read is guarded.
                // A missing metric renders a dash rather than crashing the page or
                // printing a zero that would look like a measurement.
                const accuracy = entry.metrics.accuracy;
                const balanced = entry.metrics.balanced_accuracy;
                const primary = entry.metrics[key] ?? balanced;
                const show = (value?: { mean: number; std: number }) =>
                  value ? `${value.mean.toFixed(3)}` : '—';
                const showStd = (value?: { mean: number; std: number }) =>
                  value ? ` ±${value.std.toFixed(3)}` : '';
                const isBest = entry.model === model.best_model;
                return (
                  <tr
                    className={`border-t border-line-soft ${isBest ? 'bg-sky-50/60' : ''}`}
                    key={entry.model}
                  >
                    <td className="py-2 pr-3 text-ink">
                      {humaniseKey(entry.model)}
                      {isBest ? <span className="ml-1 text-xs text-sky-700">best</span> : null}
                    </td>
                    <td className="py-2 pr-3 text-right tabular-nums">
                      {show(accuracy)}
                      <span className="text-faint">{showStd(accuracy)}</span>
                    </td>
                    <td className="py-2 pr-3 text-right tabular-nums">
                      {show(balanced)}
                      <span className="text-faint">{showStd(balanced)}</span>
                    </td>
                    <td className="py-2 text-right tabular-nums">
                      {show(primary)}
                      <span className="text-faint">{showStd(primary)}</span>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        <p className="text-xs text-muted">
          Repeated stratified 5-fold cross-validation, 10 repeats. Read the dispersion:
          at this sample size the intervals are wide, and the majority-class baseline is
          the reference to beat.
        </p>

        {model.features_excluded ? (
          <details className="rounded-md border border-line p-3">
            <summary className="cursor-pointer text-sm font-medium text-ink">
              Features excluded, and why ({Object.keys(model.features_excluded).length})
            </summary>
            <dl className="mt-2 space-y-1.5 text-xs">
              {Object.entries(model.features_excluded).map(([feature, reason]) => (
                <div key={feature}>
                  <dt className="inline font-mono font-semibold text-ink-soft">{feature}</dt>
                  <dd className="inline text-muted"> — {reason}</dd>
                </div>
              ))}
            </dl>
          </details>
        ) : null}

        {model.limitations?.length ? (
          <ul className="list-disc space-y-1 pl-5 text-xs text-muted">
            {model.limitations.map((limitation) => (
              <li key={limitation}>{limitation}</li>
            ))}
          </ul>
        ) : null}
      </div>
    </section>
  );
}

export function CohortPage() {
  // Chart colours follow the active theme; see components/charts.tsx.
  const chart = useChartTheme();
  const cohort = useQuery({ queryKey: queryKeys.cohort(), queryFn: () => api.cohort() });
  const model = useQuery({ queryKey: queryKeys.cohortModel(), queryFn: () => api.cohortModel() });

  if (cohort.isLoading) return <LoadingState title="Loading cohort statistics" />;
  if (cohort.isError) {
    return <ErrorState error={cohort.error} onRetry={() => void cohort.refetch()} />;
  }
  if (!cohort.data) return <EmptyState title="No cohort data" />;
  if (!cohort.data.available) {
    return (
      <div className="space-y-4">
        <header>
          <h1 className="text-2xl font-bold text-ink">Clinical cohort</h1>
        </header>
        <NotPrepared reason={cohort.data.reason} note={cohort.data.note} />
      </div>
    );
  }

  const reference = cohort.data.reference!;
  const groupEntries = Object.entries(reference.groups);

  return (
    <div className="space-y-4">
      <header className="relative isolate overflow-hidden rounded-2xl border border-line bg-surface px-5 py-6 sm:px-7">
        <GridTexture />
        <div className="relative max-w-3xl">
          <p className="eyebrow">Reference data</p>
          <h1 className="mt-1.5 text-2xl font-bold tracking-tight text-ink sm:text-3xl">
            Clinical cohort
          </h1>
          <p className="mt-2 max-w-3xl text-sm leading-relaxed text-muted">
            Aggregate statistics from the real clinical dataset supplied for this project,
            titled <em>{reference.cohort_title_in_source}</em> in the source file.{' '}
            {reference.subjects} subjects, aged {reference.age_range[0]}–{reference.age_range[1]}.
          </p>
        </div>
      </header>

      {/* Provenance caveat first: unknown origin bounds every reading of the data. */}
      {cohort.data.provenance_caveat ? (
        <p className="rounded-md border border-line-strong bg-subtle px-3 py-2 text-xs text-ink-soft">
          {cohort.data.provenance_caveat}
        </p>
      ) : null}

      <SymptomPathologyFinding data={cohort.data} />

      <div className="grid gap-4 lg:grid-cols-2">
        <section className="card">
          <div className="card-header">
            <h2 className="text-base font-bold text-ink">Groups</h2>
            <p className="mt-0.5 text-xs text-muted">
              As recorded by the study. Non-diabetic is not the same as healthy: IGT is
              a distinct dysglycaemic state, and the NGT controls still show reduced
              nerve fibre density.
            </p>
          </div>
          <div className="card-body">
            <ResponsiveContainer height={230} width="100%">
              <PieChart>
                <Pie
                  data={groupEntries.map(([key, group]) => ({ name: key, value: group.n }))}
                  dataKey="value"
                  innerRadius={50}
                  nameKey="name"
                  outerRadius={85}
                  paddingAngle={2}
                >
                  {groupEntries.map(([key], index) => (
                    <Cell fill={chart.series[index % chart.series.length]} key={key} />
                  ))}
                </Pie>
                <Tooltip {...chart.tooltip} />
                <Legend />
              </PieChart>
            </ResponsiveContainer>
            <dl className="mt-2 space-y-1 text-xs">
              {groupEntries.map(([key, group]) => (
                <div className="flex justify-between gap-2" key={key}>
                  <dt className="text-muted">
                    <code className="font-semibold">{key}</code> — {group.label}
                  </dt>
                  <dd className="tabular-nums font-medium text-ink">{group.n}</dd>
                </div>
              ))}
              {reference.unlabelled_subjects > 0 ? (
                <div className="flex justify-between gap-2 border-t border-line-soft pt-1">
                  <dt className="text-muted">no group recorded</dt>
                  <dd className="tabular-nums text-muted">{reference.unlabelled_subjects}</dd>
                </div>
              ) : null}
            </dl>
          </div>
        </section>

        <section className="card">
          <div className="card-header">
            <h2 className="text-base font-bold text-ink">Symptom score distribution</h2>
            <p className="mt-0.5 text-xs text-muted">
              {reference.symptom_score_histogram.instrument_note}
            </p>
          </div>
          <div className="card-body">
            <ResponsiveContainer height={230} width="100%">
              <BarChart data={reference.symptom_score_histogram.bins}>
                <CartesianGrid stroke={chart.grid} strokeDasharray="3 3" vertical={false} />
                <XAxis stroke={chart.axis} dataKey="score" tick={chart.tick} />
                <YAxis stroke={chart.axis} allowDecimals={false} tick={chart.tick} />
                <Tooltip {...chart.tooltip} />
                <Bar dataKey="count" fill={chart.series[1]} radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </section>
      </div>

      <section className="card">
        <div className="card-header">
          <h2 className="text-base font-bold text-ink">Measure distributions</h2>
          <p className="mt-0.5 text-xs text-muted">
            Aggregate quantiles. Missing counts are shown because measurements were not
            imputed — a value that was never taken stays absent.
          </p>
        </div>
        <div className="card-body overflow-x-auto">
          <table className="w-full min-w-[44rem] text-sm">
            <thead>
              <tr className="text-left text-xs uppercase tracking-wide text-muted">
                <th className="pb-2 pr-3" scope="col">Measure</th>
                <th className="pb-2 pr-3 text-right" scope="col">n</th>
                <th className="pb-2 pr-3 text-right" scope="col">missing</th>
                <th className="pb-2 pr-3 text-right" scope="col">min</th>
                <th className="pb-2 pr-3 text-right" scope="col">median</th>
                <th className="pb-2 pr-3 text-right" scope="col">max</th>
                <th className="pb-2 text-right" scope="col">mean ± sd</th>
              </tr>
            </thead>
            <tbody>
              {MEASURE_LABELS.map(([key, label]) => {
                const measure = reference.measures[key];
                if (!measure) return null;
                return (
                  <tr className="border-t border-line-soft" key={key}>
                    <td className="py-2 pr-3 text-ink">{label}</td>
                    <td className="py-2 pr-3 text-right tabular-nums">{measure.n}</td>
                    <td className="py-2 pr-3 text-right tabular-nums text-muted">
                      {measure.missing}
                    </td>
                    <td className="py-2 pr-3 text-right tabular-nums">{measure.min}</td>
                    <td className="py-2 pr-3 text-right tabular-nums font-medium">
                      {measure.median}
                    </td>
                    <td className="py-2 pr-3 text-right tabular-nums">{measure.max}</td>
                    <td className="py-2 text-right tabular-nums text-muted">
                      {measure.mean} ± {measure.std}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </section>

      {model.data ? <ModelSection model={model.data} /> : null}

      <p className="rounded-md border border-line bg-subtle px-3 py-2 text-xs text-muted">
        {reference.privacy} {cohort.data.privacy}
      </p>
    </div>
  );
}
