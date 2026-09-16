/**
 * Home page: what the system is, what it is not, and how it works.
 *
 * The live status strip is intentionally the first thing below the hero: this is a
 * local research application, and knowing whether the database, knowledge base and
 * model are actually up saves the user from a confusing failure later.
 *
 * Honesty rules this page follows
 * ------------------------------
 * Every status, count and version below is read from `/api/health`,
 * `/api/knowledge/status` or `/api/meta`. Nothing is defaulted to a healthy value:
 * while the request is in flight the cards render skeletons, and if it fails they
 * say the status is unknown. A card that showed "OK" because no data had arrived
 * would be worse than an empty page, because it looks like evidence.
 *
 * The pipeline copy is static prose describing the architecture, which is fine -
 * it is documentation of how the system works, not a claim about any result.
 */

import { Link } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';

import { useMeta } from '@/components/MetaProvider';
import { NeuralBackground } from '@/components/NeuralBackground';
import { SectionHeader, Skeleton, StatusPill, toneForStatus } from '@/components/ui';
import { api, queryKeys } from '@/lib/api';
import { formatNumber, humaniseKey } from '@/lib/format';

const PIPELINE = [
  {
    step: '1',
    title: 'Language identification',
    body: 'Script ratios and a romanised-Hindi marker lexicon separate Hindi, Hinglish, English and code-mixed input. The reasoning is reported, not hidden.',
  },
  {
    step: '2',
    title: 'Normalisation',
    body: 'Unicode form, invisible characters, Devanagari digits and nukta variants are canonicalised while a character offset map is kept so highlights stay aligned to your original words.',
  },
  {
    step: '3',
    title: 'Transformer inference',
    body: 'A multilingual sentence transformer embeds every candidate phrase from your text. This runs live on every request.',
  },
  {
    step: '4',
    title: 'Concept grounding',
    body: 'Phrase embeddings are matched against a multilingual clinical terminology, fused with a character-level orthographic score to absorb spelling variation. Negation is detected with Indic word order in mind.',
  },
  {
    step: '5',
    title: 'Knowledge retrieval',
    body: 'One query per detected concept plus the whole input are run against an embedded knowledge base of sourced medical passages, and the rankings are fused.',
  },
  {
    step: '6',
    title: 'Decision support',
    body: 'A deterministic engine maps concepts onto the items of a published screening questionnaire and reports an indicator count, the evidence, and a recommended next step.',
  },
];

const CAPABILITIES = [
  'Accepts free-text symptom descriptions in Hindi, English, Telugu, Tamil, Kannada, Malayalam, Hinglish and code-mixed input.',
  'Tolerates misspellings, fragments and colloquial phrasing rather than demanding clinical vocabulary.',
  'Extracts symptoms, body locations, duration, severity and risk factors.',
  'Detects when a symptom is being denied rather than reported.',
  'Retrieves medical evidence with its original source and citation.',
  'Reports an indicator count against a published screening questionnaire.',
  'Explains every step with the values it actually computed.',
];

const LIMITS = [
  'It does not diagnose diabetic neuropathy, or any other condition.',
  'It is not a validated clinical instrument and has not been clinically trialled.',
  'It cannot perform the physical examination that screening for this condition requires.',
  'It does not recommend, select or adjust any medication.',
  'A low indicator count does not mean neuropathy is absent.',
  'It does not replace assessment by a qualified clinician.',
];

/** One system-status card. Renders the tone it is given; never assumes health. */
function StatusCard({
  title,
  tone,
  status,
  children,
  delay,
}: {
  title: string;
  tone: Parameters<typeof StatusPill>[0]['tone'];
  status: string;
  children?: React.ReactNode;
  delay: number;
}) {
  return (
    <div className="card card-interactive animate-enter" style={{ '--delay': `${delay}ms` } as React.CSSProperties}>
      <div className="card-body">
        <div className="flex items-start justify-between gap-2">
          <p className="text-sm font-semibold text-ink">{title}</p>
          <StatusPill pulse={tone === 'ok'} tone={tone}>
            {status}
          </StatusPill>
        </div>
        {children ? <div className="mt-2 space-y-0.5">{children}</div> : null}
      </div>
    </div>
  );
}

