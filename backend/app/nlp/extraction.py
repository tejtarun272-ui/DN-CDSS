"""Clinical entity extraction: candidate spans, transformer grounding, attributes.

Pipeline implemented here
-------------------------
1. **Candidate generation.** Word n-grams (1..``EXTRACTION_MAX_NGRAM``) over the
   normalised text, filtered so the encoder is never asked to embed a bare
   function word. Filtering is what keeps this affordable: an unfiltered 30-word
   input yields ~120 candidates, filtering removes roughly half, and identical
   surface strings are de-duplicated before embedding.

2. **Transformer inference.** Every surviving candidate is embedded by the
   sentence encoder in batches under ``torch.inference_mode()``. This is real
   inference over arbitrary user text - the same code path runs whether the input
   is a known example or something never seen before.

3. **Grounding.** Cosine similarity against every terminology variant embedding
   in one matrix product, fused with a character-trigram orthographic score::

       score = w_emb * cosine + w_orth * dice   (weights sum to 1, from config)
       score *= variant_weight                   (down-weights loose colloquialisms)

   Why fuse two channels: the embedding channel generalises to paraphrases the
   lexicon has never seen, while the orthographic channel absorbs Hinglish
   spelling variation, where a contrastive encoder can be unreliable. Each covers
   the other's failure mode. Both are reported in ``score_components`` so any
   confidence shown in the UI can be broken down.

4. **Span resolution.** Greedy selection by score, enforcing one entity per
   concept and one entity per (entity type, text region), so "पैरों में जलन" does
   not yield three overlapping burning mentions.

5. **Attributes.** Duration and onset come from the deterministic temporal parser;
   negation and uncertainty scopes are applied last so a negated finding is
   recorded as negated rather than dropped (the UI must be able to show that the
   system *understood* the denial).

Confidence semantics
--------------------
A reported confidence is the fused grounding score, optionally multiplied by the
uncertainty derating. It is a similarity, not a calibrated probability, and it is
labelled as such everywhere it surfaces. No number in this module is invented.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from app.core.config import ExtractionBackend, Settings, get_settings
from app.core.logging import get_logger
from app.nlp.encoder import ModelRole, TextEncoder, get_model_registry
from app.nlp.languages import Script, script_of
from app.nlp.negation import NegationAnalysis, analyse_negation
from app.nlp.normalizer import (
    NormalizedText,
    Token,
    content_tokens,
    fold_roman,
    is_word_token,
    tokenize,
)
from app.nlp.resources import LinguisticResources
from app.nlp.temporal import extract_durations, extract_onsets
from app.nlp.terminology import (
    TerminologyIndex,
    character_ngrams,
    orthographic_similarity,
    skeleton_form,
)

logger = get_logger(__name__)

import re

#: Reused for the same-script orthographic floor in :func:`ground_candidates`.
#: Stable integer id per script, so script identity can be compared with a
#: vectorised NumPy equality rather than a Python loop over the score matrix.
#: ``-1`` means "no script detected" (digits or punctuation only) and never
#: equals any real script id, so such spans do not match variants on script.
_SCRIPT_IDS: dict[Script, int] = {script: index for index, script in enumerate(Script)}
_NO_SCRIPT = -1


def _script_id(script: Script | None) -> int:
    return _SCRIPT_IDS.get(script, _NO_SCRIPT) if script is not None else _NO_SCRIPT


def _script_id_from_name(name: str) -> int:
    """Map a terminology variant's stored script name onto its id.

    An unrecognised script name yields a distinct negative id rather than
    silently colliding with ``latin``, so a typo in a terminology file shows up
    as "this variant never matches" instead of "this variant matches everything".
    """
    try:
        return _SCRIPT_IDS[Script(name)]
    except ValueError:
        return _NO_SCRIPT - 1

#: Entity types produced by the pattern-based extractors rather than by grounding.
DURATION_ENTITY_TYPE = "DURATION"
ONSET_ENTITY_TYPE = "ONSET"


@dataclass(frozen=True, slots=True)
class CandidateSpan:
    """A word n-gram offered to the grounding step."""

    text: str
    char_start: int
    char_end: int
    token_start: int
    token_end: int  # exclusive
    n: int


@dataclass(slots=True)
class ExtractedEntity:
    """One extracted clinical mention, ready to persist.

    ``char_start``/``char_end`` are offsets into the **original** user text so the
    frontend can highlight the exact substring that was typed.
    """

    entity_type: str
    mention_text: str
    char_start: int
    char_end: int
    confidence: float
    extraction_method: str
    concept_key: str | None = None
    concept_label_en: str | None = None
    concept_label_hi: str | None = None
    semantic_group: str | None = None
    normalized_value: dict[str, Any] | None = None
    score_components: dict[str, Any] = field(default_factory=dict)
    is_negated: bool = False
    negation_cue: str | None = None
    is_uncertain: bool = False
    uncertainty_cue: str | None = None
    token_start: int = 0
    token_end: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "entity_type": self.entity_type,
            "mention_text": self.mention_text,
            "char_start": self.char_start,
            "char_end": self.char_end,
            "confidence": round(self.confidence, 4),
            "extraction_method": self.extraction_method,
            "concept_key": self.concept_key,
            "concept_label_en": self.concept_label_en,
            "concept_label_hi": self.concept_label_hi,
            "semantic_group": self.semantic_group,
            "normalized_value": self.normalized_value,
            "score_components": self.score_components,
            "is_negated": self.is_negated,
            "negation_cue": self.negation_cue,
            "is_uncertain": self.is_uncertain,
        }


@dataclass(slots=True)
class ExtractionResult:
    """Everything the extraction stage produced, including telemetry."""

    entities: list[ExtractedEntity]
    backend: str
    candidate_count: int
    embedded_count: int
    inference_latency_ms: float
    token_count: int
    subword_preview: list[str]
    model_name: str
    model_revision: str | None
    #: Per-candidate top matches, persisted as the raw model prediction record.
    grounding_trace: list[dict[str, Any]] = field(default_factory=list)
    backend_notes: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# 1. Candidate generation
# ---------------------------------------------------------------------------
def generate_candidates(
    text: str,
    tokens: list[Token],
    resources: LinguisticResources,
    max_ngram: int,
    excluded_ranges: list[tuple[int, int]] | None = None,
) -> list[CandidateSpan]:
    """Build filtered word n-gram candidates.

    Filters, in order of how much they remove:

    * punctuation-only tokens never start or end a candidate;
    * a candidate consisting entirely of stopwords is dropped;
    * a candidate that *starts or ends* with a stopword is dropped, because the
      informative core is generated separately as a shorter n-gram. This keeps
      "जलन" but drops "में जलन" and "जलन है".

    The one exception is candidates of length >= 2 whose interior contains a
    stopword ("गरम ठंडा पता नहीं चलता"): those are kept, because several
    terminology variants are multi-word phrases containing function words.

    ``excluded_ranges`` masks character ranges already explained by the
    deterministic temporal parser. Without this, "5 saal se" is parsed as a
    duration *and* the leftover token "saal" is offered to the grounder, where it
    can spuriously match an unrelated concept.
    """
    stopwords = resources.normalization.stopwords
    word_tokens = [token for token in tokens if is_word_token(token)]
    candidates: list[CandidateSpan] = []
    seen: set[tuple[int, int]] = set()
    masked = excluded_ranges or []

    def is_masked(start: int, end: int) -> bool:
        return any(start < m_end and end > m_start for m_start, m_end in masked)

    total = len(word_tokens)
    for size in range(1, max_ngram + 1):
        for start in range(total - size + 1):
            window = word_tokens[start : start + size]
            first, last = window[0], window[-1]
            if first.lower in stopwords or last.lower in stopwords:
                continue
            if all(token.lower in stopwords for token in window):
                continue
            char_start, char_end = first.start, last.end
            if (char_start, char_end) in seen:
                continue
            if is_masked(char_start, char_end):
                continue
            seen.add((char_start, char_end))
            surface = text[char_start:char_end].strip()
            if not surface:
                continue
            # Very short single tokens produce unstable embeddings; skip them.
            if size == 1 and len(surface) < resources.normalization.min_single_token_chars:
                continue
            candidates.append(
                CandidateSpan(
                    text=surface,
                    char_start=char_start,
                    char_end=char_end,
                    token_start=first.index,
                    token_end=last.index + 1,
                    n=size,
                )
            )
    return candidates


# ---------------------------------------------------------------------------
# 2 + 3. Transformer grounding
# ---------------------------------------------------------------------------
def _orthographic_scores(
    candidate_folded: str,
    index: TerminologyIndex,
    skeleton_weight: float,
    skeleton_min_chars: int,
) -> np.ndarray:
    """Fused character similarity of one candidate against every variant.

    Combines literal trigram agreement with the vowel-blind skeleton route, so a
    dropped-vowel misspelling ("jaln" for "jalan") still scores as orthographic
    evidence. See :func:`app.nlp.terminology.orthographic_similarity`.
    """
    grams = character_ngrams(candidate_folded)
    skeleton_grams = character_ngrams(skeleton_form(candidate_folded, skeleton_min_chars))
    return np.array(
        [
            orthographic_similarity(
                grams,
                variant.trigrams,
                skeleton_grams,
                variant.skeleton_trigrams,
                skeleton_weight,
            )
            for variant in index.variants
        ],
        dtype="float32",
    )


def token_alignment(
    span_tokens: tuple[str, ...],
    variant_tokens: tuple[str, ...],
    skeleton_weight: float = 0.0,
    skeleton_min_chars: int = 3,
) -> float:
    """Symmetric best-match token alignment between a span and a variant.

    For every content token on one side, find its best character-trigram match on
    the other, average, and take the *worse* of the two directions. The minimum
    matters: it penalises a side that contributes tokens with no counterpart.

    Why this is needed on top of whole-string similarity. Sentence embeddings of
    short phrases are dominated by any token the two strings share, and
    whole-string trigram overlap is also inflated by that shared token. During
    evaluation "pair chalta" ("I walk") scored 0.97 cosine and 0.44 whole-string
    Dice against the variant "pair kat gaya" ("the foot was cut off"), inventing
    an amputation history. Token alignment sees that "chalta" has no counterpart
    for "kat" and collapses the score.

    Returns 1.0 when either side has no content tokens, so the caller's other
    signals decide.

    Token comparison uses the same fused similarity as the whole-string channel,
    including the vowel-blind skeleton route. Without that, alignment silently
    re-imposes the spelling strictness the skeleton exists to remove: "jaln"
    against the variant "jalna" scores 0.94 fused yet aligns at only 0.62, and the
    product falls back below the threshold. ``skeleton_weight`` defaults to 0 so
    the function stays a pure literal comparison for callers that want one.
    """
    if not span_tokens or not variant_tokens:
        return 1.0
    span_grams = [character_ngrams(token) for token in span_tokens]
    variant_grams = [character_ngrams(token) for token in variant_tokens]
    span_skeletons = [
        character_ngrams(skeleton_form(token, skeleton_min_chars)) for token in span_tokens
    ]
    variant_skeletons = [
        character_ngrams(skeleton_form(token, skeleton_min_chars)) for token in variant_tokens
    ]

    def best_mean(
        sources: list[frozenset[str]],
        source_skeletons: list[frozenset[str]],
        targets: list[frozenset[str]],
        target_skeletons: list[frozenset[str]],
    ) -> float:
        return sum(
            max(
                orthographic_similarity(
                    source, target, source_skeleton, target_skeleton, skeleton_weight
                )
                for target, target_skeleton in zip(targets, target_skeletons)
            )
            for source, source_skeleton in zip(sources, source_skeletons)
        ) / len(sources)

    return min(
        best_mean(span_grams, span_skeletons, variant_grams, variant_skeletons),
        best_mean(variant_grams, variant_skeletons, span_grams, span_skeletons),
    )


def ground_candidates(
    candidates: list[CandidateSpan],
    index: TerminologyIndex,
    encoder: TextEncoder,
    resources: LinguisticResources,
    settings: Settings,
) -> tuple[list[tuple[CandidateSpan, str, float, dict[str, Any]]], float, int, list[dict[str, Any]]]:
    """Score every candidate against every terminology variant.

    Returns ``(matches, latency_ms, embedded_count, trace)`` where each match is
    ``(candidate, concept_key, fused_score, score_components)``.
    """
    if not candidates or index.variant_count == 0:
        return [], 0.0, 0, []

    # De-duplicate identical surfaces before inference: repeated words in a long
    # description would otherwise be embedded several times.
    unique_texts: list[str] = []
    text_to_row: dict[str, int] = {}
    for candidate in candidates:
        if candidate.text not in text_to_row:
            text_to_row[candidate.text] = len(unique_texts)
            unique_texts.append(candidate.text)

    stopwords = resources.normalization.stopwords

    encode_result = encoder.encode(unique_texts)
    span_embeddings = encode_result.embeddings

    # Both matrices are L2-normalised, so the dot product *is* cosine similarity.
    cosine = span_embeddings @ index.embeddings.T  # (unique_spans, variants)

    folded_cache = {
        text: fold_roman(text, resources.normalization) for text in unique_texts
    }
    skeleton_weight = settings.extraction_skeleton_weight
    skeleton_min_chars = settings.extraction_skeleton_min_chars
    # The skeleton discount belongs to the whole-string channel, which prices the
    # *quality* of the character match. Token alignment asks a different,
    # structural question - does every token have a counterpart on the other side?
    # A misspelled counterpart is still a counterpart, so it counts in full here.
    # Applying the discount in both places multiplies it (0.9 x 0.9 = 0.81) and
    # re-imposes exactly the spelling strictness the skeleton route exists to
    # remove: measured, "jaln" reached 0.919 fused but fell to 0.827 after a second
    # 0.9, just under the 0.84 threshold.
    alignment_skeleton_weight = 1.0 if skeleton_weight > 0.0 else 0.0
    orthographic = np.vstack(
        [
            _orthographic_scores(
                folded_cache[text], index, skeleton_weight, skeleton_min_chars
            )
            for text in unique_texts
        ]
    )

    # ---- length compatibility -------------------------------------------
    # Sentence embeddings of short phrases are dominated by their shared tokens,
    # so "pair" sits very close to "nange pair chalna" and to "dono pair". Scaling
    # by the content-token length ratio removes that whole class of false
    # positive without touching genuine same-length matches.
    span_lengths = np.array(
        [
            max(1, len(content_tokens(text, stopwords)))
            for text in unique_texts
        ],
        dtype="float32",
    )
    variant_lengths = index.variant_content_lengths[None, :]
    span_lengths_column = span_lengths[:, None]
    ratio = np.minimum(span_lengths_column, variant_lengths) / np.maximum(
        span_lengths_column, variant_lengths
    )
    length_factor = ratio ** settings.extraction_length_penalty_alpha

    w_emb = settings.extraction_weight_embedding
    w_orth = settings.extraction_weight_orthographic
    # ---- match quality vs evidence weight -------------------------------
    # These are two different questions and only the first one is a matching
    # decision:
    #
    #   match quality  - does this span say this surface form?  (lexical/semantic)
    #   variant weight - how strongly does that surface form imply the concept?
    #                    (clinical judgement, set in the terminology YAML)
    #
    # Folding the weight into the score *before* the threshold conflates them, and
    # silently makes low-weight variants unmatchable: a variant weighted 0.8 caps
    # its own score at 0.8, which can never clear a 0.84 threshold. Measured, the
    # colloquial "आग लगी" scored a perfect match against itself - cosine 1.000,
    # orthographic 1.000, alignment 1.000 - and still failed at 0.800. 31 of 542
    # variants (5.7%) were unreachable this way, 24 of them colloquial, which is
    # exactly the register real patients use.
    #
    # So the threshold is applied to match quality, and the weight scales the
    # reported confidence and the ranking between competing concepts. A hedged
    # colloquialism can now ground, but still loses to a canonical term.
    match_quality = (w_emb * cosine + w_orth * orthographic) * length_factor

    # ---- same-script orthographic floor ---------------------------------
    # Within a single script, a match with no character overlap at all means the
    # embedding is responding to nothing lexical. Short romanised tokens are where
    # this bites: during evaluation "nange" scored 0.94 cosine against the variant
    # "jalna" with zero trigram overlap, inventing a burning symptom. Cross-script
    # pairs are exempt because genuine synonyms across scripts share no characters
    # ("numbness" / "सुन्नपन"), which is exactly what the encoder is for.
    floor = settings.extraction_min_same_script_orthographic
    # Script identity is compared per script, not as "Devanagari or not". With
    # six scripts in play that distinction is load-bearing: a Tamil span and a
    # Telugu variant are both non-Devanagari, so a boolean test would call them
    # same-script and let எரிச்சல் match against మంట on cosine alone. Comparing
    # actual script identity keeps each language's variants separated.
    span_script_ids = np.array([_script_id(script_of(text)) for text in unique_texts])
    variant_script_ids = np.array(
        [_script_id_from_name(variant.script) for variant in index.variants]
    )
    same_script = span_script_ids[:, None] == variant_script_ids[None, :]
    if floor > 0.0:
        match_quality = np.where(same_script & (orthographic < floor), 0.0, match_quality)

    # ---- cross-script policy --------------------------------------------
    # Across scripts the orthographic channel is structurally zero, so a match
    # rests entirely on cosine - and for short spans that cosine is not
    # discriminative. Every remaining false positive in the evaluation was of this
    # form ("रहती" -> "raat mein", "ठंडे" -> "soojan", "walk" -> "चलने से").
    # The terminology holds Devanagari, romanised and English variants for every
    # concept, so refusing cross-script matches costs no coverage in practice.
    if not settings.extraction_allow_cross_script_match:
        match_quality = np.where(same_script, match_quality, 0.0)
    else:
        match_quality = np.where(
            same_script | (cosine >= settings.extraction_min_cross_script_similarity),
            match_quality,
            0.0,
        )

    # ---- same-script token alignment ------------------------------------
    # Applied only to pairs that would otherwise pass, so the cost is negligible.
    # Same-script only, for the same reason as the floor above: across scripts
    # there are no shared characters to align.
    alignment_matrix = np.ones_like(match_quality)
    # Both sides must be tokenised from the *same* representation. Comparing
    # folded variant tokens against unfolded span tokens silently misaligns
    # ("raat" vs the folded "rat") and destroys recall.
    span_token_lists = [
        content_tokens(folded_cache[text] or text, stopwords) for text in unique_texts
    ]
    passing = np.argwhere(match_quality >= settings.extraction_min_similarity)
    for span_row, variant_row in passing:
        if not same_script[span_row, variant_row]:
            continue
        variant = index.variants[variant_row]
        variant_tokens = content_tokens(variant.folded_form or variant.normalized_form, stopwords)
        # Alignment exists to catch tokens with no counterpart on the other side.
        # That cannot happen when both sides are a single content token, where the
        # measure degenerates to the whole-string Dice already inside `fused` and
        # simply squares it - penalising one imperfect spelling twice. Measured,
        # "tinglin" against "tingling" scored 0.843 fused and was then multiplied
        # by its own 0.778 overlap down to 0.656. Skipping the redundant case is
        # what lets a single misspelled word ground at all.
        if len(variant_tokens) <= 1 and len(span_token_lists[span_row]) <= 1:
            continue
        alignment = token_alignment(
            span_token_lists[span_row],
            variant_tokens,
            alignment_skeleton_weight,
            skeleton_min_chars,
        )
        alignment_matrix[span_row, variant_row] = alignment
    match_quality = match_quality * alignment_matrix
    # Evidence weight applied *after* the gate: it ranks and scales confidence,
    # it does not decide whether the span matched. See the note above.
    fused = match_quality * index.variant_weights[None, :]

    threshold = settings.extraction_min_similarity
    top_per_span = settings.extraction_top_concepts_per_span
    margin = settings.extraction_span_margin

    matches: list[tuple[CandidateSpan, str, float, dict[str, Any]]] = []
    trace: list[dict[str, Any]] = []

    for candidate in candidates:
        row = text_to_row[candidate.text]
        row_scores = fused[row]
        if row_scores.size == 0:
            continue
        # Collapse variants to concepts: a concept's score is its best variant.
        # Gate on match quality, rank on the weighted score.
        best_by_concept: dict[str, tuple[float, int]] = {}
        for variant_row, score in enumerate(row_scores):
            if match_quality[row, variant_row] < threshold:
                continue
            concept_key = index.variants[variant_row].concept_key
            current = best_by_concept.get(concept_key)
            if current is None or score > current[0]:
                best_by_concept[concept_key] = (float(score), variant_row)

        if not best_by_concept:
            continue

        ranked = sorted(best_by_concept.items(), key=lambda item: item[1][0], reverse=True)
        # Winner-take-all with a margin: a span refers to one thing. Keeping every
        # concept above the threshold makes "pair" simultaneously a foot, a
        # bilateral-distribution marker and barefoot walking.
        best_score = ranked[0][1][0]
        ranked = [
            item for item in ranked if item[1][0] >= best_score - margin
        ][:top_per_span]
        trace_entry: dict[str, Any] = {
            "span": candidate.text,
            "char_start": candidate.char_start,
            "char_end": candidate.char_end,
            "matches": [],
        }
        for concept_key, (score, variant_row) in ranked:
            variant = index.variants[variant_row]
            components = {
                "fused_score": round(score, 4),
                # What the threshold was actually applied to, kept separate from
                # the weighted score so a reviewer can see which of the two
                # decided the outcome.
                "match_quality": round(float(match_quality[row, variant_row]), 4),
                "embedding_cosine": round(float(cosine[row, variant_row]), 4),
                "orthographic_dice": round(float(orthographic[row, variant_row]), 4),
                "length_factor": round(float(length_factor[row, variant_row]), 4),
                "token_alignment": round(float(alignment_matrix[row, variant_row]), 4),
                "variant_weight": round(variant.weight, 3),
                "matched_variant": variant.surface_form,
                "matched_variant_language": variant.language,
                "matched_variant_type": variant.variant_type,
                "weight_embedding": w_emb,
                "weight_orthographic": w_orth,
            }
            matches.append((candidate, concept_key, score, components))
            trace_entry["matches"].append(
                {
                    "concept_key": concept_key,
                    "score": round(score, 4),
                    "embedding_cosine": components["embedding_cosine"],
                    "orthographic_dice": components["orthographic_dice"],
                    "matched_variant": variant.surface_form,
                }
            )
        trace.append(trace_entry)

    return matches, encode_result.latency_ms, len(unique_texts), trace


# ---------------------------------------------------------------------------
# 4. Span resolution
# ---------------------------------------------------------------------------
def resolve_matches(
    matches: list[tuple[CandidateSpan, str, float, dict[str, Any]]],
    index: TerminologyIndex,
    normalized: NormalizedText,
) -> list[ExtractedEntity]:
    """Greedily select non-conflicting entities, best score first.

    Two constraints:

    * **One entity per concept.** A concept mentioned twice yields one entity;
      the mention count is aggregated later at the symptom level.
    * **One entity per (entity type, text region).** Prevents "पैरों में जलन",
      "में जलन" and "जलन" all becoming SYMPTOM entities. Longer spans win when
      they score higher, which is the usual case for multi-word variants.
    """
    # Highest score first; on an exact tie prefer the *longer* span, because a
    # longer match that scores just as well is the more specific reading.
    # Concretely: "chadar se dard" -> allodynia and "dard" -> generic pain both
    # score 1.0, and the specific finding is the clinically useful one.
    #
    # This is safe against runaway spans because the content-length penalty
    # already discounts a long span matched to a short variant, so an
    # over-inclusive n-gram cannot reach a tie in the first place.
    ordered = sorted(matches, key=lambda item: (-item[2], -item[0].n))
    accepted: list[ExtractedEntity] = []
    used_concepts: set[str] = set()
    occupied: list[tuple[str, int, int]] = []  # (entity_type, char_start, char_end)

    for candidate, concept_key, score, components in ordered:
        concept = index.concept(concept_key)
        if concept is None or not concept.is_matchable:
            continue
        if concept_key in used_concepts:
            continue
        conflict = any(
            entity_type == concept.entity_type
            and candidate.char_start < end
            and candidate.char_end > start
            for entity_type, start, end in occupied
        )
        if conflict:
            continue
        # Cross-type containment suppression, in both directions. One stretch of
        # text denotes one thing, so if a candidate span contains - or is
        # contained by - an already-accepted span, the lower-scoring one (always
        # the candidate, since we iterate by descending score) is dropped.
        #   "pair bahut" -> foot_wound   dropped: contains accepted "pair"
        #   "मवाद"       -> severity     dropped: inside accepted "मवाद निकल"
        # Partial overlaps are still allowed, which preserves genuine neighbours
        # like "bahut jalte" (severity) and "raat ko bahut" (nocturnal).
        nested = any(
            (candidate.char_start <= start and candidate.char_end >= end)
            or (start <= candidate.char_start and end >= candidate.char_end)
            for _, start, end in occupied
        )
        if nested:
            continue

        original_start, original_end = normalized.to_original_span(
            candidate.char_start, candidate.char_end
        )
        accepted.append(
            ExtractedEntity(
                entity_type=concept.entity_type,
                mention_text=normalized.original[original_start:original_end],
                char_start=original_start,
                char_end=original_end,
                confidence=float(score),
                extraction_method="embedding_similarity",
                concept_key=concept_key,
                concept_label_en=concept.label_en,
                concept_label_hi=concept.label_hi,
                semantic_group=concept.semantic_group,
                score_components=components,
                token_start=candidate.token_start,
                token_end=candidate.token_end,
            )
        )
        used_concepts.add(concept_key)
        occupied.append((concept.entity_type, candidate.char_start, candidate.char_end))

    accepted.sort(key=lambda entity: entity.char_start)
    return accepted


# ---------------------------------------------------------------------------
# 5. Attributes: negation, uncertainty, duration, onset
# ---------------------------------------------------------------------------
def apply_negation(
    entities: list[ExtractedEntity],
    analysis: NegationAnalysis,
    resources: LinguisticResources,
) -> None:
    """Flag entities that fall inside a negation or uncertainty scope."""
    multiplier = resources.negation.uncertainty_multiplier
    negatable = resources.negation.negatable_entity_types
    for entity in entities:
        # Only finding-type entities can be negated: denying "burning in the
        # feet" denies the burning, not the feet.
        if not negatable or entity.entity_type in negatable:
            negation = analysis.negation_for(entity.token_start, entity.token_end)
            if negation is not None:
                entity.is_negated = True
                entity.negation_cue = negation.cue_surface
        uncertainty = analysis.uncertainty_for(entity.token_start, entity.token_end)
        if uncertainty is not None:
            entity.is_uncertain = True
            entity.uncertainty_cue = uncertainty.cue_surface
            entity.confidence = round(entity.confidence * multiplier, 6)
            entity.score_components = {
                **entity.score_components,
                "uncertainty_multiplier": multiplier,
            }


def extract_temporal_entities(
    normalized: NormalizedText, resources: LinguisticResources, tokens: list[Token]
) -> list[ExtractedEntity]:
    """DURATION and ONSET entities from the deterministic parser."""
    entities: list[ExtractedEntity] = []

    def token_range(char_start: int, char_end: int) -> tuple[int, int]:
        covered = [
            token.index for token in tokens if token.start < char_end and token.end > char_start
        ]
        return (covered[0], covered[-1] + 1) if covered else (0, 0)

    for duration in extract_durations(normalized.text, resources.temporal):
        start, end = normalized.to_original_span(duration.char_start, duration.char_end)
        token_start, token_end = token_range(duration.char_start, duration.char_end)
        entities.append(
            ExtractedEntity(
                entity_type=DURATION_ENTITY_TYPE,
                mention_text=normalized.original[start:end],
                char_start=start,
                char_end=end,
                confidence=duration.confidence,
                extraction_method="pattern",
                normalized_value=duration.to_normalized_value(),
                score_components={
                    "parser": "compositional_numeric",
                    "unit": duration.unit,
                    "approximate": duration.approximate,
                },
                token_start=token_start,
                token_end=token_end,
            )
        )

    for onset in extract_onsets(normalized.text, resources.temporal):
        start, end = normalized.to_original_span(onset.char_start, onset.char_end)
        token_start, token_end = token_range(onset.char_start, onset.char_end)
        entities.append(
            ExtractedEntity(
                entity_type=ONSET_ENTITY_TYPE,
                mention_text=normalized.original[start:end],
                char_start=start,
                char_end=end,
                confidence=onset.confidence,
                extraction_method="pattern",
                concept_label_en=onset.label_en,
                concept_label_hi=onset.label_hi,
                normalized_value=onset.to_normalized_value(),
                score_components={"parser": "onset_lexicon"},
                token_start=token_start,
                token_end=token_end,
            )
        )

    return entities


# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------
def extract_entities(
    normalized: NormalizedText,
    index: TerminologyIndex,
    resources: LinguisticResources,
    settings: Settings | None = None,
) -> ExtractionResult:
    """Run the configured extraction backend over normalised text."""
    settings = settings or get_settings()
    started = time.perf_counter()
    tokens = tokenize(normalized.text)
    notes: list[str] = []

    # Temporal expressions are resolved first, deterministically, and their
    # character ranges are then masked out of candidate generation. Anything the
    # duration parser has already explained must not be offered to the grounder.
    temporal_entities = extract_temporal_entities(normalized, resources, tokens)
    normalized_ranges: list[tuple[int, int]] = []
    for duration in extract_durations(normalized.text, resources.temporal):
        normalized_ranges.append((duration.char_start, duration.char_end))
    for onset in extract_onsets(normalized.text, resources.temporal):
        normalized_ranges.append((onset.char_start, onset.char_end))

    candidates = generate_candidates(
        normalized.text,
        tokens,
        resources,
        settings.extraction_max_ngram,
        excluded_ranges=normalized_ranges,
    )

    registry = get_model_registry()
    encoder = registry.get_encoder(ModelRole.CONCEPT, settings)

    entities: list[ExtractedEntity] = []
    latency_ms = 0.0
    embedded = 0
    trace: list[dict[str, Any]] = []
    backend = str(settings.extraction_backend)

    if settings.extraction_backend in (
        ExtractionBackend.EMBEDDING_SIMILARITY,
        ExtractionBackend.HYBRID,
    ):
        matches, latency_ms, embedded, trace = ground_candidates(
            candidates, index, encoder, resources, settings
        )
        entities.extend(resolve_matches(matches, index, normalized))

    if settings.extraction_backend in (
        ExtractionBackend.TOKEN_CLASSIFICATION,
        ExtractionBackend.HYBRID,
    ):
        # The supervised backend needs a fine-tuned artefact. Rather than
        # silently returning nothing (or worse, fabricating entities), report the
        # situation so the API can surface it.
        from app.nlp.token_classifier import extract_with_token_classifier

        supervised, note = extract_with_token_classifier(
            normalized, tokens, index, settings
        )
        if note:
            notes.append(note)
        if supervised:
            existing = {
                (entity.entity_type, entity.char_start, entity.char_end) for entity in entities
            }
            for entity in supervised:
                key = (entity.entity_type, entity.char_start, entity.char_end)
                if key not in existing:
                    entities.append(entity)
                    existing.add(key)

    entities.extend(temporal_entities)

    analysis = analyse_negation(tokens, resources.negation)
    apply_negation(entities, analysis, resources)
    entities.sort(key=lambda entity: (entity.char_start, entity.entity_type))

    elapsed_ms = (time.perf_counter() - started) * 1000.0
    logger.info(
        "entity extraction complete",
        extra={
            "backend": backend,
            "candidates": len(candidates),
            "embedded": embedded,
            "entities": len(entities),
            "negated": sum(1 for entity in entities if entity.is_negated),
            "inference_ms": round(latency_ms, 1),
            "stage_ms": round(elapsed_ms, 1),
        },
    )
    return ExtractionResult(
        entities=entities,
        backend=backend,
        candidate_count=len(candidates),
        embedded_count=embedded,
        inference_latency_ms=latency_ms,
        token_count=len([token for token in tokens if is_word_token(token)]),
        subword_preview=encoder.tokenize_preview(normalized.text),
        model_name=encoder.model_name,
        model_revision=encoder.revision,
        grounding_trace=trace,
        backend_notes=notes,
    )


__all__ = [
    "CandidateSpan",
    "DURATION_ENTITY_TYPE",
    "ExtractedEntity",
    "ExtractionResult",
    "ONSET_ENTITY_TYPE",
    "apply_negation",
    "extract_entities",
    "extract_temporal_entities",
    "generate_candidates",
    "ground_candidates",
    "resolve_matches",
]
