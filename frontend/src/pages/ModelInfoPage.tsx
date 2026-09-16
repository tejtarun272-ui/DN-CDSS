/**
 * Model Information page.
 *
 * Reports the *running* configuration from `GET /api/model/info`: which encoders
 * are actually loaded, on which device, which extraction backends are genuinely
 * available, and every threshold currently in force. It also shows the ruleset's
 * methodology and citations, so the clinical basis is inspectable here rather than
 * only in the repository.
 *
 * Where a capability is unavailable (for example, the supervised NER backend
 * before it has been trained), that is stated with the command that would enable
 * it. The page never claims a capability the deployment does not have.
 */

import { useQuery } from '@tanstack/react-query';

import { GridTexture } from '@/components/NeuralBackground';
import { ErrorState, LoadingState } from '@/components/States';
import { api, queryKeys } from '@/lib/api';
import { formatMs, formatNumber, formatParameters, humaniseKey } from '@/lib/format';

export function ModelInfoPage() {
  const info = useQuery({ queryKey: queryKeys.modelInfo, queryFn: () => api.modelInfo() });
  const ruleset = useQuery({ queryKey: queryKeys.ruleset, queryFn: () => api.ruleset() });

  if (info.isLoading) return <LoadingState title="Loading model information" />;
  if (info.isError) return <ErrorState error={info.error} onRetry={() => info.refetch()} />;
  if (!info.data) return null;

  const data = info.data;
  const configuration = data.configuration as Record<string, unknown>;

  return (
    <div className="space-y-6">
      <header className="relative isolate overflow-hidden rounded-2xl border border-line bg-surface px-5 py-6 sm:px-7">
        <GridTexture />
        <div className="relative max-w-3xl">
          <p className="eyebrow">Architecture</p>
          <h1 className="mt-1.5 text-2xl font-bold tracking-tight text-ink sm:text-3xl">
            Model information
          </h1>
          <p className="mt-2 text-sm leading-relaxed text-muted">
            The configuration this server is running right now, including which models are resident
            in memory and every threshold in force.
          </p>
        </div>
      </header>

      <PipelineDiagram />

      {/* ------------------------------------------------- loaded models */}
      <section aria-labelledby="loaded-heading" className="card">
        <div className="card-header">
          <div>
            <h2 id="loaded-heading" className="text-base font-bold text-ink">
              Loaded models
            </h2>
            <p className="mt-0.5 text-xs text-muted">
              Models load lazily and are then reused for the lifetime of the process. Roles that share
              a checkpoint share one instance.
            </p>
          </div>
          <span className="badge bg-subtle text-ink-soft">
            device requested: {data.device_requested}
          </span>
        </div>
        <div className="card-body">
          {data.loaded_models.length === 0 ? (
            <p className="text-sm text-muted">
              No model is resident yet. The first analysis request will load one.
            </p>
          ) : (
            <div className="overflow-x-auto">
              <table className="table-clean">
                <thead>
                  <tr>
                    <th scope="col">Role</th>
                    <th scope="col">Checkpoint</th>
                    <th scope="col">Architecture</th>
                    <th scope="col" className="text-right">
                      Parameters
                    </th>
                    <th scope="col" className="text-right">
                      Dim
                    </th>
                    <th scope="col">Pooling</th>
                    <th scope="col">Device</th>
                    <th scope="col" className="text-right">
                      Load time
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {data.loaded_models.map((model) => (
                    <tr key={`${model.role}-${model.name}`}>
                      <td className="text-ink-soft">{model.role}</td>
                      <td className="font-mono text-xs text-ink-soft">{model.name}</td>
                      <td className="text-xs text-muted">{model.architecture ?? '\u2014'}</td>
                      <td className="text-right font-mono text-ink-soft">
                        {formatParameters(model.num_parameters)}
                      </td>
                      <td className="text-right font-mono text-ink-soft">
                        {model.embedding_dim ?? '\u2014'}
                      </td>
                      <td className="text-xs text-muted">{model.pooling ?? '\u2014'}</td>
                      <td className="text-xs text-muted">{model.device}</td>
                      <td className="text-right font-mono text-xs text-muted">
                        {model.load_seconds !== null
                          ? formatMs(model.load_seconds * 1000)
                          : '\u2014'}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {Object.keys(data.load_errors).length > 0 ? (
            <div className="mt-4 rounded-lg border border-danger-line bg-danger-tint p-3">
              <p className="text-sm font-semibold text-danger-ink">Model load failures</p>
              <ul className="mt-1 space-y-1">
                {Object.entries(data.load_errors).map(([key, message]) => (
                  <li key={key} className="text-xs text-ink-soft">
                    <span className="font-mono">{key}</span>: {message}
                  </li>
                ))}
              </ul>
            </div>
          ) : null}
        </div>
      </section>

      {/* --------------------------------------------- extraction backends */}
      <section aria-labelledby="backends-heading" className="card">
        <div className="card-header">
          <div>
            <h2 id="backends-heading" className="text-base font-bold text-ink">
              Clinical extraction backends
            </h2>
            <p className="mt-0.5 text-xs text-muted">
              Two interchangeable strategies. Availability is reported honestly: an untrained backend
              says so rather than guessing.
            </p>
          </div>
        </div>
        <div className="card-body space-y-3">
          {data.extraction_backends.map((backend) => (
            <div
              key={backend.backend}
              className={`rounded-lg border p-4 ${
                backend.active ? 'border-line-strong bg-accent-tint' : 'border-line'
              }`}
            >
              <div className="flex flex-wrap items-center gap-2">
                <h3 className="text-sm font-semibold text-ink">
                  {humaniseKey(backend.backend)}
                </h3>
                {backend.active ? (
                  <span className="badge bg-accent text-on-accent">active</span>
                ) : null}
                <span
                  className={`badge ${
                    backend.available
                      ? 'bg-ok-tint text-ok-ink'
                      : 'bg-subtle text-muted'
                  }`}
                >
                  {backend.available ? 'available' : 'not available'}
                </span>
              </div>
              {backend.base_model ? (
                <p className="mt-1.5 font-mono text-xs text-muted">{backend.base_model}</p>
              ) : null}
              {backend.note ? (
                <p className="mt-2 text-sm leading-relaxed text-ink-soft">{backend.note}</p>
              ) : null}
              {!backend.available && backend.train_command ? (
                <pre className="mt-2 overflow-x-auto rounded bg-inset px-3 py-2 text-xs text-on-inset">
                  <code>{backend.train_command}</code>
                </pre>
              ) : null}
            </div>
          ))}
        </div>
      </section>

      {/* ------------------------------------------------ selection notes */}
      {data.selection_notes.length > 0 ? (
        <section aria-labelledby="selection-heading" className="card">
          <div className="card-header">
            <div>
              <h2 id="selection-heading" className="text-base font-bold text-ink">
                Why these models
              </h2>
              <p className="mt-0.5 text-xs text-muted">
                Findings from the model-selection experiment, not marketing claims.
              </p>
            </div>
          </div>
          <div className="card-body">
            <ul className="space-y-3">
              {data.selection_notes.map((note, index) => (
                <li key={index} className="flex gap-3 text-sm leading-relaxed text-ink-soft">
                  <span
                    aria-hidden="true"
                    className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-brand-500"
                  />
                  <span>{note}</span>
                </li>
              ))}
            </ul>
          </div>
        </section>
      ) : null}

      {/* ------------------------------------------------- configuration */}
      <section aria-labelledby="config-heading" className="card">
        <div className="card-header">
          <div>
            <h2 id="config-heading" className="text-base font-bold text-ink">
              Active configuration
            </h2>
            <p className="mt-0.5 text-xs text-muted">
              Every value is read from the environment at start-up. Credentials are excluded.
            </p>
          </div>
          {typeof configuration.resource_fingerprint === 'string' ? (
            <span className="badge bg-subtle font-mono text-ink-soft">
              {configuration.resource_fingerprint}
            </span>
          ) : null}
        </div>
        <div className="card-body space-y-4">
          {(
            ['extraction', 'retrieval', 'input_limits'] as const
          ).map((group) => {
            const values = configuration[group] as Record<string, unknown> | undefined;
            if (!values) return null;
            return (
              <div key={group}>
                <p className="text-xs font-semibold uppercase tracking-wide text-muted">
                  {humaniseKey(group)}
                </p>
                <dl className="mt-2 grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
                  {Object.entries(values).map(([key, value]) => (
                    <div key={key} className="rounded-lg bg-subtle px-3 py-2">
                      <dt className="text-xs text-muted">{humaniseKey(key)}</dt>
                      <dd className="font-mono text-sm font-medium text-ink">
                        {String(value)}
                      </dd>
                    </div>
                  ))}
                </dl>
              </div>
            );
          })}

          <div>
            <p className="text-xs font-semibold uppercase tracking-wide text-muted">
              Resource versions
            </p>
            <dl className="mt-2 grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
              {Object.entries(data.resource_versions).map(([key, value]) => (
                <div key={key} className="rounded-lg bg-subtle px-3 py-2">
                  <dt className="text-xs text-muted">{humaniseKey(key)}</dt>
                  <dd className="font-mono text-xs font-medium text-ink">{value}</dd>
                </div>
              ))}
            </dl>
          </div>

          <details>
            <summary className="cursor-pointer text-xs font-medium text-muted">
              Full configuration payload
            </summary>
            <pre className="mt-2 max-h-96 overflow-auto rounded-lg bg-inset p-3 text-xs text-on-inset">
              {JSON.stringify(configuration, null, 2)}
            </pre>
          </details>
        </div>
      </section>

      {/* ------------------------------------------------------ ruleset */}
      {ruleset.data ? (
        <section aria-labelledby="ruleset-heading" className="card">
          <div className="card-header">
            <div>
              <h2 id="ruleset-heading" className="text-base font-bold text-ink">
                Decision-support methodology
              </h2>
              <p className="mt-0.5 font-mono text-xs text-muted">
                {ruleset.data.ruleset_key} v{ruleset.data.version}
              </p>
            </div>
            <span className="badge bg-subtle text-ink-soft">
              {formatNumber(ruleset.data.indicators.length)} indicators
            </span>
          </div>
          <div className="card-body space-y-4">
            {ruleset.data.description ? (
              <p className="text-sm leading-relaxed text-ink-soft">{ruleset.data.description}</p>
            ) : null}

            {ruleset.data.methodology ? (
              <details open>
                <summary className="cursor-pointer text-sm font-semibold text-ink">
                  Step-by-step methodology
                </summary>
                <p className="mt-2 whitespace-pre-line text-sm leading-relaxed text-ink-soft">
                  {ruleset.data.methodology}
                </p>
              </details>
            ) : null}

            {ruleset.data.source_citations.length > 0 ? (
              <div>
                <p className="text-xs font-semibold uppercase tracking-wide text-muted">
                  Sources the methodology derives from
                </p>
                <ul className="mt-2 space-y-2">
                  {ruleset.data.source_citations.map((citation, index) => (
                    <li key={index} className="rounded-lg bg-subtle p-3 text-xs">
                      <p className="font-semibold text-ink">{citation.organization}</p>
                      <p className="mt-0.5 text-ink-soft">{citation.title}</p>
                      {citation.citation ? (
                        <p className="mt-0.5 text-muted">{citation.citation}</p>
                      ) : null}
                      {citation.role ? (
                        <p className="mt-1 italic text-muted">Used for: {citation.role}</p>
                      ) : null}
                      {citation.url ? (
                        <a
                          href={citation.url}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="mt-1 inline-block break-all text-accent-ink underline"
                        >
                          {citation.url}
                        </a>
                      ) : null}
                    </li>
                  ))}
                </ul>
              </div>
            ) : null}

            <details>
              <summary className="cursor-pointer text-sm font-semibold text-ink">
                Evidence strength bands and thresholds
              </summary>
              <div className="mt-2 overflow-x-auto">
                <table className="table-clean">
                  <thead>
                    <tr>
                      <th scope="col">Band</th>
                      <th scope="col">Score range</th>
                      <th scope="col">Meaning</th>
                    </tr>
                  </thead>
                  <tbody>
                    {ruleset.data.evidence_strength_bands.map((band, index) => (
                      <tr key={index}>
                        <td className="font-medium text-ink">{String(band.label_en ?? '')}</td>
                        <td className="font-mono text-xs text-muted">
                          {band.min_score !== undefined ? `${String(band.min_score)}` : '0'}
                          {band.max_score !== undefined ? `\u2013${String(band.max_score)}` : '+'}
                        </td>
                        <td className="text-xs text-muted">{String(band.detail_en ?? '')}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </details>

            <details>
              <summary className="cursor-pointer text-sm font-semibold text-ink">
                All {ruleset.data.indicators.length} screening indicators
              </summary>
              <div className="mt-2 overflow-x-auto">
                <table className="table-clean">
                  <thead>
                    <tr>
                      <th scope="col">Item</th>
                      <th scope="col">Indicator</th>
                      <th scope="col" className="text-right">
                        Points
                      </th>
                      <th scope="col">Polarity</th>
                      <th scope="col">Concepts</th>
                    </tr>
                  </thead>
                  <tbody>
                    {ruleset.data.indicators.map((indicator, index) => (
                      <tr key={index}>
                        <td className="font-mono text-xs text-muted">
                          {String(indicator.instrument_item ?? '\u2014')}
                        </td>
                        <td className="text-ink">{String(indicator.label_en ?? '')}</td>
                        <td className="text-right font-mono text-ink-soft">
                          {String(indicator.points ?? 0)}
                        </td>
                        <td className="text-xs text-muted">
                          {String(indicator.polarity ?? 'positive')}
                        </td>
                        <td className="font-mono text-xs text-muted">
                          {Array.isArray(indicator.concepts)
                            ? (indicator.concepts as string[]).join(', ')
                            : '\u2014'}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </details>
          </div>
        </section>
      ) : null}
    </div>
  );
}

/** The stages an assessment passes through, in order. */
const PIPELINE_STEPS: ReadonlyArray<{ label: string; detail: string }> = [
  { label: 'Input', detail: 'Typed or dictated free text' },
  { label: 'Language detection', detail: 'Script ratios + marker lexicon' },
  { label: 'Transformer understanding', detail: 'Multilingual sentence encoder' },
  { label: 'Concept extraction', detail: 'Grounding against the terminology' },
  { label: 'Knowledge retrieval', detail: 'Embedded evidence passages' },
  { label: 'Evidence integration', detail: 'Rank fusion across queries' },
  { label: 'Decision support', detail: 'Deterministic screening ruleset' },
];

/**
 * The processing pipeline, drawn.
 *
 * Architecture documentation, not telemetry: it describes the fixed order of
 * stages every assessment follows and is not tied to any particular request. The
 * travelling dash conveys direction of flow, which is the one thing a static list
 * of steps cannot show; it is marked `motion-decorative` so reduced-motion users
 * get the same diagram without the movement.
 */
function PipelineDiagram() {
  return (
    <section aria-labelledby="pipeline-heading" className="card overflow-hidden">
      <div className="card-header">
        <div>
          <h2 className="text-base font-bold text-ink" id="pipeline-heading">
            Processing pipeline
          </h2>
          <p className="mt-0.5 text-xs text-muted">
            Every assessment follows these stages in order. Each one reports what it computed, which
            is what makes a result traceable back to the words that produced it.
          </p>
        </div>
      </div>
      <div className="card-body">
        <ol className="relative flex flex-col gap-2 lg:flex-row lg:items-stretch">
          {PIPELINE_STEPS.map((step, index) => (
            <li className="relative flex flex-1 items-stretch" key={step.label}>
              <div
                className="animate-enter flex w-full flex-col rounded-xl border border-line-soft bg-subtle p-3"
                style={{ '--delay': `${index * 80}ms` } as React.CSSProperties}
              >
                <span className="flex items-center gap-2">
                  <span
                    aria-hidden="true"
                    className="grid h-6 w-6 shrink-0 place-items-center rounded-md bg-accent-tint text-[11px] font-bold text-accent-ink"
                  >
                    {index + 1}
                  </span>
                  <span className="text-xs font-semibold leading-tight text-ink">{step.label}</span>
                </span>
                <span className="mt-1.5 text-[11px] leading-relaxed text-muted">{step.detail}</span>
              </div>

              {/* Connector, drawn between cards rather than after the last one. */}
              {index < PIPELINE_STEPS.length - 1 ? (
                <span aria-hidden="true" className="pointer-events-none absolute z-10 lg:-right-1 lg:top-1/2 lg:h-4 lg:w-2 lg:-translate-y-1/2 left-1/2 -bottom-1 h-2 w-4 -translate-x-1/2 lg:left-auto lg:translate-x-0">
                  <svg className="h-full w-full text-accent" viewBox="0 0 8 16" preserveAspectRatio="none">
                    <line
                      className="motion-decorative animate-dash"
                      stroke="currentColor"
                      strokeDasharray="3 5"
                      strokeLinecap="round"
                      strokeWidth="2"
                      x1="4"
                      x2="4"
                      y1="0"
                      y2="16"
                    />
                  </svg>
                </span>
              ) : null}
            </li>
          ))}
        </ol>
      </div>
    </section>
  );
}
