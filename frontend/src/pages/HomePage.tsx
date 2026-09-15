/**
 * Home page: what the system is, what it is not, and how it works.
 *
 * The live status strip is intentionally the first thing below the hero: this is a
 * local research application, and knowing whether the database, knowledge base and
 * model are actually up saves the user from a confusing failure later.
 */

import { Link } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';

import { useMeta } from '@/components/MetaProvider';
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
    body: 'Phrase embeddings are matched against a Hindi/Hinglish/English clinical terminology, fused with a character-level orthographic score to absorb spelling variation. Negation is detected with Hindi word order in mind.',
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

export function HomePage() {
  const { meta, appName } = useMeta();
  const { data: health } = useQuery({
    queryKey: queryKeys.health,
    queryFn: () => api.health(),
    refetchInterval: 60_000,
    retry: 1,
  });
  const { data: knowledge } = useQuery({
    queryKey: queryKeys.knowledgeStatus,
    queryFn: () => api.knowledgeStatus(),
    retry: 1,
  });

  const terminology = (knowledge?.terminology ?? {}) as Record<string, number>;

  return (
    <div className="space-y-8">
      {/* -------------------------------------------------------- hero */}
      <section className="rounded-2xl bg-gradient-to-br from-brand-800 to-brand-600 px-6 py-10 text-white sm:px-10 sm:py-14">
        <p className="text-xs font-semibold uppercase tracking-widest text-brand-100">
          M.Tech research prototype
        </p>
        <h1 className="mt-3 max-w-3xl text-2xl font-bold leading-tight sm:text-3xl">{appName}</h1>
        <p className="mt-4 max-w-2xl text-sm leading-relaxed text-brand-50 sm:text-base">
          Describe diabetic neuropathy symptoms in Hindi or Hinglish. The system performs real
          transformer inference, extracts clinical concepts, retrieves sourced medical evidence, and
          produces a transparent, explainable decision-support assessment.
        </p>
        <div className="mt-6 flex flex-wrap gap-3">
          <Link to="/assessment" className="btn bg-white text-brand-800 hover:bg-brand-50">
            Start an assessment
          </Link>
          <Link
            to="/about"
            className="btn border border-brand-300/60 text-white hover:bg-brand-700/40"
          >
            Read the disclaimer
          </Link>
        </div>
      </section>

      {/* --------------------------------------------------- live status */}
      <section aria-labelledby="status-heading">
        <h2 id="status-heading" className="text-base font-bold text-slate-900">
          System status
        </h2>
        <div className="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          {(health?.components ?? []).map((component) => (
            <div key={component.name} className="card">
              <div className="card-body">
                <div className="flex items-center justify-between gap-2">
                  <p className="text-sm font-semibold text-slate-800">
                    {humaniseKey(component.name)}
                  </p>
                  <span
                    className={`badge ${
                      component.status === 'ok'
                        ? 'bg-teal-100 text-teal-900'
                        : 'bg-amber-100 text-amber-900'
                    }`}
                  >
                    {component.status}
                  </span>
                </div>
                {component.detail ? (
                  <p className="mt-1 text-xs text-slate-500">{component.detail}</p>
                ) : null}
              </div>
            </div>
          ))}
          {knowledge ? (
            <div className="card">
              <div className="card-body">
                <p className="text-sm font-semibold text-slate-800">Knowledge base</p>
                <p className="mt-1 text-xs text-slate-600">
                  {formatNumber(knowledge.active_document_count)} sourced documents &middot;{' '}
                  {formatNumber(knowledge.embedded_chunk_count)} embedded passages
                </p>
                <p className="mt-0.5 text-xs text-slate-600">
                  {formatNumber(terminology.matchable_concepts ?? 0)} clinical concepts &middot;{' '}
                  {formatNumber(terminology.variants ?? 0)} Hindi/Hinglish/English terms
                </p>
              </div>
            </div>
          ) : null}
        </div>
      </section>

      {/* ---------------------------------------------- what it is / isn't */}
      <section aria-labelledby="scope-heading" className="grid gap-4 lg:grid-cols-2">
        <h2 id="scope-heading" className="sr-only">
          Scope of the system
        </h2>
        <div className="card border-teal-200">
          <div className="card-header bg-teal-50">
            <h3 className="text-sm font-bold text-teal-900">What this system does</h3>
          </div>
          <div className="card-body">
            <ul className="space-y-2 text-sm text-slate-700">
              <li>Accepts free-text Hindi, Hinglish and English symptom descriptions.</li>
              <li>Extracts symptoms, body locations, duration, severity and risk factors.</li>
              <li>Detects when a symptom is being denied rather than reported.</li>
              <li>Retrieves medical evidence with its original source and citation.</li>
              <li>Reports an indicator count against a published screening questionnaire.</li>
              <li>Explains every step with the values it actually computed.</li>
            </ul>
          </div>
        </div>
        <div className="card border-amber-200">
          <div className="card-header bg-amber-50">
            <h3 className="text-sm font-bold text-amber-900">What this system does not do</h3>
          </div>
          <div className="card-body">
            <ul className="space-y-2 text-sm text-slate-700">
              <li>It does not diagnose diabetic neuropathy, or any other condition.</li>
              <li>It is not a validated clinical instrument and has not been clinically trialled.</li>
              <li>
                It cannot perform the physical examination that screening for this condition
                requires.
              </li>
              <li>It does not recommend, select or adjust any medication.</li>
              <li>A low indicator count does not mean neuropathy is absent.</li>
              <li>It does not replace assessment by a qualified clinician.</li>
            </ul>
          </div>
        </div>
      </section>

      {/* ----------------------------------------------------- pipeline */}
      <section aria-labelledby="pipeline-heading">
        <h2 id="pipeline-heading" className="text-base font-bold text-slate-900">
          How an assessment is produced
        </h2>
        <ol className="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {PIPELINE.map((item) => (
            <li key={item.step} className="card">
              <div className="card-body">
                <span
                  aria-hidden="true"
                  className="grid h-7 w-7 place-items-center rounded-lg bg-brand-100 text-xs font-bold text-brand-800"
                >
                  {item.step}
                </span>
                <h3 className="mt-2 text-sm font-semibold text-slate-900">{item.title}</h3>
                <p className="mt-1 text-sm leading-relaxed text-slate-600">{item.body}</p>
              </div>
            </li>
          ))}
        </ol>
      </section>

      {/* -------------------------------------------------------- notice */}
      {meta ? (
        <section
          aria-labelledby="notice-heading"
          className="rounded-xl border border-amber-200 bg-amber-50 p-5"
        >
          <h2 id="notice-heading" className="text-sm font-bold text-amber-900">
            Before you begin
          </h2>
          <p className="mt-1 text-sm text-amber-900">{meta.disclaimer_en}</p>
          {meta.disclaimer_hi ? (
            <p lang="hi" className="mt-2 text-sm text-amber-900">
              {meta.disclaimer_hi}
            </p>
          ) : null}
        </section>
      ) : null}
    </div>
  );
}
