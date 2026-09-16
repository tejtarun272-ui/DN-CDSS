# Knowledge base

## 1. Traceability is enforced, not encouraged

Every knowledge document must cite a source declared in
`knowledge/corpus/_sources.yaml`. The loader **refuses** to ingest one that does not:

```python
source = sources.get(source_key)
if source is None:
    raise ConfigurationError(
        f"Document {doc_key!r} cites unknown source {source_key!r}. "
        "Every knowledge item must reference a source declared in _sources.yaml."
    )
```

That is the mechanism behind the project rule that no medical claim may be
untraceable. It is impossible to add clinical content to this system without a
citation — not by convention, but because ingestion fails.

`test_every_document_carries_a_traceable_source` asserts over the whole corpus that
each document has a source organisation, a title and an `http` URL.

## 2. Sources

All verified against the primary literature during corpus construction. Nothing was
written from memory.

| Key | Source | Used for |
|---|---|---|
| `mnsi_feldman_1994` | Feldman EL, et al. *Diabetes Care* 1994;17(11):1281-1289 | origin and design of the MNSI |
| `mnsi_scoring_umich` | University of Michigan, MNSI scoring instructions | item list, point values, reverse-scored and unscored items |
| `mnsi_herman_2012` | Herman WH, et al. *Diabet Med* 2012;29(7):937-944 | revised cut-point of ≥ 4 |
| `ada_position_statement_2017` | Pop-Busui R, et al. *Diabetes Care* 2017;40(1):136-154 | annual screening; up to half are asymptomatic |
| `iwgdf_prevention_2023` | Bus SA, et al. IWGDF 2023 prevention guideline | risk stratification, protective footwear |
| `nice_ng19` | NICE guideline NG19 | urgent referral pathways for active foot problems |
| `niddk_peripheral_neuropathy` | NIDDK (NIH), *Peripheral Neuropathy* | symptoms, examination components, differential tests |

Each entry records organisation, title, URL, type, full citation, identifier
(DOI/PMID), publication year, `retrieved_at`, and a licence note where the source has
restrictions.

**Licensing.** NIDDK content is a US Government work. NICE content is subject to the
NICE Notice of Rights and is reproduced here in paraphrase for research use. The MNSI
is distributed by the University of Michigan — consult the distributor regarding
permitted use. All content is paraphrased, never reproduced verbatim at length.

## 3. Corpus structure

25 documents across six categories:

| Category | Count | Contents |
|---|---|---|
| `symptom` | 9 | one per MNSI symptom area, with the instrument's own framing |
| `risk_factor` | 5 | hyperglycaemia, screening intervals, DSPN prevalence, prior ulcer/amputation, IWGDF stratification |
| `clinical_concept` | 4 | what the MNSI is, its scoring, why free text cannot reproduce it, loss of protective sensation |
| `evaluation` | 2 | components of the foot/neurological examination, tests to exclude other causes |
| `red_flag` | 2 | active wound/infection referral, unnoticed injury |
| `patient_education` | 3 | daily foot care, protective footwear, what treatment can and cannot change |

Each document declares `related_concepts` — the terminology concepts it is about.
This is written when the document is authored, and is later reused as a distant
supervision signal for retrieval evaluation.

### Notable content decisions

Two documents exist specifically to keep the system honest:

- `concept_free_text_adaptation_limits` explains why a free-text score is not the
  instrument score. It is retrievable evidence, so the caveat can surface to the user
  in context rather than only in a footer.
- `symptom_muscle_cramps_unscored` documents that MNSI items 4 and 10 score zero.
  Detecting a cramp, displaying it, and giving it no weight is only possible because
  scoring lives in data.

## 4. Chunking

`knowledge/loader.chunk_text`, controlled by `KNOWLEDGE_CHUNK_MAX_CHARS` (700) and
`KNOWLEDGE_CHUNK_OVERLAP_CHARS` (100).

