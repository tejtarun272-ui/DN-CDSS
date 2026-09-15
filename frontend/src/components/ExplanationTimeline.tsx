/**
 * Renders the pipeline reasoning trace as an ordered timeline.
 *
 * Each step is a stage the request actually passed through, with the observable
 * artefacts it produced (script statistics, real subword tokens, similarity
 * scores, retrieval queries, which rule fired). The raw `evidence` payload is
 * available behind a disclosure so a researcher can inspect the numbers without
 * cluttering the patient-facing reading.
 *
 * This is not model chain-of-thought - it is a record of computed values.
 */

import { formatMs, humaniseKey } from '@/lib/format';
import type { ExplanationStep } from '@/lib/types';

const STAGE_LABELS: Record<string, string> = {
  language_identification: 'Language identification',
  normalization: 'Text normalisation',
  tokenization: 'Transformer tokenisation',
  inference: 'Transformer inference',
  extraction: 'Clinical concept extraction',
  retrieval: 'Knowledge retrieval',
  decision: 'Decision engine',
  recommendation: 'Recommendation',
};

export function ExplanationTimeline({ steps }: { steps: ExplanationStep[] }) {
  if (steps.length === 0) return null;

  return (
    <ol className="relative space-y-4 border-l-2 border-slate-200 pl-6">
      {steps.map((step) => (
        <li key={step.step_index} className="relative">
          <span
            aria-hidden="true"
            className="absolute -left-[1.9rem] top-1 grid h-6 w-6 place-items-center rounded-full bg-brand-700 text-xs font-bold text-white"
          >
            {step.step_index + 1}
          </span>
          <div className="card">
            <div className="card-body">
              <p className="text-xs font-medium uppercase tracking-wide text-brand-700">
                {STAGE_LABELS[step.stage] ?? humaniseKey(step.stage)}
              </p>
              <h3 className="mt-1 text-sm font-semibold text-slate-900">{step.title}</h3>
              <p className="mt-1 text-sm leading-relaxed text-slate-600">{step.detail}</p>

              {step.evidence ? <StageEvidence stage={step.stage} evidence={step.evidence} /> : null}
            </div>
          </div>
        </li>
      ))}
    </ol>
  );
}

/** Stage-specific highlights, plus the full payload behind a disclosure. */
function StageEvidence({
  stage,
  evidence,
}: {
  stage: string;
  evidence: Record<string, unknown>;
}) {
  const chips: Array<{ label: string; value: string }> = [];

  const num = (key: string): number | null => {
    const value = evidence[key];
    return typeof value === 'number' ? value : null;
  };
  const str = (key: string): string | null => {
    const value = evidence[key];
    return typeof value === 'string' && value.length > 0 ? value : null;
  };

  if (stage === 'language_identification') {
    const confidence = num('confidence');
    if (confidence !== null) chips.push({ label: 'confidence', value: confidence.toFixed(2) });
    const method = str('method');
    if (method) chips.push({ label: 'method', value: method });
  }

  if (stage === 'inference') {
    const model = str('model');
    if (model) chips.push({ label: 'model', value: model.split('/').pop() ?? model });
    const spans = num('candidate_spans');
    const embedded = num('unique_spans_embedded');
    if (spans !== null) chips.push({ label: 'candidate spans', value: String(spans) });
    if (embedded !== null) chips.push({ label: 'embedded', value: String(embedded) });
    const latency = num('inference_latency_ms');
    if (latency !== null) chips.push({ label: 'latency', value: formatMs(latency) });
  }

  if (stage === 'retrieval') {
    const size = num('index_size');
    if (size !== null) chips.push({ label: 'indexed passages', value: String(size) });
    const backend = str('backend');
    if (backend) chips.push({ label: 'vector store', value: backend });
    const latency = num('latency_ms');
    if (latency !== null) chips.push({ label: 'latency', value: formatMs(latency) });
  }

  if (stage === 'decision') {
    const score = num('indicator_score');
    const max = num('max_assessable_score');
    if (score !== null && max !== null) {
      chips.push({ label: 'score', value: `${score} / ${max}` });
    }
    const unassessed = num('unassessed_item_count');
    if (unassessed !== null) chips.push({ label: 'unaddressed items', value: String(unassessed) });
  }

  // Transformer subword tokens are the single most convincing artefact that a
  // real tokenizer processed the text, so they get dedicated rendering.
  const subwordTokens = Array.isArray(evidence.subword_tokens)
    ? (evidence.subword_tokens as unknown[]).filter((item): item is string => typeof item === 'string')
    : [];

  return (
    <div className="mt-3">
      {chips.length > 0 ? (
        <dl className="flex flex-wrap gap-2">
          {chips.map((chip) => (
            <div
              key={chip.label}
              className="flex items-baseline gap-1.5 rounded-lg bg-slate-50 px-2.5 py-1"
            >
              <dt className="text-xs text-slate-500">{chip.label}</dt>
              <dd className="font-mono text-xs font-medium text-slate-800">{chip.value}</dd>
            </div>
          ))}
        </dl>
      ) : null}

      {subwordTokens.length > 0 ? (
        <div className="mt-3">
          <p className="text-xs font-medium text-slate-500">Subword tokens produced by the model</p>
          <ul className="mt-1.5 flex flex-wrap gap-1">
            {subwordTokens.map((token, index) => (
              <li
                key={`${token}-${index}`}
                lang="hi"
                className="rounded border border-slate-200 bg-slate-50 px-1.5 py-0.5 font-mono text-xs text-slate-700"
              >
                {token}
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      <details className="mt-3">
        <summary className="cursor-pointer text-xs font-medium text-slate-500 hover:text-slate-700">
          Inspect raw stage data
        </summary>
        <pre className="mt-2 max-h-72 overflow-auto rounded-lg bg-slate-900 p-3 text-xs leading-relaxed text-slate-100">
          {JSON.stringify(evidence, null, 2)}
        </pre>
      </details>
    </div>
  );
}
