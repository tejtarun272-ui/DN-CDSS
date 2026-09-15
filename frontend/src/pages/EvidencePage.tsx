/**
 * Knowledge base browser.
 *
 * This page is the auditability surface for the clinical content. Every document
 * shows its source organisation, citation and a link to the original, and the
 * terminology tab lists exactly which Hindi, Hinglish and English surface forms the
 * system can recognise. Nothing here is generated: it is the ingested corpus.
 */

import { useEffect, useState } from 'react';
import { useQuery } from '@tanstack/react-query';

import { EmptyState, ErrorState, LoadingState, Spinner } from '@/components/States';
import { useMeta } from '@/components/MetaProvider';
import { api, queryKeys } from '@/lib/api';
import { formatNumber, humaniseEntityType, humaniseKey } from '@/lib/format';

const PAGE_SIZE = 10;

export function EvidencePage() {
  const { meta } = useMeta();
  const [view, setView] = useState<'documents' | 'terminology'>('documents');
  const [category, setCategory] = useState('');
  const [search, setSearch] = useState('');
  const [debounced, setDebounced] = useState('');
  const [offset, setOffset] = useState(0);
  const [expanded, setExpanded] = useState<string | null>(null);

  // Debounce the search box so typing does not fire a request per keystroke.
  useEffect(() => {
    const timer = setTimeout(() => setDebounced(search), 300);
    return () => clearTimeout(timer);
  }, [search]);

  const params = {
    limit: PAGE_SIZE,
    offset,
    ...(category ? { category } : {}),
    ...(debounced.trim().length >= 2 ? { search: debounced.trim() } : {}),
  };

  const documents = useQuery({
    queryKey: queryKeys.knowledge(params),
    queryFn: () => api.listKnowledge(params),
    enabled: view === 'documents',
  });

  const status = useQuery({
    queryKey: queryKeys.knowledgeStatus,
    queryFn: () => api.knowledgeStatus(),
  });

  const concepts = useQuery({
    queryKey: queryKeys.concepts({ include_reference_only: false }),
    queryFn: () => api.listConcepts({ include_reference_only: false }),
    enabled: view === 'terminology',
  });

  const detail = useQuery({
    queryKey: queryKeys.knowledgeDocument(expanded ?? ''),
    queryFn: () => api.getKnowledgeDocument(expanded as string),
    enabled: expanded !== null,
  });

  const terminology = (status.data?.terminology ?? {}) as Record<string, unknown>;

  return (
    <div className="space-y-6">
      <header>
        <h1 className="text-2xl font-bold text-slate-900">Clinical knowledge base</h1>
        <p className="mt-1 text-sm text-slate-600">
          The evidence the decision support draws on, and the multilingual vocabulary it recognises.
          Every knowledge item is traceable to a named medical source.
        </p>
      </header>

      {status.data ? (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <Stat label="Documents" value={formatNumber(status.data.active_document_count)} />
          <Stat label="Embedded passages" value={formatNumber(status.data.embedded_chunk_count)} />
          <Stat
            label="Clinical concepts"
            value={formatNumber(Number(terminology.matchable_concepts ?? 0))}
          />
          <Stat
            label="Recognised terms"
            value={formatNumber(Number(terminology.variants ?? 0))}
          />
        </div>
      ) : null}

      {status.data && !status.data.ready && status.data.message ? (
        <div role="alert" className="rounded-xl border border-amber-200 bg-amber-50 p-4">
          <p className="text-sm font-semibold text-amber-900">Knowledge base not ready</p>
          <p className="mt-1 text-sm text-amber-900">{status.data.message}</p>
        </div>
      ) : null}

      <div className="border-b border-slate-200">
        <nav aria-label="Knowledge views" className="-mb-px flex gap-1">
          {(
            [
              ['documents', 'Documents'],
              ['terminology', 'Terminology'],
            ] as const
          ).map(([id, label]) => (
            <button
              key={id}
              type="button"
              onClick={() => setView(id)}
              aria-current={view === id ? 'page' : undefined}
              className={`rounded-t-lg border-b-2 px-4 py-2.5 text-sm font-medium transition-colors ${
                view === id
                  ? 'border-brand-700 text-brand-800'
                  : 'border-transparent text-slate-500 hover:border-slate-300 hover:text-slate-700'
              }`}
            >
              {label}
            </button>
          ))}
        </nav>
      </div>

      {view === 'documents' ? (
        <>
          <div className="card">
            <div className="card-body">
              <div className="flex flex-wrap items-end gap-4">
                <div className="min-w-56 flex-1">
                  <label htmlFor="kb-search" className="label">
                    Search
                  </label>
                  <input
                    id="kb-search"
                    type="search"
                    value={search}
                    onChange={(event) => {
                      setSearch(event.target.value);
                      setOffset(0);
                    }}
                    placeholder="e.g. monofilament, burning, ulcer"
                    className="input mt-1"
                  />
                </div>
                <div>
                  <label htmlFor="kb-category" className="label">
                    Category
                  </label>
                  <select
                    id="kb-category"
                    value={category}
                    onChange={(event) => {
                      setCategory(event.target.value);
                      setOffset(0);
                    }}
                    className="input mt-1 w-52"
                  >
                    <option value="">All categories</option>
                    {(meta?.knowledge_categories ?? []).map((value) => (
                      <option key={value} value={value}>
                        {humaniseKey(value)}
                      </option>
                    ))}
                  </select>
                </div>
                {documents.isFetching ? <Spinner label="Searching" /> : null}
              </div>
            </div>
          </div>

          {documents.isLoading ? <LoadingState title="Loading knowledge base" /> : null}
          {documents.isError ? (
            <ErrorState error={documents.error} onRetry={() => documents.refetch()} />
          ) : null}

          {documents.data && documents.data.items.length === 0 ? (
            <EmptyState
              title="No documents match"
              description="Try a different search term or clear the category filter."
            />
          ) : null}

          <ul className="space-y-3">
            {documents.data?.items.map((document) => (
              <li key={document.doc_key} className="card">
                <div className="card-body">
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div className="min-w-0 flex-1">
                      <span className="badge bg-slate-100 text-slate-700">
                        {humaniseKey(document.category)}
                      </span>
                      <h2 className="mt-2 text-sm font-semibold text-slate-900">
                        {document.title}
                      </h2>
                      {document.summary ? (
                        <p className="mt-1 text-sm text-slate-600">{document.summary}</p>
                      ) : null}
                      <dl className="mt-3 space-y-1 text-xs">
                        <div className="flex flex-wrap gap-x-2">
                          <dt className="font-semibold text-slate-500">Source</dt>
                          <dd className="text-slate-700">{document.source.organization}</dd>
                        </div>
                        {document.source.citation ? (
                          <div className="flex flex-wrap gap-x-2">
                            <dt className="font-semibold text-slate-500">Citation</dt>
                            <dd className="text-slate-700">{document.source.citation}</dd>
                          </div>
                        ) : null}
                        <div className="flex flex-wrap gap-x-2">
                          <dt className="font-semibold text-slate-500">Link</dt>
                          <dd className="min-w-0">
                            <a
                              href={document.source.url}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="break-all text-brand-700 underline"
                            >
                              {document.source.url}
                            </a>
                          </dd>
                        </div>
                      </dl>
                      {document.related_concepts.length > 0 ? (
                        <ul className="mt-2 flex flex-wrap gap-1">
                          {document.related_concepts.map((key) => (
                            <li
                              key={key}
                              className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-xs text-slate-600"
                            >
                              {key}
                            </li>
                          ))}
                        </ul>
                      ) : null}
                    </div>
                    <button
                      type="button"
                      onClick={() =>
                        setExpanded((current) =>
                          current === document.doc_key ? null : document.doc_key,
                        )
                      }
                      aria-expanded={expanded === document.doc_key}
                      className="btn-secondary shrink-0"
                    >
                      {expanded === document.doc_key ? 'Hide text' : 'Read full text'}
                    </button>
                  </div>

                  {expanded === document.doc_key ? (
                    <div className="mt-4 border-t border-slate-100 pt-4">
                      {detail.isLoading ? <Spinner label="Loading document" /> : null}
                      {detail.isError ? <ErrorState error={detail.error} compact /> : null}
                      {detail.data ? (
                        <>
                          <p className="whitespace-pre-line text-sm leading-relaxed text-slate-700">
                            {detail.data.content}
                          </p>
                          <p className="mt-3 text-xs text-slate-500">
                            {detail.data.chunks.length} retrieval chunk
                            {detail.data.chunks.length === 1 ? '' : 's'} &middot; corpus{' '}
                            {detail.data.corpus_version} &middot; embedded by{' '}
                            <span className="font-mono">
                              {detail.data.chunks[0]?.embedding_model?.split('/').pop() ?? 'n/a'}
                            </span>
                          </p>
                        </>
                      ) : null}
                    </div>
                  ) : null}
                </div>
              </li>
            ))}
          </ul>

          {documents.data && documents.data.total > PAGE_SIZE ? (
            <nav aria-label="Pagination" className="flex items-center justify-between gap-3">
              <button
                type="button"
                onClick={() => setOffset((value) => Math.max(0, value - PAGE_SIZE))}
                disabled={offset === 0}
                className="btn-secondary"
              >
                Previous
              </button>
              <p className="text-sm text-slate-600">
                {offset + 1}&ndash;{offset + documents.data.items.length} of {documents.data.total}
              </p>
              <button
                type="button"
                onClick={() => setOffset((value) => value + PAGE_SIZE)}
                disabled={offset + documents.data.items.length >= documents.data.total}
                className="btn-secondary"
              >
                Next
              </button>
            </nav>
          ) : null}
        </>
      ) : null}

      {view === 'terminology' ? (
        <>
          {concepts.isLoading ? <LoadingState title="Loading terminology" /> : null}
          {concepts.isError ? (
            <ErrorState error={concepts.error} onRetry={() => concepts.refetch()} />
          ) : null}
          {concepts.data ? (
            <div className="card">
              <div className="card-header">
                <div>
                  <h2 className="text-base font-bold text-slate-900">Recognised clinical concepts</h2>
                  <p className="mt-0.5 text-xs text-slate-500">
                    Each concept collapses many Hindi, Hinglish and English surface forms. Adding a
                    dialect word is a data change, not a code change.
                  </p>
                </div>
              </div>
              <div className="card-body overflow-x-auto">
                <table className="table-clean">
                  <thead>
                    <tr>
                      <th scope="col">Type</th>
                      <th scope="col">Concept</th>
                      <th scope="col">Hindi label</th>
                      <th scope="col" className="text-right">
                        Terms
                      </th>
                      <th scope="col">By language</th>
                    </tr>
                  </thead>
                  <tbody>
                    {concepts.data.map((concept) => (
                      <tr key={concept.concept_key}>
                        <td>
                          <span className="badge bg-slate-100 text-slate-700">
                            {humaniseEntityType(concept.entity_type)}
                          </span>
                        </td>
                        <td>
                          <p className="font-medium text-slate-800">{concept.label_en}</p>
                          <p className="font-mono text-xs text-slate-500">{concept.concept_key}</p>
                        </td>
                        <td lang="hi" className="font-hindi text-slate-700">
                          {concept.label_hi ?? '\u2014'}
                        </td>
                        <td className="text-right font-mono text-slate-700">
                          {concept.variant_count}
                        </td>
                        <td className="text-xs text-slate-600">
                          {Object.entries(concept.variants_by_language)
                            .map(([language, count]) => `${language} ${count}`)
                            .join(' \u00b7 ')}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          ) : null}
        </>
      ) : null}
    </div>
  );
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div className="card">
      <div className="card-body">
        <p className="text-xs font-medium uppercase tracking-wide text-slate-500">{label}</p>
        <p className="mt-1 text-xl font-bold text-slate-900">{value}</p>
      </div>
    </div>
  );
}
