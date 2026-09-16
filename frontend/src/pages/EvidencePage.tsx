/**
 * Knowledge base browser.
 *
 * This page is the auditability surface for the clinical content. Every document
 * shows its source organisation, citation and a link to the original, and the
 * terminology tab lists exactly which Hindi, Hinglish and English surface forms the
 * system can recognise. Nothing here is generated: it is the ingested corpus.
 */

import { useEffect, useMemo, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';

import { ConceptGraph } from '@/components/ConceptGraph';
import { GridTexture } from '@/components/NeuralBackground';
import { EmptyState, ErrorState, LoadingState, Spinner } from '@/components/States';
import { useMeta } from '@/components/MetaProvider';
import { api, queryKeys } from '@/lib/api';
import { formatNumber, humaniseEntityType, humaniseKey } from '@/lib/format';

const PAGE_SIZE = 10;

export function EvidencePage() {
  const { meta } = useMeta();
  const [view, setView] = useState<'documents' | 'terminology' | 'graph'>('documents');
  const [category, setCategory] = useState('');
  const [search, setSearch] = useState('');
  const [debounced, setDebounced] = useState('');
  const [offset, setOffset] = useState(0);
  const [expanded, setExpanded] = useState<string | null>(null);

  /**
   * Deep links, used by the command palette.
   *
   * `?doc=<doc_key>&q=<title>` opens a document, `?concept=<concept_key>` narrows
   * the terminology table. The title is carried alongside the key because the list
   * endpoint matches title/summary/content but not `doc_key`, so without it the
   * requested document could be on a later page and the link would appear to do
   * nothing.
   */
  const [searchParams, setSearchParams] = useSearchParams();
  const focusDoc = searchParams.get('doc');
  const focusConcept = searchParams.get('concept');
  const focusQuery = searchParams.get('q');

  useEffect(() => {
    if (focusConcept) {
      setView('terminology');
      return;
    }
    if (focusDoc) {
      setView('documents');
      setExpanded(focusDoc);
      setOffset(0);
    }
    if (focusQuery) {
      setSearch(focusQuery);
      // Applied immediately as well: the arriving link is already a settled
      // intent, so there is nothing to debounce.
      setDebounced(focusQuery);
    }
  }, [focusDoc, focusConcept, focusQuery]);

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

  const graph = useQuery({
    queryKey: queryKeys.conceptGraph({}),
    queryFn: () => api.conceptGraph(),
    enabled: view === 'graph',
    staleTime: 300_000,
  });
  const detail = useQuery({
    queryKey: queryKeys.knowledgeDocument(expanded ?? ''),
    queryFn: () => api.getKnowledgeDocument(expanded as string),
    enabled: expanded !== null,
  });

  const terminology = (status.data?.terminology ?? {}) as Record<string, unknown>;

  // Client-side because the whole concept list is already loaded; a request would
  // add latency to filtering data the browser is holding.
  const visibleConcepts = useMemo(() => {
    const all = concepts.data ?? [];
    if (!focusConcept) return all;
    return all.filter((concept) => concept.concept_key === focusConcept);
  }, [concepts.data, focusConcept]);

  /**
   * Drop the concept filter without discarding the rest of the query string, and
   * with `replace` so Back does not step through the filter being toggled.
   */
  function clearConceptFocus() {
    const next = new URLSearchParams(searchParams);
    next.delete('concept');
    setSearchParams(next, { replace: true });
  }

  return (
    <div className="space-y-6">
      <header className="relative isolate overflow-hidden rounded-2xl border border-line bg-surface px-5 py-6 sm:px-7">
        <GridTexture />
        <div className="relative max-w-3xl">
          <p className="eyebrow">Sources</p>
          <h1 className="mt-1.5 text-2xl font-bold tracking-tight text-ink sm:text-3xl">
            Clinical knowledge base
          </h1>
          <p className="mt-2 text-sm leading-relaxed text-muted">
            The evidence the decision support draws on, and the multilingual vocabulary it
            recognises. Every knowledge item is traceable to a named medical source.
          </p>
        </div>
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
        <div role="alert" className="rounded-xl border border-warn-line bg-warn-tint p-4">
          <p className="text-sm font-semibold text-warn-ink">Knowledge base not ready</p>
          <p className="mt-1 text-sm text-warn-ink">{status.data.message}</p>
        </div>
      ) : null}

      <div className="border-b border-line">
        <nav aria-label="Knowledge views" className="-mb-px flex gap-1">
          {(
            [
              ['documents', 'Documents'],
              ['terminology', 'Terminology'],
              ['graph', 'Concept graph'],
            ] as const
          ).map(([id, label]) => (
            <button
              key={id}
              type="button"
              onClick={() => setView(id)}
              aria-current={view === id ? 'page' : undefined}
              className={`rounded-t-lg border-b-2 px-4 py-2.5 text-sm font-medium transition-colors ${
                view === id
                  ? 'border-accent text-accent-ink'
                  : 'border-transparent text-muted hover:border-line-strong hover:text-ink-soft'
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
                      <span className="badge bg-subtle text-ink-soft">
                        {humaniseKey(document.category)}
                      </span>
                      <h2 className="mt-2 text-sm font-semibold text-ink">
                        {document.title}
                      </h2>
                      {document.summary ? (
                        <p className="mt-1 text-sm text-muted">{document.summary}</p>
                      ) : null}
                      <dl className="mt-3 space-y-1 text-xs">
                        <div className="flex flex-wrap gap-x-2">
                          <dt className="font-semibold text-muted">Source</dt>
                          <dd className="text-ink-soft">{document.source.organization}</dd>
                        </div>
                        {document.source.citation ? (
                          <div className="flex flex-wrap gap-x-2">
                            <dt className="font-semibold text-muted">Citation</dt>
                            <dd className="text-ink-soft">{document.source.citation}</dd>
                          </div>
                        ) : null}
                        <div className="flex flex-wrap gap-x-2">
                          <dt className="font-semibold text-muted">Link</dt>
                          <dd className="min-w-0">
                            <a
                              href={document.source.url}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="break-all text-accent-ink underline"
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
                              className="rounded bg-subtle px-1.5 py-0.5 font-mono text-xs text-muted"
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
                    <div className="mt-4 border-t border-line-soft pt-4">
                      {detail.isLoading ? <Spinner label="Loading document" /> : null}
                      {detail.isError ? <ErrorState error={detail.error} compact /> : null}
                      {detail.data ? (
                        <>
                          <p className="whitespace-pre-line text-sm leading-relaxed text-ink-soft">
                            {detail.data.content}
                          </p>
                          <p className="mt-3 text-xs text-muted">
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
              <p className="text-sm text-muted">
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

      {view === 'graph' ? (
        <>
          {graph.isLoading ? <LoadingState title="Building the concept graph" /> : null}
          {graph.isError ? (
            <ErrorState error={graph.error} onRetry={() => graph.refetch()} />
          ) : null}
          {graph.data ? (
            graph.data.nodes.length > 0 ? (
              <ConceptGraph graph={graph.data} />
            ) : (
              <EmptyState
                description="No concept in the terminology is connected to another by a knowledge document, the ruleset or a shared semantic group, so there is no graph to draw."
                title="No relationships to show"
              />
            )
          ) : null}
        </>
      ) : null}

      {view === 'terminology' ? (
        <>
          {concepts.isLoading ? <LoadingState title="Loading terminology" /> : null}
          {concepts.isError ? (
            <ErrorState error={concepts.error} onRetry={() => concepts.refetch()} />
          ) : null}
          {focusConcept ? (
            <div className="flex flex-wrap items-center gap-3 rounded-xl border border-line bg-subtle px-4 py-3">
              <p className="text-sm text-ink-soft">
                Filtered to <span className="font-mono text-xs text-ink">{focusConcept}</span>
              </p>
              <button className="btn-secondary" onClick={clearConceptFocus} type="button">
                Show all concepts
              </button>
            </div>
          ) : null}

          {concepts.data && focusConcept && visibleConcepts.length === 0 ? (
            <EmptyState
              title="Concept not in the matchable vocabulary"
              description={`"${focusConcept}" is not listed among the concepts the extractor matches against. It may be reference-only, or it may have been removed from the terminology resource.`}
            />
          ) : null}

          {concepts.data && visibleConcepts.length > 0 ? (
            <div className="card">
              <div className="card-header">
                <div>
                  <h2 className="text-base font-bold text-ink">Recognised clinical concepts</h2>
                  <p className="mt-0.5 text-xs text-muted">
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
                    {visibleConcepts.map((concept) => (
                      <tr key={concept.concept_key}>
                        <td>
                          <span className="badge bg-subtle text-ink-soft">
                            {humaniseEntityType(concept.entity_type)}
                          </span>
                        </td>
                        <td>
                          <p className="font-medium text-ink">{concept.label_en}</p>
                          <p className="font-mono text-xs text-muted">{concept.concept_key}</p>
                        </td>
                        <td lang="hi" className="font-hindi text-ink-soft">
                          {concept.label_hi ?? '\u2014'}
                        </td>
                        <td className="text-right font-mono text-ink-soft">
                          {concept.variant_count}
                        </td>
                        <td className="text-xs text-muted">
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
        <p className="text-xs font-medium uppercase tracking-wide text-muted">{label}</p>
        <p className="mt-1 text-xl font-bold text-ink">{value}</p>
      </div>
    </div>
  );
}
