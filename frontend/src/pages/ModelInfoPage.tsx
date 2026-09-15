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
      <header>
        <h1 className="text-2xl font-bold text-slate-900">Model information</h1>
        <p className="mt-1 text-sm text-slate-600">
          The configuration this server is running right now, including which models are resident in
          memory and every threshold in force.
        </p>
      </header>

      {/* ------------------------------------------------- loaded models */}
      <section aria-labelledby="loaded-heading" className="card">
        <div className="card-header">
          <div>
            <h2 id="loaded-heading" className="text-base font-bold text-slate-900">
              Loaded models
            </h2>
            <p className="mt-0.5 text-xs text-slate-500">
              Models load lazily and are then reused for the lifetime of the process. Roles that share
              a checkpoint share one instance.
            </p>
          </div>
          <span className="badge bg-slate-100 text-slate-700">
            device requested: {data.device_requested}
          </span>
        </div>
        <div className="card-body">
          {data.loaded_models.length === 0 ? (
            <p className="text-sm text-slate-500">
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
                      <td className="text-slate-700">{model.role}</td>
                      <td className="font-mono text-xs text-slate-700">{model.name}</td>
                      <td className="text-xs text-slate-600">{model.architecture ?? '\u2014'}</td>
                      <td className="text-right font-mono text-slate-700">
                        {formatParameters(model.num_parameters)}
                      </td>
                      <td className="text-right font-mono text-slate-700">
                        {model.embedding_dim ?? '\u2014'}
                      </td>
                      <td className="text-xs text-slate-600">{model.pooling ?? '\u2014'}</td>
                      <td className="text-xs text-slate-600">{model.device}</td>
                      <td className="text-right font-mono text-xs text-slate-600">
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
            <div className="mt-4 rounded-lg border border-alert-200 bg-alert-50 p-3">
              <p className="text-sm font-semibold text-alert-700">Model load failures</p>
              <ul className="mt-1 space-y-1">
                {Object.entries(data.load_errors).map(([key, message]) => (
                  <li key={key} className="text-xs text-slate-700">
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
            <h2 id="backends-heading" className="text-base font-bold text-slate-900">
              Clinical extraction backends
            </h2>
            <p className="mt-0.5 text-xs text-slate-500">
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
                backend.active ? 'border-brand-300 bg-brand-50' : 'border-slate-200'
              }`}
            >
              <div className="flex flex-wrap items-center gap-2">
                <h3 className="text-sm font-semibold text-slate-900">
                  {humaniseKey(backend.backend)}
                </h3>
                {backend.active ? (
                  <span className="badge bg-brand-700 text-white">active</span>
                ) : null}
                <span
                  className={`badge ${
                    backend.available
                      ? 'bg-teal-100 text-teal-900'
                      : 'bg-slate-200 text-slate-600'
                  }`}
                >
                  {backend.available ? 'available' : 'not available'}
                </span>
              </div>
              {backend.base_model ? (
                <p className="mt-1.5 font-mono text-xs text-slate-600">{backend.base_model}</p>
              ) : null}
              {backend.note ? (
                <p className="mt-2 text-sm leading-relaxed text-slate-700">{backend.note}</p>
              ) : null}
              {!backend.available && backend.train_command ? (
                <pre className="mt-2 overflow-x-auto rounded bg-slate-900 px-3 py-2 text-xs text-slate-100">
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
              <h2 id="selection-heading" className="text-base font-bold text-slate-900">
                Why these models
              </h2>
              <p className="mt-0.5 text-xs text-slate-500">
                Findings from the model-selection experiment, not marketing claims.
              </p>
            </div>
          </div>
          <div className="card-body">
            <ul className="space-y-3">
              {data.selection_notes.map((note, index) => (
                <li key={index} className="flex gap-3 text-sm leading-relaxed text-slate-700">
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
            <h2 id="config-heading" className="text-base font-bold text-slate-900">
              Active configuration
            </h2>
            <p className="mt-0.5 text-xs text-slate-500">
              Every value is read from the environment at start-up. Credentials are excluded.
            </p>
          </div>
          {typeof configuration.resource_fingerprint === 'string' ? (
            <span className="badge bg-slate-100 font-mono text-slate-700">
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
                <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                  {humaniseKey(group)}
                </p>
                <dl className="mt-2 grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
                  {Object.entries(values).map(([key, value]) => (
                    <div key={key} className="rounded-lg bg-slate-50 px-3 py-2">
                      <dt className="text-xs text-slate-500">{humaniseKey(key)}</dt>
                      <dd className="font-mono text-sm font-medium text-slate-800">
                        {String(value)}
                      </dd>
                    </div>
                  ))}
                </dl>
              </div>
            );
          })}

          <div>
            <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">
              Resource versions
            </p>
            <dl className="mt-2 grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
              {Object.entries(data.resource_versions).map(([key, value]) => (
                <div key={key} className="rounded-lg bg-slate-50 px-3 py-2">
                  <dt className="text-xs text-slate-500">{humaniseKey(key)}</dt>
                  <dd className="font-mono text-xs font-medium text-slate-800">{value}</dd>
                </div>
              ))}
            </dl>
          </div>

          <details>
            <summary className="cursor-pointer text-xs font-medium text-slate-500">
              Full configuration payload
            </summary>
            <pre className="mt-2 max-h-96 overflow-auto rounded-lg bg-slate-900 p-3 text-xs text-slate-100">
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
              <h2 id="ruleset-heading" className="text-base font-bold text-slate-900">
                Decision-support methodology
              </h2>
              <p className="mt-0.5 font-mono text-xs text-slate-500">
                {ruleset.data.ruleset_key} v{ruleset.data.version}
              </p>
            </div>
            <span className="badge bg-slate-100 text-slate-700">
              {formatNumber(ruleset.data.indicators.length)} indicators
            </span>
          </div>
          <div className="card-body space-y-4">
            {ruleset.data.description ? (
              <p className="text-sm leading-relaxed text-slate-700">{ruleset.data.description}</p>
            ) : null}

            {ruleset.data.methodology ? (
              <details open>
                <summary className="cursor-pointer text-sm font-semibold text-slate-800">
                  Step-by-step methodology
                </summary>
                <p className="mt-2 whitespace-pre-line text-sm leading-relaxed text-slate-700">
                  {ruleset.data.methodology}
                </p>
              </details>
            ) : null}

            {ruleset.data.source_citations.length > 0 ? (
              <div>
                <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                  Sources the methodology derives from
                </p>
                <ul className="mt-2 space-y-2">
                  {ruleset.data.source_citations.map((citation, index) => (
                    <li key={index} className="rounded-lg bg-slate-50 p-3 text-xs">
                      <p className="font-semibold text-slate-800">{citation.organization}</p>
                      <p className="mt-0.5 text-slate-700">{citation.title}</p>
                      {citation.citation ? (
                        <p className="mt-0.5 text-slate-600">{citation.citation}</p>
                      ) : null}
                      {citation.role ? (
                        <p className="mt-1 italic text-slate-500">Used for: {citation.role}</p>
                      ) : null}
                      {citation.url ? (
                        <a
                          href={citation.url}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="mt-1 inline-block break-all text-brand-700 underline"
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
              <summary className="cursor-pointer text-sm font-semibold text-slate-800">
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
                        <td className="font-medium text-slate-800">{String(band.label_en ?? '')}</td>
                        <td className="font-mono text-xs text-slate-600">
                          {band.min_score !== undefined ? `${String(band.min_score)}` : '0'}
                          {band.max_score !== undefined ? `\u2013${String(band.max_score)}` : '+'}
                        </td>
                        <td className="text-xs text-slate-600">{String(band.detail_en ?? '')}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </details>

            <details>
              <summary className="cursor-pointer text-sm font-semibold text-slate-800">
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
                        <td className="font-mono text-xs text-slate-500">
                          {String(indicator.instrument_item ?? '\u2014')}
                        </td>
                        <td className="text-slate-800">{String(indicator.label_en ?? '')}</td>
                        <td className="text-right font-mono text-slate-700">
                          {String(indicator.points ?? 0)}
                        </td>
                        <td className="text-xs text-slate-600">
                          {String(indicator.polarity ?? 'positive')}
                        </td>
                        <td className="font-mono text-xs text-slate-500">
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
