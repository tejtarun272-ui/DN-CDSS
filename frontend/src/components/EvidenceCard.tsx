/**
 * Displays one retrieved knowledge passage with full provenance.
 *
 * Every card shows the source organisation, a link to the original document and
 * the citation where one exists. That is a hard requirement of this project: no
 * medical statement is displayed without a traceable source, and no citation is
 * ever synthesised - all of this comes from the ingested corpus metadata.
 *
 * The similarity score is labelled as a cosine similarity so it is not mistaken
 * for a clinical confidence.
 */

import { humaniseKey } from '@/lib/format';
import type { Evidence } from '@/lib/types';

function categoryClasses(category: string): string {
  switch (category) {
    case 'red_flag':
      return 'bg-danger-tint text-danger-ink ring-1 ring-danger-line';
    case 'symptom':
      return 'bg-ok-tint text-ok-ink ring-1 ring-ok-ink/30';
    case 'risk_factor':
      return 'bg-violet-100 text-violet-900 ring-1 ring-violet-300';
    case 'evaluation':
      return 'bg-sky-100 text-sky-900 ring-1 ring-sky-300';
    case 'patient_education':
      return 'bg-lime-100 text-lime-900 ring-1 ring-lime-300';
    default:
      return 'bg-subtle text-ink-soft ring-1 ring-line-strong';
  }
}

export function EvidenceCard({ evidence }: { evidence: Evidence }) {
  return (
    <article className="card">
      <div className="card-header">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <span className="badge bg-inset text-on-inset">#{evidence.rank}</span>
            <span className={`badge ${categoryClasses(evidence.category)}`}>
              {humaniseKey(evidence.category)}
            </span>
          </div>
          <h3 className="mt-2 text-sm font-semibold text-ink">{evidence.title}</h3>
        </div>
        <div className="shrink-0 text-right">
          <p className="font-mono text-sm font-semibold text-ink">
            {evidence.similarity.toFixed(3)}
          </p>
          <p className="text-xs text-muted">cosine similarity</p>
        </div>
      </div>

      <div className="card-body">
        <p className="whitespace-pre-line text-sm leading-relaxed text-ink-soft">
          {evidence.content}
        </p>

        <dl className="mt-4 space-y-1.5 border-t border-line-soft pt-3 text-xs">
          <div className="flex flex-wrap gap-x-2">
            <dt className="font-semibold text-muted">Source</dt>
            <dd className="text-ink-soft">{evidence.source.organization}</dd>
          </div>
          {evidence.source.citation ? (
            <div className="flex flex-wrap gap-x-2">
              <dt className="font-semibold text-muted">Citation</dt>
              <dd className="text-ink-soft">{evidence.source.citation}</dd>
            </div>
          ) : null}
          <div className="flex flex-wrap gap-x-2">
            <dt className="font-semibold text-muted">Link</dt>
            <dd className="min-w-0">
              <a
                href={evidence.source.url}
                target="_blank"
                rel="noopener noreferrer"
                className="break-all text-accent-ink underline hover:text-accent-ink"
              >
                {evidence.source.url}
              </a>
            </dd>
          </div>
          <div className="flex flex-wrap gap-x-2">
            <dt className="font-semibold text-muted">Matched query</dt>
            <dd className="text-ink-soft">
              <span className="font-mono">{evidence.query_key}</span>
              {evidence.query_key !== '__full_text__' ? (
                <span className="text-muted"> &ldquo;{evidence.query_text}&rdquo;</span>
              ) : (
                <span className="text-muted"> (whole input)</span>
              )}
            </dd>
          </div>
          <div className="flex flex-wrap gap-x-2">
            <dt className="font-semibold text-muted">Document key</dt>
            <dd className="font-mono text-muted">{evidence.doc_key}</dd>
          </div>
        </dl>
      </div>
    </article>
  );
}
