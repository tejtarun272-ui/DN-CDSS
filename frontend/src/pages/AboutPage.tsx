/**
 * About & disclaimer page.
 *
 * This is where the project states its scope, its limitations and its safety
 * position in full. The disclaimer text and the standing limitations are read from
 * the API (i.e. from the active decision ruleset), not written here, so they cannot
 * drift from the methodology that is actually in force.
 */

import { useQuery } from '@tanstack/react-query';

import { useMeta } from '@/components/MetaProvider';
import { GridTexture } from '@/components/NeuralBackground';
import { api, queryKeys } from '@/lib/api';
import { humaniseKey } from '@/lib/format';

export function AboutPage() {
  const { meta, appName } = useMeta();
  const ruleset = useQuery({ queryKey: queryKeys.ruleset, queryFn: () => api.ruleset() });
  const knowledge = useQuery({
    queryKey: queryKeys.knowledgeStatus,
    queryFn: () => api.knowledgeStatus(),
  });

  const limitations = ruleset.data?.standing_limitations ?? [];
  const organizations = knowledge.data?.source_organizations ?? {};

  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <header className="relative isolate overflow-hidden rounded-2xl border border-line bg-surface px-5 py-6 sm:px-7">
        <GridTexture />
        <div className="relative max-w-3xl">
          <p className="eyebrow">Overview</p>
          <h1 className="mt-1.5 text-2xl font-bold tracking-tight text-ink sm:text-3xl">
            About this system
          </h1>
          <p className="mt-2 text-sm leading-relaxed text-muted">{appName}</p>
        </div>
      </header>

      {/* ------------------------------------------------------ disclaimer */}
      <section
        aria-labelledby="disclaimer-heading"
        className="rounded-xl border-2 border-warn-line bg-warn-tint p-5"
      >
        <h2 id="disclaimer-heading" className="text-base font-bold text-warn-ink">
          Medical disclaimer
        </h2>
        {meta ? (
          <>
            <p className="mt-2 text-sm leading-relaxed text-warn-ink">{meta.disclaimer_en}</p>
            {meta.disclaimer_hi ? (
              <p lang="hi" className="mt-3 border-t border-warn-line pt-3 text-sm leading-relaxed text-warn-ink">
                {meta.disclaimer_hi}
              </p>
            ) : null}
          </>
        ) : null}
        <p className="mt-3 border-t border-warn-line pt-3 text-sm font-semibold text-warn-ink">
          If you have diabetes and notice a wound, sore, discharge, spreading redness or blackened
          skin on your foot, contact a healthcare professional promptly. Do not wait for a routine
          appointment.
        </p>
      </section>

      {/* --------------------------------------------------------- purpose */}
      <section aria-labelledby="purpose-heading" className="card">
        <div className="card-header">
          <h2 id="purpose-heading" className="text-base font-bold text-ink">
            Research purpose
          </h2>
        </div>
        <div className="card-body space-y-3 text-sm leading-relaxed text-ink-soft">
          <p>
            This is an M.Tech research prototype investigating whether transformer-based language
            models can extract clinically meaningful structure from spontaneous Hindi and Hinglish
            symptom descriptions, and whether that structure can be combined with a traceable medical
            knowledge base to produce transparent decision support.
          </p>
          <p>
            The motivation is access. Screening questionnaires for diabetic neuropathy exist in
            English and assume a clinical setting. People describe their symptoms in their own
            language, in their own words, often mixing Hindi and English in one sentence. A system
            that can read that text is a step towards screening support that does not require the
            patient to translate themselves first.
          </p>
          <p>
            The system is built so that its clinical content is inspectable rather than embedded: the
            knowledge base, the multilingual terminology and the scoring rules are all versioned data
            files, and the decision engine is a deterministic evaluator over them. The same input and
            the same versions always produce the same output.
          </p>
        </div>
      </section>

      {/* ----------------------------------------------------- limitations */}
      <section aria-labelledby="limitations-heading" className="card border-warn-line">
        <div className="card-header bg-warn-tint">
          <h2 id="limitations-heading" className="text-base font-bold text-warn-ink">
            Limitations
          </h2>
        </div>
        <div className="card-body">
          {limitations.length > 0 ? (
            <ul className="space-y-2.5">
              {limitations.map((limitation, index) => (
                <li key={index} className="flex gap-2 text-sm leading-relaxed text-ink-soft">
                  <span aria-hidden="true" className="text-warn-ink">
                    &bull;
                  </span>
                  <span>{limitation}</span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-sm text-muted">
              Limitations are published by the active decision ruleset, which has not loaded.
            </p>
          )}

          <div className="mt-4 border-t border-line-soft pt-4">
            <h3 className="text-sm font-semibold text-ink">Additional research limitations</h3>
            <ul className="mt-2 space-y-2.5 text-sm leading-relaxed text-ink-soft">
              <li>
                <strong>No clinical validation.</strong> The mapping from free text to questionnaire
                items has not been evaluated against clinician-assigned labels or nerve conduction
                studies, so its sensitivity and specificity are unknown.
              </li>
              <li>
                <strong>Terminology coverage bounds recall.</strong> The zero-shot extraction backend
                can only ground concepts that exist in the curated terminology. A regional dialect
                word absent from it will be missed, and dialect coverage has not been surveyed.
              </li>
              <li>
                <strong>Grounding scores are similarities, not probabilities.</strong> They are not
                calibrated, so a score of 0.8 does not mean an 80% chance of correctness.
              </li>
              <li>
                <strong>Attribute attachment is proximity-based.</strong> Linking a severity or
                location to the symptom it qualifies uses character distance, not syntactic parsing,
                so complex sentences can attach an attribute to the wrong symptom.
              </li>
              <li>
                <strong>Single-turn input only.</strong> The system cannot ask a follow-up question,
                which is exactly how the missing questionnaire items would normally be resolved.
              </li>
              <li>
                <strong>No patient dataset.</strong> Development used constructed examples, not real
                clinical records. No claim about real-world performance follows from it.
              </li>
            </ul>
          </div>
        </div>
      </section>

      {/* --------------------------------------------------------- sources */}
      <section aria-labelledby="sources-heading" className="card">
        <div className="card-header">
          <div>
            <h2 id="sources-heading" className="text-base font-bold text-ink">
              Medical sources
            </h2>
            <p className="mt-0.5 text-xs text-muted">
              All clinical content is paraphrased from these named sources. Nothing is model-generated
              medical text, and no citation is synthesised.
            </p>
          </div>
        </div>
        <div className="card-body">
          {Object.keys(organizations).length > 0 ? (
            <ul className="space-y-1.5">
              {Object.entries(organizations)
                .sort((a, b) => b[1] - a[1])
                .map(([organization, count]) => (
                  <li
                    key={organization}
                    className="flex flex-wrap items-baseline justify-between gap-2 text-sm"
                  >
                    <span className="text-ink-soft">{organization}</span>
                    <span className="text-xs text-muted">
                      {count} document{count === 1 ? '' : 's'}
                    </span>
                  </li>
                ))}
            </ul>
          ) : (
            <p className="text-sm text-muted">Knowledge base has not been loaded.</p>
          )}
          <p className="mt-3 border-t border-line-soft pt-3 text-xs text-muted">
            Full text, citation and original link for every item are available in the{' '}
            <a href="/evidence" className="text-accent-ink underline">
              knowledge base browser
            </a>
            .
          </p>
        </div>
      </section>

      {/* -------------------------------------------------------- privacy */}
      <section aria-labelledby="privacy-heading" className="card">
        <div className="card-header">
          <h2 id="privacy-heading" className="text-base font-bold text-ink">
            Data handling
          </h2>
        </div>
        <div className="card-body space-y-2.5 text-sm leading-relaxed text-ink-soft">
          <p>
            The symptom description you submit is stored, because it is the research datum and is
            required to reproduce a result. No name, contact detail, date of birth or medical record
            number is requested or stored, so records are pseudonymous.
          </p>
          <p>
            Server-side logging of the submitted text is disabled by default; logs record the length,
            detected language and a non-reversible hash instead. This is a local research deployment
            with no authentication, so it should not be exposed to a public network.
          </p>
          <p>
            Any stored assessment can be deleted from the{' '}
            <a href="/history" className="text-accent-ink underline">
              history page
            </a>
            , which removes it and all of its analysis records.
          </p>
        </div>
      </section>

      {/* ----------------------------------------------------- vocabulary */}
      <section aria-labelledby="terminology-heading" className="card">
        <div className="card-header">
          <div>
            <h2 id="terminology-heading" className="text-base font-bold text-ink">
              Terminology used in results
            </h2>
            <p className="mt-0.5 text-xs text-muted">
              Wording is chosen deliberately to avoid implying a diagnosis.
            </p>
          </div>
        </div>
        <div className="card-body">
          <dl className="space-y-3 text-sm">
            {[
              [
                'Symptom indicator',
                'An item of a published screening questionnaire that your description supported. It is a count of reported features, not a measure of disease severity.',
              ],
              [
                'Evidence strength',
                'How many indicators were supported, banded for readability. It describes the amount of information found in your text, not a probability of having neuropathy.',
              ],
              [
                'Items not addressed',
                'Questionnaire items your description said nothing about. These are reported separately and are never counted as a "no" answer.',
              ],
              [
                'Recommended next step',
                'A suggested action, selected by documented rules. It is not a prescription or a treatment plan.',
              ],
              [
                'Red flag',
                'A described finding that warrants prompt clinical contact regardless of the indicator count.',
              ],
            ].map(([term, definition]) => (
              <div key={term as string}>
                <dt className="font-semibold text-ink">{term}</dt>
                <dd className="mt-0.5 leading-relaxed text-muted">{definition}</dd>
              </div>
            ))}
          </dl>
        </div>
      </section>

      {/* ------------------------------------------------------- versions */}
      {meta ? (
        <section aria-labelledby="version-heading" className="card">
          <div className="card-header">
            <h2 id="version-heading" className="text-base font-bold text-ink">
              Version information
            </h2>
          </div>
          <div className="card-body">
            <dl className="grid gap-3 sm:grid-cols-2">
              {[
                ['Application', `v${meta.app_version}`],
                ['Environment', humaniseKey(meta.app_env)],
                [
                  'Knowledge corpus',
                  (knowledge.data?.corpus_versions ?? []).join(', ') || '\u2014',
                ],
                [
                  'Decision ruleset',
                  ruleset.data ? `${ruleset.data.ruleset_key} v${ruleset.data.version}` : '\u2014',
                ],
              ].map(([label, value]) => (
                <div key={label} className="rounded-lg bg-subtle px-3 py-2">
                  <dt className="text-xs uppercase tracking-wide text-muted">{label}</dt>
                  <dd className="mt-0.5 font-mono text-sm text-ink">{value}</dd>
                </div>
              ))}
            </dl>
          </div>
        </section>
      ) : null}
    </div>
  );
}