Paragraph-aware: paragraphs accumulate until adding the next would exceed the limit,
then a chunk is emitted. A paragraph longer than the limit is hard-split with
carry-over so a sentence spanning the boundary remains retrievable from one side.

25 documents produce 36 chunks. Offsets into the source document are stored, so a
retrieved passage can be located in its original.

Chunks are embedded **together with their document title**, because a mid-document
passage often lacks the topical signal the title carries.

## 5. Retrieval

`backend/app/knowledge/retriever.py`

**Multi-query.** One query per detected concept (using the concept's clean label) plus
one for the whole input. Embedding a whole description into a single vector averages
burning, numbness and duration into something that matches nothing well.

Concept *labels* are used rather than raw mentions because labels are clean topical
text close to the knowledge documents in embedding space, whereas a raw mention
carries conversational noise (`mere pairon mein`).

**Reciprocal Rank Fusion.** `score = Σ 1/(60 + rank)` across queries. RRF needs only
ranks, not calibrated scores — and cosine values from queries of different lengths are
not comparable. `k = 60` is the value from Cormack, Clarke & Buettcher (SIGIR 2009).

**Exact search by default.** `VECTOR_STORE_BACKEND=numpy` does one matrix product over
36 chunks — faster than building an approximate index, and exact.
`VECTOR_STORE_BACKEND=faiss` is implemented for benchmarking, and fails with a clear
message if `faiss-cpu` is absent rather than degrading silently.

**Vector-space safety.** Each chunk records `embedding_model`. If the configured
retrieval model differs from the stored one, index construction **raises** with the
remediation command. Comparing vectors from two different embedding spaces is the most
dangerous silent failure a similarity system has, and it produces plausible-looking
nonsense rather than an error.

**Thresholding.** Results below `RETRIEVAL_MIN_SCORE` (0.25) are dropped rather than
padding the list. When nothing qualifies the UI says so, instead of showing weak
matches as if they were evidence.

Every returned passage carries its full provenance and the query that found it.

### Measured performance

`python ml/scripts/evaluate_retrieval.py --split test`

| Metric | Value |
|---|---|
| Hit rate (≥ 1 relevant passage) | **1.000** |
| Mean reciprocal rank | 0.844 |
| nDCG@6 | 0.567 |
| Precision@6 | 0.411 |
| Recall@6 | 0.377 |
| Similarity range | 0.298 – 0.809 (mean 0.516) |

Relevance is **distant supervision**: a document counts as relevant when its declared
`related_concepts` intersect the example's gold concepts. It is not a human relevance
judgement, and the report says so.

Precision@6 is modest because `k = 6` with typically 2–4 declared-relevant documents
per example means several slots are necessarily filled by related-but-not-declared
passages. MRR 0.844 with a 100% hit rate is the more meaningful reading: the top
result is usually relevant.

## 6. Terminology

`knowledge/terminology/*.yaml` — 78 concepts, 486 variants, across 13 entity types.

| Field | Purpose |
|---|---|
| `concept_key` | stable identifier referenced by rules and documents; never reused |
| `entity_type` | annotation schema label |
| `matchable` | `false` for reference-only concepts that exist purely for linking |
| `variants[].form` | surface string |
| `variants[].language` | `hi` / `hinglish` / `en` |
| `variants[].script` | `devanagari` / `latin` — drives the cross-script policy |
| `variants[].weight` | down-weights loose colloquialisms |

**Reference-only concepts** matter. 24 of the 78 are `matchable: false` — things like
`clinical_concept.peripheral_artery_disease`. They let knowledge documents share a
vocabulary, but the grounding step never proposes them, so the system cannot claim to
have "detected peripheral artery disease" from a symptom description.

## 7. Ingestion

```bash
python scripts/init_knowledge.py             # incremental
python scripts/init_knowledge.py --check     # validate only, rolled back
python scripts/init_knowledge.py --reembed   # force re-embedding
```

**Idempotent.** Every row is keyed by a stable human-readable key
(`doc_key`, `concept_key`, `ruleset_key` + `version`). Re-running after editing YAML
updates in place. Running it twice does not duplicate anything, which is why the
Docker entrypoint can run it on every container start.

**Content-addressed skipping.** Each row stores a SHA-256 of its content; unchanged
documents are not re-chunked or re-embedded. A reload after a typo fix takes a second
rather than a minute.

**Validation performed at ingestion:**

- unknown source key → error (the traceability guarantee);
- unknown category or entity type → error, with the allowed values listed;
- duplicate `doc_key` or `concept_key` → error;
- empty content → error;
- ruleset with no indicators or no recommendation rules → error;
- a `related_concepts` entry that is not a real concept → warning, printed.

**Ordering.** Terminology is ingested before the corpus, because documents reference
concept keys and dangling references can only be reported once the concepts exist.

**Deletions propagate.** A variant removed from the YAML is deleted from the database,
so the file is genuinely the source of truth rather than an append-only log.

## 8. Extending it

To add a knowledge document:

1. Add the source to `_sources.yaml` if it is new — organisation, title, URL, type,
   citation, `retrieved_at`.
2. Add the document to a file in `knowledge/corpus/` with a unique `doc_key`, a valid
   `category`, the `source` key, paraphrased `content`, and `related_concepts`.
3. `python scripts/init_knowledge.py --check` then `python scripts/init_knowledge.py`.

To add a Hindi or Hinglish term:

1. Add a `variants` entry to the relevant concept in `knowledge/terminology/`.
2. Re-run the loader; only that concept's variants are re-embedded.
3. Optionally add an example to `ml/data/raw/constructed_examples.yaml` and re-run
   `build_dataset.py` and `evaluate_ner.py` to confirm it helps.

Do **not** paraphrase medical content from memory. Fetch the source, paraphrase it,
and record the URL and retrieval date.

---

# Update: language independence

The knowledge base is stored **once**, in English, and serves every supported
language. There are no per-language copies of medical knowledge, and adding a
language adds no knowledge documents.

## How a non-English input reaches English evidence

```
Telugu text → canonical concept keys → English canonical labels → vector search
```

`build_queries()` in `app/knowledge/retriever.py` issues one query per detected
concept using the concept's **canonical English label**, plus one query for the full
input text. So the concept-driven queries are English-to-English regardless of input
language — the cross-lingual step already happened during grounding, at the
canonical concept boundary.

The full-text query *is* cross-lingual, and benefits from LaBSE's translation-based
training. Measured: all seven acceptance languages retrieve the same 6 evidence
items for the equivalent clinical scenario.

## Why English content is the right choice

The sources are English-language clinical literature — NIDDK, ADA, MNSI, IWGDF,
NICE. Storing translated copies would mean either:

- machine-translating clinical evidence, putting unreviewed clinical claims in front
  of users, or
- maintaining five parallel corpora that can drift out of step with the citations.

Both are worse than showing sourced English evidence alongside a localised summary.
Evidence titles and content therefore stay in the source language, with the
surrounding presentation localised.

## `related_concepts` is the join

Documents link to canonical concept keys, not to language-specific terms:

```yaml
related_concepts:
  - symptom.burning
  - symptom.numbness
  - body_location.foot
```

A Tamil input that grounds to `symptom.burning` reaches exactly the same documents
as an English input that grounds to `symptom.burning`. The knowledge layer never
learns what language the request was in.

## Embeddings after the encoder change

Chunk embeddings are 768-dimensional (LaBSE) rather than 384 (MiniLM). The loader
detects a model mismatch and re-embeds; `embedding_model` and `embedding_dim` are
stored per row so a mismatch is always detectable rather than silently wrong.

Re-embed after any encoder change:

```bash
python scripts/init_knowledge.py --reembed
```

A bug worth recording: `--reembed` deletes all chunks first, and the ingest path
only rebuilt chunks when content had changed or embeddings were *stale*. With zero
chunks present, neither condition held, so documents were skipped and retrieval was
left silently empty. Fixed by also rebuilding when a document has no chunks at all.