export function HomePage() {
  const { meta, appName } = useMeta();
  const {
    data: health,
    isLoading: healthLoading,
    isError: healthError,
  } = useQuery({
    queryKey: queryKeys.health,
    queryFn: () => api.health(),
    refetchInterval: 60_000,
    retry: 1,
  });
  const {
    data: knowledge,
    isLoading: knowledgeLoading,
    isError: knowledgeError,
  } = useQuery({
    queryKey: queryKeys.knowledgeStatus,
    queryFn: () => api.knowledgeStatus(),
    retry: 1,
  });

  const terminology = (knowledge?.terminology ?? {}) as Record<string, number>;
  const isStatusLoading = healthLoading || knowledgeLoading;

  return (
    <div className="space-y-12">
      {/* -------------------------------------------------------------- hero */}
      <section className="hero-surface relative isolate overflow-hidden rounded-3xl px-6 py-14 sm:px-12 sm:py-20">
        <NeuralBackground />

        <div className="relative max-w-3xl">
          <p className="inline-flex items-center gap-2 rounded-full border border-white/20 bg-white/10 px-3 py-1 text-xs font-semibold uppercase tracking-widest backdrop-blur">
            <span aria-hidden="true" className="h-1.5 w-1.5 rounded-full bg-current" />
            M.Tech research prototype
          </p>

          <h1 className="mt-5 text-3xl font-bold leading-[1.15] tracking-tight sm:text-5xl">
            AI-powered multilingual clinical decision support for diabetic neuropathy research.
          </h1>

          <p className="mt-5 max-w-2xl text-sm leading-relaxed text-white/85 sm:text-base">
            Describe symptoms by typing or speaking, in Hindi, English, Telugu, Tamil, Kannada,
            Malayalam or a mix. The system runs real transformer inference, extracts clinical
            concepts, retrieves sourced medical evidence, and produces a transparent, explainable
            decision-support assessment.
          </p>

          <div className="mt-8 flex flex-wrap gap-3">
            <Link
              className="btn group bg-white text-[var(--hero-via)] shadow-lg transition-transform hover:scale-[1.02] hover:bg-white"
              to="/assessment"
            >
              Start Symptom Assessment
              <svg
                aria-hidden="true"
                className="h-4 w-4 transition-transform duration-300 group-hover:translate-x-0.5"
                fill="none"
                stroke="currentColor"
                strokeLinecap="round"
                strokeLinejoin="round"
                strokeWidth="2"
                viewBox="0 0 24 24"
              >
                <path d="M5 12h14M13 6l6 6-6 6" />
              </svg>
            </Link>
            <Link
              className="btn border border-white/30 text-white backdrop-blur transition-colors hover:bg-white/10"
              to="/evidence"
            >
              Explore Knowledge Base
            </Link>
          </div>

          {/* Version and environment come from /api/meta; absent until it loads. */}
          {meta ? (
            <p className="mt-6 text-xs text-white/60">
              {appName}
              {meta.app_version ? ` \u00b7 v${meta.app_version}` : ''}
              {meta.app_env && meta.app_env !== 'production' ? ` \u00b7 ${meta.app_env}` : ''}
            </p>
          ) : null}
        </div>
      </section>

      {/* ----------------------------------------------------- live status */}
      <section aria-labelledby="status-heading">
        <SectionHeader
          description="Read live from the running services. Nothing here defaults to a healthy value."
          eyebrow="Live"
          id="status-heading"
          title="System status"
        />

        {isStatusLoading ? (
          <div aria-busy="true" className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <span className="sr-only">Loading system status</span>
            {Array.from({ length: 4 }, (_, index) => (
              <div className="card" key={index}>
                <div className="card-body space-y-3">
                  <Skeleton className="h-4 w-28" />
                  <Skeleton className="h-3 w-full" />
                  <Skeleton className="h-3 w-2/3" />
                </div>
              </div>
            ))}
          </div>
        ) : (
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            {/*
              One card per component the health endpoint actually reports, so a
              new backend component appears here without a frontend change.
            */}
            {(health?.components ?? []).map((component, index) => (
              <StatusCard
                delay={index * 60}
                key={component.name}
                status={component.status}
                title={humaniseKey(component.name)}
                tone={toneForStatus(component.status)}
              >
                {component.detail ? (
                  <p className="text-xs leading-relaxed text-muted">{component.detail}</p>
                ) : null}
              </StatusCard>
            ))}

            {/* Health could not be reached at all. Say so rather than showing nothing. */}
            {healthError ? (
              <StatusCard delay={0} status="unreachable" title="Services" tone="danger">
                <p className="text-xs leading-relaxed text-muted">
                  The health endpoint did not respond, so no component status is available.
                </p>
              </StatusCard>
            ) : null}

            {knowledge ? (
              <StatusCard
                delay={(health?.components?.length ?? 0) * 60}
                status="loaded"
                title="Knowledge base"
                tone="ok"
              >
                <p className="text-xs leading-relaxed text-muted">
                  {formatNumber(knowledge.active_document_count)} sourced documents &middot;{' '}
                  {formatNumber(knowledge.embedded_chunk_count)} embedded passages
                </p>
                <p className="text-xs leading-relaxed text-muted">
                  {formatNumber(terminology.matchable_concepts ?? 0)} clinical concepts &middot;{' '}
                  {formatNumber(terminology.variants ?? 0)} multilingual terms
                </p>
              </StatusCard>
            ) : knowledgeError ? (
              <StatusCard delay={0} status="unavailable" title="Knowledge base" tone="warn">
                <p className="text-xs leading-relaxed text-muted">
                  Status could not be read. Evidence retrieval may not be available.
                </p>
              </StatusCard>
            ) : null}
          </div>
        )}
      </section>

      {/* --------------------------------------------- what it is / isn't */}
      <section aria-labelledby="scope-heading" className="grid gap-4 lg:grid-cols-2">
        <h2 className="sr-only" id="scope-heading">
          Scope of the system
        </h2>

        <div className="card overflow-hidden">
          <div className="card-header bg-ok-tint">
            <h3 className="flex items-center gap-2 text-sm font-bold text-ok-ink">
              <svg
                aria-hidden="true"
                className="h-4 w-4"
                fill="none"
                stroke="currentColor"
                strokeLinecap="round"
                strokeLinejoin="round"
                strokeWidth="2.2"
                viewBox="0 0 24 24"
              >
                <path d="M4 12.5l5 5 11-11" />
              </svg>
              What this system does
            </h3>
          </div>
          <div className="card-body">
            <ul className="space-y-2.5">
              {CAPABILITIES.map((item) => (
                <li className="flex gap-2.5 text-sm leading-relaxed text-ink-soft" key={item}>
                  <span aria-hidden="true" className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-ok-ink" />
                  {item}
                </li>
              ))}
            </ul>
          </div>
        </div>

        <div className="card overflow-hidden">
          <div className="card-header bg-warn-tint">
            <h3 className="flex items-center gap-2 text-sm font-bold text-warn-ink">
              <svg
                aria-hidden="true"
                className="h-4 w-4"
                fill="none"
                stroke="currentColor"
                strokeLinecap="round"
                strokeWidth="2.2"
                viewBox="0 0 24 24"
              >
                <circle cx="12" cy="12" r="9" />
                <path d="M8.5 15.5l7-7" />
              </svg>
              What this system does not do
            </h3>
          </div>
          <div className="card-body">
            <ul className="space-y-2.5">
              {LIMITS.map((item) => (
                <li className="flex gap-2.5 text-sm leading-relaxed text-ink-soft" key={item}>
                  <span
                    aria-hidden="true"
                    className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-warn-ink"
                  />
                  {item}
                </li>
              ))}
            </ul>
          </div>
        </div>
      </section>

      {/* --------------------------------------------------------- pipeline */}
      <section aria-labelledby="pipeline-heading">
        <SectionHeader
          description="Six deterministic stages. Every one of them reports what it computed, so a result can be traced back to the words that produced it."
          eyebrow="Architecture"
          id="pipeline-heading"
          title="How an assessment is produced"
        />
        <ol className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {PIPELINE.map((item, index) => (
            <li
              className="card card-interactive group animate-enter"
              key={item.step}
              style={{ '--delay': `${index * 70}ms` } as React.CSSProperties}
            >
              <div className="card-body">
                <span
                  aria-hidden="true"
                  className="grid h-8 w-8 place-items-center rounded-lg bg-accent-tint text-xs font-bold
                             text-accent-ink transition-transform duration-300 group-hover:scale-110"
                >
                  {item.step}
                </span>
                <h3 className="mt-3 text-sm font-semibold text-ink">{item.title}</h3>
                <p className="mt-1.5 text-sm leading-relaxed text-muted">{item.body}</p>
              </div>
            </li>
          ))}
        </ol>
      </section>

      {/* ----------------------------------------------------------- notice */}
      {meta ? (
        <section
          aria-labelledby="notice-heading"
          className="rounded-2xl border border-warn-line bg-warn-tint p-5 sm:p-6"
        >
          <h2 className="text-sm font-bold text-warn-ink" id="notice-heading">
            Before you begin
          </h2>
          <p className="mt-1.5 text-sm leading-relaxed text-warn-ink">{meta.disclaimer_en}</p>
          {meta.disclaimer_hi ? (
            <p className="mt-2 text-sm leading-relaxed text-warn-ink" lang="hi">
              {meta.disclaimer_hi}
            </p>
          ) : null}
        </section>
      ) : null}
    </div>
  );
}
